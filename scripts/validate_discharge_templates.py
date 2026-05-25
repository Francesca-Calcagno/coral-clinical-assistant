"""Validate structured discharge-letter JSON templates."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.rag.structured_discharge_template import render_template_markdown_from_json


TEMPLATES_DIR = Path("templates/discharge_letters_structured")
REQUIRED_SECTION_KEYS = {"key", "title", "section_type", "source_policy"}
THERAPY_SECTION_TITLES = {
    "prosegue_terapia_domiciliare_con",
    "aggiunge",
    "si_consiglia",
}
THERAPY_KEY_TERMS = {
    "prosegue",
    "terapia_domiciliare",
    "aggiunge",
    "si_consiglia",
}
DRUG_OR_DOSAGE_TERMS = {
    "zofenopril",
    "lansoprazolo",
    "moduretic",
    "lixiana",
    "tegretol",
    "amlodipina",
    "inderal",
    "lasix",
    "canreonato",
    "quetiapina",
    "uracidina",
}


def validate_template_file(path: str | Path) -> list[str]:
    path = Path(path)
    errors: list[str] = []
    try:
        template = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{path}: invalid_json: {exc}"]

    sections = template.get("sections")
    if not isinstance(sections, list):
        return [f"{path}: sections must be a list"]

    section_keys: set[str] = set()
    section_titles: list[str] = []
    for index, section in enumerate(sections):
        if not isinstance(section, dict):
            errors.append(f"{path}: section[{index}] must be an object")
            continue

        missing = sorted(key for key in REQUIRED_SECTION_KEYS if not section.get(key))
        if missing:
            errors.append(f"{path}: section[{index}] missing required values: {', '.join(missing)}")

        key = str(section.get("key", "")).strip()
        title = str(section.get("title", "")).strip()
        normalized_title = _normalize(title)
        if key in section_keys:
            errors.append(f"{path}: duplicate section key: {key}")
        section_keys.add(key)
        section_titles.append(title)

        if normalized_title in THERAPY_SECTION_TITLES or key in THERAPY_KEY_TERMS:
            errors.append(f"{path}: therapy content interpreted as section: {title or key}")
        if _looks_like_drug_or_dosage(key):
            errors.append(f"{path}: drug/dosage interpreted as section key: {key}")

        fields = section.get("fields", [])
        if fields is None:
            fields = []
        if not isinstance(fields, list):
            errors.append(f"{path}: section {key or index} fields must be a list")
            continue

        field_keys: set[str] = set()
        for field_index, field in enumerate(fields):
            if not isinstance(field, dict):
                errors.append(f"{path}: section {key or index} field[{field_index}] must be an object")
                continue
            field_key = str(field.get("key", "")).strip()
            if not field_key:
                errors.append(f"{path}: section {key or index} field[{field_index}] missing key")
            if field_key in field_keys:
                errors.append(f"{path}: duplicate field key in section {key or index}: {field_key}")
            field_keys.add(field_key)
            if _looks_like_drug_or_dosage(field_key):
                errors.append(f"{path}: drug/dosage interpreted as field key: {field_key}")

    preview = render_template_markdown_from_json(template)
    preview_titles = _markdown_section_titles(preview)
    if preview_titles != section_titles:
        errors.append(f"{path}: Markdown preview sections do not match JSON sections")
    if any(title.startswith("-") for title in preview_titles):
        errors.append(f"{path}: field rendered as Markdown heading")

    return errors


def validate_templates(paths: list[str | Path] | None = None) -> list[str]:
    template_paths = [Path(path) for path in paths] if paths else sorted(TEMPLATES_DIR.glob("*.json"))
    errors: list[str] = []
    for path in template_paths:
        errors.extend(validate_template_file(path))
    return errors


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    errors = validate_templates(args or None)
    if errors:
        for error in errors:
            print(error)
        return 1
    print("Structured discharge templates valid.")
    return 0


def _markdown_section_titles(markdown: str) -> list[str]:
    return [
        match.group(1).strip()
        for match in re.finditer(r"^##\s+(.+?)\s*$", markdown, flags=re.MULTILINE)
    ]


def _looks_like_drug_or_dosage(value: str) -> bool:
    normalized = _normalize(value)
    if any(term in normalized for term in DRUG_OR_DOSAGE_TERMS):
        return True
    return bool(re.search(r"\b\d+(?:[,.]\d+)?\s*(?:mg|mcg|g|ml|ui|cp|cpr|cps)\b", normalized))


def _normalize(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    return re.sub(r"_+", "_", normalized)


if __name__ == "__main__":
    raise SystemExit(main())
