"""Legacy renderer for historical Markdown discharge-letter templates.

The production discharge workflow renders from structured JSON templates.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .template_extractor import load_department_template


MISSING_VALUE = "dato non disponibile"
MISSING_NARRATIVE = "da completare a cura del medico"

MAIN_PLACEHOLDERS = {
    "patient_name",
    "patient_surname",
    "birth_date",
    "event_code",
    "uo_description",
    "discharge_diagnosis",
    "clinical_relevant_data",
    "admission_reason",
    "hospital_course",
    "recommendations",
    "therapy",
    "follow_up",
    "prognosis",
}


def render_department_template(department: str, patient_record: dict[str, Any]) -> str:
    """
    Compile a department discharge-letter template with current patient data.

    The renderer uses only values available in patient_record/event_record. The
    example letter that produced the template is never used as a clinical source.
    """
    try:
        template = load_department_template(department)
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"Template Markdown legacy per reparto '{department}' non trovato."
        ) from exc

    values = _placeholder_values(patient_record)

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in values:
            return values[name]
        if name.startswith("section_content_"):
            return MISSING_NARRATIVE
        return MISSING_VALUE

    return re.sub(r"\{([a-zA-Z0-9_]+)\}", replace, template)


def _placeholder_values(patient_record: dict[str, Any]) -> dict[str, str]:
    patient = _patient(patient_record)
    event = _event(patient_record)

    values = {
        "patient_name": _text(patient.get("name")),
        "patient_surname": _text(patient.get("surname")),
        "birth_date": _text(patient.get("birthDate")),
        "event_code": _first_text(event.get("eventCode"), event.get("eventId")),
        "uo_description": _text(event.get("uoDescription")),
        "discharge_diagnosis": _diagnosis_text(event),
        "clinical_relevant_data": _clinical_relevant_data(patient, event),
        "admission_reason": _text(event.get("eventReason")),
        "hospital_course": _hospital_course(event),
        "recommendations": _narrative_from_keys(patient_record, "recommendations", "recommendation", "instructions"),
        "therapy": _therapy_text(patient_record),
        "follow_up": _narrative_from_keys(patient_record, "follow_up", "followUp", "followup", "controls"),
        "prognosis": _narrative_from_keys(patient_record, "prognosis"),
    }

    return {
        name: _fallback(value, narrative=name in _narrative_placeholders())
        for name, value in values.items()
        if name in MAIN_PLACEHOLDERS
    }


def _content(record: dict[str, Any]) -> dict[str, Any]:
    content = record.get("content")
    return content if isinstance(content, dict) else record


def _patient(record: dict[str, Any]) -> dict[str, Any]:
    patient = _content(record).get("patient", {})
    return patient if isinstance(patient, dict) else {}


def _event(record: dict[str, Any]) -> dict[str, Any]:
    event = _content(record).get("event", {})
    return event if isinstance(event, dict) else {}


def _diagnosis_text(event: dict[str, Any]) -> str:
    diagnosis = event.get("diagnosis")
    if not isinstance(diagnosis, dict):
        return ""

    parts = []
    primary = _text(diagnosis.get("primary"))
    primary_code = _text(diagnosis.get("primaryCode"))
    if primary:
        parts.append(f"{primary} ({primary_code})" if primary_code else primary)

    secondary = diagnosis.get("secondary")
    if isinstance(secondary, list) and secondary:
        parts.append("Diagnosi secondarie: " + ", ".join(str(item) for item in secondary if item))

    return "\n".join(parts)


def _clinical_relevant_data(patient: dict[str, Any], event: dict[str, Any]) -> str:
    parts = []
    allergy = _text(patient.get("allergy"))
    if allergy:
        parts.append(f"Allergie: {allergy}")

    adt = event.get("adt")
    if isinstance(adt, dict):
        status = _text(adt.get("status"))
        admission_type = _text(adt.get("admissionType"))
        if status:
            parts.append(f"Stato ADT: {status}")
        if admission_type:
            parts.append(f"Tipo accesso: {admission_type}")

    drg = event.get("drg")
    if isinstance(drg, dict):
        drg_text = _join_label_values("DRG", drg.get("code"), drg.get("description"))
        if drg_text:
            parts.append(drg_text)

    return "\n".join(parts)


def _hospital_course(event: dict[str, Any]) -> str:
    parts = []
    date_start = _text(event.get("dateStart"))
    date_end = _first_text(event.get("dateEnd"), event.get("dateArchived"))
    if date_start:
        parts.append(f"Ricovero iniziato il {date_start}.")
    if date_end:
        parts.append(f"Dimissione/archiviazione registrata il {date_end}.")

    surgeries = event.get("surgeries")
    if isinstance(surgeries, dict):
        items = surgeries.get("items")
        if isinstance(items, list) and items:
            descriptions = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                description = _text(item.get("description"))
                date = _text(item.get("date"))
                if description and date:
                    descriptions.append(f"{description} ({date})")
                elif description:
                    descriptions.append(description)
            if descriptions:
                parts.append("Procedure/interventi: " + "; ".join(descriptions) + ".")

    return "\n".join(parts)


def _therapy_text(record: dict[str, Any]) -> str:
    therapy = _find_first(record, "therapy", "terapia", "dischargeTherapy", "discharge_therapy")
    if isinstance(therapy, list):
        return "\n".join(str(item) for item in therapy if item)
    return _text(therapy)


def _narrative_from_keys(record: dict[str, Any], *keys: str) -> str:
    value = _find_first(record, *keys)
    if isinstance(value, list):
        return "\n".join(str(item) for item in value if item)
    return _text(value)


def _find_first(record: dict[str, Any], *keys: str) -> Any:
    candidates = [record, _content(record), _patient(record), _event(record)]
    for container in candidates:
        for key in keys:
            if isinstance(container, dict) and container.get(key) not in (None, ""):
                return container[key]
    return None


def _join_label_values(label: str, *values: Any) -> str:
    cleaned = [str(value).strip() for value in values if str(value or "").strip()]
    return f"{label}: " + " - ".join(cleaned) if cleaned else ""


def _fallback(value: str, *, narrative: bool) -> str:
    value = _text(value)
    if value:
        return value
    return MISSING_NARRATIVE if narrative else MISSING_VALUE


def _narrative_placeholders() -> set[str]:
    return {
        "clinical_relevant_data",
        "hospital_course",
        "recommendations",
        "therapy",
        "follow_up",
        "prognosis",
    }


def _first_text(*values: Any) -> str:
    for value in values:
        text = _text(value)
        if text:
            return text
    return ""


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()
