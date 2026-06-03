"""Deterministic query mapping for field-aware discharge RAG targets."""

from __future__ import annotations

import re
from typing import Any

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
    "risk_factors.diabetes": (
        "diabete mellito diabetico anamnesi fattori rischio",
        ("diabete", "diabetico"),
        ("risk_factors",),
    ),
    "risk_factors.hypertension": (
        "ipertensione arteriosa iperteso anamnesi fattori rischio",
        ("ipertensione", "iperteso"),
        ("risk_factors",),
    ),
    "risk_factors.smoking": (
        "fumo tabagismo fumatore anamnesi fattori rischio",
        ("fumo", "tabagismo", "fumatore"),
        ("risk_factors",),
    ),
    "risk_factors.copd": (
        "bpco broncopneumopatia cronica ostruttiva anamnesi",
        ("bpco", "broncopneumopatia"),
        ("risk_factors",),
    ),
    "risk_factors.dyslipidemia": (
        "dislipidemia ipercolesterolemia anamnesi fattori rischio",
        ("dislipidemia", "ipercolesterolemia"),
        ("risk_factors",),
    ),
    "risk_factors.anemia": (
        "anemia emoglobina anamnesi esami",
        ("anemia", "emoglobina"),
        ("risk_factors", "blood_tests"),
    ),
    "risk_factors.chronic_kidney_disease": (
        "insufficienza renale cronica irc malattia renale cronica anamnesi",
        ("insufficienza renale", "irc"),
        ("risk_factors",),
    ),
    "cardiovascular_history.atrial_fibrillation": (
        "fibrillazione atriale fa persistente anamnesi cardiovascolare",
        ("fibrillazione atriale", "fa"),
        ("history",),
    ),
    "cardiovascular_history.previous_ptca": (
        "pregressa ptca angioplastica coronarica anamnesi cardiovascolare",
        ("ptca", "angioplastica"),
        ("history", "procedure"),
    ),
    "cardiovascular_history.angina_or_previous_mi": (
        "pregresso ima infarto miocardico angina anamnesi cardiovascolare",
        ("ima", "infarto", "angina"),
        ("history",),
    ),
}

SUBTARGET_QUERY_PRESETS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "clinical_reason": (
        "motivo clinico del ricovero ragione accesso quadro iniziale",
        ("ricovero", "accesso"),
        ("admission",),
    ),
    "initial_symptoms": (
        "sintomi iniziali accesso pronto soccorso esordio dispnea dolore febbre",
        ("sintomi", "accesso"),
        ("admission",),
    ),
    "acute_picture": (
        "quadro clinico acuto ingresso instabilita shock insufficienza respiratoria",
        ("quadro", "ingresso"),
        ("admission",),
    ),
    "admission_diagnosis": (
        "diagnosi ingresso diagnosi accettazione motivo ricovero",
        ("diagnosi", "ingresso"),
        ("admission", "diagnosis"),
    ),
    "ward_or_er_access": (
        "accesso pronto soccorso reparto trasferimento in reparto motivo accesso",
        ("accesso",),
        ("admission",),
    ),
    "clinical_evolution": (
        "evoluzione clinica durante ricovero andamento clinico",
        ("evoluzione", "clinica"),
        ("course",),
    ),
    "hospital_course": (
        "andamento durante degenza decorso clinico ricovero",
        ("degenza", "decorso"),
        ("course",),
    ),
    "complications": (
        "complicanze durante ricovero peggioramento eventi avversi",
        ("complicanze",),
        ("course",),
    ),
    "respiratory_support": (
        "supporto respiratorio ventilatorio NIV CPAP ossigenoterapia insufficienza respiratoria",
        ("supporto", "respiratorio"),
        ("course", "respiratory"),
    ),
    "relevant_procedures": (
        "procedure rilevanti interventi durante ricovero procedura",
        ("procedura",),
        ("course", "procedure"),
    ),
    "infections": (
        "infezione sepsi febbre antibiotico PCR durante ricovero",
        ("infezione",),
        ("course", "blood_tests"),
    ),
    "transfers": (
        "trasferimento reparto terapia intensiva dimissione trasferito",
        ("trasferimento",),
        ("course", "discharge_status"),
    ),
    "clinical_trend": (
        "peggioramento miglioramento stabilita clinica compenso durante degenza",
        ("miglioramento", "peggioramento"),
        ("course",),
    ),
    "remote_history": (
        "anamnesi patologica remota storia pregressa",
        ("anamnesi",),
        ("history",),
    ),
    "previous_admissions": (
        "precedenti ricoveri anamnesi ricoveri pregressi",
        ("precedenti", "ricoveri"),
        ("history",),
    ),
    "comorbidities": (
        "comorbidita patologie pregresse anamnesi",
        ("comorbidita",),
        ("history", "risk_factors"),
    ),
    "past_diseases": (
        "patologie pregresse storia clinica anamnesi",
        ("patologie", "pregresse"),
        ("history",),
    ),
    "prior_interventions": (
        "precedenti interventi procedure pregresse anamnesi chirurgica",
        ("precedenti", "interventi"),
        ("history", "procedure"),
    ),
    "vital_signs": (
        "parametri vitali pressione frequenza cardiaca saturazione temperatura",
        ("parametri",),
        ("course", "blood_tests"),
    ),
    "lab_tests": (
        "esami laboratorio esami ematici emocromo creatinina PCR elettroliti",
        ("esami", "laboratorio"),
        ("blood_tests",),
    ),
    "blood_markers": (
        "emoglobina Hb creatinina proBNP PCR markers laboratorio",
        ("emoglobina", "creatinina"),
        ("blood_tests",),
    ),
    "imaging_reports": (
        "referti imaging radiografia TAC RMN ecografia",
        ("referti",),
        ("exam",),
    ),
    "ecg_echo": (
        "ECG elettrocardiogramma ecocardiogramma FE ritmo",
        ("ecg", "ecocardiogramma"),
        ("ecg", "echocardiogram"),
    ),
    "diagnostic_relevance": (
        "dati clinici rilevanti diagnosi referti esami significativi",
        ("dati", "clinici"),
        ("exam", "diagnosis"),
    ),
    "discharge_condition": (
        "condizioni alla dimissione stato clinico finale",
        ("dimissione", "condizioni"),
        ("discharge_status",),
    ),
    "hospital_outcome": (
        "esito del ricovero esito evento dimissione",
        ("esito", "ricovero"),
        ("discharge_status",),
    ),
    "transfer": (
        "trasferimento dimissione trasferito reparto struttura",
        ("trasferimento",),
        ("discharge_status",),
    ),
    "death": (
        "decesso exitus evento concluso con decesso",
        ("decesso", "exitus"),
        ("discharge_status",),
    ),
    "stabilization_or_worsening": (
        "stabilizzazione peggioramento clinico finale dimissione",
        ("stabilizzazione", "peggioramento"),
        ("discharge_status", "course"),
    ),
    "explicit_prognosis": (
        "prognosi esplicita prognosi clinica esito",
        ("prognosi",),
        ("discharge_status",),
    ),
}

