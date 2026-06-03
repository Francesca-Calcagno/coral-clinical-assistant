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


def test_narrative_sections_without_fields_generate_section_aware_subtargets():
    template = {
        "sections": [
            {
                "key": "accesso_reparto",
                "title": "Accesso in reparto",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            },
            {
                "key": "sintesi_decorso",
                "title": "Sintesi del decorso",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            },
            {
                "key": "prognosis",
                "title": "Prognosi",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            },
        ]
    }

    targets = extract_template_targets(template)
    target_ids = {target.target_id for target in targets}

    assert len(targets) > 3
    assert "accesso_reparto.initial_symptoms" in target_ids
    assert "accesso_reparto.acute_picture" in target_ids
    assert "sintesi_decorso.clinical_evolution" in target_ids
    assert "sintesi_decorso.complications" in target_ids
    assert "prognosis.hospital_outcome" in target_ids
    assert "prognosis.explicit_prognosis" in target_ids


def test_target_expansion_works_for_new_non_hardcoded_section_names():
    template = {
        "sections": [
            {
                "key": "post_op_story",
                "title": "Decorso post-operatorio",
                "section_type": "narrative",
                "source_policy": "rag_or_manual",
                "fields": [],
            },
            {
                "key": "trauma_history",
                "title": "Anamnesi traumatologica",
                "section_type": "narrative",
                "source_policy": "rag_or_manual",
                "fields": [],
            },
        ]
    }

    target_ids = {target.target_id for target in extract_template_targets(template)}

    assert "post_op_story.hospital_course" in target_ids
    assert "post_op_story.relevant_procedures" in target_ids
    assert "trauma_history.remote_history" in target_ids
    assert "trauma_history.previous_admissions" in target_ids
