"""Legacy baseline per bozze Markdown di lettere di dimissione.

Il workflow principale usa i template JSON strutturati. Questo modulo resta come
baseline legacy per la compilazione narrativa da diari clinici patient-scoped e
per test/debug dei vecchi template Markdown; non recupera stile da lettere
esempio e non deve diventare source of truth della struttura.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .clinical_note_sections import (
    build_section_context_text,
    get_patient_clinical_note_sections,
    retrieve_section_contexts,
)
from .clinical_notes_ingestion import build_clinical_notes_index
from .clinical_notes_retriever import retrieve_patient_clinical_notes
from .section_queries import SECTION_QUERIES
from .template_section_mapping import infer_narrative_placeholder_from_section_title


MISSING_VALUE = "dato non disponibile"
MISSING_NARRATIVE = "da completare a cura del medico"
EXITUS_INSTRUCTIONS = "Non applicabile: evento concluso con exitus."

STRUCTURED_PLACEHOLDERS = {
    "patient_name",
    "patient_surname",
    "patient_full_name",
    "birth_date",
    "fiscal_code",
    "allergy",
    "patient_id",
    "patient_record_id",
    "patient_internal_id",
    "event_id",
    "event_code",
    "event_type",
    "department",
    "admission_date",
    "discharge_date",
    "event_reason",
    "primary_diagnosis",
    "primary_diagnosis_code",
    "secondary_diagnoses",
    "drg_code",
    "drg_description",
    "adt_status",
    "surgeries_summary",
}

NARRATIVE_PLACEHOLDER_QUERIES = {
    "reason_for_admission": "motivo del ricovero accesso sintomi iniziali ingresso ospedale",
    "admission_history": "anamnesi motivo del ricovero accesso sintomi iniziali",
    "hospital_course": "decorso clinico evoluzione ricovero condizioni cliniche complicanze terapia",
    "clinical_course": "decorso clinico evoluzione ricovero condizioni cliniche complicanze terapia",
    "procedures_and_consultations": "procedure consulenze esami interventi valutazione specialistica",
    "procedures": "procedure esami interventi ECG EGA ecocardio consulenze",
    "consultations": "consulenza consulenze valutazione specialistica cardiologica infettivologica rianimatoria",
    "discharge_status": "dimissione trasferimento stato finale compenso clinico miglioramento exitus",
    "outcome": "esito evento stato finale dimissione trasferimento exitus deceduto",
    "discharge_instructions": "indicazioni dimissione controlli follow-up terapia consigliata raccomandazioni",
    "discharge_therapy": "terapia alla dimissione terapia domiciliare terapia orale prescrizione",
    "follow_up": "follow-up controllo controlli ambulatoriale rivalutazione raccomandazioni",
}

STRUCTURED_SECTION_KEYS = {
    "diagnosi",
    "diagnosi_ed_interventi",
    "diagnosi_di_dimissione",
    "diagnosi_di_dimissione_ed_eventuali_condizioni_patologiche_associate",
    "drg",
    "dati_paziente",
    "evento",
    "reparto",
    "procedure_codificate",
}

RAG_NARRATIVE_SECTION_KEYS = {
    "reason_for_admission",
    "admission_history",
    "hospital_course",
    "clinical_course",
    "clinical_data",
    "procedures_and_consultations",
    "procedures",
    "consultations",
    "discharge_status",
    "outcome",
    "prognosi",
    "dati_principali_clinici_e_di_laboratorio_su_cui_si_basa_la_diagnosi_o_comunque_giudicati_rilevanti",
    "motivo_del_ricovero",
    "sintesi_del_decorso_in_ospedale",
}

MANUAL_REQUIRED_SECTION_KEYS = {
    "manual_required",
    "discharge_instructions",
    "discharge_therapy",
    "follow_up",
    "terapia_consigliata",
    "terapia_domiciliare",
    "controlli_previsti",
    "follow_up",
    "consigli_igienico_dietetici",
    "farmaci_da_evitare",
    "eventuali_segnalazioni_al_medico_curante",
    "consigli_igienico_dietetici_precauzioni_eventuali_farmaci_da_evitare",
    "controlli_previsti_in_ospedale_amb_o_day_h_o_ricovero_date_e_luogo_di_presentazione",
}

MANUAL_REQUIRED_TITLE_TERMS = [
    "anamnesi patologica",
    "anamnesi patologica cardiovascolare",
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

PRESCRIPTIVE_EVIDENCE_TERMS = {
    "discharge_therapy": [
        "terapia alla dimissione",
        "terapia consigliata",
        "terapia domiciliare",
        "terapia prescritta",
        "prescrizione alla dimissione",
    ],
    "follow_up": [
        "follow-up",
        "follow up",
        "controllo",
        "controlli",
        "ambulatorio",
        "rivalutazione",
    ],
    "discharge_instructions": [
        "indicazioni alla dimissione",
        "raccomandazioni alla dimissione",
        "follow-up",
        "follow up",
        "controllo",
        "controlli",
        "terapia alla dimissione",
    ],
}

PROCEDURE_EVIDENCE_TERMS = [
    "procedura",
    "procedure",
    "consulenza",
    "consulenze",
    "esame",
    "esami",
    "ega",
    "ecg",
    "ecocardio",
    "ecocardiogramma",
    "rx",
    "tc",
    "intervento",
    "interventi",
]

FALLBACK_TEMPLATE = """# Lettera di dimissione

