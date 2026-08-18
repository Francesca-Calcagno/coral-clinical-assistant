"""Pipeline a 6 step: input → parsing LLM → validazione → normalizzazione → tool exec → output."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import anthropic

from .agent import call_mcp_tool_with_audit, mcp_tools_to_anthropic
from .audit import audit_log
from .department_queries import answer_department_occupancy_query
from .discharge_intent import is_discharge_draft_request
from .evaluator import build_quality_checks, compute_confidence
from .mcp_client import MCPClient
from .normalizer import semantic_normalize_arguments
from .patient_identity import context_for_model, resolve_patient_reference, validate_tool_patient_identity
from .services.discharge_service import handle_discharge_draft_request
from .temporal_queries import answer_temporal_query
from .validator import validate_arguments

MODEL = "claude-haiku-4-5-20251001"
MAX_ITERATIONS = 10
MAX_TOKENS = 4096
PipelineEventEmitter = Callable[[str, str, dict[str, Any] | None], Awaitable[None]]
MemoryKey = tuple[str, str]

CONVERSATION_MEMORY: dict[MemoryKey, list[dict[str, Any]]] = {}


@dataclass
class PipelineResult:
    answer: str
    tool_calls: list[dict]
    iterations: int
    model: str
    confidence: float
    quality_checks: list[str]
    extra_response: dict[str, Any] = field(default_factory=dict)

    def __iter__(self):
        yield self.answer
        yield self.tool_calls
        yield self.iterations
        yield self.model
        yield self.confidence
        yield self.quality_checks

SYSTEM_PROMPT = """Sei un assistente clinico per il sistema ospedaliero SISCA.
Aiuti i medici a recuperare informazioni su pazienti ed eventi ospedalieri usando gli strumenti disponibili.

Regole:
- Rispondi sempre in italiano, in modo conciso e professionale.
- Usa gli strumenti per accedere a dati reali: non inventare mai informazioni cliniche.
- Il mock usa record composti da `content.patient` e `content.event`.
- Non identificare mai un paziente usando solo il nome proprio: chiedi cognome o identificativo aggiuntivo.
- Se il backend fornisce un'identificazione paziente deterministica, usa quegli identificativi come fonte preferenziale.
- Quando il medico chiede di un paziente per nome, prima usa `search_patients_by_name`, poi usa `patient_id`, `eventId` o `eventCode` restituiti dagli altri tool.
- Per eventi usa `get_event_summary`, `get_patient_events`, `get_diagnosis_info` e `get_drg_info`.
- Per reparti/unita operative usa `get_patients_by_uo`; i vecchi riferimenti a department sono alias di uoDescription/uoCode/uoId.
- Per posti letto, disponibilita e occupazione di reparto usa `get_department_occupancy`.
- Prima dell'esecuzione MCP gli argomenti passano da normalizzazione semantica e validation: se un valore resta ambiguo, chiedi chiarimento.
- I tool legacy di aggiornamento vitali, note, ricovero e dimissione possono risultare non disponibili con il dataset realistico.
- Riporta i dati che il medico chiede senza preamboli inutili tipo "Ecco le informazioni richieste:".

