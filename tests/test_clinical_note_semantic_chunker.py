from app.rag.clinical_note_semantic_chunker import (
    chunk_clinical_note_entry_semantically,
    classify_clinical_text,
)


def test_semantic_chunker_separates_ecg_echo_blood_tests_course_and_therapy():
    entry = {
        "metadata": {"patient_id": "P1", "event_id": "E1", "event_code": "GSO_TEST"},
        "text": """
Data 01/01/2026 10:00
Descrizione
Decorso clinico: paziente stabile, apiretico, in compenso.
ECG: ritmo sinusale, alterazioni aspecifiche della ripolarizzazione.
Ecocardiogramma: FE 45%, IM lieve, non versamento pericardico.
Esami Ematici
Creatinina in dimissione: 1.4
Hb: 12.1
Terapia: si prosegue beta bloccante a domicilio.
""",
    }

    chunks = chunk_clinical_note_entry_semantically(entry)
    categories = [chunk.clinical_category for chunk in chunks]
    by_target = {chunk.target_key: chunk.text for chunk in chunks if chunk.target_key}

    assert "course" in categories
    assert "ecg" in categories
    assert "echocardiogram" in categories
    assert "blood_tests" in categories
    assert "therapy" in categories
    assert by_target["performed_exams.ecg"].startswith("ECG")
    assert by_target["performed_exams.echocardiogram"].startswith("Ecocardiogramma")
    assert "Ecocardiogramma" not in by_target["performed_exams.ecg"]
    assert "ECG:" not in by_target["performed_exams.echocardiogram"]


def test_semantic_chunker_adds_metadata_without_losing_scope():
    entry = {
        "metadata": {"patient_id": "P1", "event_id": "E1", "source_file": "note.txt"},
        "text": "ECG: ritmo sinusale\nEcocardiogramma: FE conservata",
    }

    chunks = chunk_clinical_note_entry_semantically(entry, entry_index=7)

    assert [chunk.metadata["semantic_chunk_index"] for chunk in chunks] == [0, 1]
    assert all(chunk.metadata["patient_id"] == "P1" for chunk in chunks)
    assert all(chunk.metadata["event_id"] == "E1" for chunk in chunks)
    assert all(chunk.metadata["entry_index"] == 7 for chunk in chunks)


def test_semantic_chunker_preserves_target_key_across_related_lines():
    entry = {
        "metadata": {"patient_id": "P1", "event_id": "E1"},
        "text": "ECG: ritmo sinusale\nSi esegue EGA di controllo",
    }

    chunks = chunk_clinical_note_entry_semantically(entry)

    assert len(chunks) == 1
    assert chunks[0].clinical_category == "ecg"
    assert chunks[0].target_key == "performed_exams.ecg"


def test_unknown_heading_after_ecg_does_not_inherit_ecg_category():
    entry = {
        "metadata": {"patient_id": "P1", "event_id": "E1"},
        "text": "ECG: ritmo sinusale\nE.O. torace: crepitii bibasali",
    }

    chunks = chunk_clinical_note_entry_semantically(entry)

    assert [chunk.clinical_category for chunk in chunks] == ["ecg", "general"]
    assert chunks[0].target_key == "performed_exams.ecg"
    assert chunks[1].target_key is None


def test_classify_clinical_text_recognizes_specific_fields():
    assert classify_clinical_text("ECG: ritmo sinusale") == ("ecg", "performed_exams.ecg")
    assert classify_clinical_text("Hb: 11.8") == ("blood_tests", "blood_tests.hemoglobin")
    assert classify_clinical_text("Creatinina in dimissione: 1.2") == (
        "blood_tests",
        "blood_tests.creatinine_discharge",
    )
