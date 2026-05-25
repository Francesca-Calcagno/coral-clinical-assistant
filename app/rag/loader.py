"""Loader documentale per il futuro modulo RAG SISCA."""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any

from pypdf import PdfReader


SUPPORTED_EXTENSIONS = {".md", ".txt", ".pdf"}
DOCUMENT_TYPE = "discharge_letter"


def load_documents(path: str | Path) -> list[dict[str, Any]]:
    """
    Carica lettere di dimissione da una directory o da un singolo file.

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

        text = _extract_text(file)
        if not text:
            continue

        documents.append({
            "id": str(file),
            "source": str(file),
            "department": _department_from_path(file),
            "filename": file.name,
            "document_type": DOCUMENT_TYPE,
            "text": text,
        })

    return documents


def load_document_text(path: str | Path) -> str:
    file = Path(path)
    if not file.exists() or file.suffix.lower() not in SUPPORTED_EXTENSIONS:
        return ""
    return _extract_text(file)


def _extract_text(file: Path) -> str:
    suffix = file.suffix.lower()
    if suffix in {".txt", ".md"}:
        return file.read_text(encoding="utf-8").strip()
    if suffix == ".pdf":
        return _extract_pdf_text(file)
    return ""


def _extract_pdf_text(file: Path) -> str:
    try:
        reader = PdfReader(str(file))
        pages_text = [
            page_text.strip()
            for page in reader.pages
            if (page_text := page.extract_text() or "").strip()
        ]
    except Exception as exc:
        warnings.warn(f"Impossibile leggere il PDF '{file}': {exc}", RuntimeWarning, stacklevel=2)
        return ""

    text = "\n\n".join(pages_text).strip()
    if not text:
        warnings.warn(
            f"Il PDF '{file}' non contiene testo estraibile. OCR non implementato.",
            RuntimeWarning,
            stacklevel=2,
        )
    return text


def _department_from_path(file: Path) -> str:
    return file.parent.name
