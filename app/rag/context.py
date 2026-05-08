"""Costruzione del contesto RAG da passare in futuro al modello."""

from __future__ import annotations

from typing import Any


def build_rag_context(chunks: list[dict[str, Any]], max_chars: int = 3000) -> str:
    """
    Crea un blocco di contesto testuale dai chunk recuperati.

    MCP continuera a gestire dati strutturati del paziente/evento; questo
    contesto RAG servira per documenti testuali lunghi come lettere di dimissione.
    """
    if not chunks:
        return ""

    sections: list[str] = []
    used_chars = 0
    for chunk in chunks:
        source = chunk.get("source", "documento sconosciuto")
        text = str(chunk.get("text", "")).strip()
        if not text:
            continue
        section = f"Fonte: {source}\n{text}"
        if used_chars + len(section) > max_chars:
            break
        sections.append(section)
        used_chars += len(section)

    return "\n\n---\n\n".join(sections)
