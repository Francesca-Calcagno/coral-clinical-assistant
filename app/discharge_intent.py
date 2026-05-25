"""Riconoscimento conservativo delle richieste di bozza dimissione."""

from __future__ import annotations

import re
from typing import Any


def is_discharge_draft_request(question: str) -> bool:
    text = _normalize(question)
    if not text:
        return False

    explicit_document_intent = [
        "lettera di dimissione",
        "lettera dimissione",
        "relazione di dimissione",
        "relazione dimissione",
        "bozza di dimissione",
        "bozza dimissione",
        "bozza della lettera di dimissione",
        "bozza lettera di dimissione",
    ]
    if any(phrase in text for phrase in explicit_document_intent):
        return True

    if "dimissione del paziente" in text or "dimissione per il paziente" in text:
        return True

    return bool(
        re.search(r"\b(genera|crea|prepara|fammi|redigi|compila)\b.{0,60}\bdimissione\b", text)
    )


def extract_discharge_identifiers(question: str) -> dict[str, str]:
    identifiers: dict[str, str] = {}

    event_code = re.search(r"\b(GSO_\d{6,})\b", question, flags=re.IGNORECASE)
    if event_code:
        identifiers["event_code"] = event_code.group(1).upper()

    event_id = re.search(r"\b(EVT-\d{4}-\d{4,})\b", question, flags=re.IGNORECASE)
    if event_id:
        identifiers["event_id"] = event_id.group(1).upper()

    patient_id = re.search(r"\b(P(?:AT)?[_-]RAG[_-][A-Z0-9_-]+)\b", question, flags=re.IGNORECASE)
    if patient_id:
        identifiers["patient_id"] = patient_id.group(1).upper()

    return identifiers


def extract_patient_name_candidate(question: str) -> str | None:
    if extract_discharge_identifiers(question):
        return None

    text = re.sub(r"\s+", " ", str(question or "")).strip()
    patterns = [
        r"(?:lettera|relazione|bozza)\s+di\s+dimissione\s+(?:di|del|della|per)\s+(.+)$",
        r"(?:genera|crea|prepara|fammi|redigi|compila)\s+(?:una\s+)?(?:bozza\s+di\s+)?dimissione\s+(?:di|del|della|per)\s+(.+)$",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if not match:
            continue
        candidate = _clean_name_candidate(match.group(1))
        if candidate and len(candidate.split()) >= 2:
            return candidate
    return None


def _clean_name_candidate(value: str) -> str:
    candidate = re.split(r"\b(?:con|in|del reparto|evento|eventcode|eventid|patientid)\b", value, maxsplit=1, flags=re.IGNORECASE)[0]
    candidate = re.sub(r"[?.!,;:]+$", "", candidate.strip())
    candidate = re.sub(r"\s+", " ", candidate)
    return candidate


def _normalize(value: Any) -> str:
    text = str(value or "").casefold()
    text = re.sub(r"\s+", " ", text).strip()
    return text