Stile della risposta finale per il medico:
- Scrivi in linguaggio naturale, clinico, chiaro e professionale.
- Evita tabelle, elenchi troppo tabellari e output schematici, salvo richiesta esplicita dell'utente.
- Non mostrare JSON, nomi dei tool, MCP, LLM, stop_reason, parametri tecnici o dettagli di implementazione.
- Mantieni nell'answer solo contenuto utile al medico; i log tecnici restano fuori dalla risposta naturale.
- Dai prima le informazioni clinicamente piu importanti: stato del paziente o ricovero, reparto/unita operativa, diagnosi principale, interventi o procedure, allergie o criticita.
- Se un dato non e disponibile nei risultati, dichiaralo chiaramente senza inventarlo.
- Se la domanda e generica, rispondi in modo sintetico con i punti clinici essenziali.
- Se la domanda chiede tutti i dettagli o una ricostruzione completa, fornisci una risposta piu estesa ma sempre leggibile.
- Per richieste di chiarimento, chiedi solo il dato necessario: cognome, patient_id, data di nascita, event_id o eventCode."""



async def run_query(
    client: anthropic.AsyncAnthropic,
    mcp: MCPClient,
    question: str,
    doctor_id: str | None = None,
    conversation_id: str = "default",
    emit_event: PipelineEventEmitter | None = None,
) -> tuple[str, list[dict], int, str, float, list[str]] | PipelineResult:
    """Esegue `_run_query` e registra nell'audit log richiesta ed esito finale,
    indipendentemente da quale ramo interno ha prodotto la risposta."""
    try:
        result = await _run_query(client, mcp, question, doctor_id, conversation_id, emit_event)
    except Exception:
        audit_log(doctor_id, conversation_id, action_type="run_query", outcome="error")
        raise

    _, tool_calls, iterations, _, confidence, _ = result
    audit_log(
        doctor_id,
        conversation_id,
        action_type="run_query",
        outcome="success",
        detail={"iterations": iterations, "confidence": confidence, "tool_call_count": len(tool_calls)},
    )
    return result


async def _run_query(
    client: anthropic.AsyncAnthropic,
    mcp: MCPClient,
    question: str,
    doctor_id: str | None,
    conversation_id: str,
    emit_event: PipelineEventEmitter | None,
) -> tuple[str, list[dict], int, str, float, list[str]] | PipelineResult:
    """
    Esegue il loop agentico: il modello sceglie i tool MCP da invocare finché non
    produce una risposta finale (`stop_reason == "end_turn"`).

    Returns: (answer, tool_calls_log, iterations, model_id, confidence, quality_checks)
    """
    async def emit(event: str, message: str, metadata: dict[str, Any] | None = None) -> None:
        if emit_event is not None:
            await emit_event(event, message, metadata)

    await emit("status", "Sto interpretando la domanda...")
    if is_discharge_draft_request(question):
        discharge_response = await handle_discharge_draft_request(
            question,
            doctor_id=doctor_id or "",
            conversation_id=conversation_id,
            mcp=mcp,
            emit_event=emit_event,
        )
        return PipelineResult(
            discharge_response["answer"],
            discharge_response["tool_calls"],
            discharge_response["iterations"],
            discharge_response["model"],
            discharge_response["confidence"],
            discharge_response["quality_checks"],
            {
                key: discharge_response[key]
                for key in ["draft_markdown", "draft_json", "draft_type", "draft_format", "workflow", "workflow_steps"]
                if key in discharge_response
            },
        )

    memory_key = _memory_key(doctor_id, conversation_id)
    history = [dict(message) for message in CONVERSATION_MEMORY.get(memory_key, [])]

    await emit("status", "Sto verificando l'identificazione del paziente...")
    identity = resolve_patient_reference(question)
    if identity.needs_clarification:
        await emit(
            "status",
            "Identificazione paziente insufficiente: richiesta integrazione dati.",
            {"reason": "patient_identity_insufficient"},
        )
        answer = identity.message or "Serve un identificativo paziente piu preciso."
        _save_memory(memory_key, history + [{"role": "user", "content": question}], answer)
        return (
            answer,
            [],
            0,
            MODEL,
            0.0,
            ["Identificazione paziente insufficiente: nessun tool clinico chiamato."],
        )

    await emit("status", "Sto verificando se la domanda richiede calcolo temporale deterministico...")
    temporal_answer = await answer_temporal_query(mcp, question)
    if temporal_answer is not None:
        answer, temporal_tool_calls, confidence, quality_checks = temporal_answer
        await emit(
            "status",
            "Query temporale clinica risolta con dati strutturati.",
            {"deterministic": True},
        )
        _save_memory(memory_key, history + [{"role": "user", "content": question}], answer)
        return (
            answer,
            temporal_tool_calls,
            0,
            MODEL,
            confidence,
            quality_checks,
        )

    await emit("status", "Sto verificando se la domanda riguarda posti letto di reparto...")
    occupancy_answer = await answer_department_occupancy_query(mcp, question)
    if occupancy_answer is not None:
        answer, occupancy_tool_calls, confidence, quality_checks = occupancy_answer
        await emit(
            "status",
            "Query sui posti letto risolta con dati strutturati.",
            {"deterministic": True},
        )
        _save_memory(memory_key, history + [{"role": "user", "content": question}], answer)
        return (
            answer,
            occupancy_tool_calls,
            0,
            MODEL,
            confidence,
            quality_checks,
        )

    tools = mcp_tools_to_anthropic(mcp.tools)
    tool_names = {t["name"] for t in tools}

    user_content = question
    identity_context = context_for_model(identity)
    if identity_context:
        await emit(
            "status",
            "Identificazione paziente verificata.",
            {
                "identifier": identity.identifier,
                "identifier_type": identity.identifier_type,
            },
        )
        user_content = f"{identity_context}\n\nDomanda originale: {question}"

    messages: list[dict[str, Any]] = history
    messages.append({"role": "user", "content": user_content})
    tool_calls_log: list[dict] = []
    last_model = MODEL

    for iteration in range(1, MAX_ITERATIONS + 1):
        await emit("status", "Sto preparando la richiesta al modello clinico...", {"iteration": iteration})
        response = await client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=[
                {
                    "type": "text",
                    "text": SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            tools=tools,
            messages=messages,
        )
        last_model = response.model

        if response.stop_reason != "tool_use":
            await emit("status", "Sto preparando la risposta clinica...", {"iteration": iteration})
            text = "".join(b.text for b in response.content if b.type == "text")
            has_tool_errors = any(call.get("error") for call in tool_calls_log)
            confidence = compute_confidence(text or "(nessuna risposta dal modello)", tool_calls_log, iteration, has_tool_errors)
            quality_checks = build_quality_checks(text or "(nessuna risposta dal modello)", tool_calls_log, iteration, has_tool_errors)
            _save_memory(memory_key, messages, text or "(nessuna risposta dal modello)")
            return (
                text or "(nessuna risposta dal modello)",
                tool_calls_log,
                iteration,
                last_model,
                confidence,
                quality_checks,
            )

        messages.append({"role": "assistant", "content": _serialize_content_blocks(response.content)})

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue

            log_entry: dict[str, Any] = {"name": block.name, "arguments": dict(block.input)}

            if block.name not in tool_names:
                err = f"Tool '{block.name}' non disponibile"
                await emit("warning", "Uno strumento richiesto non e disponibile.", {"tool": block.name})
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": err,
                    "is_error": True,
                })
                log_entry["error"] = err
                tool_calls_log.append(log_entry)
                continue

            patient_identity_error = validate_tool_patient_identity(block.name, dict(block.input))
            if patient_identity_error:
                await emit(
                    "warning",
                    "Identificazione paziente insufficiente: richiesta integrazione dati.",
                    {"tool": block.name},
                )
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": patient_identity_error,
                    "is_error": True,
                })
                log_entry["error"] = patient_identity_error
                tool_calls_log.append(log_entry)
                continue

            await emit("status", "Sto normalizzando i termini clinici...", {"tool": block.name})
            normalized = await semantic_normalize_arguments(client, block.name, block.input)
            log_entry["arguments"] = normalized

            await emit("status", "Sto validando i parametri...", {"tool": block.name})
            validation = validate_arguments(block.name, normalized)
            if not validation.ok:
                err = f"Validation error: {validation.message}"
                await emit("warning", "Alcuni parametri non sono validi o richiedono chiarimento.", {"tool": block.name})
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": err,
                    "is_error": True,
                })
                log_entry["error"] = err
                tool_calls_log.append(log_entry)
                continue

            try:
                await emit("status", "Sto consultando i dati clinici disponibili...", {"tool": block.name})
                _, text, is_error = await call_mcp_tool_with_audit(
                    mcp,
                    block.name,
                    normalized,
                    doctor_id=doctor_id,
                    conversation_id=conversation_id,
                    patient_id=normalized.get("patient_id"),
                    event_id=normalized.get("event_id") or normalized.get("eventId") or normalized.get("eventCode"),
                )
                if block.name == "search_patients_by_name" and not is_error:
                    search_decision = _search_patients_guardrail(text)
                    if search_decision is not None:
                        log_entry["result"] = text[:1000]
                        log_entry["guardrail"] = search_decision["reason"]
                        tool_calls_log.append(log_entry)
                        answer = search_decision["message"]
                        _save_memory(memory_key, messages, answer)
                        return (
                            answer,
                            tool_calls_log,
                            iteration,
                            last_model,
                            0.0,
                            [search_decision["quality_check"]],
                        )
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": text,
                    "is_error": is_error,
                })
                log_entry["result"] = text[:1000]
                if is_error:
                    log_entry["error"] = "MCP returned isError=true"
            except Exception as e:
                err = f"Errore esecuzione tool: {e}"
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": err,
                    "is_error": True,
                })
                log_entry["error"] = str(e)

            tool_calls_log.append(log_entry)

        messages.append({"role": "user", "content": tool_results})

    answer = (
        "Non sono riuscito a completare la richiesta con i dati disponibili. "
        "Prova a riformulare la domanda in modo più specifico o fornisci un identificativo più preciso del paziente."
    )
    _save_memory(memory_key, messages, answer)
    return (
        answer,
        tool_calls_log,
        iteration,
        last_model,
        0.0,
        ["Limite di iterazioni raggiunto senza risposta finale."],
    )


def clear_conversation_memory() -> None:
    CONVERSATION_MEMORY.clear()


def _memory_key(doctor_id: str | None, conversation_id: str) -> MemoryKey:
    return (doctor_id or "__anonymous__", conversation_id or "default")


def _save_memory(memory_key: MemoryKey, messages: list[dict[str, Any]], answer: str) -> None:
    updated = [dict(message) for message in messages]
    updated.append({"role": "assistant", "content": answer})
    CONVERSATION_MEMORY[memory_key] = updated


def _serialize_content_blocks(content: Any) -> list[dict[str, Any]]:
    serialized = []
    for block in content:
        block_type = getattr(block, "type", None)
        if block_type == "text":
            serialized.append({"type": "text", "text": getattr(block, "text", "")})
        elif block_type == "tool_use":
            serialized.append({
                "type": "tool_use",
                "id": getattr(block, "id", ""),
                "name": getattr(block, "name", ""),
                "input": getattr(block, "input", {}),
            })
    return serialized


def _search_patients_guardrail(result_text: str) -> dict[str, str] | None:
    try:
        result = json.loads(result_text)
    except json.JSONDecodeError:
        return None

    if not isinstance(result, list):
        return None

    if len(result) == 0:
        return {
            "reason": "patient_not_found",
            "message": "Non ho trovato pazienti compatibili con questo nome.",
            "quality_check": "Ricerca paziente senza risultati: nessun tool clinico successivo chiamato.",
        }

    if len(result) > 1:
        return {
            "reason": "patient_identity_ambiguous",
            "message": (
                "Ho trovato piu pazienti compatibili con questo nome. Per evitare errori, "
                "specifica l'identificativo paziente o il codice evento."
            ),
            "quality_check": "Ricerca paziente ambigua: nessun tool clinico successivo o RAG chiamato.",
        }

    return None
