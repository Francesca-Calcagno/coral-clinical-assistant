"""Servizio isolato per richieste esplicite di bozza dimissione."""

from __future__ import annotations

from typing import Any, Awaitable, Callable
import logging
import re

from app.agent import mcp_result_to_text
from app.audit import audit_log
from app.discharge_intent import extract_discharge_identifiers, extract_patient_name_candidate
from app.rag.discharge_draft_builder import (
    EXITUS_INSTRUCTIONS,
    MISSING_NARRATIVE,
    MANUAL_REQUIRED_SECTION_KEYS,
    RAG_NARRATIVE_SECTION_KEYS,
    STRUCTURED_SECTION_KEYS,
    build_structured_values,
    load_patient_event_record,
)
from app.rag.discharge_field_evidence_builder import (
    build_evidence_for_structured_template,
    field_evidence_summary,
)
from app.rag.discharge_narrative_synthesizer import synthesize_section_with_claude
from app.rag.structured_discharge_template import (
    build_sections_from_structured_template,
    load_structured_discharge_template_info,
    render_structured_sections_markdown,
    structured_template_coverage,
)
from app.rag.template_section_mapping import infer_narrative_placeholder_from_section_title


logger = logging.getLogger(__name__)

DISCHARGE_MODEL = "discharge-draft-builder"
CLARIFICATION_MESSAGE = (
    "Per generare la lettera di dimissione ho bisogno di un identificativo univoco "
    "del paziente o dell'evento, ad esempio eventCode, eventId o patientId."
)
AMBIGUOUS_MESSAGE = (
    "Ho trovato più pazienti compatibili. Per evitare errori, inserisci patientId o eventCode."
)

PipelineEventEmitter = Callable[[str, str, dict[str, Any] | None], Awaitable[None]]

# TODO: Future refactor: introduce Protocol interfaces for draft generators/renderers.


