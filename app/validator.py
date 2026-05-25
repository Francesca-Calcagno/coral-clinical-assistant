"""Validazione degli argomenti prima dell'esecuzione dei tool MCP."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .reference import load_reference_data


@dataclass
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)

    @property
    def message(self) -> str:
        return " ".join(self.errors)


def _as_set(values: list[Any]) -> set[str]:
    return {str(value) for value in values}


def _valid_uo_values(reference: dict[str, Any]) -> set[str]:
    return (
        _as_set(reference.get("valid_uo_codes", []))
        | _as_set(reference.get("valid_uo_descriptions", []))
        | _as_set(reference.get("valid_uo_ids", []))
    )


def _valid_legacy_department_values() -> set[str]:
    return {
        "cardiology",
        "cardiologia",
        "neurology",
        "neurologia",
        "oncology",
        "oncologia",
        "pediatrics",
        "pediatria",
        "emergency",
        "pronto soccorso",
    }


def _validate_blood_pressure(value: str, reference: dict[str, Any], errors: list[str]) -> None:
    match = re.fullmatch(r"\s*(\d{2,3})\s*/\s*(\d{2,3})\s*", value)
    if not match:
        errors.append("blood_pressure deve essere nel formato sistolica/diastolica, ad esempio 120/80.")
        return

    systolic = int(match.group(1))
    diastolic = int(match.group(2))
    ranges = reference.get("valid_ranges", {})
    sys_range = ranges.get("blood_pressure_systolic", {})
    dia_range = ranges.get("blood_pressure_diastolic", {})
    if not sys_range.get("min", 0) <= systolic <= sys_range.get("max", 999):
        errors.append(f"blood_pressure sistolica fuori range: {systolic}.")
    if not dia_range.get("min", 0) <= diastolic <= dia_range.get("max", 999):
        errors.append(f"blood_pressure diastolica fuori range: {diastolic}.")


def _validate_clinical_ranges(arguments: dict[str, Any], reference: dict[str, Any], errors: list[str]) -> None:
    ranges = reference.get("valid_ranges", {})

    for field_name in ["heart_rate", "temperature", "oxygen_saturation"]:
        if field_name not in arguments or arguments[field_name] is None:
            continue
        limits = ranges.get(field_name)
        if not limits:
            continue
        value = arguments[field_name]
        if not isinstance(value, int | float):
            errors.append(f"{field_name} deve essere numerico.")
            continue
        if not limits["min"] <= value <= limits["max"]:
            errors.append(f"{field_name} fuori range ammesso ({limits['min']}-{limits['max']}): {value}.")

    if arguments.get("blood_pressure"):
        _validate_blood_pressure(str(arguments["blood_pressure"]), reference, errors)


def validate_arguments(tool_name: str, arguments: dict[str, Any]) -> ValidationResult:
    """
    Blocca valori incoerenti prima della chiamata MCP.

    La validation lavora sui valori canonici post-normalizzazione. Quando non puo
    garantire coerenza, restituisce un errore chiaro e la pipeline non invoca MCP.
    """
    reference = load_reference_data()
    errors: list[str] = []

    valid_uos = _valid_uo_values(reference)
    valid_adt = _as_set(reference.get("valid_adt_statuses", []))
    valid_drg = _as_set(reference.get("valid_drg_codes", []))
    valid_event_types = _as_set(reference.get("valid_event_types", []))
    valid_events = _as_set(reference.get("valid_event_ids", [])) | _as_set(reference.get("valid_event_codes", []))
    valid_patients = _as_set(reference.get("valid_patient_ids", []))

    legacy_department_values = _valid_legacy_department_values()
    for key in ["uo", "department", "uoCode", "uoDescription", "uoId"]:
        if key in arguments and arguments[key] and str(arguments[key]) not in valid_uos:
            if tool_name == "get_department_occupancy" and str(arguments[key]).strip().lower() in legacy_department_values:
                continue
            errors.append(
                f"Valore unita operativa non riconosciuto per `{key}`: {arguments[key]!r}. "
                "Serve uoCode, uoId o uoDescription presente nei reference data."
            )

    status = arguments.get("status") or arguments.get("adt_status")
    if status and str(status) not in valid_adt and tool_name not in {"set_patient_status"}:
        errors.append(f"ADT status non valido: {status!r}.")

    drg_code = arguments.get("drg_code") or arguments.get("drgCode")
    if drg_code and str(drg_code) not in valid_drg:
        errors.append(f"DRG code non valido: {drg_code!r}.")

    event_type = arguments.get("eventType") or arguments.get("event_type")
    if event_type and str(event_type) not in valid_event_types:
        errors.append(f"Tipo evento non valido: {event_type!r}.")

    if tool_name in {"get_event_summary", "get_diagnosis_info", "get_drg_info"}:
        event_id = str(arguments.get("event_id", ""))
        if event_id and event_id not in valid_events:
            errors.append(f"Identificativo evento non riconosciuto: {event_id!r}.")

    if tool_name in {"get_patient", "get_patient_events", "get_patient_status"}:
        patient_id = str(arguments.get("patient_id", ""))
        allowed = valid_patients | valid_events
        if patient_id and patient_id not in allowed:
            errors.append(f"Identificativo paziente/evento non riconosciuto: {patient_id!r}.")

    if tool_name == "update_vital_signs":
        _validate_clinical_ranges(arguments, reference, errors)

    return ValidationResult(ok=not errors, errors=errors)
