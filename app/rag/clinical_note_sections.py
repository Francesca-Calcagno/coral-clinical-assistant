"""Retrieval sezionale patient-scoped dai diari clinici."""

from __future__ import annotations

import json
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from .clinical_notes_ingestion import build_clinical_notes_index
from .section_queries import SECTION_QUERIES


PROCEDURE_KEYWORDS = {
    "consulenza",
    "consulto",
    "procedura",
    "esegue",
    "eseguito",
    "ecg",
    "ega",
    "ecocardio",
    "ecoscopia",
    "tac",
    "rx",
    "emocoltura",
    "esami",
    "trasferimento",
    "rianimatore",
    "infettivologica",
    "ematologica",
    "cardiologica",
}

ADMISSION_KEYWORDS = {
    "arrivo",
    "giunge",
    "ingresso",
    "accesso",
    "ricovero",
    "sintomi",
    "iniziali",
    "ospedale",
    "pronto soccorso",
    "ps",
}

DISCHARGE_STATUS_KEYWORDS = {
    "dimissione",
    "trasferimento",
    "suap",
    "exitus",
    "deceduto",
    "stato finale",
    "compenso",
    "migliorate",
    "miglioramento",
    "stazionarie",
    "terminale",
}

PATIENTS_FILE = Path(__file__).resolve().parents[2] / "data" / "patients.json"

DISCHARGE_INSTRUCTION_STRONG_KEYWORDS = {
    "alla dimissione",
    "dimissione",
    "dimesso",
    "dimessa",
    "domicilio",
    "terapia domiciliare",
    "terapia alla dimissione",
    "controllo ambulatoriale",
    "follow-up",
    "follow up",
    "programma controllo",
    "si programma controllo",
    "si consiglia controllo",
    "trasferimento presso",
    "trasferita presso",
    "trasferito presso",
    "suap",
    "rsa",
    "riabilitazione",
    "prescrive",
    "raccomandazioni",
}

MIN_SECTION_SCORES = {
    "reason_for_admission": 1.0,
    "hospital_course": 1.0,
    "procedures_and_consultations": 1.0,
    "discharge_status": 1.0,
    "discharge_instructions": 3.0,
}


def retrieve_section_contexts(
    patient_id: str,
    event_id: str,
    top_k_per_section: int = 5,
) -> dict[str, list[dict[str, Any]]]:
    index = build_clinical_notes_index()
    scoped_chunks = _scoped_chunks(index, patient_id, event_id)
    timeline = _timeline(scoped_chunks)
    adt_status = _event_adt_status(patient_id, event_id)
    section_results: dict[str, list[dict[str, Any]]] = {}

    for section_name, query in SECTION_QUERIES.items():
        results = _retrieve_section(
            section_name=section_name,
            query=query,
            scoped_chunks=scoped_chunks,
            timeline=timeline,
            adt_status=adt_status,
            top_k=top_k_per_section,
        )
        _assert_scoped_results(results, patient_id, event_id)
        section_results[section_name] = results

    return section_results


def build_section_context_text(
    section_results: dict[str, list[dict[str, Any]]],
    max_chars_per_section: int = 2500,
) -> dict[str, str]:
    contexts: dict[str, str] = {}

    for section_name in SECTION_QUERIES:
        chunks = section_results.get(section_name, [])
        context = "\n\n".join(_format_chunk(chunk) for chunk in chunks)
        contexts[section_name] = context[:max_chars_per_section]

    return contexts


def get_patient_clinical_note_sections(
    patient_id: str,
    event_id: str,
    top_k_per_section: int = 5,
) -> dict[str, str]:
    section_results = retrieve_section_contexts(
        patient_id=patient_id,
        event_id=event_id,
        top_k_per_section=top_k_per_section,
    )
    return build_section_context_text(section_results)


def _retrieve_section(
    section_name: str,
    query: str,
    scoped_chunks: list[dict[str, Any]],
    timeline: dict[str, int],
    adt_status: str | None,
    top_k: int,
) -> list[dict[str, Any]]:
    if section_name == "discharge_instructions" and adt_status == "deceduto":
        return []

    scored: list[dict[str, Any]] = []
    query_tokens = _tokens(query)
    min_score = MIN_SECTION_SCORES.get(section_name, 1.0)

    for chunk in scoped_chunks:
        result = _score_chunk(section_name, chunk, query_tokens, timeline)
        if result["score"] >= min_score:
            scored.append(result)

    scored = _deduplicate(scored)
    scored.sort(key=lambda result: _sort_key(section_name, result))
    return scored[:top_k]


