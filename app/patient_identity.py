"""Identificazione deterministica dei riferimenti paziente nella domanda."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any


PATIENTS_FILE = Path(__file__).resolve().parent.parent / "data" / "patients.json"


@dataclass(frozen=True)
class PatientMatch:
    identifier: str
    name: str
    surname: str
    birth_date: str | None = None
    fiscal_code: str | None = None
    event_id: str | None = None
    event_code: str | None = None

    @property
    def full_name(self) -> str:
        return " ".join(part for part in [self.name, self.surname] if part)


@dataclass(frozen=True)
class PatientIdentityResult:
    status: str
    identifier: str | None = None
    identifier_type: str | None = None
    match: PatientMatch | None = None
    matches: list[PatientMatch] = field(default_factory=list)
    message: str | None = None

    @property
    def resolved(self) -> bool:
        return self.status == "resolved"

    @property
    def needs_clarification(self) -> bool:
        return self.status == "needs_clarification"


def normalize_text(value: str) -> str:
    """Normalizza case, punteggiatura e spazi per confronti deterministici."""
    lowered = value.casefold()
    cleaned = re.sub(r"[^\w\s-]", " ", lowered, flags=re.UNICODE)
    cleaned = re.sub(r"[_-]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _content(record: dict[str, Any]) -> dict[str, Any]:
    content = record.get("content")
    return content if isinstance(content, dict) else record


def _patient(record: dict[str, Any]) -> dict[str, Any]:
    return _content(record).get("patient", {})


def _event(record: dict[str, Any]) -> dict[str, Any]:
    return _content(record).get("event", {})


@lru_cache(maxsize=1)
def load_patient_records() -> list[dict[str, Any]]:
    with PATIENTS_FILE.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        return []
    return data


def _patient_match(record: dict[str, Any]) -> PatientMatch:
    patient = _patient(record)
    event = _event(record)
    identifier = (
        patient.get("internalId")
        or event.get("patientId")
        or patient.get("id")
        or event.get("eventId")
        or event.get("eventCode")
        or ""
    )
    return PatientMatch(
        identifier=str(identifier),
        name=str(patient.get("name", "")),
        surname=str(patient.get("surname", "")),
        birth_date=patient.get("birthDate"),
        fiscal_code=patient.get("fiscalCode"),
        event_id=event.get("eventId"),
        event_code=event.get("eventCode"),
    )


def _identifiers(record: dict[str, Any]) -> dict[str, str]:
    patient = _patient(record)
    event = _event(record)
    values = {
        "internalId": patient.get("internalId"),
        "patient_id": event.get("patientId"),
        "patient.id": patient.get("id"),
        "fiscalCode": patient.get("fiscalCode"),
        "eventId": event.get("eventId"),
        "eventCode": event.get("eventCode"),
    }
    return {key: str(value) for key, value in values.items() if value}


def _contains_identifier(question: str, identifier: str) -> bool:
    pattern = rf"(?<![\w-]){re.escape(identifier)}(?![\w-])"
    return re.search(pattern, question, flags=re.IGNORECASE) is not None


def _clarification_for_single_name(name: str) -> str:
    return (
        f"Per sicurezza non posso identificare automaticamente un paziente usando solo il nome "
        f"'{name}'. Indica anche cognome, patient_id, codice fiscale, event_id o eventCode."
    )


def _clarification_for_multiple(matches: list[PatientMatch]) -> str:
    names = ", ".join(
        f"{match.full_name} ({match.identifier}, event_id {match.event_id or 'non disponibile'}, "
        f"event_code {match.event_code or 'non disponibile'})"
        for match in matches
    )
    return (
        "Ho trovato piu pazienti compatibili con questo nome. Per evitare errori, specifica "
        "l'identificativo paziente o il codice evento. Puoi indicare patient_id/internalId, "
        "event_id, event_code o codice fiscale se disponibile. "
        f"Possibili match: {names}."
    )


def resolve_patient_reference(
    question: str,
    records: list[dict[str, Any]] | None = None,
) -> PatientIdentityResult:
    """
    Applica una policy deterministica:
    identificativi espliciti > nome+cognome univoco > chiarimento per nome solo o match multipli.
    """
    records = records if records is not None else load_patient_records()
    normalized_question = normalize_text(question)
    tokens = set(normalized_question.split())

    for record in records:
        for identifier_type, identifier in _identifiers(record).items():
            if _contains_identifier(question, identifier):
                return PatientIdentityResult(
                    status="resolved",
                    identifier=identifier,
                    identifier_type=identifier_type,
                    match=_patient_match(record),
                )

    full_name_matches: list[PatientMatch] = []
    first_name_hits: set[str] = set()

    for record in records:
        patient = _patient(record)
        name = str(patient.get("name", "")).strip()
        surname = str(patient.get("surname", "")).strip()
        normalized_name = normalize_text(name)
        normalized_full_name = normalize_text(f"{name} {surname}")

        if normalized_full_name and re.search(rf"\b{re.escape(normalized_full_name)}\b", normalized_question):
            full_name_matches.append(_patient_match(record))
            continue

        if normalized_name and normalized_name in tokens:
            first_name_hits.add(name)

    if len(full_name_matches) == 1:
        match = full_name_matches[0]
        return PatientIdentityResult(
            status="resolved",
            identifier=match.identifier,
            identifier_type="internalId",
            match=match,
        )

    if len(full_name_matches) > 1:
        return PatientIdentityResult(
            status="needs_clarification",
            matches=full_name_matches,
            message=_clarification_for_multiple(full_name_matches),
        )

    if first_name_hits:
        name = sorted(first_name_hits, key=str.casefold)[0]
        return PatientIdentityResult(
            status="needs_clarification",
            message=_clarification_for_single_name(name),
        )

    return PatientIdentityResult(status="no_reference")


def context_for_model(identity: PatientIdentityResult) -> str:
    if not identity.resolved or identity.match is None:
        return ""

    match = identity.match
    return (
        "Identificazione paziente deterministica gia verificata prima della tool execution:\n"
        f"- identificativo preferenziale: {identity.identifier}\n"
        f"- tipo identificativo: {identity.identifier_type}\n"
        f"- nome completo: {match.full_name}\n"
        f"- data di nascita: {match.birth_date or 'non disponibile'}\n"
        f"- codice fiscale: {match.fiscal_code or 'non disponibile'}\n"
        f"- eventId: {match.event_id or 'non disponibile'}\n"
        f"- eventCode: {match.event_code or 'non disponibile'}\n"
        "Usa questi identificativi per scegliere i tool; non rieseguire inferenze sul solo nome proprio."
    )


def validate_tool_patient_identity(tool_name: str, arguments: dict[str, Any]) -> str | None:
    if tool_name != "search_patients_by_name":
        return None

    name = arguments.get("name")
    if not isinstance(name, str) or not name.strip():
        return None

    result = resolve_patient_reference(name)
    if result.needs_clarification:
        return result.message
    return None
