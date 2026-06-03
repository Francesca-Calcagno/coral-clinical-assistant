"""Section-aware and field-aware chunking for clinical notes."""

from __future__ import annotations

import re
from typing import Any

from .discharge_field_rag_schema import ClinicalEvidenceChunk


CATEGORY_PATTERNS: list[tuple[str, str | None, tuple[str, ...]]] = [
    ("ecg", "performed_exams.ecg", ("ecg", "elettrocardiogramma")),
    ("echocardiogram", "performed_exams.echocardiogram", ("ecocardiogramma", "ecocardio", "ecoscopia")),
    ("blood_tests", None, ("esami ematici", "ematochimici", "emocromo", "creatinina", "clearance", "probnp", "pro bnp", "hb", "emoglobina")),
    ("risk_factors", None, ("diabete", "ipertensione", "fumo", "tabagismo", "bpco", "dislipidemia", "anemia", "insufficienza renale", "fibrillazione atriale")),
    ("therapy", "recommended_therapy", ("terapia:", "terapia domiciliare", "terapia alla dimissione", "farmaco", "farmaci", "prescrive", "prescrizione")),
    ("diagnosis", "diagnosis_and_interventions", ("diagnosi", "problemi attivi")),
    ("admission", "reason_for_admission", ("motivo del ricovero", "accesso", "ingresso", "giunge", "sintomi")),
    ("course", "clinical_course", ("decorso clinico", "durante", "degenza", "evoluzione", "stabilizzazione")),
    ("procedure", "diagnosis_and_interventions", ("procedura", "intervento", "consulenza", "ptca", "coronarografia")),
    ("discharge_status", "prognosis", ("prognosi", "dimissione", "trasferimento", "exitus", "deceduto")),
]

FIELD_TARGET_PATTERNS: list[tuple[str, str, tuple[str, ...]]] = [
    ("blood_tests.creatinine_clearance_discharge", "blood_tests", ("clearance",)),
    ("blood_tests.creatinine_discharge", "blood_tests", ("creatinina",)),
    ("blood_tests.hemoglobin", "blood_tests", ("hb", "emoglobina")),
    ("blood_tests.pro_bnp_admission", "blood_tests", ("probnp ingresso", "pro bnp ingresso")),
    ("blood_tests.pro_bnp_discharge", "blood_tests", ("probnp in dimissione", "probnp dimissione", "pro bnp dimissione")),
    ("clinical_status.nyha_class", "clinical_status", ("classe nyha", "nyha")),
    ("clinical_status.heart_rate", "clinical_status", ("frequenza cardiaca",)),
    ("clinical_status.blood_pressure", "clinical_status", ("p.a.", "pressione arteriosa")),
    ("clinical_status.ejection_fraction_discharge", "clinical_status", ("fe alla dimissione", "fe ", "frazione di eiezione")),
    ("risk_factors.diabetes", "risk_factors", ("diabete", "diabetico")),
    ("risk_factors.hypertension", "risk_factors", ("ipertensione", "iperteso", "ipertesa")),
    ("risk_factors.smoking", "risk_factors", ("fumo", "tabagismo", "fumatore", "fumatrice")),
    ("risk_factors.copd", "risk_factors", ("bpco", "broncopneumopatia")),
    ("risk_factors.dyslipidemia", "risk_factors", ("dislipidemia", "ipercolesterolemia")),
    ("risk_factors.anemia", "risk_factors", ("anemia", "anemico", "anemica")),
    ("risk_factors.chronic_kidney_disease", "risk_factors", ("insufficienza renale cronica", "irc", "malattia renale cronica")),
    ("cardiovascular_history.atrial_fibrillation", "history", ("fibrillazione atriale", "fa persistente", "fa parossistica")),
    ("cardiovascular_history.previous_ptca", "history", ("pregressa ptca", "ptca pregressa", "angioplastica pregressa")),
    ("cardiovascular_history.angina_or_previous_mi", "history", ("pregresso ima", "ima pregresso", "angina")),
]

IGNORED_LINES = {"descrizione", "note"}
IGNORED_LINE_PATTERNS = (
    re.compile(r"^rivalutare\s+entro\b", flags=re.IGNORECASE),
    re.compile(r"^\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}(?::\d{2})?$"),
)


