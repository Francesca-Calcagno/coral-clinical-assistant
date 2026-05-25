"""Build a field-aware clinical-note index for discharge letters."""

from __future__ import annotations

from typing import Any

from .clinical_note_semantic_chunker import chunk_clinical_note_entry_semantically
from .clinical_notes_ingestion import DEFAULT_RAW_DIR, load_raw_clinical_note_documents, split_clinical_notes_into_entries
from .discharge_field_rag_schema import ClinicalEvidenceChunk


def build_discharge_field_rag_index(raw_dir: str = DEFAULT_RAW_DIR) -> list[ClinicalEvidenceChunk]:
    chunks: list[ClinicalEvidenceChunk] = []
    for document in load_raw_clinical_note_documents(raw_dir):
        for entry_index, entry in enumerate(split_clinical_notes_into_entries(document)):
            chunks.extend(chunk_clinical_note_entry_semantically(entry, entry_index=entry_index))
    return chunks


def filter_field_rag_index_by_patient_event(
    index: list[ClinicalEvidenceChunk | dict[str, Any]],
    patient_id: str,
    event_id: str,
) -> list[ClinicalEvidenceChunk | dict[str, Any]]:
    return [
        chunk
        for chunk in index
        if _metadata(chunk).get("patient_id") == patient_id and _metadata(chunk).get("event_id") == event_id
    ]


def field_rag_index_to_dicts(index: list[ClinicalEvidenceChunk]) -> list[dict[str, Any]]:
    return [chunk.to_dict() for chunk in index]


def _metadata(chunk: ClinicalEvidenceChunk | dict[str, Any]) -> dict[str, Any]:
    if isinstance(chunk, ClinicalEvidenceChunk):
        return chunk.metadata
    metadata = chunk.get("metadata", {})
    return metadata if isinstance(metadata, dict) else {}
