"""
SISCA mock MCP server.

Espone un dataset ospedaliero finto ma piu realistico: ogni record contiene
un paziente anagrafico (`content.patient`) e un evento ospedaliero (`content.event`).
Trasporto: stdio. Pensato per essere consumato da un backend client MCP in sviluppo.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP


DATA_DIR = Path(__file__).parent / "data"
PATIENTS_FILE = DATA_DIR / "patients.json"
DEPARTMENTS_FILE = DATA_DIR / "departments.json"
REFERENCE_DATA_FILE = DATA_DIR / "reference_data.json"

VALID_STATUSES = {"stable", "critical", "observation", "recovering", "discharged"}

mcp = FastMCP("sisca-hospital")


# ---------------------------------------------------------------------------
# Funzioni di utilita
# ---------------------------------------------------------------------------

def _load(path: Path) -> Any:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _save(path: Path, data: Any) -> None:
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _content(record: dict) -> dict:
    return record.get("content", {})


def _event(record: dict) -> dict:
    return _content(record).get("event", {})


def _patient(record: dict) -> dict:
    return _content(record).get("patient", {})


def _full_name(patient: dict) -> str:
    return " ".join(part for part in [patient.get("name"), patient.get("surname")] if part)


def _diagnosis_primary(event: dict) -> str | None:
    diagnosis = event.get("diagnosis")
    if isinstance(diagnosis, dict):
        return diagnosis.get("primary") or diagnosis.get("description")
    if isinstance(diagnosis, str):
        return diagnosis
    return None


def _record_identifiers(record: dict) -> set[str]:
    event = _event(record)
    patient = _patient(record)
    return {
        str(value)
        for value in [
            patient.get("internalId"),
            event.get("patientId"),
            patient.get("id"),
            event.get("eventId"),
            event.get("eventCode"),
        ]
        if value
    }


def _find_patient(records: list[dict], patient_id: str) -> dict:
    """Trova un record usando ID paziente legacy o nuovi ID paziente/evento."""
    for record in records:
        if patient_id in _record_identifiers(record):
            return record
    raise ValueError(f"Patient or event '{patient_id}' not found")


def _find_event(records: list[dict], event_id: str) -> dict:
    for record in records:
        event = _event(record)
        if event_id in {event.get("eventId"), event.get("eventCode")}:
            return record
    raise ValueError(f"Event '{event_id}' not found")


def _compact_record(record: dict) -> dict:
    event = _event(record)
    patient = _patient(record)
    return {
        "patient_id": patient.get("internalId") or event.get("patientId") or patient.get("id"),
        "internalId": patient.get("internalId"),
        "name": patient.get("name"),
        "surname": patient.get("surname"),
        "eventId": event.get("eventId"),
        "eventCode": event.get("eventCode"),
        "uoDescription": event.get("uoDescription"),
        "uoCode": event.get("uoCode"),
        "uoId": event.get("uoId"),
        "dateStart": event.get("dateStart"),
        "dateEnd": event.get("dateEnd"),
        "diagnosis_primary": _diagnosis_primary(event),
        "allergy": patient.get("allergy"),
    }


def _clinical_event_record(record: dict) -> dict:
    event = _event(record)
    patient = _patient(record)
    return {
        "patient_id": patient.get("internalId") or event.get("patientId") or patient.get("id"),
        "name": patient.get("name"),
        "surname": patient.get("surname"),
        "dateStart": event.get("dateStart"),
        "dateEnd": event.get("dateEnd"),
        "uoDescription": event.get("uoDescription"),
        "diagnosis_primary": _diagnosis_primary(event),
        "eventReason": event.get("eventReason"),
        "eventId": event.get("eventId"),
        "eventCode": event.get("eventCode"),
    }


def _uo_matches(event: dict, uo: str) -> bool:
    query = uo.strip().lower()
    if not query:
        return False
    values = [
        event.get("uoDescription"),
        event.get("uoCode"),
        event.get("uoId"),
    ]
    return any(query in str(value).lower() for value in values if value)


def _normalize_lookup(value: Any) -> str:
    return str(value or "").strip().lower()


LEGACY_DEPARTMENT_BY_UO_CODE = {
    "0801": "cardiology",
    "3201": "neurology",
    "6401": "oncology",
    "3901": "pediatrics",
    "CARD-RG": "cardiology",
    "UTIC-RG": "cardiology",
}


def _legacy_departments_by_code() -> dict[str, dict]:
    return {_normalize_lookup(department.get("code")): department for department in _load(DEPARTMENTS_FILE)}


def _legacy_department_lookup() -> dict[str, str]:
    lookup: dict[str, str] = {}
    for department in _load(DEPARTMENTS_FILE):
        code = department.get("code")
        if not code:
            continue
        lookup[_normalize_lookup(code)] = code
        lookup[_normalize_lookup(department.get("name"))] = code
    return lookup


def _uo_to_legacy_department_lookup() -> dict[str, str]:
    legacy_lookup = _legacy_department_lookup()
    lookup: dict[str, str] = {}
    for uo in _load(REFERENCE_DATA_FILE).get("valid_uos", []):
        legacy_code = LEGACY_DEPARTMENT_BY_UO_CODE.get(uo.get("uoCode"))
        if legacy_code is None:
            description = _normalize_lookup(uo.get("uoDescription")).removeprefix("reparto ").strip()
            legacy_code = legacy_lookup.get(description)
        if legacy_code is None:
            continue
        for key in ["uoCode", "uoDescription", "uoId"]:
            value = uo.get(key)
            if value:
                lookup[_normalize_lookup(value)] = legacy_code
    return lookup


def _resolve_department(department: str) -> dict[str, Any]:
    query = _normalize_lookup(department)
    legacy_code = _legacy_department_lookup().get(query) or _uo_to_legacy_department_lookup().get(query)
    legacy_department = _legacy_departments_by_code().get(_normalize_lookup(legacy_code))

    uo_code = None
    for uo in _load(REFERENCE_DATA_FILE).get("valid_uos", []):
        values = {uo.get("uoCode"), uo.get("uoDescription"), uo.get("uoId")}
        if any(query == _normalize_lookup(value) for value in values):
            uo_code = uo.get("uoCode")
            break

    if uo_code is None:
        for value, mapped_legacy_code in _uo_to_legacy_department_lookup().items():
            if mapped_legacy_code == legacy_code:
                for uo in _load(REFERENCE_DATA_FILE).get("valid_uos", []):
                    if value == _normalize_lookup(uo.get("uoCode")):
                        uo_code = uo.get("uoCode")
                        break
                if uo_code is not None:
                    break

    return {
        "legacy_code": legacy_code,
        "legacy_department": legacy_department,
        "uo_code": uo_code,
    }


def _department_event_matches(event: dict, department: str, resolved: dict[str, Any]) -> bool:
    if _uo_matches(event, department):
        return True
    legacy_code = resolved.get("legacy_code")
    if not legacy_code:
        return False
    for value, mapped_legacy_code in _uo_to_legacy_department_lookup().items():
        if mapped_legacy_code == legacy_code and _uo_matches(event, value):
            return True
    return False


def _legacy_unavailable(tool_name: str) -> dict:
    return {
        "available": False,
        "tool": tool_name,
        "message": (
            "Tool legacy non disponibile con il dataset event+patient: "
            "il mock non contiene piu i campi vital_signs/status/clinical_notes in formato precedente."
        ),
    }


# ---------------------------------------------------------------------------
# Resources - snapshot read-only del dataset
# ---------------------------------------------------------------------------

@mcp.resource(
    "file:///patients.json",
    name="patients",
    description="Elenco completo dei record paziente+evento (JSON).",
    mime_type="application/json",
)
def patients_resource() -> str:
    return json.dumps(_load(PATIENTS_FILE), indent=2, ensure_ascii=False)


@mcp.resource(
    "file:///departments.json",
    name="departments",
    description="Elenco legacy dei reparti ospedalieri.",
    mime_type="application/json",
)
def departments_resource() -> str:
    return json.dumps(_load(DEPARTMENTS_FILE), indent=2, ensure_ascii=False)


@mcp.resource(
    "patient://{patient_id}",
    name="patient-detail",
    description="Record completo per ID paziente o evento (es. P001, PAT-001, GSO_2026000001).",
    mime_type="application/json",
)
def patient_resource(patient_id: str) -> str:
    record = _find_patient(_load(PATIENTS_FILE), patient_id)
    return json.dumps(record, indent=2, ensure_ascii=False)


@mcp.resource(
    "event://{event_id}",
    name="event-detail",
    description="Dettaglio evento per eventId o eventCode.",
    mime_type="application/json",
)
def event_resource(event_id: str) -> str:
    record = _find_event(_load(PATIENTS_FILE), event_id)
    return json.dumps(_event(record), indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Tools - actions invocabili da LLM/backend
# ---------------------------------------------------------------------------

@mcp.tool()
def list_patients() -> list[dict]:
    """Ritorna una vista compatta dei record paziente+evento."""
    return [_compact_record(record) for record in _load(PATIENTS_FILE)]


@mcp.tool()
def list_clinical_events() -> list[dict]:
    """Lista eventi clinici con campi minimi per query temporali deterministiche."""
    return [_clinical_event_record(record) for record in _load(PATIENTS_FILE)]


@mcp.tool()
def get_patient(patient_id: str) -> dict:
    """Ritorna il record completo usando patient.internalId, event.patientId o patient.id."""
    return _find_patient(_load(PATIENTS_FILE), patient_id)


@mcp.tool()
def search_patients_by_name(name: str) -> list[dict]:
    """Cerca in patient.name, patient.surname e nome completo."""
    query = name.strip().lower()
    if not query:
        return []

    matches = []
    for record in _load(PATIENTS_FILE):
        patient = _patient(record)
        searchable = " ".join([
            str(patient.get("name", "")),
            str(patient.get("surname", "")),
            _full_name(patient),
        ]).lower()
        if query in searchable:
            matches.append(_compact_record(record))
    return matches


@mcp.tool()
def get_patients_by_uo(uo: str) -> list[dict]:
    """Lista i pazienti filtrando per uoDescription, uoCode o uoId."""
    return [
        _compact_record(record)
        for record in _load(PATIENTS_FILE)
        if _uo_matches(_event(record), uo)
    ]


@mcp.tool()
def get_patients_by_department(department: str) -> list[dict]:
    """Alias legacy: filtra per unita operativa invece che per department."""
    return get_patients_by_uo(department)


@mcp.tool()
def get_event_summary(event_id: str) -> dict:
    """Riepilogo leggibile di un evento ospedaliero per eventId o eventCode."""
    record = _find_event(_load(PATIENTS_FILE), event_id)
    event = _event(record)
    patient = _patient(record)
    return {
        "eventId": event.get("eventId"),
        "eventCode": event.get("eventCode"),
        "eventType": event.get("eventType"),
        "patient": {
            "id": patient.get("id"),
            "internalId": patient.get("internalId"),
            "name": patient.get("name"),
            "surname": patient.get("surname"),
            "birthDate": patient.get("birthDate"),
            "allergy": patient.get("allergy"),
        },
        "uoDescription": event.get("uoDescription"),
        "uoCode": event.get("uoCode"),
        "uoId": event.get("uoId"),
        "dateStart": event.get("dateStart"),
        "dateEnd": event.get("dateEnd"),
        "eventReason": event.get("eventReason"),
        "diagnosis_primary": _diagnosis_primary(event),
        "drg": event.get("drg"),
        "adt": event.get("adt"),
    }


@mcp.tool()
def get_patient_events(patient_id: str) -> list[dict]:
    """Ritorna gli eventi collegati a un paziente. Nel mock attuale: uno per record."""
    events = []
    for record in _load(PATIENTS_FILE):
        event = _event(record)
        patient = _patient(record)
        patient_ids = {
            value
            for value in [patient.get("internalId"), event.get("patientId"), patient.get("id")]
            if value
        }
        if patient_id in patient_ids:
            events.append({
                "eventId": event.get("eventId"),
                "eventCode": event.get("eventCode"),
                "eventType": event.get("eventType"),
                "dateStart": event.get("dateStart"),
                "dateEnd": event.get("dateEnd"),
                "uoDescription": event.get("uoDescription"),
                "eventReason": event.get("eventReason"),
                "diagnosis_primary": _diagnosis_primary(event),
            })
    if not events:
        raise ValueError(f"No events found for patient '{patient_id}'")
    return events


@mcp.tool()
def get_diagnosis_info(event_id: str) -> dict:
    """Ritorna le informazioni di diagnosi per eventId o eventCode."""
    record = _find_event(_load(PATIENTS_FILE), event_id)
    event = _event(record)
    return {
        "eventId": event.get("eventId"),
        "eventCode": event.get("eventCode"),
        "diagnosis": event.get("diagnosis"),
    }


@mcp.tool()
def get_drg_info(event_id: str) -> dict:
    """Ritorna le informazioni DRG per eventId o eventCode."""
    record = _find_event(_load(PATIENTS_FILE), event_id)
    event = _event(record)
    return {
        "eventId": event.get("eventId"),
        "eventCode": event.get("eventCode"),
        "drg": event.get("drg"),
    }


@mcp.tool()
def get_patient_status(patient_id: str) -> dict:
    """Compatibilita legacy: restituisce stato ADT e dati evento disponibili."""
    record = _find_patient(_load(PATIENTS_FILE), patient_id)
    event = _event(record)
    patient = _patient(record)
    return {
        "patient_id": patient.get("internalId") or event.get("patientId") or patient.get("id"),
        "name": patient.get("name"),
        "surname": patient.get("surname"),
        "adt_status": event.get("adt", {}).get("status"),
        "uoDescription": event.get("uoDescription"),
        "uoCode": event.get("uoCode"),
        "uoId": event.get("uoId"),
        "room": event.get("adt", {}).get("room"),
        "bed": event.get("adt", {}).get("bed"),
        "diagnosis_primary": _diagnosis_primary(event),
        "dateStart": event.get("dateStart"),
        "dateEnd": event.get("dateEnd"),
        "vital_signs": None,
        "note": "Il nuovo mock non contiene parametri vitali strutturati.",
    }


@mcp.tool()
def update_vital_signs(
    patient_id: str,
    heart_rate: int | None = None,
    blood_pressure: str | None = None,
    temperature: float | None = None,
    oxygen_saturation: int | None = None,
) -> dict:
    """Tool legacy: non aggiorna dati se vital_signs non e presente nel record."""
    patients = _load(PATIENTS_FILE)
    record = _find_patient(patients, patient_id)
    if "vital_signs" not in record:
        return _legacy_unavailable("update_vital_signs")

    vitals = record["vital_signs"]
    if heart_rate is not None:
        vitals["heart_rate"] = heart_rate
    if blood_pressure is not None:
        vitals["blood_pressure"] = blood_pressure
    if temperature is not None:
        vitals["temperature"] = temperature
    if oxygen_saturation is not None:
        vitals["oxygen_saturation"] = oxygen_saturation
    vitals["recorded_at"] = _now_iso()
    _save(PATIENTS_FILE, patients)
    return vitals


@mcp.tool()
def set_patient_status(patient_id: str, status: str) -> dict:
    """Tool legacy: aggiorna status solo se il vecchio campo status esiste."""
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{status}'. Must be one of {sorted(VALID_STATUSES)}")
    patients = _load(PATIENTS_FILE)
    record = _find_patient(patients, patient_id)
    if "status" not in record:
        return _legacy_unavailable("set_patient_status")
    record["status"] = status
    _save(PATIENTS_FILE, patients)
    return {"patient_id": patient_id, "status": status}


@mcp.tool()
def add_clinical_note(patient_id: str, author: str, text: str) -> dict:
    """Tool legacy: aggiunge note solo se clinical_notes esiste nel record."""
    if not text.strip():
        raise ValueError("Note text cannot be empty")
    patients = _load(PATIENTS_FILE)
    record = _find_patient(patients, patient_id)
    if "clinical_notes" not in record:
        return _legacy_unavailable("add_clinical_note")
    note = {"date": _now_iso(), "author": author, "text": text}
    record.setdefault("clinical_notes", []).append(note)
    _save(PATIENTS_FILE, patients)
    return note


@mcp.tool()
def admit_patient(
    name: str,
    birth_date: str,
    gender: str,
    department: str,
    room: str,
    diagnosis: str,
    allergies: list[str] | None = None,
) -> dict:
    """Tool legacy non disponibile: il nuovo mock richiede record event+patient completi."""
    return _legacy_unavailable("admit_patient")


@mcp.tool()
def discharge_patient(patient_id: str, summary: str) -> dict:
    """Tool legacy non disponibile: dimissioni non gestite sul nuovo mock realistico."""
    return _legacy_unavailable("discharge_patient")


@mcp.tool()
def list_departments() -> list[dict]:
    """Elenco legacy dei reparti. Per i nuovi dati preferire le unita operative."""
    return _load(DEPARTMENTS_FILE)


@mcp.tool()
def get_department_occupancy(department: str) -> dict:
    """Restituisce occupazione reparto/UO e posti letto disponibili dal mock strutturato."""
    resolved = _resolve_department(department)
    active = [
        _compact_record(record)
        for record in _load(PATIENTS_FILE)
        if _department_event_matches(_event(record), department, resolved) and _event(record).get("dateEnd") is None
    ]
    legacy_department = resolved.get("legacy_department") or {}
    beds_total = legacy_department.get("beds_total")
    beds_available = legacy_department.get("beds_available")
    if beds_total is None or beds_available is None:
        occupancy_note = (
            "Dati sui posti letto non disponibili in departments.json per questo reparto; "
            "non vengono stimati dal numero di pazienti del mock clinico."
        )
    else:
        occupancy_note = (
            "Posti letto letti da departments.json; i pazienti attivi provengono dal mock clinico parziale."
        )
    return {
        "department": department,
        "department_name": legacy_department.get("name"),
        "legacy_department_code": resolved.get("legacy_code"),
        "uo_code": resolved.get("uo_code"),
        "active_patients": len(active),
        "patient_ids": [p["patient_id"] for p in active],
        "beds_total": beds_total,
        "beds_available": beds_available,
        "occupancy_note": occupancy_note,
    }


if __name__ == "__main__":
    mcp.run()