def chunk_clinical_note_entry_semantically(
    entry: dict[str, Any],
    entry_index: int = 0,
    max_chars: int = 600,
) -> list[ClinicalEvidenceChunk]:
    text = str(entry.get("text", "")).strip()
    if not text:
        return []

    metadata = dict(entry.get("metadata", {}))
    metadata["entry_index"] = entry_index
    chunks: list[ClinicalEvidenceChunk] = []
    current_lines: list[str] = []
    current_category = "general"
    current_target: str | None = None
    semantic_index = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or _is_ignored_line(line):
            continue

        raw_category, raw_target = classify_clinical_text(line, "__unknown__")
        if raw_category == "__unknown__" and _looks_like_field_heading(line):
            detected_category, detected_target = "general", None
        elif raw_category == "__unknown__":
            detected_category, detected_target = current_category, None
        else:
            detected_category, detected_target = raw_category, raw_target
        next_target = detected_target if detected_target is not None else (
            current_target if detected_category == current_category else None
        )
        starts_new = _starts_new_semantic_unit(line, detected_category, current_category)
        would_overflow = sum(len(item) + 1 for item in current_lines) + len(line) > max_chars
        if current_lines and (starts_new or would_overflow):
            chunks.append(_make_chunk(current_lines, metadata, semantic_index, current_category, current_target))
            semantic_index += 1
            current_lines = []

        current_category = detected_category
        current_target = next_target
        current_lines.append(line)

    if current_lines:
        chunks.append(_make_chunk(current_lines, metadata, semantic_index, current_category, current_target))
    return chunks


def chunk_clinical_note_entries_semantically(entries: list[dict[str, Any]], max_chars: int = 600) -> list[ClinicalEvidenceChunk]:
    chunks: list[ClinicalEvidenceChunk] = []
    for entry_index, entry in enumerate(entries):
        chunks.extend(chunk_clinical_note_entry_semantically(entry, entry_index=entry_index, max_chars=max_chars))
    return chunks


def classify_clinical_text(text: str, default_category: str = "general") -> tuple[str, str | None]:
    normalized = _normalize(text)
    for category, target_key, terms in CATEGORY_PATTERNS[:2]:
        if any(term in normalized for term in terms):
            return category, target_key
    for target_key, category, terms in FIELD_TARGET_PATTERNS:
        if any(term in normalized for term in terms):
            return category, target_key
    for category, target_key, terms in CATEGORY_PATTERNS[2:]:
        if any(term in normalized for term in terms):
            return category, target_key
    return default_category, None


def _starts_new_semantic_unit(line: str, category: str, current_category: str) -> bool:
    if category != current_category:
        return True
    if re.match(r"^-?\s*[A-Za-zÀ-ÖØ-öø-ÿ0-9 ./'-]{2,45}\s*:", line):
        return True
    return False


def _looks_like_field_heading(line: str) -> bool:
    return bool(re.match(r"^-?\s*[A-Za-zÀ-ÖØ-öø-ÿ0-9 ./'-]{2,45}\s*:", line))


def _make_chunk(
    lines: list[str],
    metadata: dict[str, Any],
    semantic_index: int,
    clinical_category: str,
    target_key: str | None,
) -> ClinicalEvidenceChunk:
    chunk_metadata = dict(metadata)
    chunk_metadata["semantic_chunk_index"] = semantic_index
    chunk_metadata["clinical_category"] = clinical_category
    if target_key:
        chunk_metadata["target_key"] = target_key
    return ClinicalEvidenceChunk(
        text="\n".join(lines).strip(),
        metadata=chunk_metadata,
        clinical_category=clinical_category,
        target_key=target_key,
    )


def _is_date_only_line(line: str) -> bool:
    return bool(re.fullmatch(r"Data\s+\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}", line, flags=re.IGNORECASE))


def _is_ignored_line(line: str) -> bool:
    if line.casefold() in IGNORED_LINES or _is_date_only_line(line):
        return True
    return any(pattern.search(line) for pattern in IGNORED_LINE_PATTERNS)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold()).strip()
