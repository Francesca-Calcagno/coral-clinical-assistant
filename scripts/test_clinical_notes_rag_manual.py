"""Debug manuale del RAG sui diari clinici anonimizzati.

Esegue solo ingestion e retrieval locali. Non chiama Claude, FastAPI, MCP o /query.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.rag.clinical_notes_ingestion import (
    SUPPORTED_EXTENSIONS,
    build_clinical_notes_index,
    debug_raw_clinical_notes_ingestion,
)
from app.rag.clinical_notes_retriever import retrieve_patient_clinical_notes


RAW_DIR = "documents/clinical_notes_raw"
TEXT_PREVIEW_CHARS = 700

MANUAL_QUERIES = [
    {
        "title": "Cardiologia",
        "patient_id": "P_RAG_CARD_001",
        "event_id": "EVT-2021-08784",
        "query": "decorso clinico complicanze terapia",
    },
    {
        "title": "Medicina",
        "patient_id": "P_RAG_MED_001",
        "event_id": "EVT-2022-04399",
        "query": "insufficienza respiratoria ventilazione trasferimento medicina",
    },
    {
        "title": "UTIC",
        "patient_id": "P_RAG_UTIC_001",
        "event_id": "EVT-2022-03045",
        "query": "shock cardiogeno angioplastica arresto cardiocircolatorio",
    },
]


def main() -> None:
    raw_path = Path(RAW_DIR)
    resolved_raw_path = raw_path.resolve()

    print("RAG diari clinici - debug manuale")
    print(f"Current working directory: {Path.cwd()}")
    print(f"Raw dir: {RAW_DIR}")
    print(f"Raw dir assoluto: {resolved_raw_path}")
    print(f"Raw dir esiste: {raw_path.exists()}")
    print()

    all_files = _all_files(raw_path)
    candidate_files = [
        path for path in all_files if path.suffix.lower() in SUPPORTED_EXTENSIONS
    ]

    print("File trovati nella cartella:")
    if not all_files:
        print("- Nessun file trovato.")
    for path in all_files:
        print(f"- {path}")

    print()
    print("File candidati (.pdf, .txt, .md):")
    if not candidate_files:
        print("- Nessun file candidato trovato.")
    for path in candidate_files:
        print(f"- {path}")

    print()
    print("Report debug ingestion:")
    reports = debug_raw_clinical_notes_ingestion(RAW_DIR)
    if not reports:
        print("- Nessun file da analizzare.")
    for report in reports:
        _print_ingestion_report(report)

    index = build_clinical_notes_index(RAW_DIR)

    print()
    print(f"Chunk/note indicizzate: {len(index)}")
    print()

    print("Documenti indicizzati:")
    documents = _indexed_documents(index)
    if not documents:
        print("- Nessun documento indicizzato.")
    for metadata in documents:
        print(
            "- "
            f"source_file={metadata.get('source_file')} | "
            f"event_code={metadata.get('event_code')} | "
            f"patient_id={metadata.get('patient_id')} | "
            f"event_id={metadata.get('event_id')} | "
            f"department={metadata.get('department')}"
        )

    for manual_query in MANUAL_QUERIES:
        _run_query(index, manual_query)


def _all_files(raw_path: Path) -> list[Path]:
    if not raw_path.exists():
        return []
    return sorted(path for path in raw_path.rglob("*") if path.is_file())


def _print_ingestion_report(report: dict[str, Any]) -> None:
    print("-" * 80)
    print(f"file={report.get('file')}")
    print(f"exists={report.get('exists')}")
    print(f"extension={report.get('extension')}")
    print(f"text_chars={report.get('text_chars')}")
    print("text_preview=")
    print(str(report.get("text_preview") or "")[:300])
    print(f"event_code={report.get('event_code')}")
    print(f"event_code_in_index={report.get('event_code_in_index')}")
    print(f"matched_patient_id={report.get('matched_patient_id')}")
    print(f"matched_event_id={report.get('matched_event_id')}")
    print(f"indexed={report.get('indexed')}")
    print(f"skip_reason={report.get('skip_reason')}")
    if report.get("index_error"):
        print(f"index_error={report.get('index_error')}")


def _indexed_documents(index: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[Any, Any, Any]] = set()
    documents: list[dict[str, Any]] = []
    for chunk in index:
        metadata = dict(chunk.get("metadata", {}))
        key = (
            metadata.get("source_file"),
            metadata.get("event_code"),
            metadata.get("event_id"),
        )
        if key in seen:
            continue
        seen.add(key)
        documents.append(metadata)
    documents.sort(key=lambda item: str(item.get("source_file", "")))
    return documents


def _run_query(index: list[dict[str, Any]], manual_query: dict[str, str]) -> None:
    title = manual_query["title"]
    patient_id = manual_query["patient_id"]
    event_id = manual_query["event_id"]
    query = manual_query["query"]

    print()
    print("=" * 80)
    print(f"Query {title}")
    print(f"patient_id={patient_id}")
    print(f"event_id={event_id}")
    print(f"query={query}")

    results = retrieve_patient_clinical_notes(
        patient_id=patient_id,
        event_id=event_id,
        query=query,
        index=index,
    )

    print(f"Risultati: {len(results)}")
    for result_index, result in enumerate(results, start=1):
        metadata = dict(result.get("metadata", {}))
        _assert_scoped_result(metadata, patient_id, event_id)

        text = str(result.get("text", ""))
        preview = text[:TEXT_PREVIEW_CHARS].replace("\r\n", "\n")

        print()
        print(f"Risultato {result_index}")
        print(f"score={result.get('score')}")
        print("metadata=")
        print(json.dumps(metadata, ensure_ascii=False, indent=2))
        print("testo_preview=")
        print(preview)


def _assert_scoped_result(metadata: dict[str, Any], patient_id: str, event_id: str) -> None:
    result_patient_id = metadata.get("patient_id")
    result_event_id = metadata.get("event_id")
    if result_patient_id != patient_id or result_event_id != event_id:
        raise AssertionError(
            "Risultato fuori scope patient/event: "
            f"atteso patient_id={patient_id}, event_id={event_id}; "
            f"ottenuto patient_id={result_patient_id}, event_id={result_event_id}"
        )


if __name__ == "__main__":
    main()
