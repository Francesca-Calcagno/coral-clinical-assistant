"""Debug manuale delle bozze sintetizzate della baseline legacy.

Usa la fase LLM opzionale isolata. Non chiama /query, FastAPI o MCP live. Non
usa i template Markdown rimossi.
"""

from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.rag.discharge_narrative_synthesizer import generate_synthesized_discharge_draft
from app.rag.discharge_draft_builder import generate_discharge_draft


OUTPUT_ROOT = Path("outputs/discharge_drafts")
DEBUG_DIR = OUTPUT_ROOT / "debug"
CLEAN_DIR = OUTPUT_ROOT / "clean"
SYNTHESIZED_DIR = OUTPUT_ROOT / "synthesized"
PREVIEW_CHARS = 4000

CASES = [
    {
        "title": "Cardiologia",
        "event_code": "GSO_2021008784",
        "debug_file": "cardiologia_ragusa_draft_debug.md",
        "clean_file": "cardiologia_ragusa_draft_clean.md",
        "synthesized_file": "cardiologia_ragusa_draft_synthesized.md",
    },
    {
        "title": "Medicina",
        "event_code": "GSO_2022004399",
        "debug_file": "medicina_generale_draft_debug.md",
        "clean_file": "medicina_generale_draft_clean.md",
        "synthesized_file": "medicina_generale_draft_synthesized.md",
    },
    {
        "title": "UTIC",
        "event_code": "GSO_2022003045",
        "debug_file": "utic_ragusa_draft_debug.md",
        "clean_file": "utic_ragusa_draft_clean.md",
        "synthesized_file": "utic_ragusa_draft_synthesized.md",
    },
]


def main() -> None:
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    SYNTHESIZED_DIR.mkdir(parents=True, exist_ok=True)
    print("Bozze sintetizzate lettere di dimissione - debug manuale")
    print(f"Output dir: {OUTPUT_ROOT.resolve()}")

    for case in CASES:
        debug_draft = generate_discharge_draft(event_code=case["event_code"], include_sources=True)
        clean_draft = generate_discharge_draft(event_code=case["event_code"], include_sources=False)
        synthesized_draft = generate_synthesized_discharge_draft(event_code=case["event_code"])
        debug_path = DEBUG_DIR / case["debug_file"]
        clean_path = CLEAN_DIR / case["clean_file"]
        synthesized_path = SYNTHESIZED_DIR / case["synthesized_file"]
        debug_path.write_text(debug_draft, encoding="utf-8")
        clean_path.write_text(clean_draft, encoding="utf-8")
        synthesized_path.write_text(synthesized_draft, encoding="utf-8")

        print()
        print("=" * 80)
        print(case["title"])
        print(f"event_code={case['event_code']}")
        print(f"debug_saved_to={debug_path}")
        print(f"clean_saved_to={clean_path}")
        print(f"synthesized_saved_to={synthesized_path}")
        print("Synthesized preview:")
        print(synthesized_draft[:PREVIEW_CHARS])


if __name__ == "__main__":
    main()
