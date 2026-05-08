"""Chunking semplice per documenti clinici testuali."""

from __future__ import annotations

from typing import Any


def chunk_documents(
    documents: list[dict[str, Any]],
    chunk_size: int = 900,
    overlap: int = 120,
) -> list[dict[str, Any]]:
    """
    Divide i documenti in chunk testuali.

    Per ora e un chunker leggero e deterministico. Quando arriveranno lettere di
    dimissione reali potra essere sostituito con logica per sezioni cliniche.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size deve essere maggiore di 0")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap deve essere >= 0 e minore di chunk_size")

    chunks: list[dict[str, Any]] = []
    for document in documents:
        text = str(document.get("text", ""))
        if not text.strip():
            continue

        start = 0
        chunk_index = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            chunk_text = text[start:end].strip()
            if chunk_text:
                chunks.append({
                    "id": f"{document.get('id', document.get('source', 'document'))}#{chunk_index}",
                    "document_id": document.get("id"),
                    "source": document.get("source"),
                    "text": chunk_text,
                    "chunk_index": chunk_index,
                })
            if end == len(text):
                break
            start = end - overlap
            chunk_index += 1

    return chunks
