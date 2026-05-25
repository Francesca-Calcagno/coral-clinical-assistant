"""Small data contracts for the field-aware discharge RAG prototype."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


TargetKind = Literal["section", "field"]


@dataclass(frozen=True)
class TemplateTarget:
    target_id: str
    kind: TargetKind
    section_key: str
    section_title: str
    section_type: str
    source_policy: str
    field_key: str | None = None
    field_label: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FieldRagQuery:
    target_id: str
    query: str
    required_terms: tuple[str, ...] = ()
    category_hints: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ClinicalEvidenceChunk:
    text: str
    metadata: dict[str, Any]
    clinical_category: str
    target_key: str | None = None
    score: float = 0.0
    score_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TargetEvidence:
    target: TemplateTarget
    query: FieldRagQuery
    evidence: tuple[ClinicalEvidenceChunk, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target.to_dict(),
            "query": self.query.to_dict(),
            "evidence": [chunk.to_dict() for chunk in self.evidence],
        }