## Dati paziente
Nome e cognome: {patient_full_name}  
Data di nascita: {birth_date}  
Codice fiscale: {fiscal_code}  
Allergie: {allergy}  

## Evento
Patient ID: {patient_id}  
Event ID: {event_id}  
Codice evento: {event_code}  
Tipo evento: {event_type}  
Reparto: {department}  
Data ricovero: {admission_date}  
Data dimissione/fine evento: {discharge_date}  
Stato ADT: {adt_status}  

## Diagnosi
Diagnosi principale: {primary_diagnosis}  
Codice diagnosi principale: {primary_diagnosis_code}  
Diagnosi secondarie: {secondary_diagnoses}  
DRG: {drg_code} - {drg_description}  
Procedure codificate: {surgeries_summary}  

## Motivo del ricovero

{reason_for_admission}

## Decorso clinico

{hospital_course}

## Procedure e consulenze

{procedures_and_consultations}

## Stato alla dimissione / esito evento

{discharge_status}

## Indicazioni alla dimissione

{discharge_instructions}

## Nota
Bozza generata automaticamente da dati strutturati e diari clinici del paziente/evento corrente. Da validare e completare a cura del medico.
"""


def load_patient_event_record(
    patient_id: str | None = None,
    event_id: str | None = None,
    event_code: str | None = None,
    patients_path: str = "data/patients.json",
) -> dict[str, Any]:
    if not any([patient_id, event_id, event_code]):
        raise ValueError("Specificare almeno patient_id, event_id o event_code.")

    with Path(patients_path).open(encoding="utf-8") as f:
        records = json.load(f)
    if not isinstance(records, list):
        raise ValueError("patients.json deve contenere una lista di record.")

    matches = [
        record
        for record in records
        if _record_matches(record, patient_id=patient_id, event_id=event_id, event_code=event_code)
    ]
    if not matches:
        raise ValueError("Nessun record paziente/evento trovato per gli identificativi forniti.")
    if len(matches) > 1:
        raise ValueError("Identificativi ambigui: trovati piu record paziente/evento.")
    return matches[0]


def normalize_department_name(department: str) -> str:
    normalized = department.casefold().strip()
    normalized = re.sub(r"[^\w\s-]", "", normalized, flags=re.UNICODE)
    normalized = re.sub(r"[\s-]+", "_", normalized)
    normalized = re.sub(r"_+", "_", normalized)
    return normalized.strip("_")


def build_template_key_candidates(department: str) -> list[str]:
    full_key = normalize_department_name(department)
    candidates = [full_key] if full_key else []

    significant_words = [
        word
        for word in re.findall(r"\w+", department.casefold(), flags=re.UNICODE)
        if word
    ]
    if significant_words:
        simplified_key = normalize_department_name(significant_words[0])
        if simplified_key and simplified_key not in candidates:
            candidates.append(simplified_key)

    return candidates


def load_discharge_template(
    department: str,
    templates_dir: str | None = None,
) -> str:
    return load_discharge_template_info(department, templates_dir)["template"]


def load_discharge_template_info(
    department: str,
    templates_dir: str | None = None,
) -> dict[str, Any]:
    candidates = build_template_key_candidates(department)
    if templates_dir is not None:
        for candidate in candidates:
            template_path = Path(templates_dir) / f"{candidate}.md"
            if template_path.exists():
                return {
                    "template": template_path.read_text(encoding="utf-8"),
                    "template_path": str(template_path),
                    "template_candidates": candidates,
                    "template_key": candidate,
                    "template_type": "legacy_markdown_template",
                    "is_fallback": False,
                }
    return {
        "template": FALLBACK_TEMPLATE,
        "template_path": None,
        "template_candidates": candidates,
        "template_key": None,
        "template_type": "fallback_template",
        "is_fallback": True,
    }


def extract_template_placeholders(template: str) -> set[str]:
    return set(re.findall(r"\{([a-zA-Z0-9_]+)\}", template))


def build_structured_values(record: dict[str, Any]) -> dict[str, str]:
    patient = _patient(record)
    event = _event(record)
    diagnosis = event.get("diagnosis", {}) if isinstance(event.get("diagnosis"), dict) else {}
    drg = event.get("drg", {}) if isinstance(event.get("drg"), dict) else {}
    adt = event.get("adt", {}) if isinstance(event.get("adt"), dict) else {}

    patient_name = _text(patient.get("name"))
    patient_surname = _text(patient.get("surname"))

    return {
        "patient_name": _fallback(patient_name),
        "patient_surname": _fallback(patient_surname),
        "patient_full_name": _fallback(" ".join(part for part in [patient_name, patient_surname] if part)),
        "birth_date": _fallback(patient.get("birthDate")),
        "fiscal_code": _fallback(patient.get("fiscalCode")),
        "allergy": _fallback(patient.get("allergy")),
        "patient_id": _fallback(event.get("patientId") or patient.get("internalId") or patient.get("id")),
        "patient_record_id": _fallback(patient.get("id")),
        "patient_internal_id": _fallback(patient.get("internalId")),
        "event_id": _fallback(event.get("eventId")),
        "event_code": _fallback(event.get("eventCode")),
        "event_type": _fallback(event.get("eventType")),
        "department": _fallback(event.get("uoDescription")),
        "admission_date": _fallback(event.get("dateStart")),
        "discharge_date": _fallback(event.get("dateEnd") or event.get("dateArchived")),
        "event_reason": _fallback(event.get("eventReason")),
        "primary_diagnosis": _fallback(diagnosis.get("primary")),
        "primary_diagnosis_code": _fallback(diagnosis.get("primaryCode")),
        "secondary_diagnoses": _fallback(_join_list(diagnosis.get("secondary"))),
        "drg_code": _fallback(drg.get("code")),
        "drg_description": _fallback(drg.get("description")),
        "adt_status": _fallback(adt.get("status")),
        "surgeries_summary": _fallback(_surgeries_summary(event.get("surgeries"))),
    }


def build_rag_section_values(
    patient_id: str,
    event_id: str,
    adt_status: str | None = None,
    include_sources: bool = False,
) -> dict[str, str]:
    if include_sources:
        sections = get_patient_clinical_note_sections(patient_id, event_id)
    else:
        sections = _build_clean_rag_section_values(patient_id, event_id)
    values = {
        section_name: _narrative_fallback(sections.get(section_name))
        for section_name in SECTION_QUERIES
    }
    if str(adt_status or "").casefold() == "deceduto":
        discharge_status = _text(sections.get("discharge_status"))
        values["discharge_status"] = (
            "Stato ADT strutturato: deceduto.\n\n" + discharge_status
            if discharge_status
            else "Stato ADT strutturato: deceduto."
        )
        values["discharge_instructions"] = "Non applicabile: evento concluso con exitus."
    return values


def clean_section_context_for_doctor(section_text: str) -> str:
    cleaned_lines = []
    for raw_line in section_text.splitlines():
        line = raw_line.strip()
        if not line:
            cleaned_lines.append("")
            continue
        if re.match(r"^(source_file|note_datetime|entry_index|event_code|score|score_reason)\s*:", line):
            continue
        if line == "text:":
            continue
        cleaned_lines.append(line)
    return _compact_blank_lines("\n".join(cleaned_lines))


def build_rag_values_for_template_placeholders(
    patient_id: str,
    event_id: str,
    placeholders: set[str],
    adt_status: str | None = None,
    event_reason: str | None = None,
    discharge_date: str | None = None,
    include_sources: bool = False,
) -> dict[str, str]:
    values: dict[str, str] = {}
    exitus_placeholders = {"discharge_instructions", "discharge_therapy", "follow_up"}
    is_deceased = str(adt_status or "").casefold() == "deceduto"

    for placeholder in placeholders:
        if placeholder in STRUCTURED_PLACEHOLDERS:
            continue
        if is_deceased and placeholder in exitus_placeholders:
            values[placeholder] = EXITUS_INSTRUCTIONS
            continue
        if placeholder == "manual_required":
            values[placeholder] = MISSING_NARRATIVE
            continue
        query = NARRATIVE_PLACEHOLDER_QUERIES.get(placeholder)
        if query is None:
            values[placeholder] = MISSING_NARRATIVE
            continue

        if placeholder == "reason_for_admission":
            values[placeholder] = _build_reason_for_admission_value(
                patient_id=patient_id,
                event_id=event_id,
                event_reason=event_reason,
                include_sources=include_sources,
            )
            continue

        if placeholder in {"discharge_instructions", "discharge_therapy", "follow_up"}:
            results = retrieve_patient_clinical_notes(
                patient_id=patient_id,
                event_id=event_id,
                query=query,
                top_k=5,
            )
            evidence = _filter_prescriptive_evidence(placeholder, results)
            values[placeholder] = _format_retrieved_chunks(evidence[:2], include_sources=include_sources)
            continue

        if placeholder in {"hospital_course", "clinical_course"}:
            results = retrieve_patient_clinical_notes(
                patient_id=patient_id,
                event_id=event_id,
                query=query,
                top_k=5,
            )
            results = _representative_results(results, limit=3) or _representative_clinical_notes(
                patient_id=patient_id,
                event_id=event_id,
                limit=3,
            )
            values[placeholder] = _limit_chars(
                _format_retrieved_chunks(results, include_sources=include_sources),
                2500,
            )
            continue

        if placeholder in {"discharge_status", "outcome"}:
            final_notes = _final_clinical_notes(patient_id, event_id, limit=2)
            values[placeholder] = _format_retrieved_chunks(final_notes, include_sources=include_sources)
            if values[placeholder] == MISSING_NARRATIVE:
                results = retrieve_patient_clinical_notes(
                    patient_id=patient_id,
                    event_id=event_id,
                    query=query,
                    top_k=2,
                )
                values[placeholder] = _format_retrieved_chunks(results[:2], include_sources=include_sources)
            continue

        if placeholder in {"procedures_and_consultations", "procedures", "consultations"}:
            results = retrieve_patient_clinical_notes(
                patient_id=patient_id,
                event_id=event_id,
                query=query,
                top_k=6,
            )
            evidence = _filter_terms_evidence(results, PROCEDURE_EVIDENCE_TERMS)
            values[placeholder] = _limit_chars(
                _format_retrieved_chunks(evidence[:3], include_sources=include_sources),
                1800,
            )
            continue

        results = retrieve_patient_clinical_notes(
            patient_id=patient_id,
            event_id=event_id,
            query=query,
            top_k=3,
        )
        values[placeholder] = _format_retrieved_chunks(results[:3], include_sources=include_sources)

    return values


def merge_structured_and_rag_values(
    structured_values: dict[str, str],
    rag_sections: dict[str, str],
) -> dict[str, str]:
    allowed_rag_keys = {
        key for key in NARRATIVE_PLACEHOLDER_QUERIES
    } | {"admission_history", "clinical_course", "procedures", "consultations", "outcome", "discharge_therapy", "follow_up"}
    merged = {
        key: value
        for key, value in rag_sections.items()
        if key in allowed_rag_keys
    }
    merged.update(structured_values)
    return merged


def render_discharge_draft(
    record: dict[str, Any],
    template: str,
    rag_sections: dict[str, str] | None = None,
    include_sources: bool = False,
) -> str:
    structured_values = build_structured_values(record)
    template = _normalize_template_placeholders_from_titles(template, adt_status=structured_values["adt_status"])
    placeholders = extract_template_placeholders(template)
    generated_rag_values = build_rag_values_for_template_placeholders(
        patient_id=structured_values["patient_id"],
        event_id=structured_values["event_id"],
        placeholders=placeholders,
        adt_status=structured_values["adt_status"],
        event_reason=structured_values["event_reason"],
        discharge_date=structured_values["discharge_date"],
        include_sources=include_sources,
    )
    values = merge_structured_and_rag_values(structured_values, {**generated_rag_values, **(rag_sections or {})})

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in values:
            return values[key]
        if key in STRUCTURED_PLACEHOLDERS:
            return MISSING_VALUE
        return MISSING_NARRATIVE

    return re.sub(r"\{([a-zA-Z0-9_]+)\}", replace, template)


def generate_discharge_draft(
    patient_id: str | None = None,
    event_id: str | None = None,
    event_code: str | None = None,
    include_sources: bool = False,
) -> str:
    record = load_patient_event_record(patient_id=patient_id, event_id=event_id, event_code=event_code)
    return render_discharge_draft(record, FALLBACK_TEMPLATE, include_sources=include_sources)


def _record_matches(
    record: dict[str, Any],
    patient_id: str | None,
    event_id: str | None,
    event_code: str | None,
) -> bool:
    patient = _patient(record)
    event = _event(record)
    if patient_id is not None:
        patient_ids = {patient.get("internalId"), event.get("patientId"), patient.get("id")}
        if patient_id not in patient_ids:
            return False
    if event_id is not None and event_id != event.get("eventId"):
        return False
    if event_code is not None and event_code != event.get("eventCode"):
        return False
    return True


def _build_clean_rag_section_values(patient_id: str, event_id: str) -> dict[str, str]:
    section_results = retrieve_section_contexts(patient_id, event_id)
    debug_contexts = build_section_context_text(section_results)
    clean_values: dict[str, str] = {}
    for section_name in SECTION_QUERIES:
        chunks = section_results.get(section_name, [])
        chunk_texts = [
            _compact_blank_lines(str(chunk.get("text", "")))
            for chunk in chunks
            if _text(chunk.get("text"))
        ]
        clean_values[section_name] = (
            _compact_blank_lines("\n\n".join(chunk_texts))
            if chunk_texts
            else clean_section_context_for_doctor(debug_contexts.get(section_name, ""))
        )
    return clean_values


def _format_retrieved_chunks(results: list[dict[str, Any]], include_sources: bool) -> str:
    if not results:
        return MISSING_NARRATIVE

    formatted = []
    for result in results:
        raw_text = str(result.get("text", ""))
        text = _compact_blank_lines(raw_text if include_sources else _clean_clinical_chunk_text(raw_text))
        if not text:
            continue
        if include_sources:
            metadata = result.get("metadata", {})
            lines = [
                f"source_file: {metadata.get('source_file', MISSING_VALUE)}",
                f"note_datetime: {metadata.get('note_datetime', MISSING_VALUE)}",
                f"entry_index: {metadata.get('entry_index', MISSING_VALUE)}",
                f"event_code: {metadata.get('event_code', MISSING_VALUE)}",
                f"score: {result.get('score', MISSING_VALUE)}",
                "text:",
                text,
            ]
            formatted.append("\n".join(lines))
        else:
            formatted.append(text)

    return _compact_blank_lines("\n\n".join(formatted)) if formatted else MISSING_NARRATIVE


def _filter_prescriptive_evidence(placeholder: str, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    terms = PRESCRIPTIVE_EVIDENCE_TERMS.get(placeholder, [])
    return _filter_terms_evidence(results, terms)


def _filter_terms_evidence(results: list[dict[str, Any]], terms: list[str]) -> list[dict[str, Any]]:
    evidence = []
    for result in results:
        text = _clean_clinical_chunk_text(str(result.get("text", ""))).casefold()
        if any(term in text for term in terms):
            evidence.append(result)
    return evidence


def _build_reason_for_admission_value(
    patient_id: str,
    event_id: str,
    event_reason: str | None,
    include_sources: bool,
) -> str:
    parts: list[str] = []
    reason = _text(event_reason)
    if reason and reason != MISSING_VALUE:
        parts.append(reason)

    initial_notes = _initial_clinical_notes(patient_id, event_id, limit=1)
    rendered_notes = _format_retrieved_chunks(initial_notes, include_sources=include_sources)
    if rendered_notes != MISSING_NARRATIVE:
        parts.append(_limit_chars(rendered_notes, 900))

    return _limit_chars(_compact_blank_lines("\n\n".join(parts)), 1200) if parts else MISSING_NARRATIVE


def _initial_clinical_notes(patient_id: str, event_id: str, limit: int = 2) -> list[dict[str, Any]]:
    chunks = [
        chunk
        for chunk in build_clinical_notes_index()
        if chunk.get("metadata", {}).get("patient_id") == patient_id
        and chunk.get("metadata", {}).get("event_id") == event_id
    ]
    chunks.sort(key=_chunk_temporal_key)
    return [
        {
            "text": chunk.get("text", ""),
            "metadata": chunk.get("metadata", {}),
            "score": 1,
        }
        for chunk in chunks[:limit]
    ]


def _final_clinical_notes(patient_id: str, event_id: str, limit: int = 2) -> list[dict[str, Any]]:
    chunks = [
        chunk
        for chunk in build_clinical_notes_index()
        if chunk.get("metadata", {}).get("patient_id") == patient_id
        and chunk.get("metadata", {}).get("event_id") == event_id
    ]
    chunks.sort(key=_chunk_temporal_key, reverse=True)
    return [
        {
            "text": chunk.get("text", ""),
            "metadata": chunk.get("metadata", {}),
            "score": 1,
        }
        for chunk in chunks[:limit]
    ]


def _representative_clinical_notes(patient_id: str, event_id: str, limit: int = 3) -> list[dict[str, Any]]:
    chunks = [
        chunk
        for chunk in build_clinical_notes_index()
        if chunk.get("metadata", {}).get("patient_id") == patient_id
        and chunk.get("metadata", {}).get("event_id") == event_id
    ]
    chunks.sort(key=_chunk_temporal_key)
    if len(chunks) <= limit:
        selected = chunks
    else:
        selected = [chunks[0], chunks[len(chunks) // 2], chunks[-1]]
    return [
        {
            "text": chunk.get("text", ""),
            "metadata": chunk.get("metadata", {}),
            "score": 1,
        }
        for chunk in selected[:limit]
    ]


def _representative_results(results: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    if len(results) <= limit:
        return results
    return [results[0], results[len(results) // 2], results[-1]]


def _chunk_temporal_key(chunk: dict[str, Any]) -> tuple[int, str]:
    metadata = chunk.get("metadata", {})
    entry_index = metadata.get("entry_index")
    if isinstance(entry_index, int):
        index = entry_index
    else:
        try:
            index = int(str(entry_index))
        except (TypeError, ValueError):
            index = 999999
    return (index, str(metadata.get("note_datetime") or ""))


def _clean_clinical_chunk_text(text: str) -> str:
    cleaned_lines = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        normalized = line.casefold()
        if not line:
            cleaned_lines.append("")
            continue
        if normalized in {"descrizione", "note"}:
            continue
        if "rivalutare entro" in normalized:
            continue
        if re.fullmatch(r"ore", normalized):
            continue
        if re.fullmatch(r"\d{2}/\d{2}/\d{4}\s+\d{1,2}:\d{2}(?::\d{2})?", line):
            continue
        cleaned_lines.append(raw_line.rstrip())
    return _compact_blank_lines("\n".join(cleaned_lines))


def _normalize_template_placeholders_from_titles(template: str, adt_status: str | None = None) -> str:
    lines = template.splitlines()
    normalized_lines = []
    current_title: str | None = None

    for line in lines:
        heading_match = re.match(r"^#{1,6}\s+(.+?)\s*$", line.strip())
        if heading_match:
            current_title = heading_match.group(1).strip()
            normalized_lines.append(line)
            continue

        placeholder_match = re.fullmatch(r"\s*\{([a-zA-Z0-9_]+)\}\s*", line)
        if placeholder_match and current_title:
            inferred = infer_narrative_placeholder_from_section_title(current_title)
            current_placeholder = placeholder_match.group(1)
            if _is_manual_required_title(current_title) and current_placeholder not in STRUCTURED_PLACEHOLDERS:
                if _is_deceased_instruction_title(current_title, adt_status):
                    normalized_lines.append("{discharge_instructions}")
                    continue
                normalized_lines.append("{manual_required}")
                continue
            if inferred and current_placeholder not in STRUCTURED_PLACEHOLDERS:
                normalized_lines.append(f"{{{inferred}}}")
                continue

        normalized_lines.append(line)

    return "\n".join(normalized_lines)


def _content(record: dict[str, Any]) -> dict[str, Any]:
    content = record.get("content")
    return content if isinstance(content, dict) else record


def _patient(record: dict[str, Any]) -> dict[str, Any]:
    patient = _content(record).get("patient", {})
    return patient if isinstance(patient, dict) else {}


def _event(record: dict[str, Any]) -> dict[str, Any]:
    event = _content(record).get("event", {})
    return event if isinstance(event, dict) else {}


def _fallback(value: Any) -> str:
    text = _text(value)
    return text if text else MISSING_VALUE


def _narrative_fallback(value: Any) -> str:
    text = _text(value)
    return text if text else MISSING_NARRATIVE


def _join_list(value: Any) -> str:
    if not isinstance(value, list):
        return ""
    return ", ".join(str(item).strip() for item in value if str(item).strip())


def _surgeries_summary(surgeries: Any) -> str:
    if not isinstance(surgeries, dict):
        return ""
    items = surgeries.get("items")
    if not isinstance(items, list) or not items:
        return ""

    summaries = []
    for item in items:
        if not isinstance(item, dict):
            continue
        date = _text(item.get("date")) or MISSING_VALUE
        code = _text(item.get("code")) or MISSING_VALUE
        description = _text(item.get("description")) or MISSING_VALUE
        summaries.append(f"{date} - {code} - {description}")
    return "; ".join(summaries)


def _compact_blank_lines(text: str) -> str:
    lines = [line.rstrip() for line in text.splitlines()]
    compacted = []
    previous_blank = False
    for line in lines:
        is_blank = not line.strip()
        if is_blank and previous_blank:
            continue
        compacted.append(line)
        previous_blank = is_blank
    return "\n".join(compacted).strip()


def _limit_chars(text: str, limit: int) -> str:
    clean = _compact_blank_lines(text)
    if len(clean) <= limit:
        return clean
    truncated = clean[:limit].rsplit(" ", 1)[0].strip()
    return truncated.rstrip(".,;") + "."


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def _is_manual_required_title(section_title: str) -> bool:
    normalized = section_title.casefold().replace("_", " ")
    normalized = re.sub(r"\s+", " ", normalized)
    return any(term in normalized for term in MANUAL_REQUIRED_TITLE_TERMS)


def _is_deceased_instruction_title(section_title: str, adt_status: str | None) -> bool:
    if str(adt_status or "").casefold() != "deceduto":
        return False
    normalized = section_title.casefold().replace("_", " ")
    normalized = re.sub(r"\s+", " ", normalized)
    return any(term in normalized for term in ["follow-up", "follow up", "controlli", "terapia domiciliare", "indicazioni"])