async def handle_discharge_draft_request(
    question: str,
    doctor_id: str,
    conversation_id: str | None = None,
    mcp: Any | None = None,
    emit_event: PipelineEventEmitter | None = None,
) -> dict[str, Any]:
    async def emit(event: str, message: str, metadata: dict[str, Any] | None = None) -> None:
        if emit_event is not None:
            await emit_event(event, message, metadata)

    await emit("status", "Riconosciuta richiesta di lettera di dimissione")
    workflow_steps = ["intent_detection"]
    tool_calls_log: list[dict[str, Any]] = []
    identifiers = extract_discharge_identifiers(question)
    workflow_steps.append("identifier_extraction")
    if not identifiers:
        name_candidate = extract_patient_name_candidate(question)
        if name_candidate and mcp is not None:
            await emit("status", "Ricerca paziente tramite MCP")
            workflow_steps.append("patient_lookup_mcp")
            lookup = await _lookup_patient_by_name_mcp(mcp, name_candidate)
            tool_calls_log.append(lookup["tool_call"])
            if lookup["error"] or len(lookup["matches"]) == 0:
                return _response(
                    CLARIFICATION_MESSAGE,
                    confidence=0.0,
                    quality_checks=[
                        "Workflow dimissione attivato.",
                        "Ricerca paziente tramite MCP senza risultato univoco: nessuna bozza generata.",
                    ],
                    tool_calls=tool_calls_log,
                    workflow_steps=workflow_steps,
                )
            if len(lookup["matches"]) > 1:
                return _response(
                    AMBIGUOUS_MESSAGE,
                    confidence=0.0,
                    quality_checks=[
                        "Workflow dimissione attivato.",
                        "Ricerca paziente tramite MCP ambigua: nessuna bozza generata.",
                    ],
                    tool_calls=tool_calls_log,
                    workflow_steps=workflow_steps,
                )
            identifiers = _identifiers_from_patient_match(lookup["matches"][0])

        if not identifiers:
            await emit("status", "Identificativo paziente/evento mancante: richiesta chiarimento")
            return _response(
                CLARIFICATION_MESSAGE,
                confidence=0.0,
                quality_checks=[
                    "Workflow dimissione attivato.",
                    "Identificativo univoco mancante: nessuna bozza generata.",
                ],
                tool_calls=tool_calls_log,
                workflow_steps=workflow_steps,
            )

    try:
        await emit("status", "Recupero dati strutturati")
        workflow_steps.append("structured_data_loading")
        await emit("status", "Compilazione template di reparto")
        workflow_steps.append("template_loading")
        await emit("status", "Recupero sezioni narrative dai diari clinici")
        workflow_steps.append("rag_retrieval")
        record = load_patient_event_record(
            patient_id=identifiers.get("patient_id"),
            event_id=identifiers.get("event_id"),
            event_code=identifiers.get("event_code"),
        )
        structured_values = build_structured_values(record)
        structured_template_info = load_structured_discharge_template_info(structured_values["department"])
        if structured_template_info is None:
            raise ValueError(
                f"Template JSON strutturato non trovato per reparto: {structured_values['department']}"
            )
        template_info = structured_template_info
        field_evidence = None
        field_evidence_error = None
        try:
            field_evidence = build_evidence_for_structured_template(
                template_info["template"],
                structured_values["patient_id"],
                structured_values["event_id"],
                structured_values=structured_values,
            )
        except Exception as exc:
            logger.warning(
                "Costruzione evidenze RAG field-aware fallita per patient_id=%s, event_id=%s "
                "(event_code=%s): %s: %s. Fallback a RAG legacy patient-scoped.",
                structured_values.get("patient_id"),
                structured_values.get("event_id"),
                structured_values.get("event_code"),
                type(exc).__name__,
                exc,
            )
            field_evidence_error = str(exc)
        field_rag_summary = field_evidence_summary(field_evidence)
        uses_field_aware_rag = field_rag_summary["targets_with_evidence"] > 0
        draft_sections = build_sections_from_structured_template(
            template_info["template"],
            structured_values,
            field_evidence=field_evidence if uses_field_aware_rag else None,
        )
        draft = render_structured_sections_markdown(
            template_info["template"].get("title", "Lettera di dimissione"),
            draft_sections,
            identifiers,
        )
        workflow_steps.append("draft_generation")
    except ValueError as exc:
        message = str(exc)
        if "ambig" in message.casefold():
            answer = AMBIGUOUS_MESSAGE
            quality_check = "Identificativo ambiguo: nessuna bozza generata."
        else:
            answer = CLARIFICATION_MESSAGE
            quality_check = "Identificativo non risolto: nessuna bozza generata."
        return _response(
            answer,
            confidence=0.0,
            quality_checks=["Workflow dimissione attivato.", quality_check],
            tool_calls=tool_calls_log,
            workflow_steps=workflow_steps,
        )

    await emit("status", "Preparazione bozza")
    clean_draft = _strip_debug_metadata(draft)
    synthesized_sections = draft_sections
    final_markdown = clean_draft
    draft_json = _build_draft_json(
        markdown=final_markdown,
        record=record,
        structured_values=structured_values,
        template_info=template_info,
        sections=synthesized_sections,
        uses_field_aware_rag=uses_field_aware_rag,
        field_rag_summary=field_rag_summary,
        field_rag_error=field_evidence_error,
    )
    coverage = draft_json["template_coverage"]
    coverage_check = (
        f"Copertura template: {coverage['draft_sections_total']}/{coverage['template_sections_total']} sezioni presenti."
    )
    answer_preview = (
        f"Bozza di lettera di dimissione generata per {structured_values['event_code']}. "
        "Usa draft_markdown per la visualizzazione e draft_json.sections per la modifica a sezioni."
    )
    audit_log(
        doctor_id,
        conversation_id,
        action_type="discharge_draft_generated",
        patient_id=structured_values.get("patient_id"),
        event_id=structured_values.get("event_id"),
        outcome="success",
        detail={"event_code": structured_values.get("event_code"), "department": structured_values.get("department")},
    )
    return _response(
        final_markdown,
        confidence=draft_json["validation_summary"]["overall_confidence"],
        quality_checks=[
            "Workflow dimissione attivato.",
            "Dati strutturati recuperati da patients.json.",
            (
                "Contenuto narrativo recuperato tramite RAG field-aware patient-scoped."
                if uses_field_aware_rag
                else "RAG field-aware non disponibile o senza evidenze: fallback legacy disponibile."
            ),
            "Template JSON strutturato di reparto compilato.",
            coverage_check,
            "Bozza da validare a cura del medico.",
        ],
        draft_markdown=final_markdown,
        draft_json=draft_json,
        answer_preview=answer_preview,
        tool_calls=tool_calls_log,
        workflow_steps=workflow_steps,
    )


