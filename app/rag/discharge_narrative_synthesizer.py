"""Sintesi narrativa opzionale, isolata e template-first.

Questa fase puo usare Claude, ma non e collegata agli endpoint conversazionali.
La struttura Markdown rimane quella del template di reparto gia renderizzato.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any

from .discharge_draft_builder import (
    EXITUS_INSTRUCTIONS,
    MISSING_NARRATIVE,
    build_structured_values,
    clean_section_context_for_doctor,
    generate_discharge_draft,
    load_patient_event_record,
)
from .template_section_mapping import infer_narrative_placeholder_from_section_title


logger = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-haiku-4-5-20251001"
ADMINISTRATIVE_NARRATIVE_PATTERNS = [
    r"compilazione a posteriori",
    r"cartella compilata a posteriori",
    r"problemi con il software",
    r"diario clinico compilato",
    r"diario compilato",
    r"\bsi allega\b",
    r"vedi allegato",
    r"^\s*(source_file|note_datetime|entry_index|event_code|score|score_reason|text)\s*:",
    r"^\s*(paziente|evento n)\s*:",
]
OPERATIONAL_ONLY_PATTERNS = [
    r"^\s*ingresso in sala\b",
    r"^\s*ingresso ore\b",
    r"^\s*inizio procedura\b",
    r"^\s*fine procedura\b",
]


def clean_clinical_note_for_narrative(text: str) -> str:
    cleaned = clean_section_context_for_doctor(text)
    lines: list[str] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            lines.append("")
            continue
        if any(re.search(pattern, line, flags=re.IGNORECASE) for pattern in ADMINISTRATIVE_NARRATIVE_PATTERNS):
            continue
        line = re.sub(r"^\s*\d{1,2}:\d{2}\s+", "", line)
        line = re.sub(r"\bore\s+\d{1,2}[.:]\d{2}\b", "", line, flags=re.IGNORECASE)
        line = re.sub(r"\b\d{1,2}:\d{2}\b", "", line)
        line = re.sub(r"^Data\s+\d{1,2}/\d{1,2}/\d{4}\s*$", "", line, flags=re.IGNORECASE)
        line = re.sub(r"^Data\s+\d{1,2}/\d{1,2}/\d{4}\s+", "", line, flags=re.IGNORECASE)
        line = re.sub(r"\s+", " ", line).strip(" -")
        if line:
            lines.append(line)
    return _compact_blank_lines("\n".join(lines))


def _compact_blank_lines(text: str) -> str:
    lines = [line.rstrip() for line in text.splitlines()]
    compacted: list[str] = []
    previous_blank = False
    for line in lines:
        is_blank = not line.strip()
        if is_blank and previous_blank:
            continue
        compacted.append(line)
        previous_blank = is_blank
    return "\n".join(compacted).strip()

STRUCTURED_SECTION_KEYWORDS = {
    "dati paziente",
    "evento",
    "diagnosi",
    "diagnosi ed interventi",
    "diagnosi di dimissione",
    "drg",
    "procedure codificate",
}

EXITUS_NARRATIVE_PLACEHOLDERS = {
    "discharge_instructions",
    "discharge_therapy",
    "follow_up",
}

LLM_NARRATIVE_GENERATION_MODES = {
    "short_narrative",
    "extended_narrative",
    "history_narrative",
    "diagnostic_text",
}


def build_section_synthesis_prompt(
    section_title: str,
    section_content: str,
    structured_values: dict[str, str],
) -> str:
    structured_block = "\n".join(
        [
            f"- patient_full_name: {structured_values.get('patient_full_name', '')}",
            f"- patient_id: {structured_values.get('patient_id', '')}",
            f"- event_id: {structured_values.get('event_id', '')}",
            f"- event_code: {structured_values.get('event_code', '')}",
            f"- department: {structured_values.get('department', '')}",
            f"- admission_date: {structured_values.get('admission_date', '')}",
            f"- discharge_date: {structured_values.get('discharge_date', '')}",
            f"- primary_diagnosis: {structured_values.get('primary_diagnosis', '')}",
            f"- drg_code: {structured_values.get('drg_code', '')}",
            f"- drg_description: {structured_values.get('drg_description', '')}",
            f"- surgeries_summary: {structured_values.get('surgeries_summary', '')}",
            f"- adt_status: {structured_values.get('adt_status', '')}",
            f"- event_reason: {structured_values.get('event_reason', '')}",
        ]
    )

    section_guidance = ""
    normalized_title = section_title.casefold()
    if "motivo" in normalized_title or "ricovero" in normalized_title:
        section_guidance = (
            "- Per Motivo del ricovero includi motivo/eventReason, modalità di ingresso, quadro clinico iniziale, evento acuto principale, trattamento urgente iniziale e ragione per il ricovero in ambito ospedaliero specialistico.\n"
            "- Non includere decorso successivo, follow-up, note amministrative o dettagli tardivi.\n"
            "- Per Motivo del ricovero evita formule meccaniche come 'Dalle evidenze iniziali risultano' e non usare elenchi separati da punti e virgola: trasforma le evidenze in frasi cliniche fluide.\n"
            "- Se eventReason contiene 'successivo decorso critico' o informazioni di decorso successivo, omettile dal Motivo del ricovero.\n"
        )

    return f"""Scrivi una sezione di lettera di dimissione clinica reale. Usa solo le informazioni fornite. Non inventare. Non copiare note grezze. Elimina frasi amministrative o operative. Scrivi in modo formale, sintetico e coerente con il titolo della sezione.

Titolo sezione del template:
{section_title}

Dati strutturati essenziali del paziente/evento corrente:
{structured_block}

Contenuto RAG gia recuperato per questa sezione:
{section_content.strip() or MISSING_NARRATIVE}

Regole obbligatorie:
- Scrivi nello stile di una lettera di dimissione clinica reale. La sezione deve essere sintetica ma completa, coerente con il titolo.
- Non copiare note grezze. Elimina frasi amministrative quali 'compilazione a posteriori', 'cartella compilata a posteriori', 'problemi con il software', 'diario compilato', 'si allega', 'vedi allegato'.
- Usa solo le informazioni fornite dal contenuto RAG e dai dati strutturati.
- Se le informazioni sono insufficienti, scrivi esattamente: "{MISSING_NARRATIVE}".
- Non ripetere le stesse informazioni tra sezioni, in particolare non riscrivere in 'Decorso clinico' il motivo del ricovero se già descritto.
- Non inventare dati clinici, diagnosi, terapie, date, follow-up o raccomandazioni.
- I dati strutturati prevalgono sempre sul RAG.
- Non modificare nome paziente, patient_id, event_id, event_code, reparto, date, diagnosi, DRG, procedure codificate o stato ADT.
- Se adt_status == "deceduto", eventuali indicazioni, follow-up o terapia domiciliare devono restare: "{EXITUS_INSTRUCTIONS}".
- Non generare terapia domiciliare, follow-up o raccomandazioni se non presenti nei dati.
- Non usare dati di altri pazienti.
- Non mostrare metadata tecnici, source_file, score, score_reason, entry_index, text:, JSON o blocchi di codice.
- Restituisci solo testo Markdown per questa sezione, senza ripetere il titolo.
{section_guidance}"""


def build_narrative_section_llm_prompt(
    section_key: str,
    section_title: str,
    generation_mode: str | None,
    structured_values: dict[str, str],
    accepted_evidence: str,
) -> str:
    """Prompt section-aware per sintesi LLM da evidenze gia filtrate."""
    role = _section_role(section_key, section_title, generation_mode)
    structured_block = _safe_structured_block(structured_values)
    sentence_range = "2-5"
    if generation_mode == "short_narrative":
        sentence_range = "1-3"
    elif generation_mode == "extended_narrative":
        sentence_range = "4-8"

    return f"""Sei un medico che redige una lettera di dimissione ospedaliera.

