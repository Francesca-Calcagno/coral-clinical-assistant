"""Clinical consistency guards for structured discharge generation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .discharge_draft_builder import EXITUS_INSTRUCTIONS


EXITUS_NOT_APPLICABLE_TEXT = "Non applicabile: evento concluso con exitus."

_EXITUS_SENSITIVE_TERMS = (
    "clinical_status",
    "stato clinico",
    "stato alla dimissione",
    "condizioni cliniche",
    "condizioni alla dimissione",
    "prognosis",
    "prognosi",
    "outcome",
    "esito",
)
_FOLLOW_UP_TERMS = ("follow_up", "follow up", "follow-up", "controlli previsti")
_PRESCRIPTIVE_TERMS = (
    "terapia",
    "raccomandazioni",
    "raccomandazione",
    "indicazioni",
    "prescrizione",
    "prescrizioni",
    "follow up",
    "follow-up",
)
_ALIVE_STATUS_TERMS = (
    "stabile",
    "sveglio",
    "vigile",
    "contattabile",
    "asintomatico",
    "buone condizioni",
    "compenso emodinamico",
    "eupnoico",
)


@dataclass(frozen=True)
class ClinicalConsistencyDecision:
    allowed: bool
    replacement_text: str | None = None
    source: str = "structured"
    requires_completion: bool = False
    safety_flags: tuple[str, ...] = field(default_factory=tuple)
    blocked_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "replacement_text": self.replacement_text,
            "source": self.source,
            "requires_completion": self.requires_completion,
            "safety_flags": list(self.safety_flags),
            "blocked_reason": self.blocked_reason,
        }


def section_consistency_decision(
    section_key: str,
    section_title: str,
    structured_values: dict[str, str],
) -> ClinicalConsistencyDecision:
    """Return a blocking/replacement decision before free generation starts."""
    if not is_deceased_event(structured_values):
        return ClinicalConsistencyDecision(allowed=True)

    if is_follow_up_section(section_key, section_title):
        return ClinicalConsistencyDecision(
            allowed=False,
            replacement_text=EXITUS_INSTRUCTIONS,
            safety_flags=("not_applicable_exitus", "blocked_ordinary_follow_up"),
            blocked_reason="follow_up_not_applicable_for_deceased_event",
        )
    if is_exitus_sensitive_status_section(section_key, section_title):
        return ClinicalConsistencyDecision(
            allowed=False,
            replacement_text=EXITUS_NOT_APPLICABLE_TEXT,
            safety_flags=("not_applicable_exitus", "blocked_alive_status_for_exitus"),
            blocked_reason="clinical_status_not_applicable_for_deceased_event",
        )
    if is_prescriptive_section(section_key, section_title):
        return ClinicalConsistencyDecision(
            allowed=False,
            replacement_text=None,
            source="manual_required",
            requires_completion=True,
            safety_flags=("requires_medical_completion", "blocked_prescriptive_generation"),
            blocked_reason="prescriptive_generation_blocked",
        )
    return ClinicalConsistencyDecision(allowed=True)


def content_is_inconsistent_for_exitus(text: str, structured_values: dict[str, str]) -> bool:
    if not is_deceased_event(structured_values):
        return False
    normalized = _normalize(text)
    return any(term in normalized for term in _ALIVE_STATUS_TERMS)


def is_deceased_event(structured_values: dict[str, str]) -> bool:
    return _normalize(structured_values.get("adt_status", "")) == "deceduto"


def is_exitus_sensitive_status_section(section_key: str, section_title: str) -> bool:
    normalized = _normalize(" ".join([section_key, section_title]))
    return any(term in normalized for term in _EXITUS_SENSITIVE_TERMS)


def is_follow_up_section(section_key: str, section_title: str) -> bool:
    normalized = _normalize(" ".join([section_key, section_title]))
    return any(term in normalized for term in _FOLLOW_UP_TERMS)


def is_prescriptive_section(section_key: str, section_title: str) -> bool:
    normalized = _normalize(" ".join([section_key, section_title]))
    return any(term in normalized for term in _PRESCRIPTIVE_TERMS)


def _normalize(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("_", " ").casefold()).strip()
