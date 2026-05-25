"""Estrae template JSON strutturati da lettere di dimissione esempio.

Le lettere esempio in documents/discharge_letters/ definiscono struttura,
sezioni e ordine; i diari clinici non vengono letti da questo script.
Eventuali preview Markdown devono derivare dal JSON strutturato generato.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.rag.loader import SUPPORTED_EXTENSIONS, load_document_text
from app.rag.structured_discharge_template import render_template_markdown_from_json
from app.rag.structured_template_extractor import extract_structured_template_from_text, save_structured_template


SOURCE_DIR = Path("documents/discharge_letters")
OUTPUT_DIR = Path("templates/discharge_letters_structured")


def extract_discharge_templates(
    source_dir: str | Path = SOURCE_DIR,
    output_dir: str | Path = OUTPUT_DIR,
) -> list[dict[str, Any]]:
    source_root = Path(source_dir)
    template_root = Path(output_dir)
    templates_parent = template_root.parent

    templates_created = not templates_parent.exists()
    output_created = not template_root.exists()
    template_root.mkdir(parents=True, exist_ok=True)

    reports: list[dict[str, Any]] = []
    if not source_root.exists():
        return [
            {
                "source_file": None,
                "department_key": None,
                "template_path": None,
                "sections_detected": 0,
                "warnings": [f"source_dir_not_found: {source_root}"],
                "templates_created": templates_created,
                "output_created": output_created,
            }
        ]

    files = sorted(
        file
        for file in source_root.rglob("*")
        if file.is_file() and file.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    grouped_files: dict[str, list[Path]] = defaultdict(list)
    for file in files:
        grouped_files[_department_key_for_file(file, source_root)].append(file)

    for department_key, department_files in sorted(grouped_files.items()):
        source_file = department_files[0]
        warnings: list[str] = []
        if len(department_files) > 1:
            warnings.append(
                f"multiple_examples_for_department: using {source_file.name}, skipped {len(department_files) - 1}"
            )

        text = load_document_text(source_file)
        if not text:
            reports.append(
                {
                    "source_file": str(source_file),
                    "department_key": department_key,
                    "template_path": None,
                    "sections_detected": 0,
                    "warnings": warnings + ["empty_or_unreadable_text"],
                    "templates_created": templates_created,
                    "output_created": output_created,
                }
            )
            continue

        template = extract_structured_template_from_text(
            text,
            department_key,
            title=_title_for_department(department_key),
        )
        template_path = save_structured_template(template, template_root / f"{department_key}.json")
        preview_path = template_root / f"{department_key}.preview.md"
        preview_path.write_text(render_template_markdown_from_json(template) + "\n", encoding="utf-8")
        reports.append(
            {
                "source_file": str(source_file),
                "department_key": department_key,
                "template_path": str(template_path),
                "preview_path": str(preview_path),
                "sections_detected": _count_sections(template),
                "warnings": warnings,
                "templates_created": templates_created,
                "output_created": output_created,
            }
        )

    if not reports:
        reports.append(
            {
                "source_file": None,
                "department_key": None,
                "template_path": None,
                "sections_detected": 0,
                "warnings": ["no_supported_documents_found"],
                "templates_created": templates_created,
                "output_created": output_created,
            }
        )

    return reports


def main() -> None:
    reports = extract_discharge_templates()
    for report in reports:
        print("-" * 80)
        print(f"source_file: {report['source_file']}")
        print(f"department_key: {report['department_key']}")
        print(f"template_path: {report['template_path']}")
        print(f"sections_detected: {report['sections_detected']}")
        print(f"templates_dir_created: {report['output_created']}")
        warnings = report.get("warnings") or []
        print(f"warnings: {', '.join(warnings) if warnings else 'nessuno'}")


def _department_key_for_file(file: Path, source_root: Path) -> str:
    relative = file.relative_to(source_root)
    if len(relative.parts) > 1:
        return _slugify(relative.parts[0])
    return _slugify(file.stem)


def _count_sections(template: dict[str, Any] | str) -> int:
    if isinstance(template, dict):
        return len(template.get("sections", []))
    return sum(1 for line in template.splitlines() if line.startswith("## "))


def _title_for_department(department_key: str) -> str:
    if department_key == "cardiologia":
        return "Lettera di dimissione cardiologia"
    if department_key == "utic":
        return "Lettera di dimissione cardiologica"
    return "Lettera di dimissione"


def _slugify(value: str) -> str:
    import re

    slug = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    return slug or "template"


if __name__ == "__main__":
    main()
