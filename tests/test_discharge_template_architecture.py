import asyncio
import importlib.util
import json
import re
from pathlib import Path

import pytest

from app.rag import discharge_draft_builder
from app.rag.structured_discharge_template import render_template_markdown_from_json
from app.services import discharge_service
from scripts.validate_discharge_templates import validate_template_file, validate_templates


def test_style_rag_component_is_not_available_to_discharge_workflow():
    assert importlib.util.find_spec("app.rag.style_retriever") is None


def test_legacy_clinical_rag_baseline_remains_available():
    assert "Legacy baseline" in (discharge_draft_builder.__doc__ or "")
    assert callable(discharge_draft_builder.build_rag_values_for_template_placeholders)
    assert callable(discharge_draft_builder.build_rag_section_values)


def test_no_official_markdown_templates_remain():
    templates_dir = Path("templates/discharge_letters")

    assert not [path for path in templates_dir.glob("*.md") if path.name != "README.md"]


def test_legacy_baseline_does_not_read_official_markdown_templates(monkeypatch):
    def fail_if_markdown_loader_is_used(*args, **kwargs):
        raise AssertionError("Official Markdown templates must not be loaded")

    monkeypatch.setattr(discharge_draft_builder, "load_discharge_template", fail_if_markdown_loader_is_used)
    monkeypatch.setattr(discharge_draft_builder, "load_discharge_template_info", fail_if_markdown_loader_is_used)

    draft = discharge_draft_builder.generate_discharge_draft(
        event_code="GSO_2021008784",
        include_sources=False,
    )

    assert draft.startswith("# Lettera di dimissione")
    assert "GSO_2021008784" in draft


def test_discharge_workflow_uses_structured_json_template_not_markdown(monkeypatch):
    markdown_loader_called = False

    def fail_if_markdown_loader_is_used(*args, **kwargs):
        nonlocal markdown_loader_called
        markdown_loader_called = True
        raise AssertionError("Markdown template loader must not be used by discharge workflow")

    template_json = {
        "department_key": "cardiologia",
        "title": "Lettera JSON",
        "sections": [
            {
                "key": "recommended_therapy",
                "title": "Terapia consigliata",
                "section_type": "prescriptive",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ],
    }
    record = {
        "content": {
            "patient": {"name": "Ada", "surname": "Json", "internalId": "P_JSON"},
            "event": {
                "patientId": "P_JSON",
                "eventId": "EVT_JSON",
                "eventCode": "GSO_2026999999",
                "uoDescription": "Cardiologia Ragusa",
                "diagnosis": {"primary": "Diagnosi"},
                "adt": {"status": "dimesso"},
            },
        }
    }

    monkeypatch.setattr(discharge_draft_builder, "load_discharge_template_info", fail_if_markdown_loader_is_used)
    monkeypatch.setattr(discharge_draft_builder, "load_discharge_template", fail_if_markdown_loader_is_used)
    monkeypatch.setattr(discharge_draft_builder, "generate_discharge_draft", fail_if_markdown_loader_is_used)
    monkeypatch.setattr(discharge_service, "load_patient_event_record", lambda **kwargs: record)
    monkeypatch.setattr(
        discharge_service,
        "load_structured_discharge_template_info",
        lambda department: {
            "template": template_json,
            "template_path": "templates/discharge_letters_structured/cardiologia.json",
            "template_key": "cardiologia",
            "template_type": "structured_json",
            "template_source": "structured_json",
            "is_fallback": False,
        },
    )

    result = asyncio.run(
        discharge_service.handle_discharge_draft_request(
            "Genera lettera per GSO_2026999999",
            doctor_id="DOC-1",
        )
    )

    assert markdown_loader_called is False
    assert result["draft_json"]["template_source"] == "structured_json"
    assert result["draft_json"]["template_path"].endswith("cardiologia.json")
    assert result["draft_json"]["sections"]
    assert result["draft_markdown"]
    assert "## Terapia consigliata" in result["draft_markdown"]


def test_markdown_preview_is_generated_from_json_and_matches_sections():
    template_json = {
        "title": "Preview",
        "sections": [
            {"key": "narrative", "title": "Sezione narrativa", "section_type": "narrative", "source_policy": "manual_required", "fields": []},
            {
                "key": "risk",
                "title": "Fattori di rischio",
                "section_type": "field_group",
                "source_policy": "structured_or_manual",
                "fields": [
                    {"key": "smoking", "label": "Fumo"},
                    {"key": "hypertension", "label": "Ipertensione"},
                ],
            },
        ],
    }

    preview = render_template_markdown_from_json(template_json)
    headings = re.findall(r"^##\s+(.+?)$", preview, flags=re.MULTILINE)

    assert headings == ["Sezione narrativa", "Fattori di rischio"]
    assert "- Fumo: {smoking}" in preview
    assert "- Ipertensione: {hypertension}" in preview
    assert "## Fumo" not in preview
    assert "## Ipertensione" not in preview


def test_actual_structured_templates_validate():
    assert validate_templates() == []


def test_validator_rejects_therapy_content_as_sections_or_fields(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(
        json.dumps(
            {
                "department_key": "bad",
                "title": "Bad",
                "sections": [
                    {
                        "key": "prosegue_terapia_domiciliare_con",
                        "title": "Prosegue terapia domiciliare con",
                        "section_type": "narrative",
                        "source_policy": "manual_required",
                        "fields": [{"key": "zofenopril_30_mg", "label": "Zofenopril 30 mg"}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    errors = validate_template_file(path)

    assert any("therapy content interpreted as section" in error for error in errors)
    assert any("drug/dosage interpreted as field key" in error for error in errors)
