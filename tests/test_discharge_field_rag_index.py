from app.rag.discharge_field_rag_index import (
    build_discharge_field_rag_index,
    field_rag_index_to_dicts,
    filter_field_rag_index_by_patient_event,
)


def test_build_field_rag_index_creates_semantic_chunks_from_raw_notes(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "card.txt").write_text(
        "\n".join(
            [
                "Evento N: GSO_2021008784",
                "Data 18/10/2021 15:00",
                "Decorso clinico: paziente stabile.",
                "ECG: ritmo sinusale.",
                "Ecocardiogramma: FE 45%.",
                "Creatinina in dimissione: 1.3",
            ]
        ),
        encoding="utf-8",
    )

    index = build_discharge_field_rag_index(str(raw_dir))
    categories = {chunk.clinical_category for chunk in index}
    target_keys = {chunk.target_key for chunk in index}

    assert {"course", "ecg", "echocardiogram", "blood_tests"} <= categories
    assert "performed_exams.ecg" in target_keys
    assert "performed_exams.echocardiogram" in target_keys
    assert "blood_tests.creatinine_discharge" in target_keys
    assert all(chunk.metadata["patient_id"] == "P_RAG_CARD_001" for chunk in index)
    assert all(chunk.metadata["event_id"] == "EVT-2021-08784" for chunk in index)


def test_filter_field_rag_index_by_patient_event_keeps_scope():
    index = [
        {
            "text": "ECG paziente A",
            "metadata": {"patient_id": "P1", "event_id": "E1"},
            "clinical_category": "ecg",
        },
        {
            "text": "ECG paziente B",
            "metadata": {"patient_id": "P2", "event_id": "E2"},
            "clinical_category": "ecg",
        },
    ]

    scoped = filter_field_rag_index_by_patient_event(index, "P1", "E1")

    assert len(scoped) == 1
    assert scoped[0]["text"] == "ECG paziente A"


def test_field_rag_index_to_dicts_preserves_chunk_shape(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "card.txt").write_text(
        "Evento N: GSO_2021008784\nData 18/10/2021 15:00\nECG: ritmo sinusale.",
        encoding="utf-8",
    )

    as_dicts = field_rag_index_to_dicts(build_discharge_field_rag_index(str(raw_dir)))

    assert as_dicts
    assert as_dicts[0]["clinical_category"] == "ecg"
    assert as_dicts[0]["target_key"] == "performed_exams.ecg"
    assert as_dicts[0]["metadata"]["semantic_chunk_index"] == 0
