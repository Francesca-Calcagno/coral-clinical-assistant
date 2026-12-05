import json
from pathlib import Path

import pytest

from app.rag.loader import load_document_text
from app.rag.structured_template_extractor import extract_structured_template_from_text


MEDICINA_PDF = Path("documents/discharge_letters/medicina/Medicina_1.pdf")
CARDIOLOGIA_PDF = Path("documents/discharge_letters/cardiologia/Cardiologia_1.pdf")


@pytest.mark.skipif(
    not MEDICINA_PDF.is_file(),
    reason="Synthetic local Medicina PDF fixture is not tracked and is unavailable in this checkout.",
)
def test_medicina_example_extracts_monitoring_and_single_therapy_section():
    template = _extract("medicina", "documents/discharge_letters/medicina/Medicina_1.pdf")
    keys = _section_keys(template)

    assert "monitoring_indications" in keys
    assert "recommended_therapy" in keys
    assert "home_therapy" not in keys
    assert "additional_therapy" not in keys
    assert "prosegue_terapia_domiciliare_con" not in keys
    assert "aggiunge" not in keys


@pytest.mark.skipif(
    not CARDIOLOGIA_PDF.is_file(),
    reason="Synthetic local Cardiologia PDF fixture is not tracked and is unavailable in this checkout.",
)
def test_cardiologia_example_extracts_monitoring_indications():
    template = _extract("cardiologia", "documents/discharge_letters/cardiologia/Cardiologia_1.pdf")
    section = _section_by_key(template, "monitoring_indications")

    assert section["title"] == "Indici di tempi di monitoraggio"
    assert section["section_type"] == "narrative"
    assert section["source_policy"] == "manual_required"
    assert section["fields"] == []


@pytest.mark.skipif(
    not MEDICINA_PDF.is_file(),
    reason="Synthetic local Medicina PDF fixture is not tracked and is unavailable in this checkout.",
)
def test_medicina_therapy_content_does_not_create_sections_or_fields():
    template = _extract("medicina", "documents/discharge_letters/medicina/Medicina_1.pdf")
    section_keys = set(_section_keys(template))
    field_keys = {field["key"] for section in template["sections"] for field in section.get("fields", [])}
    forbidden_terms = {
        "prosegue",
        "aggiunge",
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
        "ecn",
        "uracidina",
        "30_mg",
        "10mg",
        "cpr",
        "cps",
    }

    assert section_keys.isdisjoint(forbidden_terms)
    assert field_keys.isdisjoint(forbidden_terms)
    assert not field_keys


def test_structured_json_outputs_include_expected_medicina_and_cardiologia_sections():
    medicina = _load_json_template("medicina")
    cardiologia = _load_json_template("cardiologia")

    assert "monitoring_indications" in _section_keys(medicina)
    assert "monitoring_indications" in _section_keys(cardiologia)
    assert "recommended_therapy" in _section_keys(medicina)
    assert "home_therapy" not in _section_keys(medicina)
    assert "additional_therapy" not in _section_keys(medicina)


def test_utic_structured_json_is_not_changed_by_general_therapy_rules():
    utic = _load_json_template("utic")

    assert _section_keys(utic) == [
        "diagnosis_and_interventions",
        "risk_factors",
        "reason_for_admission",
        "cardiovascular_history",
        "comorbidities",
        "drug_intolerances_allergies",
        "clinical_course",
        "clinical_status",
        "performed_exams",
        "blood_tests",
        "follow_up",
    ]


def _extract(department: str, path: str) -> dict:
    return extract_structured_template_from_text(load_document_text(Path(path)), department)


def _load_json_template(department: str) -> dict:
    path = Path("templates/discharge_letters_structured") / f"{department}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _section_keys(template: dict) -> list[str]:
    return [section["key"] for section in template["sections"]]


def _section_by_key(template: dict, key: str) -> dict:
    for section in template["sections"]:
        if section["key"] == key:
            return section
    raise AssertionError(f"Section not found: {key}")
