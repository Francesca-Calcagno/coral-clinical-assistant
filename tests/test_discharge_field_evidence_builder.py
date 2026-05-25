import json
from pathlib import Path

from app.rag.discharge_field_evidence_builder import build_evidence_for_structured_template, field_evidence_summary


def test_evidence_builder_produces_separate_template_targets(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "utic.txt").write_text(
        "\n".join(
            [
                "Evento N: GSO_2022003045",
                "Data 10/03/2026 09:00",
                "ECG: tachicardia ventricolare.",
                "Ecocardiogramma: FE severamente ridotta.",
                "Creatinina in dimissione: 2.2",
            ]
        ),
        encoding="utf-8",
    )
    template = json.loads(Path("templates/discharge_letters_structured/utic.json").read_text(encoding="utf-8"))

    evidence = build_evidence_for_structured_template(template, "P_RAG_UTIC_001", "EVT-2022-03045", raw_dir=str(raw_dir))

    assert "performed_exams.ecg" in evidence
    assert "performed_exams.echocardiogram" in evidence
    assert "blood_tests.creatinine_discharge" in evidence
    assert "monitoring_indications" not in evidence
    assert evidence["performed_exams.ecg"].evidence[0].target_key == "performed_exams.ecg"
    assert evidence["performed_exams.echocardiogram"].evidence[0].target_key == "performed_exams.echocardiogram"
    assert field_evidence_summary(evidence)["targets_with_evidence"] >= 3


def test_evidence_builder_returns_empty_evidence_when_no_matching_patient_event(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "utic.txt").write_text(
        "Evento N: GSO_2022003045\nData 10/03/2026 09:00\nECG: tachicardia ventricolare.",
        encoding="utf-8",
    )
    template = json.loads(Path("templates/discharge_letters_structured/utic.json").read_text(encoding="utf-8"))

    evidence = build_evidence_for_structured_template(template, "P_UNKNOWN", "E_UNKNOWN", raw_dir=str(raw_dir))

    assert evidence
    assert all(not item.evidence for item in evidence.values())
