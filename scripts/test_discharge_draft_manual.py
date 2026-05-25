"""Debug manuale della baseline legacy di bozza dimissione.

Non chiama Claude, Anthropic, MCP live, FastAPI o /query. Non usa i template
Markdown rimossi: la struttura ufficiale resta nei JSON strutturati.
"""

from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.rag.discharge_draft_builder import (
    build_structured_values,
    generate_discharge_draft,
    load_patient_event_record,
)


OUTPUT_DIR = Path("outputs/discharge_drafts")
DEBUG_DIR = OUTPUT_DIR / "debug"
CLEAN_DIR = OUTPUT_DIR / "clean"
PREVIEW_CHARS = 4000

CASES = [
    {
        "title": "Cardiologia",
        "event_code": "GSO_2021008784",
        "debug_file": "cardiologia_ragusa_draft_debug.md",
        "clean_file": "cardiologia_ragusa_draft_clean.md",
    },
    {
        "title": "Medicina",
        "event_code": "GSO_2022004399",
        "debug_file": "medicina_generale_draft_debug.md",
        "clean_file": "medicina_generale_draft_clean.md",
    },
    {
        "title": "UTIC",
        "event_code": "GSO_2022003045",
        "debug_file": "utic_ragusa_draft_debug.md",
        "clean_file": "utic_ragusa_draft_clean.md",
    },
]


def main() -> None:
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    print("Bozze lettere di dimissione - debug manuale")
    print(f"Output dir: {OUTPUT_DIR.resolve()}")

    for case in CASES:
        record = load_patient_event_record(event_code=case["event_code"])
        structured_values = build_structured_values(record)
        debug_draft = generate_discharge_draft(event_code=case["event_code"], include_sources=True)
        clean_draft = generate_discharge_draft(event_code=case["event_code"], include_sources=False)
        debug_path = DEBUG_DIR / case["debug_file"]
        clean_path = CLEAN_DIR / case["clean_file"]
        debug_path.write_text(debug_draft, encoding="utf-8")
        clean_path.write_text(clean_draft, encoding="utf-8")

        print()
        print("=" * 80)
        print(case["title"])
        print(f"event_code={case['event_code']}")
        print(f"department={structured_values['department']}")
        print("template_source=legacy_internal_fallback")
        print(f"debug_saved_to={debug_path}")
        print(f"clean_saved_to={clean_path}")
        print("Clean preview:")
        print(clean_draft[:PREVIEW_CHARS])


if __name__ == "__main__":
    main()