def _score_chunk(
    section_name: str,
    chunk: dict[str, Any],
    query_tokens: set[str],
    timeline: dict[str, int],
) -> dict[str, Any]:
    text = str(chunk.get("text", ""))
    metadata = dict(chunk.get("metadata", {}))
    chunk_tokens = _tokens(text)
    base_score = float(len(query_tokens & chunk_tokens))
    bonus = 0.0
    penalty = 0.0
    reasons: list[str] = []

    if base_score > 0:
        reasons.append(f"keyword={base_score:g}")

    position = _entry_position(metadata, timeline)
    if section_name == "reason_for_admission":
        admission_hits = _keyword_hits(text, ADMISSION_KEYWORDS)
        if base_score == 0 and admission_hits == 0:
            return _scored_result(text, metadata, 0.0, ["no_admission_terms"])
        if admission_hits:
            bonus += float(admission_hits)
            reasons.append(f"admission_bonus={admission_hits:g}")
        early_bonus = max(0.0, 3.0 * (1.0 - position))
        if early_bonus:
            bonus += early_bonus
            reasons.append(f"early_bonus={early_bonus:.2f}")
    elif section_name == "procedures_and_consultations":
        procedure_hits = _keyword_hits(text, PROCEDURE_KEYWORDS)
        if base_score == 0 and procedure_hits == 0:
            return _scored_result(text, metadata, 0.0, ["no_procedure_terms"])
        if procedure_hits:
            bonus += float(procedure_hits)
            reasons.append(f"procedure_bonus={procedure_hits:g}")
    elif section_name == "discharge_status":
        status_hits = _keyword_hits(text, DISCHARGE_STATUS_KEYWORDS)
        if base_score == 0 and status_hits == 0:
            return _scored_result(text, metadata, 0.0, ["no_discharge_status_terms"])
        late_bonus = 3.0 * position
        status_bonus = float(status_hits)
        early_penalty = 2.0 if position < 0.25 else 0.0
        bonus += late_bonus + status_bonus
        penalty += early_penalty
        if late_bonus:
            reasons.append(f"late_bonus={late_bonus:.2f}")
        if status_bonus:
            reasons.append(f"status_bonus={status_bonus:g}")
        if early_penalty:
            reasons.append(f"early_penalty=-{early_penalty:g}")
    elif section_name == "discharge_instructions":
        strong_hits = _strong_instruction_keyword_hits(text)
        if strong_hits == 0:
            return _scored_result(text, metadata, 0.0, ["no_strong_discharge_instruction_terms"])
        strong_bonus = float(strong_hits * 2)
        bonus += strong_bonus
        reasons.append(f"instruction_strong_bonus={strong_bonus:g}")

    score = max(0.0, base_score + bonus - penalty)
    return _scored_result(text, metadata, score, reasons)


def _scored_result(
    text: str,
    metadata: dict[str, Any],
    score: float,
    reasons: list[str],
) -> dict[str, Any]:
    return {
        "text": text,
        "metadata": metadata,
        "score": score,
        "score_reason": ", ".join(reasons) if reasons else "no_match",
    }


def _scoped_chunks(index: list[dict[str, Any]], patient_id: str, event_id: str) -> list[dict[str, Any]]:
    return [
        chunk
        for chunk in index
        if chunk.get("metadata", {}).get("patient_id") == patient_id
        and chunk.get("metadata", {}).get("event_id") == event_id
    ]


def _event_adt_status(patient_id: str, event_id: str) -> str | None:
    for record in _patient_records():
        content = record.get("content", {}) if isinstance(record, dict) else {}
        event = content.get("event", {}) if isinstance(content, dict) else {}
        patient = content.get("patient", {}) if isinstance(content, dict) else {}
        patient_ids = {patient.get("internalId"), event.get("patientId"), patient.get("id")}
        event_ids = {event.get("eventId"), event.get("eventCode")}
        if patient_id in patient_ids and event_id in event_ids:
            adt = event.get("adt", {})
            status = adt.get("status") if isinstance(adt, dict) else None
            return str(status).casefold() if status else None
    return None


