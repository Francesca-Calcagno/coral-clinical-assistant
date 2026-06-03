"""Temporal compatibility checks for numeric discharge fields."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .discharge_field_rag_schema import ClinicalEvidenceChunk, TargetEvidence
from .discharge_numeric_field_extractor import NumericFieldCandidate, extract_numeric_field_candidates


_FINAL_CONTEXT_TERMS = (
    "dimissione",
    "alla dimissione",
    "in dimissione",
    "uscita",
    "controllo finale",
    "finale",
    "stato clinico",
    "condizioni cliniche",
)
_ADMISSION_CONTEXT_TERMS = ("ingresso", "accesso", "entrata", "all'ingresso", "ricovero")
_ACUTE_CONTEXT_TERMS = (
    "shock",
    "fase acuta",
    "procedura",
    "procedura urgente",
    "sala emodinamica",
    "emergenza",
    "urgenza",
    "rianimazione",
)
_TEMPORAL_FINAL_FIELD_TERMS = ("discharge", "dimissione", "uscita", "finale")
_VITAL_FIELD_KEYS = {"heart_rate", "blood_pressure"}


@dataclass(frozen=True)
class TemporalNumericCandidate:
    field_key: str
    value: str
    text: str
    context: str
    compatible: bool
    reason: str
    index: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "field_key": self.field_key,
            "value": self.value,
            "text": self.text,
            "context": self.context,
            "compatible": self.compatible,
            "reason": self.reason,
            "index": self.index,
        }


@dataclass(frozen=True)
class TemporalNumericSelection:
    value: str | None
    source: str
    compatible: bool
    reason: str
    candidates: tuple[TemporalNumericCandidate, ...] = field(default_factory=tuple)
    safety_flags: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "source": self.source,
            "compatible": self.compatible,
            "reason": self.reason,
            "candidates": [candidate.to_dict() for candidate in self.candidates],
            "safety_flags": list(self.safety_flags),
        }


def select_compatible_numeric_value(
    field_key: str,
    evidence: TargetEvidence | tuple[ClinicalEvidenceChunk, ...] | list[ClinicalEvidenceChunk] | str | None,
    structured_values: dict[str, str] | None = None,
    section_key: str = "",
    field_label: str = "",
) -> TemporalNumericSelection:
    """Select a numeric value only if its temporal context matches the target field."""
    raw_candidates = extract_numeric_field_candidates(field_key, evidence)
    target_context = _target_context(field_key, section_key, field_label)
    candidates = tuple(_classify_candidate(candidate, target_context) for candidate in raw_candidates)

    if not candidates:
        return TemporalNumericSelection(
            value=None,
            source="missing_after_search",
            compatible=False,
            reason="no_numeric_candidate",
            safety_flags=("numeric_candidate_not_found",),
        )

    compatible = [candidate for candidate in candidates if candidate.compatible]
    if compatible:
        selected = _best_candidate(compatible)
        return TemporalNumericSelection(
            value=selected.value,
            source="numeric_extractor",
            compatible=True,
            reason=selected.reason,
            candidates=candidates,
            safety_flags=("temporal_context_compatible",),
        )

    return TemporalNumericSelection(
        value=None,
        source="missing_after_search",
        compatible=False,
        reason="temporal_context_not_compatible",
        candidates=candidates,
        safety_flags=("temporal_context_not_compatible",),
    )


def extract_temporal_numeric_candidates(
    field_key: str,
    evidence: TargetEvidence | tuple[ClinicalEvidenceChunk, ...] | list[ClinicalEvidenceChunk] | str | None,
    section_key: str = "",
    field_label: str = "",
) -> list[TemporalNumericCandidate]:
    target_context = _target_context(field_key, section_key, field_label)
    return [
        _classify_candidate(candidate, target_context)
        for candidate in extract_numeric_field_candidates(field_key, evidence)
    ]


def _classify_candidate(candidate: NumericFieldCandidate, target_context: str) -> TemporalNumericCandidate:
    text_context = _text_context(candidate.text)
    if target_context == "admission":
        compatible = text_context in {"admission", "unknown"}
        reason = "admission_context_compatible" if compatible else "not_admission_context"
    elif target_context == "final":
        compatible = text_context == "final"
        reason = "final_context_compatible" if compatible else f"{text_context}_context_not_final"
    else:
        compatible = text_context not in {"acute"}
        reason = "non_temporal_field" if compatible else "acute_context_not_compatible"

    return TemporalNumericCandidate(
        field_key=candidate.field_key,
        value=candidate.value,
        text=candidate.text,
        context=text_context,
        compatible=compatible,
        reason=reason,
        index=candidate.index,
    )


def _best_candidate(candidates: list[TemporalNumericCandidate]) -> TemporalNumericCandidate:
    return sorted(candidates, key=lambda candidate: (0 if candidate.context == "final" else 1, candidate.index))[-1]


def _target_context(field_key: str, section_key: str, field_label: str) -> str:
    normalized = _normalize(" ".join([field_key, section_key, field_label]))
    leaf = str(field_key).split(".")[-1]
    if any(term in normalized for term in ("admission", "ingresso", "accesso", "entrata")):
        return "admission"
    if leaf in _VITAL_FIELD_KEYS:
        return "final"
    if any(term in normalized for term in _TEMPORAL_FINAL_FIELD_TERMS):
        return "final"
    return "any"


def _text_context(text: str) -> str:
    normalized = _normalize(text)
    has_final = any(term in normalized for term in _FINAL_CONTEXT_TERMS)
    has_admission = any(term in normalized for term in _ADMISSION_CONTEXT_TERMS)
    has_acute = any(term in normalized for term in _ACUTE_CONTEXT_TERMS)
    if has_final:
        return "final"
    if has_acute:
        return "acute"
    if has_admission:
        return "admission"
    return "unknown"


def _normalize(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("_", " ").casefold()).strip()