def _response(
    answer: str,
    confidence: float,
    quality_checks: list[str],
    draft_markdown: str | None = None,
    draft_json: dict[str, Any] | None = None,
    answer_preview: str | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
    workflow_steps: list[str] | None = None,
) -> dict[str, Any]:
    response = {
        "answer": answer,
        "tool_calls": tool_calls or [],
        "iterations": 0,
        "model": DISCHARGE_MODEL,
        "confidence": confidence,
        "quality_checks": quality_checks,
        "workflow": "discharge_draft",
        "workflow_steps": workflow_steps or [],
    }
    if draft_markdown is not None:
        response["draft_markdown"] = draft_markdown
        response["draft_type"] = "discharge_letter"
        response["draft_format"] = "markdown"
    if draft_json is not None:
        response["draft_json"] = draft_json
    if answer_preview is not None:
        response["answer_preview"] = answer_preview
    return response


def _strip_debug_metadata(markdown: str) -> str:
    forbidden_prefixes = ("source_file:", "score:", "score_reason:", "entry_index:", "text:")
    lines = [
        line
        for line in markdown.splitlines()
        if not line.strip().casefold().startswith(forbidden_prefixes)
    ]
    return "\n".join(lines).strip()


def _ensure_identifier_context(markdown: str, identifiers: dict[str, str]) -> str:
    context_lines = []
    labels = {
        "event_code": "Codice evento",
        "event_id": "Event ID",
        "patient_id": "Patient ID",
    }
    for key in ["event_code", "event_id", "patient_id"]:
        value = identifiers.get(key)
        if value and value not in markdown:
            context_lines.append(f"{labels[key]}: {value}")
    if not context_lines:
        return markdown
    return "\n".join(context_lines).strip() + "\n\n" + markdown.strip()


async def _lookup_patient_by_name_mcp(mcp: Any, name_candidate: str) -> dict[str, Any]:
    arguments = {"name": name_candidate}
    tool_call: dict[str, Any] = {"name": "search_patients_by_name", "arguments": arguments}
    try:
        result = await mcp.call_tool("search_patients_by_name", arguments)
        result_text, is_error = mcp_result_to_text(result)
        tool_call["result"] = result_text
        if is_error:
            tool_call["error"] = "MCP returned isError=true"
            return {"matches": [], "tool_call": tool_call, "error": True}
        import json

        matches = json.loads(result_text)
        if not isinstance(matches, list):
            tool_call["error"] = "Formato MCP inatteso"
            return {"matches": [], "tool_call": tool_call, "error": True}
        return {"matches": matches, "tool_call": tool_call, "error": False}
    except Exception as exc:
        tool_call["error"] = str(exc)
        return {"matches": [], "tool_call": tool_call, "error": True}


def _identifiers_from_patient_match(match: dict[str, Any]) -> dict[str, str]:
    identifiers: dict[str, str] = {}
    if match.get("eventCode"):
        identifiers["event_code"] = str(match["eventCode"])
    if match.get("eventId"):
        identifiers["event_id"] = str(match["eventId"])
    if match.get("patient_id"):
        identifiers["patient_id"] = str(match["patient_id"])
    elif match.get("internalId"):
        identifiers["patient_id"] = str(match["internalId"])
    return identifiers


