import json
from pathlib import Path

from app.rag.discharge_template_targets import extract_template_targets


def test_extract_targets_from_utic_template_includes_sections_and_fields():
    template = json.loads(Path("templates/discharge_letters_structured/utic.json").read_text(encoding="utf-8"))

    targets = extract_template_targets(template)
    target_ids = {target.target_id for target in targets}

    assert "reason_for_admission" in target_ids
    assert "clinical_course" in target_ids
    assert "performed_exams.ecg" in target_ids
    assert "performed_exams.echocardiogram" in target_ids
    assert "blood_tests.creatinine_discharge" in target_ids
    assert "diagnosis_and_interventions.primary_diagnosis" not in target_ids
    assert "diagnosis_and_interventions.procedures" in target_ids


def test_manual_required_sections_are_not_targets():
    template = json.loads(Path("templates/discharge_letters_structured/cardiologia.json").read_text(encoding="utf-8"))

    targets = extract_template_targets(template)
    target_ids = {target.target_id for target in targets}

    assert "monitoring_indications" not in target_ids
    assert all(target.source_policy != "manual_required" for target in targets)


def test_field_targets_keep_section_context():
    template = json.loads(Path("templates/discharge_letters_structured/utic.json").read_text(encoding="utf-8"))

    target = next(target for target in extract_template_targets(template) if target.target_id == "performed_exams.ecg")

    assert target.kind == "field"
    assert target.section_key == "performed_exams"
    assert target.section_title == "Esami eseguiti"
    assert target.field_key == "ecg"
    assert target.field_label == "ECG"
