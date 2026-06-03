"""Exact numeric extraction for structured discharge template fields."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from .discharge_field_rag_schema import ClinicalEvidenceChunk, TargetEvidence


NUMERIC_FIELD_KEYS = {
    "creatinine_clearance_discharge",
    "creatinine_discharge",
    "hemoglobin",
    "pro_bnp_admission",
    "pro_bnp_discharge",
    "ejection_fraction_discharge",
    "blood_pressure",
    "heart_rate",
}


@dataclass(frozen=True)
class NumericFieldCandidate:
    field_key: str
    value: str
    text: str
    index: int


_NUMBER = r"(\d{1,6}(?:[.,]\d{1,2})?)"
_SEPARATOR = r"(?:\s*(?:=|:|-|pari a|di|risulta|era|è|e')\s*)"


def extract_numeric_field_value(field_key: str, evidence: TargetEvidence | Iterable[ClinicalEvidenceChunk] | str | None) -> str | None:
    """Return a normalized numeric value only when an explicit field-specific value is present."""
    key = _leaf_key(field_key)
    if key not in NUMERIC_FIELD_KEYS:
        return None

    text = _evidence_text(evidence)
    if not text:
        return None

    extractor = _EXTRACTORS.get(key)
    if extractor is None:
        return None
    return extractor(text)


def extract_numeric_field_candidates(
    field_key: str,
    evidence: TargetEvidence | Iterable[ClinicalEvidenceChunk] | str | None,
) -> list[NumericFieldCandidate]:
    """Return all field-specific numeric candidates found in local text snippets."""
    key = _leaf_key(field_key)
    if key not in NUMERIC_FIELD_KEYS:
        return []

    candidates: list[NumericFieldCandidate] = []
    seen: set[tuple[str, str]] = set()
    for index, snippet in enumerate(_candidate_snippets(_evidence_text(evidence))):
        value = _candidate_numeric_value(key, snippet)
        if value is None:
            continue
        marker = (value, snippet.casefold())
        if marker in seen:
            continue
        seen.add(marker)
        candidates.append(NumericFieldCandidate(field_key=key, value=value, text=snippet, index=index))
    return candidates


def is_numeric_field_key(field_key: str) -> bool:
    return _leaf_key(field_key) in NUMERIC_FIELD_KEYS


def _extract_creatinine(text: str) -> str | None:
    value = _first_match(
        text,
        [
            rf"\bcreatinin[ae]\b[^\n.;:]{{0,45}}?{_SEPARATOR}?{_NUMBER}\s*(mg/dl|mg/dL)?",
            rf"\bcrea\b[^\n.;:]{{0,25}}?{_SEPARATOR}?{_NUMBER}\s*(mg/dl|mg/dL)?",
        ],
    )
    return _with_unit(value, "mg/dL")


def _extract_hemoglobin(text: str) -> str | None:
    value = _first_match(
        text,
        [
            rf"\b(?:hb|emoglobina)\b[^\n.;:]{{0,35}}?{_SEPARATOR}?{_NUMBER}\s*(g/dl|g/dL)?",
        ],
    )
    return _with_unit(value, "g/dL")


def _extract_pro_bnp_admission(text: str) -> str | None:
    scoped = _lines_matching(text, ("ingresso", "accesso", "entrata"))
    value = _extract_pro_bnp_from_text(scoped)
    if value:
        return value
    if _has_admission_context(text):
        return _extract_pro_bnp_from_text(text)
    return None


def _extract_pro_bnp_discharge(text: str) -> str | None:
    scoped = _lines_matching(text, ("dimissione", "uscita", "controllo"))
    value = _extract_pro_bnp_from_text(scoped)
    if value:
        return value
    if _has_discharge_context(text):
        return _extract_pro_bnp_from_text(text)
    return None


def _candidate_numeric_value(key: str, text: str) -> str | None:
    if key in {"pro_bnp_admission", "pro_bnp_discharge"}:
        return _extract_pro_bnp_from_text(text)
    extractor = _EXTRACTORS.get(key)
    return extractor(text) if extractor else None


def _extract_pro_bnp_from_text(text: str) -> str | None:
    value = _first_match(
        text,
        [
            rf"\b(?:nt[-\s]?pro[-\s]?bnp|pro[-\s]?bnp|probnp|bnp)\b[^\n.;:]{{0,55}}?{_SEPARATOR}?{_NUMBER}\s*(pg/ml|pg/mL|ng/l|ng/L)?",
        ],
    )
    return _with_unit(value, "pg/mL")


def _extract_clearance(text: str) -> str | None:
    value = _first_match(
        text,
        [
            rf"\b(?:clearance|egfr|e-gfr|filtrato)\b[^\n.;:]{{0,55}}?{_SEPARATOR}?{_NUMBER}\s*(ml/min(?:/1\.73m2)?|mL/min(?:/1\.73m2)?)?",
        ],
    )
    return _with_unit(value, "mL/min")


def _extract_ejection_fraction(text: str) -> str | None:
    value = _first_match(
        text,
        [
            rf"\b(?:fe|frazione di eiezione|lvef)\b[^\n.;:]{{0,55}}?{_SEPARATOR}?{_NUMBER}\s*(%)",
        ],
    )
    return _with_unit(value, "%", attach_without_space=True)


def _extract_heart_rate(text: str) -> str | None:
    value = _first_match(
        text,
        [
            rf"\b(?:frequenza cardiaca|fc|f\.c\.)\b[^\n.;:]{{0,35}}?{_SEPARATOR}?{_NUMBER}\s*(?:bpm|b/min|/min)?",
        ],
    )
    return _with_unit(value, "bpm")


def _extract_blood_pressure(text: str) -> str | None:
    match = re.search(
        r"\b(?:pa|p\.a\.|pressione arteriosa)\b[^\n.;:]{0,40}?(?:=|:|-|pari a|di|risulta|era|è|e')?\s*(\d{2,3})\s*/\s*(\d{2,3})\s*(?:mmhg|mmHg)?",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    return f"{match.group(1)}/{match.group(2)} mmHg"


def _first_match(text: str, patterns: list[str]) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            return match.group(1)
    return None


def _with_unit(value: str | None, unit: str, attach_without_space: bool = False) -> str | None:
    if value is None:
        return None
    normalized = value.replace(",", ".").strip()
    if attach_without_space:
        return f"{normalized}{unit}"
    return f"{normalized} {unit}"


def _lines_matching(text: str, terms: tuple[str, ...]) -> str:
    return "\n".join(line for line in text.splitlines() if any(term in line.casefold() for term in terms))


def _has_admission_context(text: str) -> bool:
    normalized = text.casefold()
    return any(term in normalized for term in ("ingresso", "accesso", "entrata"))


def _has_discharge_context(text: str) -> bool:
    normalized = text.casefold()
    return any(term in normalized for term in ("dimissione", "uscita", "controllo"))


def _evidence_text(evidence: TargetEvidence | Iterable[ClinicalEvidenceChunk] | str | None) -> str:
    if evidence is None:
        return ""
    if isinstance(evidence, str):
        return evidence
    if isinstance(evidence, TargetEvidence):
        return "\n".join(chunk.text for chunk in evidence.evidence)
    return "\n".join(chunk.text for chunk in evidence)


def _candidate_snippets(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return []
    parts = [
        part.strip()
        for part in re.split(r"(?<=[.;])\s+|\n+", str(text))
        if part.strip()
    ]
    return parts or [clean]


def _leaf_key(field_key: str) -> str:
    return str(field_key).split(".")[-1]


_EXTRACTORS = {
    "creatinine_clearance_discharge": _extract_clearance,
    "creatinine_discharge": _extract_creatinine,
    "hemoglobin": _extract_hemoglobin,
    "pro_bnp_admission": _extract_pro_bnp_admission,
    "pro_bnp_discharge": _extract_pro_bnp_discharge,
    "ejection_fraction_discharge": _extract_ejection_fraction,
    "blood_pressure": _extract_blood_pressure,
    "heart_rate": _extract_heart_rate,
}
