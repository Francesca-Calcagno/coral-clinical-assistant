"""Deterministic query mapping for field-aware discharge RAG targets."""

from __future__ import annotations

import re

from .discharge_field_rag_schema import FieldRagQuery, TemplateTarget


QUERY_PRESETS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "reason_for_admission": (
        "motivo del ricovero accesso ingresso sintomi iniziali pronto soccorso",
        ("ricovero", "accesso", "ingresso", "sintomi"),
        ("admission",),
    ),
    "clinical_course": (
        "decorso clinico evoluzione ricovero complicanze stabilizzazione terapia durante degenza",
        ("decorso", "degenza", "evoluzione"),
        ("course",),
    ),
    "clinical_relevant_data": (
        "dati clinici laboratorio rilevanti diagnosi esami parametri consulenze",
        ("dati", "clinici", "laboratorio", "esami"),
        ("course", "blood_tests", "exam"),
    ),
    "diagnosis_and_interventions": (
        "diagnosi interventi procedure codificate consulenze procedura intervento",
        ("diagnosi", "procedura", "intervento"),
        ("diagnosis", "procedure"),
    ),
    "prognosis": (
        "prognosi dimissione esito stato finale trasferimento miglioramento",
        ("prognosi", "dimissione", "esito"),
        ("discharge_status",),
    ),
    "recommended_therapy": (
        "terapia consigliata terapia domiciliare farmaci prescrizione dose dimissione",
        ("terapia", "farmaci", "prescrizione"),
        ("therapy",),
    ),
    "performed_exams.ecg": (
        "ecg elettrocardiogramma ritmo qrs st sopraslivellamento ventricologramma",
        ("ecg", "elettrocardiogramma"),
        ("ecg",),
    ),
    "performed_exams.echocardiogram": (
        "ecocardiogramma ecocardio FE ventricolo sinistro valvole PAPs pericardico",
        ("ecocardiogramma", "ecocardio"),
        ("echocardiogram",),
    ),
    "blood_tests.creatinine_clearance_discharge": (
        "clearance creatinina dimissione filtrato egfr funzionalita renale",
        ("clearance", "creatinina"),
        ("blood_tests",),
    ),
    "blood_tests.creatinine_discharge": (
        "creatinina dimissione funzionalita renale esami ematici",
        ("creatinina",),
        ("blood_tests",),
    ),
    "blood_tests.hemoglobin": (
        "hb emoglobina emocromo esami ematici",
        ("hb", "emoglobina"),
        ("blood_tests",),
    ),
    "blood_tests.pro_bnp_admission": (
        "probnp ingresso pro bnp bnp esami ematici scompenso",
        ("probnp", "bnp"),
        ("blood_tests",),
    ),
    "blood_tests.pro_bnp_discharge": (
        "probnp dimissione pro bnp bnp esami ematici scompenso",
        ("probnp", "bnp"),
        ("blood_tests",),
    ),
}

FIELD_CATEGORY_HINTS = {
    "ecg": ("ecg",),
    "echocardiogram": ("echocardiogram",),
    "hemoglobin": ("blood_tests",),
    "creatinine": ("blood_tests",),
    "probnp": ("blood_tests",),
    "therapy": ("therapy",),
}


def query_for_target(target: TemplateTarget) -> FieldRagQuery:
    preset = QUERY_PRESETS.get(target.target_id) or QUERY_PRESETS.get(target.section_key)
    if preset is not None:
        query, required_terms, category_hints = preset
        return FieldRagQuery(target.target_id, query, required_terms, category_hints)

    label_text = " ".join(
        part
        for part in [target.section_title, target.section_key, target.field_label or "", target.field_key or ""]
        if part
    )
    query = _normalize_query(label_text)
    category_hints = _category_hints_for_text(label_text)
    required_terms = tuple(token for token in _tokens(label_text) if len(token) > 3)[:4]
    return FieldRagQuery(target.target_id, query, required_terms, category_hints)


def queries_for_targets(targets: list[TemplateTarget]) -> dict[str, FieldRagQuery]:
    return {target.target_id: query_for_target(target) for target in targets}


def _category_hints_for_text(text: str) -> tuple[str, ...]:
    normalized = text.casefold()
    hints: list[str] = []
    for term, categories in FIELD_CATEGORY_HINTS.items():
        if term in normalized:
            hints.extend(categories)
    if "terapia" in normalized:
        hints.append("therapy")
    if "diagnosi" in normalized:
        hints.append("diagnosis")
    if "decorso" in normalized:
        hints.append("course")
    return tuple(dict.fromkeys(hints))


def _normalize_query(text: str) -> str:
    return " ".join(_tokens(text))


def _tokens(text: str) -> list[str]:
    return [token for token in re.findall(r"\w+", text.casefold()) if len(token) > 1]
