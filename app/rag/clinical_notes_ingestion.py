"""Ingestion dei diari clinici anonimizzati, collegati solo tramite eventCode."""

from __future__ import annotations

import json
import re
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any

from pypdf import PdfReader


SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".md"}
DEFAULT_RAW_DIR = "documents/clinical_notes_raw"
EVENT_CODE_RE = re.compile(r"\bEvento\s+N\s*:\s*(GSO_\d+)\b", flags=re.IGNORECASE)
NOTE_START_RE = re.compile(r"(?=Data\s+\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2})", flags=re.IGNORECASE)
NOTE_DATETIME_RE = re.compile(r"Data\s+(\d{2}/\d{2}/\d{4})\s+(\d{2}:\d{2})", flags=re.IGNORECASE)
HEADER_FOOTER_LINE_RE = re.compile(
    r"^(?:"
    r"REGIONE\s+SICILIA|"
    r"AZIENDA\s+DEMO|"
    r"AZIENDA\s+SANITARIA\s+PROVINCIALE\s+RAGUSA|"
    r"OSPEDALE\s+GIOVANNI\s+PAOLO\s+II|"
    r"Cardiologia\s+Ragusa|"
    r"UTIC\s+RAGUSA|"
    r"Anestesia\s+e\s+rianimazione|"
    r"Medicina\s+Generale|"
    r"Direttore:.*|"
    r"Evento\s+N\s*:\s*GSO_\d+\b.*|"
    r"C\.?\s*F\.?\s*:.*|"
    r"Nato\s+il\s*:.*|"
    r"Telefono\s*:.*|"
    r"Indirizzo\s*:.*|"
    r"ALLERGIE\s*:.*|"
    r"Diario\s+Medico|"
    r"Pagina\s+\d+\s+di\s+\d+"
    r")$",
    flags=re.IGNORECASE,
)


def extract_event_code(text: str) -> str | None:
    """Estrae il codice evento dalla riga `Evento N: GSO_...`, senza usare il nome paziente."""
    match = EVENT_CODE_RE.search(text)
    return match.group(1).upper() if match else None


def clean_clinical_note_text(text: str) -> str:
    """Rimuove header/footer PDF ricorrenti senza toccare le righe Data usate per lo split."""
    cleaned_lines: list[str] = []
    previous_blank = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if NOTE_DATETIME_RE.search(line):
            cleaned_lines.append(line)
            previous_blank = False
            continue
        if HEADER_FOOTER_LINE_RE.match(line):
            continue
        if not line:
            if not previous_blank:
                cleaned_lines.append("")
            previous_blank = True
            continue
        cleaned_lines.append(line)
        previous_blank = False

    return "\n".join(cleaned_lines).strip()


def load_patient_event_index(patients_path: str = "data/patients.json") -> dict[str, dict[str, Any]]:
    with Path(patients_path).open(encoding="utf-8") as f:
        records = json.load(f)

    if not isinstance(records, list):
        raise ValueError("patients.json deve contenere una lista di record paziente/evento")

    index: dict[str, dict[str, Any]] = {}
    for record in records:
        content = record.get("content", {}) if isinstance(record, dict) else {}
        event = content.get("event", {}) if isinstance(content, dict) else {}
        patient = content.get("patient", {}) if isinstance(content, dict) else {}
        event_code = event.get("eventCode")
        if not event_code:
            continue

        event_code = str(event_code)
        if event_code in index:
            raise ValueError(f"eventCode duplicato in patients.json: {event_code}")

        index[event_code] = {
            "patient_id": event.get("patientId"),
            "patient_internal_id": patient.get("internalId"),
            "patient_record_id": patient.get("id"),
            "patient_name": patient.get("name"),
            "patient_surname": patient.get("surname"),
            "event_id": event.get("eventId"),
            "event_code": event_code,
            "department": event.get("uoDescription"),
            "event_reason": event.get("eventReason"),
            "date_start": event.get("dateStart"),
            "date_end": event.get("dateEnd"),
        }

    return index