FIELD_CATEGORY_HINTS = {
    "ecg": ("ecg",),
    "echocardiogram": ("echocardiogram",),
    "hemoglobin": ("blood_tests",),
    "creatinine": ("blood_tests",),
    "probnp": ("blood_tests",),
    "therapy": ("therapy",),
    "diabete": ("risk_factors",),
    "ipertensione": ("risk_factors",),
    "fumo": ("risk_factors",),
    "bpco": ("risk_factors",),
    "dislipidemia": ("risk_factors",),
    "anemia": ("risk_factors", "blood_tests"),
    "fibrillazione": ("history",),
    "ptca": ("history", "procedure"),
    "ima": ("history",),
}


def query_for_target(target: TemplateTarget, structured_values: dict[str, Any] | None = None) -> FieldRagQuery:
    preset = (
        QUERY_PRESETS.get(target.target_id)
        or SUBTARGET_QUERY_PRESETS.get(target.field_key or "")
        or QUERY_PRESETS.get(target.section_key)
    )
    if preset is not None:
        query, required_terms, category_hints = preset
        query = _with_structured_expansion(query, target, structured_values)
        return FieldRagQuery(target.target_id, query, required_terms, category_hints)

    label_text = " ".join(
        part
        for part in [target.section_title, target.section_key, target.field_label or "", target.field_key or ""]
        if part
    )
    query = _with_structured_expansion(_normalize_query(label_text), target, structured_values)
    category_hints = _category_hints_for_text(label_text)
    required_terms = tuple(token for token in _tokens(label_text) if len(token) > 3)[:4]
    return FieldRagQuery(target.target_id, query, required_terms, category_hints)


def queries_for_targets(
    targets: list[TemplateTarget],
    structured_values: dict[str, Any] | None = None,
) -> dict[str, FieldRagQuery]:
    return {target.target_id: query_for_target(target, structured_values=structured_values) for target in targets}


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


def _with_structured_expansion(
    query: str,
    target: TemplateTarget,
    structured_values: dict[str, Any] | None,
) -> str:
    terms = _structured_diagnosis_terms(structured_values)
    if not terms:
        return query
    target_text = " ".join([target.section_key, target.section_title, target.field_key or "", target.field_label or ""])
    normalized = target_text.casefold()
    if _is_admission_or_course_or_relevant_data(normalized):
        return _append_unique_terms(query, terms)
    if any(term in normalized for term in ["anamnesi", "storia", "history", "comorbid"]):
        history_terms = [term for term in terms if term not in {"dispnea", "supporto ventilatorio", "niv", "cpap"}]
        return _append_unique_terms(query, history_terms)
    return query


def _structured_diagnosis_terms(structured_values: dict[str, Any] | None) -> list[str]:
    if not structured_values:
        return []
    diagnosis_text = " ".join(
        str(structured_values.get(key, ""))
        for key in ["primary_diagnosis", "secondary_diagnoses", "drg_description"]
    ).casefold()
    mapping = (
        (("insufficienza respiratoria", "respiratoria"), ("insufficienza respiratoria", "dispnea", "supporto ventilatorio", "NIV", "CPAP")),
        (("anemia",), ("anemia", "emoglobina", "Hb")),
        (("sepsi", "settic"), ("sepsi", "infezione", "PCR")),
        (("fibrillazione atriale",), ("fibrillazione atriale", "aritmia", "FA")),
        (("shock",), ("shock", "instabilita emodinamica")),
        (("scompenso", "insufficienza cardiaca"), ("scompenso", "dispnea", "proBNP")),
        (("infarto", "sindrome coronarica", "coronarica"), ("dolore toracico", "ECG", "coronarografia", "angioplastica")),
    )
    terms: list[str] = []
    for triggers, expansions in mapping:
        if any(trigger in diagnosis_text for trigger in triggers):
            terms.extend(expansions)
    return list(dict.fromkeys(terms))


def _is_admission_or_course_or_relevant_data(normalized: str) -> bool:
    return any(
        term in normalized
        for term in [
            "motivo",
            "ricovero",
            "accesso",
            "decorso",
            "evoluzione",
            "andamento",
            "dati clinici",
            "clinical_relevant",
            "laboratorio",
            "parametri",
            "esami",
        ]
    )


def _append_unique_terms(query: str, terms: list[str]) -> str:
    existing = query.casefold()
    additions = [term for term in terms if term and term.casefold() not in existing]
    return " ".join([query, *additions]).strip()