Titolo della sezione:
{section_title}

Ruolo clinico della sezione:
{role}

Dati strutturati sicuri:
{structured_block}

Chunk RAG accettati, gia filtrati e patient/event scoped:
{accepted_evidence.strip() or MISSING_NARRATIVE}

Vincoli obbligatori:
- Usa solo dati strutturati sicuri e chunk RAG accettati.
- Non inventare diagnosi, eventi, procedure, terapie, date, follow-up o raccomandazioni.
- Non prescrivere e non aggiungere follow-up se la sezione non lo richiede esplicitamente.
- Non copiare testo grezzo dai chunk: riformula in stile lettera di dimissione.
- Non usare abbreviazioni colloquiali o di diario come "pz".
- Non mostrare metadata, JSON, score, source_file, entry_index o intestazioni tecniche.
- Non ripetere la label della sezione o label diagnostiche come "ECG: ECG:".
- Se le evidenze non sono sufficienti per questa sezione, rispondi esattamente: "{MISSING_NARRATIVE}".

Richiesta:
Produci {sentence_range} frasi fluide, cliniche e coerenti con la sezione. Restituisci solo il testo finale della sezione."""


def synthesize_section_with_claude(
    section_title: str,
    section_content: str,
    structured_values: dict[str, str],
) -> str:
    clean_source = clean_clinical_note_for_narrative(section_content).strip()
    if not clean_source:
        return MISSING_NARRATIVE

    if _is_exitus_instruction_section(section_title, structured_values):
        return EXITUS_INSTRUCTIONS

    prompt = build_section_synthesis_prompt(section_title, clean_source, structured_values)
    try:
        synthesized = _call_claude_text(prompt)
    except Exception as exc:
        logger.warning(
            "Sintesi Claude fallita per sezione %r (patient_id=%s, event_id=%s): %s: %s. "
            "Fallback a sintesi locale.",
            section_title,
            structured_values.get("patient_id"),
            structured_values.get("event_id"),
            type(exc).__name__,
            exc,
        )
        return synthesize_section_locally(section_title, clean_source, structured_values)

    sanitized = _sanitize_section_output(synthesized)
    return sanitized or synthesize_section_locally(section_title, clean_source, structured_values)


def synthesize_narrative_section(
    section_key: str,
    section_title: str,
    structured_context: dict,
    rag_evidence: str,
    generation_mode: str | None = None,
) -> str:
    """Sintetizza sezioni narrative/mixed senza alterare il template strutturato."""
    structured_values = {str(key): str(value) for key, value in structured_context.items()}
    clean_source = clean_clinical_note_for_narrative(rag_evidence).strip()
    if not clean_source and not _usable_structured_reason(section_key, structured_values):
        return MISSING_NARRATIVE
    if _is_exitus_instruction_section(section_title, structured_values):
        return EXITUS_INSTRUCTIONS

    evidence = clean_source
    event_reason = _usable_structured_reason(section_key, structured_values)
    if event_reason and _normalize_fact(event_reason) not in _normalize_fact(clean_source):
        evidence = _compact_blank_lines(f"{event_reason}\n\n{clean_source}")

    if generation_mode in LLM_NARRATIVE_GENERATION_MODES:
        try:
            prompt = build_narrative_section_llm_prompt(
                section_key,
                section_title,
                generation_mode,
                structured_values,
                evidence,
            )
            synthesized = _call_claude_text(prompt)
        except Exception as exc:
            logger.warning(
                "Sintesi Claude fallita per sezione %r (chiave=%s, patient_id=%s, event_id=%s, "
                "generation_mode=%s): %s: %s. Fallback a generazione rule-based.",
                section_title,
                section_key,
                structured_values.get("patient_id"),
                structured_values.get("event_id"),
                generation_mode,
                type(exc).__name__,
                exc,
            )
            fallback = _synthesize_section_rule_based(
                section_key,
                section_title,
                evidence,
                structured_values,
                generation_mode=generation_mode,
            )
            if fallback != MISSING_NARRATIVE:
                return fallback
            return _minimal_narrative_fallback(section_key, section_title, structured_values, generation_mode)

        sanitized = _postprocess_narrative_style(
            _sanitize_section_output(synthesized),
            generation_mode=generation_mode,
            structured_values=structured_values,
        )
        if _is_missing_narrative_text(sanitized):
            return MISSING_NARRATIVE
        if section_key == "reason_for_admission" or generation_mode == "short_narrative":
            sanitized = _postprocess_reason_for_admission(sanitized)
            sanitized = _ensure_reason_context_sentence(sanitized, evidence)
        if _is_missing_narrative_text(sanitized):
            return MISSING_NARRATIVE
        if sanitized == MISSING_NARRATIVE:
            return MISSING_NARRATIVE
        return sanitized or _minimal_narrative_fallback(section_key, section_title, structured_values, generation_mode)

    try:
        synthesized = _call_claude_text(build_section_synthesis_prompt(section_title, evidence, structured_values))
    except Exception as exc:
        logger.warning(
            "Sintesi Claude fallita per sezione %r (chiave=%s, patient_id=%s, event_id=%s): %s: %s. "
            "Fallback a generazione rule-based.",
            section_title,
            section_key,
            structured_values.get("patient_id"),
            structured_values.get("event_id"),
            type(exc).__name__,
            exc,
        )
        return _synthesize_section_rule_based(section_key, section_title, evidence, structured_values)

    sanitized = _postprocess_narrative_style(
        _sanitize_section_output(synthesized),
        generation_mode=generation_mode,
        structured_values=structured_values,
    )
    if section_key == "reason_for_admission":
        sanitized = _postprocess_reason_for_admission(sanitized)
        sanitized = _ensure_reason_context_sentence(sanitized, evidence)
    return sanitized or _synthesize_section_rule_based(
        section_key,
        section_title,
        evidence,
        structured_values,
        generation_mode=generation_mode,
    )


def synthesize_section_locally(
    section_title: str,
    section_content: str,
    structured_values: dict[str, str] | None = None,
) -> str:
    """Fallback deterministico: compatta note RAG in prosa breve senza inventare."""
    clean_source = clean_clinical_note_for_narrative(section_content).strip()
    if not clean_source:
        return MISSING_NARRATIVE
    if structured_values and _is_exitus_instruction_section(section_title, structured_values):
        return EXITUS_INSTRUCTIONS

    section_key = infer_narrative_placeholder_from_section_title(section_title) or _normalize_heading(section_title).replace(" ", "_")
    return _synthesize_section_rule_based(section_key, section_title, clean_source, structured_values or {})


def _minimal_narrative_fallback(
    section_key: str,
    section_title: str,
    structured_values: dict[str, str],
    generation_mode: str | None,
) -> str:
    if _is_exitus_instruction_section(section_title, structured_values):
        return EXITUS_INSTRUCTIONS
    if generation_mode == "short_narrative":
        reason = _admission_reason_without_course(_usable_structured_reason(section_key, structured_values))
        if reason:
            return _postprocess_reason_for_admission(
                f"{_event_reason_sentence(reason)} {_admission_context_sentence(reason, '', [])}"
            )
    if generation_mode == "extended_narrative":
        sentences = _clinical_course_structured_sentences(structured_values)
        if _is_deceased_structured_status(structured_values):
            sentences.append("L'evento si Ã¨ concluso con exitus.")
        if sentences:
            return _postprocess_narrative_style(
                " ".join(sentences[:3]),
                generation_mode=generation_mode,
                structured_values=structured_values,
            )
    if generation_mode == "diagnostic_text":
        primary = _usable_structured_value(structured_values.get("primary_diagnosis"))
        if primary:
            return f"Dati diagnostici da integrare nel contesto della diagnosi principale di {primary}."
    return MISSING_NARRATIVE


def _is_missing_narrative_text(text: str) -> bool:
    normalized = re.sub(r"[.\s]+$", "", str(text or "").casefold().strip())
    return normalized == MISSING_NARRATIVE.casefold()


def _synthesize_section_rule_based(
    section_key: str,
    section_title: str,
    clean_source: str,
    structured_values: dict[str, str],
    generation_mode: str | None = None,
) -> str:
    blocks = _clinical_note_blocks(clean_source)
    if not blocks:
        return _limit_text(_strip_note_markers(clean_source), _char_limit_for_title(section_title))

    if generation_mode == "short_narrative" or section_key == "reason_for_admission":
        return _synthesize_reason_for_admission_rule_based(clean_source, structured_values)
    if generation_mode == "extended_narrative" or section_key == "clinical_course":
        return _synthesize_clinical_course_rule_based(clean_source, section_title, structured_values)
    if generation_mode == "history_narrative" or section_key == "cardiovascular_history":
        return _synthesize_cardiovascular_history_rule_based(clean_source, section_title)

    selected = blocks[: _block_limit_for_title(section_title)]
    sentences: list[str] = []
    max_sentences = 3 if "motivo" in _normalize_heading(section_title) else 2
    for block in selected:
        body = _strip_note_markers(block)
        for sentence in _extract_meaningful_sentences(body, max_sentences=max_sentences):
            if sentence and not _is_operational_only_sentence(sentence) and sentence not in sentences:
                sentences.append(sentence)

    if "decorso" in _normalize_heading(section_title) and len(sentences) > 1:
        filtered = [
            sentence
            for sentence in sentences
            if not re.search(r"\b(motivo|ricovero|ingresso|arrivo|ps|pronto soccorso)\b", sentence.casefold())
        ]
        if filtered:
            sentences = filtered

    if not sentences:
        return _limit_text(_strip_note_markers(clean_source), _char_limit_for_title(section_title))

    return _limit_text(" ".join(sentences), _char_limit_for_title(section_title))


def _section_role(section_key: str, section_title: str, generation_mode: str | None) -> str:
    normalized = _normalize_heading(" ".join([section_key, section_title]))
    if any(term in normalized for term in ("prognosi", "esito", "outcome")):
        return "Descrivere solo esito, prognosi, trasferimento, dimissione o decesso esplicitamente supportati."
    if generation_mode == "short_narrative" or any(term in normalized for term in ("motivo", "accesso", "ricovero")):
        return "Riassumere motivo dell'accesso o ricovero, quadro iniziale e necessita di ricovero o monitoraggio."
    if generation_mode == "extended_narrative" or any(term in normalized for term in ("decorso", "evoluzione", "andamento")):
        return "Descrivere in ordine clinico il decorso durante la degenza, includendo eventi, complicanze, procedure o supporti solo se documentati."
    if generation_mode == "history_narrative" or any(term in normalized for term in ("anamnesi", "storia", "pregress")):
        return "Riassumere solo anamnesi remota, patologie pregresse, precedenti ricoveri o interventi pregressi."
    if generation_mode == "diagnostic_text":
        return "Sintetizzare solo dati diagnostici, referti, esami strumentali o elementi clinico-laboratoristici pertinenti."
    return "Sintetizzare le evidenze cliniche pertinenti alla sezione del template."


def _safe_structured_block(structured_values: dict[str, str]) -> str:
    keys = [
        "patient_id",
        "event_id",
        "event_code",
        "department",
        "admission_date",
        "discharge_date",
        "adt_status",
        "event_reason",
        "primary_diagnosis",
        "secondary_diagnoses",
        "surgeries_summary",
        "drg_description",
    ]
    lines = []
    for key in keys:
        value = str(structured_values.get(key, "")).strip()
        if value:
            lines.append(f"- {key}: {value}")
    return "\n".join(lines) if lines else "- nessun dato strutturato disponibile"


def _synthesize_reason_for_admission_rule_based(clean_source: str, structured_values: dict[str, str]) -> str:
    event_reason = _admission_reason_without_course(
        _usable_structured_reason("reason_for_admission", structured_values)
    )
    candidate_text = _strip_note_markers(clean_source)
    if event_reason:
        candidate_text = re.sub(re.escape(event_reason), " ", candidate_text, flags=re.IGNORECASE)
    sentences = [
        sentence
        for sentence in _extract_meaningful_sentences(candidate_text, max_sentences=8)
        if not _is_operational_only_sentence(sentence)
    ]

    facts: list[str] = []
    for sentence in sentences:
        normalized = sentence.casefold()
        if event_reason and _normalize_fact(sentence) == _normalize_fact(event_reason):
            continue
        if any(term in normalized for term in ["shock", "emodinam", "rianimator", "inotrop", "ricovero", "accesso", "ingresso", "trasfer"]):
            facts.append(sentence.rstrip("."))
        if len(facts) >= 3:
            break

    parts: list[str] = []
    if event_reason:
        parts.append(_event_reason_sentence(event_reason))
    if facts:
        parts.extend(_facts_to_admission_sentences(facts))
    if event_reason or facts:
        parts.append(_admission_context_sentence(event_reason, clean_source, facts))

    synthesized = _postprocess_reason_for_admission(" ".join(parts))
    if len(synthesized) < 250 and facts:
        synthesized = _postprocess_reason_for_admission(
            synthesized
            + " La sintesi è formulata esclusivamente sulla base del motivo strutturato del ricovero e delle prime evidenze cliniche disponibili."
        )
    return _limit_text(synthesized, 900) if synthesized else MISSING_NARRATIVE


def _admission_context_sentence(event_reason: str, clean_source: str, facts: list[str]) -> str:
    context = " ".join([event_reason or "", clean_source or "", " ".join(facts)])
    if has_high_acuity_context(context):
        return "Il ricovero è pertanto correlato alla necessità di gestione ospedaliera specialistica del quadro clinico acuto."
    return "Il ricovero è pertanto correlato alla necessità di inquadramento e trattamento ospedaliero del quadro clinico acuto."


def _ensure_reason_context_sentence(text: str, evidence_context: str) -> str:
    cleaned = str(text or "").strip()
    if not cleaned or "pertanto correlato" in cleaned.casefold():
        return cleaned
    context_sentence = _admission_context_sentence("", evidence_context, [])
    return _postprocess_reason_for_admission(f"{cleaned} {context_sentence}")


def has_high_acuity_context(text: str) -> bool:
    normalized = _normalize_high_acuity_text(text)
    return any(
        term in normalized
        for term in (
            "shock",
            "instabilita emodinamica",
            "arresto cardiocircolatorio",
            "rianimazione",
            "rianimator",
            "terapia intensiva",
            "subintensiva",
            "monitoraggio intensivo",
            "supporto ventilatorio",
            "niv",
            "cpap",
            "inotrop",
            "procedura urgente",
            "emodinamica urgente",
        )
    )


def _normalize_high_acuity_text(text: str) -> str:
    normalized = str(text or "").casefold()
    replacements = {
        "à": "a",
        "è": "e",
        "é": "e",
        "ì": "i",
        "ò": "o",
        "ù": "u",
        "Ã ": "a",
        "Ã¨": "e",
        "Ã©": "e",
        "Ã¬": "i",
        "Ã²": "o",
        "Ã¹": "u",
    }
    for source, target in replacements.items():
        normalized = normalized.replace(source, target)
    return re.sub(r"\s+", " ", normalized)


def _synthesize_clinical_course_rule_based(
    clean_source: str,
    section_title: str,
    structured_values: dict[str, str],
) -> str:
    evidence_sentences = [
        _normalize_clinical_course_sentence(sentence)
        for sentence in _extract_meaningful_sentences(_strip_note_markers(clean_source), max_sentences=12)
        if _is_course_sentence(sentence) and not _is_prescriptive_sentence(sentence)
    ]
    evidence_sentences = [
        sentence
        for sentence in evidence_sentences
        if sentence and not _is_raw_course_fragment(sentence)
    ]
    evidence_sentences = _dedupe_sentences(evidence_sentences)
    if _is_deceased_structured_status(structured_values):
        evidence_sentences = _prioritize_exitus_course_sentences(evidence_sentences)

    sentences = _clinical_course_structured_sentences(structured_values)
    if evidence_sentences:
        first_evidence = evidence_sentences[0]
        if not first_evidence.casefold().startswith(("durante", "nel corso", "in degenza")):
            first_evidence = "Durante la degenza, " + _lower_initial(first_evidence.rstrip(".")) + "."
        sentences.append(first_evidence)
        sentences.extend(evidence_sentences[1:4])

    if _is_deceased_structured_status(structured_values) and _source_supports_exitus(clean_source, structured_values):
        sentences.append("Nonostante la gestione intensiva, l'evento si è concluso con exitus.")

    sentences = _dedupe_sentences([_ensure_sentence(sentence) for sentence in sentences if sentence])
    if not sentences:
        return MISSING_NARRATIVE
    if len(sentences) < 3 and evidence_sentences:
        sentences.extend(_ensure_sentence(sentence) for sentence in evidence_sentences[len(sentences):3])
    return _clean_narrative_output(
        " ".join(sentences[:6]),
        _char_limit_for_title(section_title),
        generation_mode="extended_narrative",
        structured_values=structured_values,
    )


def _synthesize_cardiovascular_history_rule_based(clean_source: str, section_title: str) -> str:
    sentences = [
        sentence
        for sentence in _extract_meaningful_sentences(_strip_note_markers(clean_source), max_sentences=10)
        if _is_history_sentence(sentence) and not _is_history_exclusion_sentence(sentence)
    ]
    sentences = _dedupe_sentences(sentences)
    if not sentences:
        return MISSING_NARRATIVE
    first = sentences[0].rstrip(".")
    if not first.casefold().startswith(("in anamnesi", "anamnesi", "storia")):
        sentences[0] = "In anamnesi " + _lower_initial(first) + "."
    return _limit_text(" ".join(sentences[:4]), _char_limit_for_title(section_title))


def _clinical_course_structured_sentences(structured_values: dict[str, str]) -> list[str]:
    sentences: list[str] = []
    primary = _usable_structured_value(structured_values.get("primary_diagnosis"))
    secondary = _usable_structured_value(structured_values.get("secondary_diagnoses"))
    procedures = _usable_structured_value(structured_values.get("surgeries_summary"))

    if primary:
        sentences.append(f"Il paziente è stato ricoverato per {primary}.")
    if secondary:
        sentences.append(f"Il quadro clinico era complicato da {secondary}.")
    if procedures:
        sentences.append(f"Nel corso del ricovero è stata eseguita {_procedure_phrase(procedures)}.")
    return sentences


def _prioritize_exitus_course_sentences(sentences: list[str]) -> list[str]:
    final_terms = ("exitus", "decesso", "deceduto", "constata", "peggioramento", "aggravamento", "shock", "arresto")
    improvement_terms = ("miglioramento", "stabile", "stabilizzazione", "buon compenso")
    final = [sentence for sentence in sentences if any(term in sentence.casefold() for term in final_terms)]
    neutral = [
        sentence
        for sentence in sentences
        if sentence not in final and not any(term in sentence.casefold() for term in improvement_terms)
    ]
    intermediate = [sentence for sentence in sentences if sentence not in final and sentence not in neutral]
    return final + neutral + intermediate


def _normalize_clinical_course_sentence(sentence: str) -> str:
    cleaned = clean_clinical_note_for_narrative(sentence)
    cleaned = re.sub(r"^\s*(decorso clinico|decorso|evoluzione)\s*[:,;-]\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bqtc\b", "QTc", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bQTc nei limiti\b", "QTc nei limiti.", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\s*mantenuta\s+(.+)$", r"Durante la degenza è stata mantenuta \1", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\s*episodio\s+di\s+(.+)$", r"La degenza è stata caratterizzata da un episodio di \1", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ;,")
    if not cleaned:
        return ""
    return _ensure_sentence(cleaned)


def _is_raw_course_fragment(sentence: str) -> bool:
    normalized = sentence.casefold().strip()
    return normalized.startswith(("evoluzione,", "evoluzione;", "decorso,", "decorso;"))


def _source_supports_exitus(clean_source: str, structured_values: dict[str, str]) -> bool:
    if _is_deceased_structured_status(structured_values):
        return True
    normalized = clean_source.casefold()
    return any(term in normalized for term in ("exitus", "decesso", "deceduto", "deceduta"))


def _is_deceased_structured_status(structured_values: dict[str, str]) -> bool:
    return str(structured_values.get("adt_status", "")).casefold().strip() == "deceduto"


def _usable_structured_value(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if text.casefold() in {MISSING_NARRATIVE, "dato non disponibile", "non disponibile", "unknown", "none", "null"}:
        return ""
    return text.rstrip(".")


def _ensure_sentence(text: str) -> str:
    clean = re.sub(r"\s+", " ", str(text or "")).strip(" ;,")
    if not clean:
        return ""
    if clean.endswith((".", "!", "?")):
        return clean
    return clean + "."


def _clean_narrative_output(
    text: str,
    limit: int,
    generation_mode: str | None = None,
    structured_values: dict[str, str] | None = None,
) -> str:
    clean = re.sub(r"^\s*evoluzione\s*[,;:-]\s*", "", text, flags=re.IGNORECASE)
    clean = re.sub(r"\s+", " ", clean).strip(" ;,")
    clean = _limit_text(clean, limit).strip(" ;,")
    return _postprocess_narrative_style(
        _ensure_sentence(clean),
        generation_mode=generation_mode,
        structured_values=structured_values,
    )


def _postprocess_narrative_style(
    text: str,
    generation_mode: str | None = None,
    structured_values: dict[str, str] | None = None,
) -> str:
    clean = clean_clinical_note_for_narrative(text)
    clean = re.sub(r"\bsi e'\b", "si è", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\be'\b", "è", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\bqtc\b", "QTc", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\bECG:\s*ECG:\s*", "ECG: ", clean, flags=re.IGNORECASE)
    clean = _remove_immediate_label_repetitions(clean)
    clean = _remove_immediate_narrative_repetitions(clean)
    clean = re.sub(r"Tra le condizioni associate risultano", "Il quadro clinico era complicato da", clean, flags=re.IGNORECASE)
    clean = re.sub(
        r"Il decorso ospedaliero si è svolto nel contesto della diagnosi principale di",
        "Il paziente è stato ricoverato per",
        clean,
        flags=re.IGNORECASE,
    )
    clean = re.sub(
        r"Durante il ricovero sono riportate procedure o interventi codificati:\s*",
        "Nel corso del ricovero è stata eseguita ",
        clean,
        flags=re.IGNORECASE,
    )
    clean = _remove_metadata_fragments(clean)
    if generation_mode == "extended_narrative":
        full_rewrite = _rewrite_extended_narrative_sentence(_normalize_common_clinical_abbreviations(clean))
        if full_rewrite != _ensure_sentence(_normalize_common_clinical_abbreviations(clean)):
            clean = full_rewrite
        elif _looks_like_unreformulated_raw_note(clean):
            return MISSING_NARRATIVE
    clean = _remove_prescriptive_sentences_for_narrative(clean, generation_mode)
    clean = _rewrite_narrative_sentences(_style_sentences(clean, max_sentences=12), generation_mode)
    clean = _dedupe_sentences(clean)
    clean_text = " ".join(clean) if clean else clean_clinical_note_for_narrative(text)
    clean_text = re.sub(r"\s+", " ", clean_text).strip(" ;,")
    clean_text = _remove_immediate_label_repetitions(clean_text)
    clean_text = _remove_immediate_narrative_repetitions(clean_text)
    if _looks_like_unreformulated_raw_note(clean_text):
        return MISSING_NARRATIVE
    clean_text = _append_exitus_closure_if_needed(clean_text, structured_values, generation_mode)
    clean_text = _cleanup_final_narrative_text(clean_text)
    return _ensure_sentence(clean_text.strip(" ;,"))


def _cleanup_final_narrative_text(text: str) -> str:
    clean = str(text or "")
    clean = _normalize_affirmative_si(clean)
    clean = re.sub(r"\bEta\b", "Età", clean)
    clean = re.sub(r"\bnecessita\b", "necessità", clean)
    clean = re.sub(r"\s+([,.;:])", r"\1", clean)
    clean = _remove_unwanted_narrative_fragments(clean)
    sentences = [_normalize_sentence_start(sentence) for sentence in _style_sentences(clean, max_sentences=16)]
    sentences = [sentence for sentence in sentences if not _is_bad_final_narrative_sentence(sentence)]
    sentences = [sentence for sentence in sentences if not _is_truncated_narrative_sentence(sentence)]
    sentences = _dedupe_sentences(sentences)
    if sentences:
        clean = " ".join(sentences)
    if clean and not clean.endswith((".", "!", "?")):
        parts = re.split(r"(?<=[.!?])\s+", clean)
        if len(parts) > 1:
            clean = " ".join(parts[:-1])
    return re.sub(r"\s+", " ", clean).strip(" ;,")


def _normalize_sentence_start(sentence: str) -> str:
    clean = sentence.strip()
    if not clean:
        return clean
    first_char = clean[0]
    if first_char.islower():
        return first_char.upper() + clean[1:]
    return clean


def _is_truncated_narrative_sentence(sentence: str) -> bool:
    normalized = sentence.strip().casefold()
    if not normalized:
        return True
    if re.search(r"\b(?:di|da|con|per|in|su|a)\.$", normalized):
        return True
    if re.search(r"\bUOC di(?:\.|$)", normalized, flags=re.IGNORECASE):
        return True
    return False


def _is_bad_final_narrative_sentence(sentence: str) -> bool:
    normalized = sentence.casefold().strip()
    if not normalized:
        return True
    if normalized in {"sì.", "si."}:
        return True
    if re.match(r"^sì\s+(richiede|segnala|necessita|necessario|presenta|ha bisogno|è necessario|richiesta)\b", normalized):
        return True
    if re.search(r"rifiuta tracheostomia", normalized):
        return True
    if re.search(r"ulteriore miglioramento in paziente", normalized):
        return True
    return False


def _remove_unwanted_narrative_fragments(text: str) -> str:
    return re.sub(
        r"\b(?:Sì|Si)\s+(?:richiede|segnala|necessita|necessario|presenta|ha bisogno|è necessario|richiesta)\b[\s\S]*?(?=[.!?]|$)",
        "",
        text,
        flags=re.IGNORECASE,
    )


def _remove_immediate_label_repetitions(text: str) -> str:
    clean = str(text or "")
    clean = re.sub(
        r"\b(ECG|Ecocardiogramma|Elettrocardiogramma|RX|TAC|RMN)\s*:\s*(?:\1\s*:\s*)+",
        r"\1: ",
        clean,
        flags=re.IGNORECASE,
    )
    clean = re.sub(
        r"^\s*([^:.;\n]{2,40})\s*:\s*\1\s*:\s*",
        r"\1: ",
        clean,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\s+", " ", clean).strip()


def _remove_immediate_narrative_repetitions(text: str) -> str:
    clean = str(text or "")
    clean = re.sub(
        r"\bDurante la degenza,\s+la degenza\s+((?:e|è|Ã¨)\s+stata\s+caratterizzata\s+da)",
        r"La degenza \1",
        clean,
        flags=re.IGNORECASE,
    )
    clean = re.sub(
        r"\bDurante la degenza,\s+durante la degenza\b",
        "Durante la degenza",
        clean,
        flags=re.IGNORECASE,
    )
    clean = re.sub(
        r"\bNel corso del ricovero,\s+nel corso del ricovero\b",
        "Nel corso del ricovero",
        clean,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\s+", " ", clean).strip()


def _procedure_phrase(procedures: str) -> str:
    value = procedures.strip()
    parts = [part.strip() for part in value.split(" - ") if part.strip()]
    if len(parts) >= 3 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[0]) and re.fullmatch(r"[\d.]+", parts[1]):
        value = " - ".join(parts[2:])
    return _lower_initial(value.rstrip("."))


def _remove_metadata_fragments(text: str) -> str:
    lines = []
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if re.match(r"^(source_file|note_datetime|entry_index|event_code|score|score_reason|text)\s*:", line, flags=re.IGNORECASE):
            continue
        lines.append(line)
    return " ".join(lines)


def _remove_prescriptive_sentences_for_narrative(text: str, generation_mode: str | None) -> str:
    if generation_mode not in {"short_narrative", "extended_narrative", "history_narrative"}:
        return text
    sentences = [
        sentence
        for sentence in _style_sentences(text, max_sentences=12)
        if not _is_prescriptive_sentence(sentence)
    ]
    return " ".join(sentences) if sentences else text


def _rewrite_narrative_sentences(sentences: list[str], generation_mode: str | None) -> list[str]:
    rewritten: list[str] = []
    for sentence in sentences:
        clean = _normalize_common_clinical_abbreviations(sentence)
        if generation_mode == "extended_narrative":
            clean = _rewrite_extended_narrative_sentence(clean)
        elif generation_mode == "short_narrative":
            clean = _rewrite_short_narrative_sentence(clean)
        elif generation_mode == "history_narrative":
            clean = _rewrite_history_narrative_sentence(clean)
        if clean and not _looks_like_unreformulated_raw_note(clean):
            rewritten.extend(_split_long_sentence(clean))
    return rewritten


def _normalize_common_clinical_abbreviations(text: str) -> str:
    clean = re.sub(r"\bpz\b", "paziente", text, flags=re.IGNORECASE)
    clean = re.sub(r"\bPz\b", "paziente", clean)
    clean = re.sub(r"\bcpap\b", "CPAP", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\bniv\b", "NIV", clean, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", clean).strip()


def _rewrite_extended_narrative_sentence(sentence: str) -> str:
    normalized = sentence.casefold()
    if (
        any(term in normalized for term in ("agitato", "agitazione", "rimuoversi il casco", "rimuovere il casco"))
        and any(term in normalized for term in ("cpap", "niv", "supporto ventilatorio", "casco"))
    ):
        if any(term in normalized for term in ("midazolam", "sedazione", "sedat", "boli")):
            return (
                "La degenza è stata caratterizzata da episodi di agitazione notturna con difficoltà a mantenere "
                "il supporto ventilatorio, gestiti con sedazione secondo le note cliniche."
            )
        return "La degenza è stata caratterizzata da episodi di agitazione con difficoltà a mantenere il supporto ventilatorio."
    sentence = re.sub(r"\bpraticati durante la notte\s+\d+\s+boli?\s+da\s+[\d,.]+\s*mg\s+di\s+\w+", "gestiti con sedazione", sentence, flags=re.IGNORECASE)
    sentence = re.sub(r"\baumentata la velocit[àa] di infusione[^.]*", "adeguando il supporto sedativo secondo le note cliniche", sentence, flags=re.IGNORECASE)
    sentence = re.sub(r"\bha pi[ùu] volte provato a\s+", "ha presentato difficoltà a ", sentence, flags=re.IGNORECASE)
    sentence = re.sub(r"\bpaziente durante la notte\s+", "Durante la notte il paziente ", sentence, flags=re.IGNORECASE)
    return _ensure_sentence(sentence)


def _rewrite_short_narrative_sentence(sentence: str) -> str:
    sentence = re.sub(r"\bpaziente\s+all'?ingresso\b", "All'ingresso il paziente", sentence, flags=re.IGNORECASE)
    return _ensure_sentence(sentence)


def _rewrite_history_narrative_sentence(sentence: str) -> str:
    if not sentence.casefold().startswith(("in anamnesi", "anamnesi", "storia")):
        return _ensure_sentence(sentence)
    return _ensure_sentence(sentence)


def _looks_like_unreformulated_raw_note(sentence: str) -> bool:
    normalized = sentence.casefold()
    raw_patterns = (
        "si eseguono",
        "si esegue ega",
        "praticati durante la notte",
        "ha più volte provato a",
        "ha piu volte provato a",
        "aumentata la velocità di infusione",
        "aumentata la velocita di infusione",
        "note grezze",
        "dettagli di diario",
    )
    return any(pattern in normalized for pattern in raw_patterns)


def _split_long_sentence(sentence: str, max_words: int = 34) -> list[str]:
    words = sentence.split()
    if len(words) <= max_words:
        return [_ensure_sentence(sentence)]
    parts = re.split(r",\s+|;\s+", sentence)
    if len(parts) <= 1:
        return [_ensure_sentence(sentence)]
    output: list[str] = []
    current: list[str] = []
    for part in parts:
        candidate = " ".join(current + [part]).strip()
        if len(candidate.split()) > max_words and current:
            output.append(_ensure_sentence(" ".join(current)))
            current = [part]
        else:
            current.append(part)
    if current:
        output.append(_ensure_sentence(" ".join(current)))
    return output


def _style_sentences(text: str, max_sentences: int = 12) -> list[str]:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return []
    parts = re.split(r"(?<=[.!?;])\s+", clean)
    sentences: list[str] = []
    for part in parts:
        candidate = part.strip(" -;,")
        if len(candidate) >= 12:
            sentences.append(_ensure_sentence(candidate.rstrip(";")))
            if len(sentences) >= max_sentences:
                break
    return sentences


def _append_exitus_closure_if_needed(
    text: str,
    structured_values: dict[str, str] | None,
    generation_mode: str | None,
) -> str:
    if generation_mode != "extended_narrative" or not structured_values or not _is_deceased_structured_status(structured_values):
        return text
    normalized = text.casefold()
    if "exitus" in normalized or "decesso" in normalized:
        return text
    return _ensure_sentence(text) + " Nonostante la gestione intensiva, l'evento si è concluso con exitus."


def _usable_structured_reason(section_key: str, structured_values: dict[str, str]) -> str:
    if section_key != "reason_for_admission":
        return ""
    reason = str(structured_values.get("event_reason") or "").strip()
    if not reason or reason == MISSING_NARRATIVE or reason == "dato non disponibile":
        return ""
    return reason


def _normalize_affirmative_si(text: str) -> str:
    if not text:
        return text
    return re.sub(
        r"(^|[.:;!?]\s*)Si(?=(?:[.,;!?]|\s*$))",
        r"\1Sì",
        text,
    )


def _event_reason_sentence(event_reason: str) -> str:
    reason = event_reason.rstrip(".").strip()
    if not reason:
        return ""
    match = re.match(r"^ricovero\s+in\s+(.+?)\s+per\s+(.+)$", reason, flags=re.IGNORECASE)
    if match:
        ward = match.group(1).strip()
        cause = _lower_initial(match.group(2).strip())
        return f"Il ricovero in {ward} è stato motivato da {cause}."
    match = re.match(r"^ricovero\s+per\s+(.+)$", reason, flags=re.IGNORECASE)
    if match:
        return f"Il ricovero è stato motivato da {_lower_initial(match.group(1).strip())}."
    match = re.match(r"^ricovero\s+(.+)$", reason, flags=re.IGNORECASE)
    if match:
        suffix = match.group(1).strip()
        suffix = re.sub(r"^con\s+", "", suffix, flags=re.IGNORECASE)
        suffix = _lower_initial(suffix)
        if re.match(r"^(?:per|in)\b", suffix, flags=re.IGNORECASE):
            return f"Il ricovero è stato motivato da {suffix}."
        return f"Il ricovero è stato motivato da un quadro {suffix}."
    return f"Il ricovero è stato motivato da {_lower_initial(reason)}."


def _admission_reason_without_course(event_reason: str) -> str:
    reason = str(event_reason or "").strip()
    reason = re.sub(r",?\s*e\s+successivo\s+decorso\b.*$", "", reason, flags=re.IGNORECASE)
    reason = re.sub(r",?\s*successivo\s+decorso\b.*$", "", reason, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", reason).strip(" ,.;")


def _facts_to_admission_sentences(facts: list[str]) -> list[str]:
    cleaned = [_remove_operational_fragments(fact) for fact in facts]
    cleaned = [_admission_reason_without_course(fact) for fact in cleaned if fact]
    cleaned = [fact.rstrip(".") for fact in cleaned if fact.strip()]
    if not cleaned:
        return []

    clinical_status = _first_fact_matching(
        cleaned,
        ["shock", "intubat", "pas", "pad", "ipotension", "dispnea", "instabil"],
    )
    procedure = _first_fact_matching(cleaned, ["procedura", "emodinam", "rianimator"])
    therapy = _first_fact_matching(cleaned, ["inotrop"])
    access = _first_fact_matching(cleaned, ["accesso", "ingresso", "trasfer"])

    sentences: list[str] = []
    if clinical_status:
        sentences.append(f"Il quadro clinico iniziale era caratterizzato da {_lower_initial(clinical_status)}.")
    elif access:
        sentences.append(f"L'accesso è avvenuto per {_lower_initial(access)}.")

    treatment_parts = []
    if procedure:
        treatment_parts.append(_lower_initial(procedure))
    if therapy and _normalize_fact(therapy) != _normalize_fact(procedure or ""):
        treatment_parts.append(_lower_initial(therapy))
    if treatment_parts:
        if len(treatment_parts) == 1:
            sentences.append(f"Il trattamento iniziale ha incluso {treatment_parts[0]}.")
        else:
            sentences.append(f"Il trattamento iniziale ha incluso {treatment_parts[0]}, associata a {treatment_parts[1]}.")

    if not sentences:
        sentences.append(f"Il quadro iniziale comprendeva {_lower_initial(cleaned[0])}.")
    return sentences[:2]


def _first_fact_matching(facts: list[str], terms: list[str]) -> str:
    for fact in facts:
        normalized = fact.casefold()
        if any(term in normalized for term in terms):
            return fact
    return ""


def _lower_initial(text: str) -> str:
    value = text.strip()
    if not value:
        return value
    return value[:1].casefold() + value[1:]


def _postprocess_reason_for_admission(text: str) -> str:
    cleaned = clean_clinical_note_for_narrative(text)
    cleaned = re.sub(
        r"\bIl ricovero\s+in\s+U\s*T\s*I\s*C\s+(?:e|Ã¨|ÃƒÂ¨|è)\s+pertanto correlato[^.]*\.?",
        "Il ricovero è pertanto correlato alla necessità di gestione ospedaliera specialistica del quadro clinico acuto.",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\bIl ricovero\s+in\s+U\s*T\s*I\s*C\s+(?:e|Ã¨|ÃƒÂ¨|è)\s+stato motivato da\b",
        "Il ricovero è stato motivato da",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\bIl ricovero\s+(?:e|è|Ã¨)\s+stato motivato da\s+Ricovero\s+per\s+",
        "Il ricovero è stato motivato da ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\bIl ricovero\s+(?:e|è|Ã¨)\s+stato motivato da\s+Ricovero\b",
        "Il ricovero",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r",?\s*e\s+successivo\s+decorso\s+critico", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r",?\s*successivo\s+decorso\s+critico", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bDalle evidenze iniziali risultano\b\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bData\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return _limit_text(cleaned, 900)


def _is_operational_only_sentence(sentence: str) -> bool:
    normalized = sentence.strip().casefold()
    if any(re.search(pattern, normalized, flags=re.IGNORECASE) for pattern in OPERATIONAL_ONLY_PATTERNS):
        return True
    return bool(re.fullmatch(r"(descrizione|note|procedura|ingresso in sala)\.?", normalized))


def _remove_operational_fragments(text: str) -> str:
    text = re.sub(r"\bingresso in sala\b", " ", text, flags=re.IGNORECASE)
    parts = [
        part.strip(" .;")
        for part in re.split(r"(?<=[.;])\s+", text)
        if part.strip(" .;") and not _is_operational_only_sentence(part)
    ]
    return "; ".join(parts).strip()


def _is_course_sentence(sentence: str) -> bool:
    normalized = sentence.casefold()
    return any(
        term in normalized
        for term in (
            "evoluzione",
            "decorso",
            "durante",
            "degenza",
            "successivamente",
            "progressivo",
            "miglioramento",
            "peggioramento",
            "compenso",
            "stabilizzazione",
            "monitoraggio",
        )
    )


def _is_prescriptive_sentence(sentence: str) -> bool:
    normalized = sentence.casefold()
    return any(term in normalized for term in ("terapia alla dimissione", "follow-up", "follow up", "raccomanda", "indicazioni", "controllo ambulatoriale"))


def _is_history_sentence(sentence: str) -> bool:
    normalized = sentence.casefold()
    return any(
        term in normalized
        for term in (
            "anamnesi",
            "pregresso",
            "pregressa",
            "storia",
            "cardiopatia",
            "cabg",
            "ptca",
            "icd",
            "fibrillazione atriale",
            "ima",
            "angina",
        )
    )


def _is_history_exclusion_sentence(sentence: str) -> bool:
    normalized = sentence.casefold()
    return any(
        term in normalized
        for term in (
            "motivo del ricovero",
            "ingresso in sala",
            "procedura urgente",
            "shock",
            "fase acuta",
            "terapia",
            "follow-up",
            "follow up",
            "raccomanda",
            "indicazioni",
        )
    )


def _is_history_sentence(sentence: str) -> bool:
    normalized = sentence.casefold()
    if _is_history_exclusion_sentence(sentence):
        return False
    if any(
        term in normalized
        for term in (
            "ipertensione",
            "dislipidemia",
            "diabete",
            "fumo",
            "obesita",
            "obesità",
            "angina",
            "cardiopatia",
            "coronaropatia",
            "stenosi",
            "ptca",
            "stent",
            "icd",
            "fibrillazione atriale",
            "insufficienza mitralica",
            "scompenso cronico",
            "aritmia",
            "aritmia atriale",
        )
    ):
        return True
    if any(marker in normalized for marker in ("pregresso", "pregressa", "storico", "in anamnesi", "anamnesi", "precedente", "precedenti", "nota da tempo", "già presente", "gia presente")):
        if any(term in normalized for term in ("infarto miocardico acuto", "arresto cardiocircolatorio", "fibrillazione ventricolare")):
            return False
        return True
    return False


def _is_near_duplicate_sentence(shorter: str, longer: str) -> bool:
    if len(shorter) < 20 or len(longer) < 20:
        return False
    return shorter in longer or longer in shorter


def _dedupe_sentences(sentences: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for sentence in sentences:
        marker = _normalize_fact(sentence)
        if marker in seen or any(_is_near_duplicate_sentence(marker, existing) for existing in seen):
            continue
        seen.add(marker)
        deduped.append(sentence)
    return deduped


def _normalize_fact(text: str) -> str:
    return re.sub(r"\W+", "", text.casefold())


def synthesize_discharge_draft_sections(
    markdown_draft: str,
    structured_values: dict[str, str],
) -> str:
    parts = _split_markdown_sections(markdown_draft)
    rendered: list[str] = []

    for part in parts:
        if part["type"] == "preamble":
            rendered.append(part["text"])
            continue

        heading = part["heading"]
        content = part["content"]
        if _is_structured_section(heading):
            rendered.append(_render_section(heading, content))
            continue
        if _is_exitus_instruction_section(heading, structured_values):
            rendered.append(_render_section(heading, EXITUS_INSTRUCTIONS))
            continue

        synthesized = synthesize_section_with_claude(heading, content, structured_values)
        rendered.append(_render_section(heading, synthesized))

    return _compact_markdown("\n\n".join(part for part in rendered if part is not None))


def generate_synthesized_discharge_draft(
    patient_id: str | None = None,
    event_id: str | None = None,
    event_code: str | None = None,
) -> str:
    record = load_patient_event_record(patient_id=patient_id, event_id=event_id, event_code=event_code)
    structured_values = build_structured_values(record)
    clean_draft = generate_discharge_draft(
        patient_id=patient_id,
        event_id=event_id,
        event_code=event_code,
        include_sources=False,
    )
    return synthesize_discharge_draft_sections(clean_draft, structured_values)


# Backward-compatible helpers for older tests/scripts.
def build_synthesis_prompt(
    structured_values: dict[str, str],
    clean_rag_sections: dict[str, str],
) -> str:
    section_content = "\n\n".join(
        f"{key}:\n{value}" for key, value in clean_rag_sections.items()
    )
    return build_section_synthesis_prompt("Sezioni narrative", section_content, structured_values)


def synthesize_discharge_sections(
    structured_values: dict[str, str],
    clean_rag_sections: dict[str, str],
    model: str | None = None,
) -> dict[str, str]:
    del model
    synthesized: dict[str, str] = {}
    for section_name, section_content in clean_rag_sections.items():
        synthesized[section_name] = synthesize_section_with_claude(
            section_name,
            section_content,
            structured_values,
        )
    if str(structured_values.get("adt_status", "")).casefold() == "deceduto":
        for section_name in EXITUS_NARRATIVE_PLACEHOLDERS:
            if section_name in synthesized:
                synthesized[section_name] = EXITUS_INSTRUCTIONS
    return synthesized


def _call_claude_text(prompt: str) -> str:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY non configurata.")

    import anthropic

    selected_model = os.getenv("ANTHROPIC_MODEL") or DEFAULT_MODEL
    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model=selected_model,
        max_tokens=1200,
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(
        block.text
        for block in response.content
        if getattr(block, "type", None) == "text" and getattr(block, "text", None)
    ).strip()


def _split_markdown_sections(markdown_draft: str) -> list[dict[str, str]]:
    heading_pattern = re.compile(r"^##\s+(.+?)\s*$", flags=re.MULTILINE)
    matches = list(heading_pattern.finditer(markdown_draft))
    if not matches:
        return [{"type": "preamble", "text": markdown_draft.strip()}]

    parts: list[dict[str, str]] = []
    preamble = markdown_draft[: matches[0].start()].strip()
    if preamble:
        parts.append({"type": "preamble", "text": preamble})

    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown_draft)
        parts.append(
            {
                "type": "section",
                "heading": match.group(1).strip(),
                "content": markdown_draft[start:end].strip(),
            }
        )
    return parts


def _render_section(heading: str, content: str) -> str:
    return f"## {heading}\n\n{content.strip() or MISSING_NARRATIVE}"


def _is_structured_section(heading: str) -> bool:
    normalized = _normalize_heading(heading)
    return any(keyword in normalized for keyword in STRUCTURED_SECTION_KEYWORDS)


def _is_exitus_instruction_section(heading: str, structured_values: dict[str, str]) -> bool:
    if str(structured_values.get("adt_status", "")).casefold() != "deceduto":
        return False
    inferred = infer_narrative_placeholder_from_section_title(heading)
    return inferred in EXITUS_NARRATIVE_PLACEHOLDERS


def _sanitize_section_output(text: Any) -> str:
    cleaned = clean_clinical_note_for_narrative(str(text or ""))
    cleaned = re.sub(r"^```(?:markdown)?\s*", "", cleaned.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned.strip())
    cleaned = re.sub(r"^##\s+.+?$", "", cleaned, flags=re.MULTILINE).strip()
    return cleaned


def _clinical_note_blocks(text: str) -> list[str]:
    matches = list(re.finditer(r"(?m)^Data\s+\d{1,2}/\d{1,2}/\d{4}.*$", text))
    if not matches:
        return [text.strip()] if text.strip() else []
    blocks: list[str] = []
    prefix = text[: matches[0].start()].strip()
    if prefix:
        blocks.append(prefix)
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[match.start():end].strip()
        if block:
            blocks.append(block)
    return blocks


def _strip_note_markers(text: str) -> str:
    lines = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r"^Data\s+\d{1,2}/\d{1,2}/\d{4}", line):
            line = re.sub(r"^Data\s+\d{1,2}/\d{1,2}/\d{4}\s*", "", line)
            if not line.strip():
                continue
        if line.casefold() in {"descrizione", "note"}:
            continue
        lines.append(line)
    return re.sub(r"\s+", " ", " ".join(lines)).strip()


def _extract_meaningful_sentences(text: str, max_sentences: int = 2) -> list[str]:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return []
    parts = re.split(r"(?<=[.!?;])\s+|(?<=[a-zA-Z])\s+(?=[A-Z][a-z])", clean)
    sentences: list[str] = []
    for part in parts:
        candidate = part.strip(" -;,")
        if len(candidate) >= 20:
            sentence = candidate if candidate.endswith((".", "!", "?")) else candidate.rstrip(";") + "."
            sentences.append(sentence)
            if len(sentences) >= max_sentences:
                break
    return sentences


def _first_meaningful_sentence(text: str) -> str:
    sentences = _extract_meaningful_sentences(text, max_sentences=1)
    return sentences[0] if sentences else ""


def _block_limit_for_title(title: str) -> int:
    normalized = _normalize_heading(title)
    if "motivo" in normalized or "anamnesi" in normalized:
        return 2
    if "accert" in normalized or "consul" in normalized or "dati clinici" in normalized:
        return 3
    if "stato" in normalized or "prognosi" in normalized or "esito" in normalized:
        return 2
    return 3


def _char_limit_for_title(title: str) -> int:
    normalized = _normalize_heading(title)
    if "decorso" in normalized:
        return 1400
    if "accert" in normalized or "consul" in normalized or "dati clinici" in normalized:
        return 1000
    return 750


def _limit_text(text: str, limit: int) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= limit:
        return clean
    truncated = clean[:limit].rsplit(" ", 1)[0].strip()
    return truncated.rstrip(".,;") + "."


def _normalize_heading(heading: str) -> str:
    return re.sub(r"\s+", " ", heading.casefold()).strip()


def _compact_markdown(markdown: str) -> str:
    lines = [line.rstrip() for line in markdown.splitlines()]
    compacted: list[str] = []
    previous_blank = False
    for line in lines:
        blank = not line.strip()
        if blank and previous_blank:
            continue
        compacted.append(line)
        previous_blank = blank
    return "\n".join(compacted).strip() + "\n"
