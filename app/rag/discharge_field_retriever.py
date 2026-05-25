"""Field-aware retrieval over semantic clinical-note chunks."""

from __future__ import annotations

import re
from typing import Any

from .discharge_field_rag_schema import ClinicalEvidenceChunk, FieldRagQuery, TargetEvidence, TemplateTarget
from .discharge_field_rag_index import filter_field_rag_index_by_patient_event


def retrieve_evidence_for_target(
    target: TemplateTarget,
    query: FieldRagQuery,
    index: list[ClinicalEvidenceChunk | dict[str, Any]],
    patient_id: str,
    event_id: str,
    top_k: int = 3,
) -> TargetEvidence:
    scoped = filter_field_rag_index_by_patient_event(index, patient_id, event_id)
    query_tokens = _tokens(query.query)
    required_terms = tuple(term.casefold() for term in query.required_terms)
    category_hints = set(query.category_hints)
    scored: list[ClinicalEvidenceChunk] = []

    for chunk in scoped:
        evidence_chunk = _as_chunk(chunk)
        score, reasons = _score_chunk(evidence_chunk, target, query_tokens, required_terms, category_hints)
        if score <= 0:
            continue
        scored.append(
            ClinicalEvidenceChunk(
                text=evidence_chunk.text,
                metadata=evidence_chunk.metadata,
                clinical_category=evidence_chunk.clinical_category,
                target_key=evidence_chunk.target_key,
                score=score,
                score_reason=", ".join(reasons),
            )
        )

    scored.sort(key=lambda chunk: (-chunk.score, _entry_index(chunk), chunk.metadata.get("semantic_chunk_index", 0)))
    return TargetEvidence(target=target, query=query, evidence=tuple(scored[:top_k]))


def retrieve_evidence_for_targets(
    targets: list[TemplateTarget],
    queries: dict[str, FieldRagQuery],
    index: list[ClinicalEvidenceChunk | dict[str, Any]],
    patient_id: str,
    event_id: str,
    top_k: int = 3,
) -> dict[str, TargetEvidence]:
    evidence: dict[str, TargetEvidence] = {}
    for target in targets:
        query = queries[target.target_id]
        evidence[target.target_id] = retrieve_evidence_for_target(target, query, index, patient_id, event_id, top_k=top_k)
    return evidence


def _score_chunk(
    chunk: ClinicalEvidenceChunk,
    target: TemplateTarget,
    query_tokens: set[str],
    required_terms: tuple[str, ...],
    category_hints: set[str],
) -> tuple[float, list[str]]:
    text = chunk.text
    normalized_text = text.casefold()
    chunk_tokens = _tokens(text)
    score = float(len(query_tokens & chunk_tokens))
    reasons: list[str] = []
    if score:
        reasons.append(f"keyword={score:g}")

    if chunk.target_key == target.target_id:
        score += 8.0
        reasons.append("target_exact=8")
    elif chunk.target_key and _same_section_target(chunk.target_key, target):
        score += 2.0
        reasons.append("target_same_section=2")
    elif chunk.target_key and not _compatible_target(chunk.target_key, target):
        score -= 4.0
        reasons.append("target_mismatch=-4")

    if category_hints:
        if chunk.clinical_category in category_hints:
            score += 4.0
            reasons.append("category_match=4")
        elif chunk.clinical_category != "general":
            score -= 2.0
            reasons.append("category_mismatch=-2")

    required_hits = sum(1 for term in required_terms if term in normalized_text)
    if required_terms and required_hits == 0 and chunk.target_key != target.target_id:
        score -= 2.0
        reasons.append("no_required_terms=-2")
    elif required_hits:
        score += float(required_hits)
        reasons.append(f"required={required_hits:g}")

    return max(0.0, score), reasons


def _same_section_target(chunk_target_key: str, target: TemplateTarget) -> bool:
    return chunk_target_key.startswith(f"{target.section_key}.")


def _compatible_target(chunk_target_key: str, target: TemplateTarget) -> bool:
    return chunk_target_key == target.target_id or _same_section_target(chunk_target_key, target)


def _entry_index(chunk: ClinicalEvidenceChunk) -> int:
    value = chunk.metadata.get("entry_index", 0)
    return value if isinstance(value, int) else 0


def _as_chunk(chunk: ClinicalEvidenceChunk | dict[str, Any]) -> ClinicalEvidenceChunk:
    if isinstance(chunk, ClinicalEvidenceChunk):
        return chunk
    metadata = dict(chunk.get("metadata", {}))
    return ClinicalEvidenceChunk(
        text=str(chunk.get("text", "")),
        metadata=metadata,
        clinical_category=str(chunk.get("clinical_category") or metadata.get("clinical_category") or "general"),
        target_key=chunk.get("target_key") or metadata.get("target_key"),
    )


def _tokens(text: str) -> set[str]:
    return {token for token in re.findall(r"\w+", text.casefold()) if len(token) > 2}
