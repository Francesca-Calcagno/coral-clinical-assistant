"""Sintesi narrativa opzionale, isolata e template-first.

Questa fase puo usare Claude, ma non e collegata agli endpoint conversazionali.
La struttura Markdown rimane quella del template di reparto gia renderizzato.
"""

from __future__ import annotations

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


DEFAULT_MODEL = "claude-3-5-haiku-latest"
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
            "- Per Motivo del ricovero includi motivo/eventReason, modalità di ingresso, quadro clinico iniziale, evento acuto principale, trattamento urgente iniziale e ragione per il ricovero in reparto/UTIC.\n"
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
    except Exception:
        return synthesize_section_locally(section_title, clean_source, structured_values)

    sanitized = _sanitize_section_output(synthesized)
    return sanitized or synthesize_section_locally(section_title, clean_source, structured_values)


def synthesize_narrative_section(
    section_key: str,
    section_title: str,
    structured_context: dict,
    rag_evidence: str,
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

    try:
        synthesized = _call_claude_text(build_section_synthesis_prompt(section_title, evidence, structured_values))
    except Exception:
        return _synthesize_section_rule_based(section_key, section_title, evidence, structured_values)

    sanitized = _sanitize_section_output(synthesized)
    if section_key == "reason_for_admission":
        sanitized = _postprocess_reason_for_admission(sanitized)
    return sanitized or _synthesize_section_rule_based(section_key, section_title, evidence, structured_values)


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


def _synthesize_section_rule_based(
    section_key: str,
    section_title: str,
    clean_source: str,
    structured_values: dict[str, str],
) -> str:
    blocks = _clinical_note_blocks(clean_source)
    if not blocks:
        return _limit_text(_strip_note_markers(clean_source), _char_limit_for_title(section_title))

    if section_key == "reason_for_admission":
        return _synthesize_reason_for_admission_rule_based(clean_source, structured_values)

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
        if any(term in normalized for term in ["shock", "utic", "emodinam", "rianimator", "inotrop", "ricovero", "accesso", "ingresso", "trasfer"]):
            facts.append(sentence.rstrip("."))
        if len(facts) >= 3:
            break

    parts: list[str] = []
    if event_reason:
        parts.append(_event_reason_sentence(event_reason))
    if facts:
        parts.extend(_facts_to_admission_sentences(facts))
    if any("utic" in text.casefold() for text in [event_reason or "", clean_source]):
        parts.append(
            "Il ricovero in UTIC è pertanto correlato alla necessità di gestione intensiva del quadro cardiologico acuto e di monitoraggio specialistico."
        )
    elif event_reason or facts:
        parts.append("Il ricovero è pertanto correlato alla necessità di inquadramento e trattamento ospedaliero del quadro clinico acuto.")

    synthesized = _postprocess_reason_for_admission(" ".join(parts))
    if len(synthesized) < 250 and facts:
        synthesized = _postprocess_reason_for_admission(
            synthesized
            + " La sintesi è formulata esclusivamente sulla base del motivo strutturato del ricovero e delle prime evidenze cliniche disponibili."
        )
    return _limit_text(synthesized, 900) if synthesized else MISSING_NARRATIVE


def _usable_structured_reason(section_key: str, structured_values: dict[str, str]) -> str:
    if section_key != "reason_for_admission":
        return ""
    reason = str(structured_values.get("event_reason") or "").strip()
    if not reason or reason == MISSING_NARRATIVE or reason == "dato non disponibile":
        return ""
    return reason


def _event_reason_sentence(event_reason: str) -> str:
    reason = event_reason.rstrip(".").strip()
    match = re.match(r"^ricovero\s+in\s+(.+?)\s+per\s+(.+)$", reason, flags=re.IGNORECASE)
    if match:
        ward = match.group(1).strip()
        cause = match.group(2).strip()
        return f"Il ricovero in {ward} è stato motivato da {cause}."
    match = re.match(r"^ricovero\s+per\s+(.+)$", reason, flags=re.IGNORECASE)
    if match:
        return f"Il ricovero è stato motivato da {match.group(1).strip()}."
    return f"Il ricovero è stato motivato da {reason}."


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
    parts = re.split(r"(?<=[.!?;])\s+", clean)
    sentences: list[str] = []
    for part in parts:
        candidate = part.strip(" -")
        if len(candidate) >= 20:
            sentence = candidate if candidate.endswith((".", ";")) else candidate + "."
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