def _build_draft_json(
    markdown: str,
    record: dict[str, Any],
    structured_values: dict[str, str],
    template_info: dict[str, Any],
    sections: list[dict[str, Any]] | None = None,
    uses_field_aware_rag: bool = False,
    field_rag_summary: dict[str, int] | None = None,
    field_rag_error: str | None = None,
) -> dict[str, Any]:
    event = record.get("content", {}).get("event", {})
    patient = record.get("content", {}).get("patient", {})
    diagnosis = event.get("diagnosis", {}) if isinstance(event.get("diagnosis"), dict) else {}
    surgeries = event.get("surgeries", {}) if isinstance(event.get("surgeries"), dict) else {}
    surgery_items = surgeries.get("items") if isinstance(surgeries.get("items"), list) else []

    final_sections = sections if sections is not None else _markdown_sections_to_json(markdown, structured_values)
    if template_info.get("template_source") == "structured_json":
        template_coverage = structured_template_coverage(template_info.get("template", {}), final_sections)
    else:
        template_coverage = check_template_section_coverage(template_info.get("template", ""), final_sections)
    validation_summary = _build_validation_summary(final_sections)
    uses_mock_structured_data = _uses_mock_structured_data(final_sections)

    return {
        "document_type": "discharge_letter",
        "template_type": template_info.get("template_type"),
        "template_source": template_info.get("template_source", "fallback" if template_info.get("is_fallback") else "markdown"),
        "template_path": template_info.get("template_path"),
        "patient": {
            "patient_id": structured_values["patient_id"],
            "patient_record_id": structured_values["patient_record_id"],
            "internal_id": structured_values["patient_internal_id"],
            "full_name": structured_values["patient_full_name"],
            "birth_date": structured_values["birth_date"],
            "fiscal_code": structured_values["fiscal_code"],
            "allergy": structured_values["allergy"],
        },
        "event": {
            "event_id": structured_values["event_id"],
            "event_code": structured_values["event_code"],
            "event_type": structured_values["event_type"],
            "department": structured_values["department"],
            "admission_date": structured_values["admission_date"],
            "discharge_date": structured_values["discharge_date"],
            "adt_status": structured_values["adt_status"],
        },
        "diagnosis": {
            "primary": structured_values["primary_diagnosis"],
            "primary_code": structured_values["primary_diagnosis_code"],
            "secondary": diagnosis.get("secondary", []) if isinstance(diagnosis.get("secondary"), list) else [],
            "drg_code": structured_values["drg_code"],
            "drg_description": structured_values["drg_description"],
        },
        "procedures": [
            {
                "date": str(item.get("date", "")),
                "code": str(item.get("code", "")),
                "description": str(item.get("description", "")),
            }
            for item in surgery_items
            if isinstance(item, dict)
        ],
        "sections": final_sections,
        "template_coverage": template_coverage,
        "validation_summary": validation_summary,
        "safety": {
            "uses_structured_data": True,
            "mockData": uses_mock_structured_data,
            "uses_patient_scoped_rag": True,
            "uses_field_aware_rag": uses_field_aware_rag,
            "legacy_rag_available": True,
            "requires_medical_validation": True,
            "no_cross_patient_retrieval": True,
        },
        "field_aware_rag": {
            **(field_rag_summary or {"targets_total": 0, "targets_with_evidence": 0, "evidence_chunks_total": 0}),
            "error": field_rag_error,
        },
    }


def check_template_section_coverage(
    template_markdown: str,
    draft_sections: list[dict],
) -> dict[str, Any]:
    template_titles = _extract_second_level_headings(template_markdown)
    draft_titles = [str(section.get("title", "")).strip() for section in draft_sections if section.get("title")]
    template_set = {_normalize_title(title) for title in template_titles}
    draft_set = {_normalize_title(title) for title in draft_titles}
    missing = [title for title in template_titles if _normalize_title(title) not in draft_set]
    extra = [title for title in draft_titles if _normalize_title(title) not in template_set]
    return {
        "template_sections_total": len(template_titles),
        "draft_sections_total": len(draft_titles),
        "missing_sections": missing,
        "extra_sections": extra,
        "all_template_sections_present": not missing,
    }


def _markdown_sections_to_json(markdown: str, structured_values: dict[str, str]) -> list[dict[str, Any]]:
    sections = []
    pattern = re.compile(r"^##\s+(.+?)\s*$", flags=re.MULTILINE)
    matches = list(pattern.finditer(markdown))
    for index, match in enumerate(matches):
        title = match.group(1).strip()
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        content = markdown[start:end].strip()
        key = infer_narrative_placeholder_from_section_title(title) or _section_key_from_title(title)
        if _is_manual_required_title(title) and not _is_exitus_instruction_section(key, title, structured_values):
            key = _section_key_from_title(title)
        requires_completion = _requires_completion(content) or _is_manual_required_section(key, title, content)
        if _is_exitus_instruction_section(key, title, structured_values):
            content = EXITUS_INSTRUCTIONS
            requires_completion = False
        source = _section_source(key, title, content, requires_completion, structured_values)
        sections.append(
            {
                "key": key,
                "title": title,
                "content": content,
                "source": source,
                "requires_completion": requires_completion,
                **_section_review_metadata(source, content, requires_completion),
            }
        )
    return sections