def read_text_file(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def read_pdf_text(path: Path) -> str:
    try:
        reader = PdfReader(str(path))
        text = "\n\n".join(
            page_text.strip()
            for page in reader.pages
            if (page_text := page.extract_text() or "").strip()
        ).strip()
    except Exception as exc:
        warnings.warn(f"Impossibile leggere il PDF '{path}': {exc}", RuntimeWarning, stacklevel=2)
        return ""

    if not text:
        warnings.warn(
            f"Il PDF '{path}' non contiene testo estraibile. OCR non implementato.",
            RuntimeWarning,
            stacklevel=2,
        )
    return text


def load_raw_clinical_note_documents(raw_dir: str = DEFAULT_RAW_DIR) -> list[dict[str, Any]]:
    root = Path(raw_dir)
    if not root.exists():
        return []

    event_index = load_patient_event_index()
    documents: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue

        text = _read_document_text(path)
        if not text:
            continue

        event_code = extract_event_code(text)
        if not event_code:
            warnings.warn(
                f"Documento '{path.name}' saltato: eventCode non trovato.",
                RuntimeWarning,
                stacklevel=2,
            )
            continue

        event_record = event_index.get(event_code)
        if event_record is None:
            warnings.warn(
                f"Documento '{path.name}' saltato: eventCode non presente in patients.json ({event_code}).",
                RuntimeWarning,
                stacklevel=2,
            )
            continue

        cleaned_text = clean_clinical_note_text(text)
        documents.append({
            "text": cleaned_text,
            "metadata": {
                "document_type": "clinical_note",
                "source_file": path.name,
                "event_code": event_code,
                "event_id": event_record["event_id"],
                "patient_id": event_record["patient_id"],
                "department": event_record["department"],
            },
        })

    return documents


def split_clinical_notes_into_entries(document: dict[str, Any]) -> list[dict[str, Any]]:
    text = str(document.get("text", "")).strip()
    if not text:
        return []

    metadata = dict(document.get("metadata", {}))
    parts = [part.strip() for part in NOTE_START_RE.split(text) if part.strip()]
    dated_entries = [part for part in parts if NOTE_DATETIME_RE.search(part)]
    entries = dated_entries if dated_entries else [text]

    return [
        {
            "text": entry,
            "metadata": _entry_metadata(metadata, entry),
        }
        for entry in entries
    ]


def build_clinical_notes_index(raw_dir: str = DEFAULT_RAW_DIR) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for document in load_raw_clinical_note_documents(raw_dir):
        for entry_index, entry in enumerate(split_clinical_notes_into_entries(document)):
            chunks.extend(_chunk_entry(entry, entry_index))
    return chunks


def debug_raw_clinical_notes_ingestion(
    raw_dir: str = DEFAULT_RAW_DIR,
    patients_path: str = "data/patients.json",
) -> list[dict[str, Any]]:
    root = Path(raw_dir)
    if not root.exists():
        return [{
            "file": str(root),
            "exists": False,
            "extension": None,
            "text_chars": 0,
            "text_preview": "",
            "event_code": None,
            "event_code_in_index": False,
            "matched_patient_id": None,
            "matched_event_id": None,
            "indexed": False,
            "skip_reason": "raw_dir_not_found",
        }]

    try:
        event_index = load_patient_event_index(patients_path)
        index_error = None
    except ValueError as exc:
        event_index = {}
        index_error = str(exc)

    reports: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue

        extension = path.suffix.lower()
        report: dict[str, Any] = {
            "file": str(path),
            "exists": path.exists(),
            "extension": extension,
            "text_chars": 0,
            "text_preview": "",
            "event_code": None,
            "event_code_in_index": False,
            "matched_patient_id": None,
            "matched_event_id": None,
            "indexed": False,
            "skip_reason": None,
        }

        if extension not in SUPPORTED_EXTENSIONS:
            report["skip_reason"] = "unsupported_extension"
            reports.append(report)
            continue

        text = _read_document_text(path)
        report["text_chars"] = len(text)
        report["text_preview"] = text[:300]
        if not text:
            report["skip_reason"] = "empty_text"
            reports.append(report)
            continue

        event_code = extract_event_code(text)
        report["event_code"] = event_code
        if not event_code:
            report["skip_reason"] = "event_code_not_found"
            reports.append(report)
            continue

        if index_error is not None:
            report["skip_reason"] = "event_code_duplicate_or_ambiguous"
            report["index_error"] = index_error
            reports.append(report)
            continue

        event_record = event_index.get(event_code)
        report["event_code_in_index"] = event_record is not None
        if event_record is None:
            report["skip_reason"] = "event_code_unknown"
            reports.append(report)
            continue

        report["matched_patient_id"] = event_record.get("patient_id")
        report["matched_event_id"] = event_record.get("event_id")
        report["indexed"] = True
        reports.append(report)

    return reports


def _read_document_text(path: Path) -> str:
    if path.suffix.lower() in {".txt", ".md"}:
        return read_text_file(path)
    if path.suffix.lower() == ".pdf":
        return read_pdf_text(path)
    return ""


def _entry_metadata(metadata: dict[str, Any], text: str) -> dict[str, Any]:
    entry_metadata = dict(metadata)
    match = NOTE_DATETIME_RE.search(text)
    if match:
        parsed = datetime.strptime(" ".join(match.groups()), "%d/%m/%Y %H:%M")
        entry_metadata["note_datetime"] = parsed.isoformat()
    return entry_metadata


def _chunk_entry(
    entry: dict[str, Any],
    entry_index: int,
    chunk_size: int = 1800,
    overlap: int = 200,
) -> list[dict[str, Any]]:
    text = str(entry.get("text", "")).strip()
    metadata = dict(entry.get("metadata", {}))
    if len(text) <= chunk_size:
        chunk_metadata = dict(metadata)
        chunk_metadata["entry_index"] = entry_index
        chunk_metadata["chunk_index"] = 0
        return [{"text": text, "metadata": chunk_metadata}]

    chunks: list[dict[str, Any]] = []
    start = 0
    chunk_index = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunk_text = text[start:end].strip()
        if chunk_text:
            chunk_metadata = dict(metadata)
            chunk_metadata["entry_index"] = entry_index
            chunk_metadata["chunk_index"] = chunk_index
            chunks.append({"text": chunk_text, "metadata": chunk_metadata})
        if end == len(text):
            break
        start = end - overlap
        chunk_index += 1
    return chunks
