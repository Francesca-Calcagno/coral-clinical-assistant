"""Estrazione controllata di template dimissione strutturati revisionabili."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


FIELD_LABELS = {
    "diabete mellito",
    "tipo",
    "trattamento",
    "ipertensione arteriosa",
    "anemia",
    "dislipidemia",
    "fumo",
    "familiarita per patologie cardiovascolari",
    "familiarità per patologie cardiovascolari",
    "insufficienza renale cronica",
    "bpco",
    "distiroidismo",
    "altri fattori di rischio",
    "peso corporeo",
    "fibrillazione atriale",
    "arteriopatia periferica sintomatica/asintomatica",
    "precedenti ricoveri per scompenso cardiaco negli ultimi 6 mesi",
    "storia di angina o pregresso ima",
    "pregressa ptca",
    "classe nyha",
    "frequenza cardiaca",
    "p.a.",
    "pa",
    "fe alla dimissione",
    "killip massima",
    "uso di diuretici",
    "ecg",
    "ecocardiogramma",
    "clearance in dimissione",
    "creatinina in dimissione",
    "hb",
    "probnp ingresso",
    "probnp in dimissione",
}

SECTION_DEFINITIONS = [
    (
        ("diagnosi di dimissione ed eventuali condizioni patologiche associate", "diagnosi ed interventi"),
        "diagnosis_and_interventions",
        "mixed",
        "structured_plus_optional_rag",
    ),
    (
        ("dati principali (clinici e di laboratorio) su cui si basa la diagnosi o comunque giudicati rilevanti",),
        "clinical_relevant_data",
        "narrative",
        "rag",
    ),
    (("motivo del ricovero",), "reason_for_admission", "narrative", "structured_plus_rag"),
    (("sintesi del decorso in ospedale", "decorso clinico"), "clinical_course", "narrative", "rag"),
    (
        ("consigli igienico-dietetici; precauzioni; eventuali farmaci da evitare",),
        "dietary_advice",
        "prescriptive",
        "structured_or_manual",
    ),
    (("terapia consigliata",), "recommended_therapy", "prescriptive", "structured_or_manual"),
    (("indici di tempi di monitoraggio",), "monitoring_indications", "narrative", "manual_required"),
    (
        ("controlli previsti in ospedale (amb. o day-h, o ricovero) date e luogo di presentazione",),
        "planned_controls",
        "prescriptive",
        "structured_or_manual",
    ),
    (("eventuali segnalazioni al medico curante",), "gp_notes", "prescriptive", "structured_or_manual"),
    (("prognosi",), "prognosis", "narrative", "rag"),
    (("fattori di rischio",), "risk_factors", "structured_fields", "structured_or_manual"),
    (
        ("anamnesi patologica cardiovascolare",),
        "cardiovascular_history",
        "narrative",
        "specific_rag_or_manual",
    ),
    (("comorbidita", "comorbidità"), "comorbidities", "structured_or_manual", "structured_or_manual"),
    (
        ("storia di intolleranze farmacologiche e di allergie",),
        "drug_intolerances_allergies",
        "structured_or_manual",
        "structured_or_manual",
    ),
    (("stato clinico",), "clinical_status", "structured_fields", "structured_or_rag"),
    (("esami eseguiti",), "performed_exams", "structured_fields_or_rag", "diagnostic_rag_or_manual"),
    (("esami ematici",), "blood_tests", "structured_fields", "structured_or_manual"),
    (("follow-up consigliato presso ambulatorio ospedaliero",), "follow_up", "prescriptive", "structured_or_manual"),
]

FIELD_KEYS = {
    "diabete mellito": "diabetes",
    "tipo": "diabetes_type",
    "trattamento": "diabetes_treatment",
    "ipertensione arteriosa": "hypertension",
    "anemia": "anemia",
    "dislipidemia": "dyslipidemia",
    "fumo": "smoking",
    "familiarita per patologie cardiovascolari": "family_history_cvd",
    "familiarità per patologie cardiovascolari": "family_history_cvd",
    "insufficienza renale cronica": "chronic_kidney_disease",
    "bpco": "copd",
    "distiroidismo": "thyroid_disease",
    "altri fattori di rischio": "other_risk_factors",
    "peso corporeo": "body_weight",
    "fibrillazione atriale": "atrial_fibrillation",
    "arteriopatia periferica sintomatica/asintomatica": "peripheral_artery_disease",
    "precedenti ricoveri per scompenso cardiaco negli ultimi 6 mesi": "recent_hf_admissions",
    "storia di angina o pregresso ima": "angina_or_previous_mi",
    "pregressa ptca": "previous_ptca",
    "classe nyha": "nyha_class",
    "frequenza cardiaca": "heart_rate",
    "p.a.": "blood_pressure",
    "pa": "blood_pressure",
    "fe alla dimissione": "ejection_fraction_discharge",
    "killip massima": "max_killip",
    "uso di diuretici": "diuretics_use",
    "ecg": "ecg",
    "ecocardiogramma": "echocardiogram",
    "clearance in dimissione": "creatinine_clearance_discharge",
    "creatinina in dimissione": "creatinine_discharge",
    "hb": "hemoglobin",
    "probnp ingresso": "pro_bnp_admission",
    "probnp in dimissione": "pro_bnp_discharge",
}

FIELD_SECTION_KEYS = {"risk_factors", "clinical_status", "performed_exams", "blood_tests"}
INLINE_THERAPY_MARKERS = {
    "aggiunge",
    "prosegue terapia domiciliare con",
    "si consiglia",
}


def extract_structured_template_from_text(
    text: str,
    department_key: str,
    title: str = "Lettera di dimissione",
) -> dict[str, Any]:
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        clean = line.lstrip("-").strip()
        if not clean:
            continue

        section_definition = _section_definition(clean)
        if section_definition is not None:
            aliases, key, section_type, source_policy = section_definition
            current = _new_section(key, clean.rstrip(":"), section_type, source_policy)
            sections.append(current)
            continue

        if _is_inline_content(clean):
            continue

        if _looks_like_field(clean, current):
            if current is None:
                current = _new_section("section", "Sezione")
                sections.append(current)
            current.setdefault("fields", []).append({"key": _field_key(clean), "label": _field_label(clean)})
            continue

    return {
        "department_key": department_key,
        "title": title,
        "sections": sections,
    }


def save_structured_template(template: dict[str, Any], output_path: str | Path) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _new_section(
    key: str,
    title: str,
    section_type: str = "narrative",
    source_policy: str = "rag_or_manual",
) -> dict[str, Any]:
    return {
        "key": key,
        "title": title,
        "section_type": section_type,
        "source_policy": source_policy,
        "fields": [],
    }


def _looks_like_field(label: str, current: dict[str, Any] | None) -> bool:
    if not current or current.get("key") not in FIELD_SECTION_KEYS:
        return False
    normalized = _normalize(_field_name(label))
    if normalized in FIELD_KEYS:
        return True
    return False


def _section_definition(line: str) -> tuple[tuple[str, ...], str, str, str] | None:
    normalized = _normalize(line.rstrip(":"))
    for aliases, key, section_type, source_policy in SECTION_DEFINITIONS:
        if any(normalized == alias or normalized.startswith(f"{alias}*") for alias in aliases):
            return aliases, key, section_type, source_policy
    return None


def _is_inline_content(line: str) -> bool:
    normalized = _normalize(line.rstrip(":"))
    if normalized in INLINE_THERAPY_MARKERS:
        return True
    return _looks_like_drug_or_dosage(line)


def _looks_like_drug_or_dosage(line: str) -> bool:
    normalized = _normalize(line)
    if re.search(r"\b\d+(?:[,.]\d+)?\s*(?:mg|mcg|g|ml|ui|cp|cpr|cps|compress)", normalized):
        return True
    if re.search(r"\b(?:ore|h)\s*\d{1,2}(?:[.:]\d{2})?\b", normalized):
        return True
    if line.lstrip().startswith("-") and re.search(r"\d", line):
        return True
    return False


def _field_key(label: str) -> str:
    return FIELD_KEYS.get(_normalize(_field_name(label)), _slug(_field_name(label)))


def _field_label(label: str) -> str:
    return _field_name(label)


def _field_name(label: str) -> str:
    label = label.lstrip("-").strip()
    if ":" in label:
        label = label.split(":", 1)[0]
    return label.rstrip(":").strip()


def _slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    return normalized or "field"


def _normalize(value: str) -> str:
    value = value.lstrip("-").strip().rstrip(":")
    value = re.sub(r"\s+", " ", value.casefold().replace("_", " ")).strip()
    value = value.replace("'", "")
    return value
