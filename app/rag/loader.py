"""Loader documentale per il futuro modulo RAG SISCA."""

from __future__ import annotations

from pathlib import Path
from typing import Any


SUPPORTED_EXTENSIONS = {".md", ".txt"}


def load_documents(path: str | Path) -> list[dict[str, Any]]:
    """
    Carica documenti testuali da una directory o da un singolo file.

    Il RAG servira per cercare dentro lettere di dimissione e documenti clinici
    lunghi. I dati strutturati di paziente/evento restano responsabilita MCP.
    """
    root = Path(path)
    if not root.exists():
        return []

    files = [root] if root.is_file() else sorted(
        file for file in root.rglob("*") if file.is_file() and file.suffix.lower() in SUPPORTED_EXTENSIONS
    )

    documents: list[dict[str, Any]] = []
    for file in files:
        if file.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        text = file.read_text(encoding="utf-8").strip()
        if not text:
            continue
        documents.append({
            "id": str(file),
            "source": str(file),
            "text": text,
        })

    return documents
