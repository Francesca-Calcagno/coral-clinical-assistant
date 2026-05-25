"""Retriever patient-scoped per diari clinici anonimizzati."""

from __future__ import annotations

import re
from typing import Any

from .clinical_notes_ingestion import build_clinical_notes_index


def retrieve_patient_clinical_notes(
    patient_id: str,
    event_id: str,
    query: str,
    top_k: int = 5,
    index: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    chunks = index if index is not None else build_clinical_notes_index()
    scoped_chunks = [
        chunk
        for chunk in chunks
        if chunk.get("metadata", {}).get("patient_id") == patient_id
        and chunk.get("metadata", {}).get("event_id") == event_id
    ]
    if not scoped_chunks:
        return []

    query_tokens = _tokens(query)
    if not query_tokens:
        return []

    results: list[dict[str, Any]] = []
    for chunk in scoped_chunks:
        chunk_tokens = _tokens(str(chunk.get("text", "")))
        score = sum(1 for token in query_tokens if token in chunk_tokens)
        if score <= 0:
            continue
        results.append({
            "text": chunk.get("text", ""),
            "metadata": dict(chunk.get("metadata", {})),
            "score": score,
        })

    results.sort(key=lambda item: (-item["score"], item["metadata"].get("source_file", "")))
    return results[:top_k]


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"\w+", text.casefold())
        if len(token) > 2
    }
