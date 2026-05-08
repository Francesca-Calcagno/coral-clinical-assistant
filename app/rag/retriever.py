"""Retriever keyword-based per lo scheletro RAG SISCA."""

from __future__ import annotations

import re
from typing import Any


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"\w+", text.casefold())
        if len(token) > 2
    }


def retrieve_relevant_chunks(
    question: str,
    chunks: list[dict[str, Any]],
    limit: int = 5,
) -> list[dict[str, Any]]:
    """
    Recupera chunk rilevanti con scoring keyword-based.

    Non usa ancora embeddings o vector database: e solo un punto di estensione
    leggero per quando saranno disponibili lettere di dimissione e documenti
    clinici testuali lunghi.
    """
    query_tokens = _tokens(question)
    if not query_tokens:
        return []

    scored: list[tuple[int, dict[str, Any]]] = []
    for chunk in chunks:
        chunk_tokens = _tokens(str(chunk.get("text", "")))
        score = len(query_tokens & chunk_tokens)
        if score > 0:
            result = dict(chunk)
            result["score"] = score
            scored.append((score, result))

    scored.sort(key=lambda item: (-item[0], str(item[1].get("source", "")), item[1].get("chunk_index", 0)))
    return [chunk for _score, chunk in scored[:limit]]
