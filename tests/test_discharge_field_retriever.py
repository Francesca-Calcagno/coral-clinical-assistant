from app.rag.discharge_field_queries import query_for_target
from app.rag.discharge_field_rag_schema import ClinicalEvidenceChunk, TemplateTarget
from app.rag.discharge_field_retriever import retrieve_evidence_for_target, retrieve_evidence_for_targets


def test_retriever_keeps_ecg_and_echo_separate():
    ecg_target = _target("performed_exams.ecg", "ecg", "ECG")
    echo_target = _target("performed_exams.echocardiogram", "echocardiogram", "Ecocardiogramma")
    index = [
        _chunk("ECG: ritmo sinusale.", "ecg", "performed_exams.ecg"),
        _chunk("Ecocardiogramma: FE 45%.", "echocardiogram", "performed_exams.echocardiogram"),
    ]

    ecg_evidence = retrieve_evidence_for_target(ecg_target, query_for_target(ecg_target), index, "P1", "E1")
    echo_evidence = retrieve_evidence_for_target(echo_target, query_for_target(echo_target), index, "P1", "E1")

    assert len(ecg_evidence.evidence) == 1
    assert ecg_evidence.evidence[0].target_key == "performed_exams.ecg"
    assert "Ecocardiogramma" not in ecg_evidence.evidence[0].text
    assert len(echo_evidence.evidence) == 1
    assert echo_evidence.evidence[0].target_key == "performed_exams.echocardiogram"
    assert "ECG:" not in echo_evidence.evidence[0].text


def test_retriever_filters_patient_event_scope():
    target = _target("performed_exams.ecg", "ecg", "ECG")
    index = [
        _chunk("ECG paziente giusto", "ecg", "performed_exams.ecg", patient_id="P1", event_id="E1"),
        _chunk("ECG paziente sbagliato", "ecg", "performed_exams.ecg", patient_id="P2", event_id="E2"),
    ]

    evidence = retrieve_evidence_for_target(target, query_for_target(target), index, "P1", "E1")

    assert [chunk.text for chunk in evidence.evidence] == ["ECG paziente giusto"]


def test_retrieve_evidence_for_targets_returns_separate_keys():
    targets = [
        _target("performed_exams.ecg", "ecg", "ECG"),
        _target("performed_exams.echocardiogram", "echocardiogram", "Ecocardiogramma"),
    ]
    queries = {target.target_id: query_for_target(target) for target in targets}
    index = [
        _chunk("ECG: ritmo sinusale.", "ecg", "performed_exams.ecg"),
        _chunk("Ecocardiogramma: FE 45%.", "echocardiogram", "performed_exams.echocardiogram"),
    ]

    result = retrieve_evidence_for_targets(targets, queries, index, "P1", "E1")

    assert set(result) == {"performed_exams.ecg", "performed_exams.echocardiogram"}
    assert result["performed_exams.ecg"].evidence[0].clinical_category == "ecg"
    assert result["performed_exams.echocardiogram"].evidence[0].clinical_category == "echocardiogram"


def _target(target_id: str, field_key: str, label: str) -> TemplateTarget:
    return TemplateTarget(
        target_id=target_id,
        kind="field",
        section_key="performed_exams",
        section_title="Esami eseguiti",
        section_type="structured_fields_or_rag",
        source_policy="diagnostic_rag_or_manual",
        field_key=field_key,
        field_label=label,
    )


def _chunk(
    text: str,
    category: str,
    target_key: str,
    patient_id: str = "P1",
    event_id: str = "E1",
) -> ClinicalEvidenceChunk:
    return ClinicalEvidenceChunk(
        text=text,
        metadata={"patient_id": patient_id, "event_id": event_id, "entry_index": 1},
        clinical_category=category,
        target_key=target_key,
    )
