"""Debug manuale dei contesti sezionali dai diari clinici.

Esegue solo retrieval locale. Non chiama Claude, Anthropic, FastAPI, MCP o /query.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.rag.clinical_note_sections import (
    build_section_context_text,
    retrieve_section_contexts,
)
from app.rag.section_queries import SECTION_QUERIES


PREVIEW_CHARS = 1000

MANUAL_CASES = [
    {
        "title": "Cardiologia",
        "patient_id": "P_RAG_CARD_001",
        "event_id": "EVT-2021-08784",
    },
    {
        "title": "Medicina",
        "patient_id": "P_RAG_MED_001",
        "event_id": "EVT-2022-04399",
    },
    {
        "title": "UTIC",
        "patient_id": "P_RAG_UTIC_001",
        "event_id": "EVT-2022-03045",
    },
]


def main() -> None:
    print("RAG diari clinici - contesti sezionali manuali")
    print(f"Current working directory: {Path.cwd()}")

    for case in MANUAL_CASES:
        _run_case(case)


def _run_case(case: dict[str, str]) -> None:
    title = case["title"]
    patient_id = case["patient_id"]
    event_id = case["event_id"]

    print()
    print("=" * 80)
    print(title)
    print(f"patient_id={patient_id}")
    print(f"event_id={event_id}")

    raw_results = retrieve_section_contexts(patient_id=patient_id, event_id=event_id)
    _assert_scoped_results(raw_results, patient_id, event_id)

    contexts = build_section_context_text(raw_results)
    for section_name in SECTION_QUERIES:
        print()
        print(f"Sezione: {section_name}")
        section_results = raw_results.get(section_name, [])
        if not section_results:
            print("- Nessun risultato.")
        for result_index, result in enumerate(section_results, start=1):
            metadata = result.get("metadata", {})
            print(
                f"- result={result_index} "
                f"entry_index={metadata.get('entry_index')} "
                f"note_datetime={metadata.get('note_datetime')} "
                f"score={result.get('score')} "
                f"score_reason={result.get('score_reason')}"
            )
        context = contexts.get(section_name, "")
        print(f"Lunghezza contesto: {len(context)}")
        print("Preview:")
        print(context[:PREVIEW_CHARS])


def _assert_scoped_results(
    section_results: dict[str, list[dict[str, Any]]],
    patient_id: str,
    event_id: str,
) -> None:
    for section_name, results in section_results.items():
        for result in results:
            metadata = result.get("metadata", {})
            if metadata.get("patient_id") != patient_id or metadata.get("event_id") != event_id:
                raise AssertionError(
                    f"Risultato fuori scope nella sezione {section_name}: "
                    f"atteso patient_id={patient_id}, event_id={event_id}; "
                    f"ottenuto patient_id={metadata.get('patient_id')}, event_id={metadata.get('event_id')}"
                )


if __name__ == "__main__":
    main()
