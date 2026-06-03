"""Build separated field-aware evidence for structured discharge templates."""

from __future__ import annotations

from typing import Any

from .clinical_notes_ingestion import DEFAULT_RAW_DIR
from .discharge_field_queries import queries_for_targets
from .discharge_field_rag_index import build_discharge_field_rag_index
from .discharge_field_rag_schema import TargetEvidence
from .discharge_field_retriever import retrieve_evidence_for_targets
from .discharge_template_targets import extract_template_targets


def build_evidence_for_structured_template(
    template_json: dict[str, Any],
    patient_id: str,
    event_id: str,
    raw_dir: str = DEFAULT_RAW_DIR,
    top_k: int = 3,
    structured_values: dict[str, Any] | None = None,
) -> dict[str, TargetEvidence]:
    targets = extract_template_targets(template_json, structured_values=structured_values)
    queries = queries_for_targets(targets, structured_values=structured_values)
    index = build_discharge_field_rag_index(raw_dir)
    return retrieve_evidence_for_targets(
        targets=targets,
        queries=queries,
        index=index,
        patient_id=patient_id,
        event_id=event_id,
        top_k=top_k,
    )


def field_evidence_summary(field_evidence: dict[str, TargetEvidence] | None) -> dict[str, int]:
    if not field_evidence:
        return {"targets_total": 0, "targets_with_evidence": 0, "evidence_chunks_total": 0}
    return {
        "targets_total": len(field_evidence),
        "targets_with_evidence": sum(1 for item in field_evidence.values() if item.evidence),
        "evidence_chunks_total": sum(len(item.evidence) for item in field_evidence.values()),
    }