@lru_cache(maxsize=1)
def _patient_records() -> list[dict[str, Any]]:
    try:
        with PATIENTS_FILE.open(encoding="utf-8") as f:
            data = json.load(f)
    except OSError:
        return []
    return data if isinstance(data, list) else []


def _timeline(chunks: list[dict[str, Any]]) -> dict[str, int]:
    entry_indexes = [
        int(metadata["entry_index"])
        for chunk in chunks
        if isinstance((metadata := chunk.get("metadata", {})).get("entry_index"), int)
    ]
    if not entry_indexes:
        return {"min_entry": 0, "max_entry": 0}
    return {"min_entry": min(entry_indexes), "max_entry": max(entry_indexes)}


def _entry_position(metadata: dict[str, Any], timeline: dict[str, int]) -> float:
    min_entry = timeline.get("min_entry", 0)
    max_entry = timeline.get("max_entry", 0)
    entry_index = metadata.get("entry_index")
    if isinstance(entry_index, int) and max_entry > min_entry:
        return (entry_index - min_entry) / (max_entry - min_entry)

    note_datetime = _parse_datetime(metadata.get("note_datetime"))
    if note_datetime is None:
        return 0.5
    return 0.5


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _keyword_hits(text: str, keywords: set[str]) -> int:
    normalized = text.casefold()
    hits = 0
    for keyword in keywords:
        if " " in keyword or "-" in keyword:
            hits += 1 if keyword in normalized else 0
            continue
        hits += 1 if re.search(rf"\b{re.escape(keyword)}\b", normalized) else 0
    return hits


def _strong_instruction_keyword_hits(text: str) -> int:
    return _keyword_hits(text, DISCHARGE_INSTRUCTION_STRONG_KEYWORDS)


def _deduplicate(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best_by_key: dict[tuple[Any, str], dict[str, Any]] = {}
    for result in results:
        metadata = result.get("metadata", {})
        normalized_text = _normalize_for_dedupe(str(result.get("text", "")))
        key = (metadata.get("note_datetime") or metadata.get("entry_index"), normalized_text[:240])
        existing = best_by_key.get(key)
        if existing is None or float(result.get("score", 0)) > float(existing.get("score", 0)):
            best_by_key[key] = result
    return list(best_by_key.values())


def _normalize_for_dedupe(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold()).strip()


def _sort_key(section_name: str, result: dict[str, Any]) -> tuple[float, float, str]:
    metadata = result.get("metadata", {})
    score = float(result.get("score", 0))
    entry_index = metadata.get("entry_index")
    entry_value = float(entry_index) if isinstance(entry_index, int) else 0.0
    if section_name == "reason_for_admission":
        return (-score, entry_value, str(metadata.get("note_datetime", "")))
    if section_name == "discharge_status":
        return (-score, -entry_value, str(metadata.get("note_datetime", "")))
    return (-score, entry_value, str(metadata.get("note_datetime", "")))


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"\w+", text.casefold())
        if len(token) > 2
    }


def _assert_scoped_results(results: list[dict[str, Any]], patient_id: str, event_id: str) -> None:
    for result in results:
        metadata = result.get("metadata", {})
        result_patient_id = metadata.get("patient_id")
        result_event_id = metadata.get("event_id")
        if result_patient_id != patient_id or result_event_id != event_id:
            raise AssertionError(
                "Risultato fuori scope patient/event: "
                f"atteso patient_id={patient_id}, event_id={event_id}; "
                f"ottenuto patient_id={result_patient_id}, event_id={result_event_id}"
            )


def _format_chunk(chunk: dict[str, Any]) -> str:
    metadata = chunk.get("metadata", {})
    lines = [
        f"source_file: {metadata.get('source_file', 'non disponibile')}",
        f"event_code: {metadata.get('event_code', 'non disponibile')}",
        f"score: {chunk.get('score', 0)}",
    ]
    note_datetime = metadata.get("note_datetime")
    if note_datetime:
        lines.insert(1, f"note_datetime: {note_datetime}")
    entry_index = metadata.get("entry_index")
    if entry_index is not None:
        lines.insert(2 if note_datetime else 1, f"entry_index: {entry_index}")
    score_reason = chunk.get("score_reason")
    if score_reason:
        lines.append(f"score_reason: {score_reason}")
    lines.append("text:")
    lines.append(str(chunk.get("text", "")))
    return "\n".join(lines)
