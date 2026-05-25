from app.rag.discharge_field_queries import query_for_target
from app.rag.discharge_field_rag_schema import ClinicalEvidenceChunk, TargetEvidence, TemplateTarget
from app.rag.structured_discharge_template import build_sections_from_structured_template


STRUCTURED_VALUES = {
    "patient_id": "P1",
    "event_id": "E1",
    "event_reason": "Ricovero per dispnea.",
    "adt_status": "dimesso",
    "primary_diagnosis": "Diagnosi strutturata",
    "secondary_diagnoses": "dato non disponibile",
    "surgeries_summary": "dato non disponibile",
}


def test_structured_template_uses_field_evidence_for_ecg_and_echo_without_mixing():
    template = {
        "sections": [
            {
                "key": "performed_exams",
                "title": "Esami eseguiti",
                "section_type": "structured_fields_or_rag",
                "source_policy": "diagnostic_rag_or_manual",
                "fields": [
                    {"key": "ecg", "label": "ECG"},
                    {"key": "echocardiogram", "label": "Ecocardiogramma"},
                ],
            }
        ]
    }
    field_evidence = {
        "performed_exams.ecg": _target_evidence("performed_exams.ecg", "ecg", "ECG: ritmo sinusale."),
        "performed_exams.echocardiogram": _target_evidence(
            "performed_exams.echocardiogram",
            "echocardiogram",
            "Ecocardiogramma: FE 45%.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]
    fields = {field["key"]: field for field in section["fields"]}

    assert fields["ecg"]["source"] == "field_aware_rag"
    assert "ritmo sinusale" in fields["ecg"]["value"]
    assert "FE 45" not in fields["ecg"]["value"]
    assert fields["echocardiogram"]["source"] == "field_aware_rag"
    assert "FE 45" in fields["echocardiogram"]["value"]
    assert "ritmo sinusale" not in fields["echocardiogram"]["value"]


def test_manual_required_section_ignores_field_evidence():
    template = {
        "sections": [
            {
                "key": "monitoring_indications",
                "title": "Indici di tempi di monitoraggio",
                "section_type": "narrative",
                "source_policy": "manual_required",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "monitoring_indications": _target_evidence("monitoring_indications", "course", "Controllare ECG tra 30 giorni.")
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["content"] == "da completare a cura del medico"
    assert section["source"] == "manual_required"
    assert section["requires_completion"] is True


def test_without_field_evidence_legacy_path_still_runs(monkeypatch):
    import app.rag.structured_discharge_template as module

    monkeypatch.setattr(module, "build_rag_values_for_template_placeholders", lambda *args, **kwargs: {"hospital_course": "Decorso legacy"})
    monkeypatch.setattr(module, "synthesize_narrative_section", lambda key, title, values, content: content)
    template = {
        "sections": [
            {
                "key": "clinical_course",
                "title": "Decorso clinico",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            }
        ]
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES)[0]

    assert section["content"] == "Decorso legacy"
    assert section["source"] == "rag"


def _target_evidence(target_id: str, category: str, text: str) -> TargetEvidence:
    field_key = target_id.split(".")[-1] if "." in target_id else None
    target = TemplateTarget(
        target_id=target_id,
        kind="field" if field_key else "section",
        section_key=target_id.split(".")[0],
        section_title="Sezione",
        section_type="narrative",
        source_policy="rag",
        field_key=field_key,
        field_label=field_key,
    )
    return TargetEvidence(
        target=target,
        query=query_for_target(target),
        evidence=(
            ClinicalEvidenceChunk(
                text=text,
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category=category,
                target_key=target_id,
            ),
        ),
    )