def _requires_completion(content: str) -> bool:
    return not content.strip() or MISSING_NARRATIVE in content.casefold()


def _section_source(
    key: str,
    title: str,
    content: str,
    requires_completion: bool,
    structured_values: dict[str, str],
) -> str:
    if _is_exitus_instruction_section(key, title, structured_values) or content == EXITUS_INSTRUCTIONS:
        return "structured"
    if _is_manual_required_section(key, title, content) or requires_completion:
        return "manual_required"
    if key in STRUCTURED_SECTION_KEYS or _is_structured_title(title):
        return "structured"
    if key in RAG_NARRATIVE_SECTION_KEYS and key in {"reason_for_admission", "motivo_del_ricovero"}:
        return "mixed"
    if key in RAG_NARRATIVE_SECTION_KEYS:
        return "rag"
    return "rag"


def _section_key_from_title(title: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", title.casefold()).strip("_")
    return key or "section"


def _is_exitus_instruction_section(key: str, title: str, structured_values: dict[str, str]) -> bool:
    if structured_values.get("adt_status", "").casefold() != "deceduto":
        return False
    normalized = _normalize_title(title)
    return key in {"discharge_instructions", "discharge_therapy", "follow_up"} or any(
        term in normalized
        for term in ["follow-up", "follow up", "controlli", "terapia domiciliare", "indicazioni alla dimissione"]
    )


def _is_structured_title(title: str) -> bool:
    normalized = _normalize_title(title)
    return (
        normalized.startswith("diagnosi")
        or normalized == "drg"
        or normalized.startswith("dati paziente")
        or normalized.startswith("evento")
        or normalized.startswith("reparto")
        or "procedure codificate" in normalized
    )


def _is_manual_required_section(key: str, title: str, content: str) -> bool:
    if content == EXITUS_INSTRUCTIONS:
        return False
    return key in MANUAL_REQUIRED_SECTION_KEYS or _is_manual_required_title(title)


def _is_manual_required_title(title: str) -> bool:
    normalized = _normalize_title(title)
    return any(
        term in normalized
        for term in [
            "anamnesi patologica",
            "bpco",
            "ecg",
            "ecocardiogramma",
            "terapia consigliata",
            "terapia domiciliare",
            "controlli previsti",
            "follow-up",
            "follow up",
            "consigli igienico-dietetici",
            "consigli igienico dietetici",
            "farmaci da evitare",
            "eventuali segnalazioni al medico curante",
        ]
    )


def _normalize_title(title: str) -> str:
    normalized = title.casefold().replace("_", " ")
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()


def _synthesize_sections_for_review(
    sections: list[dict[str, Any]],
    structured_values: dict[str, str],
) -> list[dict[str, Any]]:
    synthesized: list[dict[str, Any]] = []
    for section in sections:
        updated = dict(section)
        if updated.get("source") in {"rag", "mixed"} and updated.get("content") != EXITUS_INSTRUCTIONS:
            content = synthesize_section_with_claude(
                str(updated.get("title", "")),
                str(updated.get("content", "")),
                structured_values,
            )
            if not content.strip():
                content = MISSING_NARRATIVE
            updated["content"] = content
            updated["requires_completion"] = _requires_completion(content)
            if updated["requires_completion"]:
                updated["source"] = "manual_required"
            updated.update(_section_review_metadata(updated["source"], updated["content"], updated["requires_completion"]))
        synthesized.append(updated)
    return synthesized


def _replace_markdown_sections(markdown: str, sections: list[dict[str, Any]]) -> str:
    pattern = re.compile(r"^##\s+(.+?)\s*$", flags=re.MULTILINE)
    matches = list(pattern.finditer(markdown))
    if not matches:
        return markdown.strip()
    preamble = markdown[: matches[0].start()].strip()
    rendered = [preamble] if preamble else []
    for section in sections:
        rendered.append(f"## {section['title']}\n\n{str(section.get('content', '')).strip() or MISSING_NARRATIVE}")
    return "\n\n".join(rendered).strip()


def _extract_second_level_headings(markdown: str) -> list[str]:
    return [
        match.group(1).strip()
        for match in re.finditer(r"^##\s+(.+?)\s*$", markdown or "", flags=re.MULTILINE)
    ]


def _section_review_metadata(source: str, content: str, requires_completion: bool) -> dict[str, Any]:
    if content == EXITUS_INSTRUCTIONS:
        return {"confidence": 0.9, "evidence_level": "high", "safety_flags": ["not_applicable_exitus"]}
    if source in {"structured", "structured_event", "structured_therapy", "structured_derived"} and not requires_completion:
        return {"confidence": 0.9, "evidence_level": "high", "safety_flags": []}
    if source == "structured_plus_rag" and not requires_completion:
        return {"confidence": 0.75, "evidence_level": "medium", "safety_flags": ["rag_patient_scoped"]}
    if source == "mixed" and not requires_completion:
        return {"confidence": 0.75, "evidence_level": "medium", "safety_flags": ["rag_patient_scoped"]}
    if source == "rag" and not requires_completion:
        return {"confidence": 0.6, "evidence_level": "medium", "safety_flags": ["rag_patient_scoped"]}
    return {"confidence": 0.2, "evidence_level": "low", "safety_flags": ["requires_medical_completion"]}


def _build_validation_summary(sections: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(sections)
    fields = [field for section in sections for field in section.get("fields", [])]
    counts = {
        "structured": sum(1 for section in sections if section.get("source") == "structured"),
        "structured_event": sum(1 for section in sections if section.get("source") == "structured_event"),
        "structured_therapy": sum(1 for section in sections if section.get("source") == "structured_therapy"),
        "structured_derived": sum(1 for section in sections if section.get("source") == "structured_derived"),
        "structured_plus_rag": sum(1 for section in sections if section.get("source") == "structured_plus_rag"),
        "mock_structured_data": sum(1 for section in sections if section.get("source") == "mock_structured_data"),
        "rag": sum(1 for section in sections if section.get("source") == "rag"),
        "field_aware_rag": sum(1 for section in sections if section.get("source") == "field_aware_rag"),
        "mixed": sum(1 for section in sections if section.get("source") == "mixed"),
        "manual_required": sum(1 for section in sections if section.get("source") == "manual_required"),
    }
    requires_completion = sum(1 for section in sections if section.get("requires_completion"))
    fields_requires_completion = sum(1 for field in fields if field.get("requires_completion"))
    confidence_values = [float(section.get("confidence", 0.0)) for section in sections] + [
        float(field.get("confidence", 0.0)) for field in fields
    ]
    overall = round(sum(confidence_values) / len(confidence_values), 2) if confidence_values else 0.0
    return {
        "sections_total": total,
        "fields_total": len(fields),
        "sections_requires_completion": requires_completion,
        "fields_requires_completion": fields_requires_completion,
        "sections_structured": counts["structured"] + counts["structured_event"] + counts["structured_therapy"] + counts["structured_derived"],
        "sections_structured_event": counts["structured_event"],
        "sections_structured_therapy": counts["structured_therapy"],
        "sections_structured_derived": counts["structured_derived"],
        "sections_structured_plus_rag": counts["structured_plus_rag"],
        "sections_mock_structured_data": counts["mock_structured_data"],
        "sections_rag": counts["rag"],
        "sections_field_aware_rag": counts["field_aware_rag"],
        "sections_mixed": counts["mixed"],
        "sections_manual_required": counts["manual_required"],
        "mockData": _uses_mock_structured_data(sections),
        "overall_confidence": overall,
        "safe_for_review": requires_completion == 0 and fields_requires_completion == 0,
    }


def _uses_mock_structured_data(sections: list[dict[str, Any]]) -> bool:
    for section in sections:
        if section.get("source") == "mock_structured_data" or section.get("mockData") is True:
            return True
        for field in section.get("fields", []):
            if field.get("source") == "mock_structured_data" or field.get("mockData") is True:
                return True
    return False
