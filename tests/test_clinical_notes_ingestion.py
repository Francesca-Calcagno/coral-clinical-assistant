import json

import pytest

from app.rag.clinical_notes_ingestion import (
    build_clinical_notes_index,
    clean_clinical_note_text,
    extract_event_code,
    load_patient_event_index,
    load_raw_clinical_note_documents,
)
from app.rag.clinical_notes_retriever import retrieve_patient_clinical_notes


def test_extract_event_code():
    assert extract_event_code("Evento N: GSO_2021008784") == "GSO_2021008784"
    assert extract_event_code("abc Evento   N:   GSO_2022004399 xyz") == "GSO_2022004399"
    assert extract_event_code("Paziente TESTO TEST\nEvento N: GSO_2022003045") == "GSO_2022003045"


def test_patient_event_index_contains_new_events():
    index = load_patient_event_index()

    assert "GSO_2021008784" in index
    assert "GSO_2022004399" in index
    assert "GSO_2022003045" in index


def test_raw_documents_are_linked_by_event_code_not_name(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "Cardiologia_Ragusa.txt").write_text(
        "Paziente: TESTO TEST\nEvento N: GSO_2021008784\nData 18/10/2021 15:00 decorso clinico",
        encoding="utf-8",
    )

    documents = load_raw_clinical_note_documents(str(raw_dir))

    assert len(documents) == 1
    metadata = documents[0]["metadata"]
    assert metadata["patient_id"] == "P_RAG_CARD_001"
    assert metadata["event_id"] == "EVT-2021-08784"
    assert metadata["event_code"] == "GSO_2021008784"
    assert metadata["patient_id"] != "TESTO TEST"


def test_event_code_is_extracted_before_cleaning_and_headers_removed_from_chunks(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "Cardiologia_Ragusa.txt").write_text(
        "\n".join(
            [
                "REGIONE SICILIA",
                "AZIENDA DEMO",
                "Cardiologia Ragusa",
                "Direttore:",
                "Evento N: GSO_2021008784 Del 18/10/2021 Paziente: TESTO TEST",
                "C.F.: TSTTST90A01C351C Nato il: 01/01/1990 Nato a: CATANIA",
                "Telefono: Indirizzo: via test, Milano",
                "ALLERGIE:nega ALERT ORGANISM:",
                "Diario Medico",
                "Pagina 1 di 59",
                "Data 18/10/2021 15:00",
                "Descrizione",
                "Decorso clinico con terapia e complicanze.",
            ]
        ),
        encoding="utf-8",
    )

    index = build_clinical_notes_index(str(raw_dir))

    assert index
    chunk_text = index[0]["text"]
    assert index[0]["metadata"]["event_code"] == "GSO_2021008784"
    assert "REGIONE SICILIA" not in chunk_text
    assert "AZIENDA DEMO" not in chunk_text
    assert "Evento N:" not in chunk_text
    assert "TESTO TEST" not in chunk_text
    assert "C.F.:" not in chunk_text
    assert "Diario Medico" not in chunk_text
    assert "Pagina 1 di 59" not in chunk_text
    assert "Decorso clinico con terapia e complicanze." in chunk_text


def test_clean_clinical_note_text_keeps_data_lines():
    cleaned = clean_clinical_note_text(
        "REGIONE SICILIA\n"
        "Evento N: GSO_2021008784 Del 18/10/2021 Paziente: TESTO TEST\n"
        "Data 18/10/2021 15:00\n"
        "Descrizione clinica rilevante\n"
        "Pagina 1 di 59\n"
    )

    assert "Data 18/10/2021 15:00" in cleaned
    assert "Descrizione clinica rilevante" in cleaned
    assert "REGIONE SICILIA" not in cleaned
    assert "Evento N:" not in cleaned
    assert "Pagina 1 di 59" not in cleaned


def test_missing_event_code_is_not_indexed(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "missing.txt").write_text("Paziente: TESTO TEST\nData 01/01/2022 10:00 nota", encoding="utf-8")

    with pytest.warns(RuntimeWarning, match="eventCode non trovato"):
        documents = load_raw_clinical_note_documents(str(raw_dir))

    assert documents == []


def test_unknown_event_code_is_not_indexed(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "unknown.txt").write_text("Evento N: GSO_2099999999\nData 01/01/2022 10:00 nota", encoding="utf-8")

    with pytest.warns(RuntimeWarning, match="eventCode non presente"):
        documents = load_raw_clinical_note_documents(str(raw_dir))

    assert documents == []


def test_retriever_filters_by_patient_and_event(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "card.txt").write_text(
        "Evento N: GSO_2021008784\nData 18/10/2021 15:00 decorso clinico cardiologico",
        encoding="utf-8",
    )
    (raw_dir / "med.txt").write_text(
        "Evento N: GSO_2022004399\nData 18/05/2022 18:44 decorso clinico respiratorio",
        encoding="utf-8",
    )
    index = build_clinical_notes_index(str(raw_dir))

    results = retrieve_patient_clinical_notes(
        patient_id="P_RAG_CARD_001",
        event_id="EVT-2021-08784",
        query="decorso clinico",
        index=index,
    )

    assert results
    assert all(result["metadata"]["patient_id"] == "P_RAG_CARD_001" for result in results)
    assert all(result["metadata"]["event_id"] == "EVT-2021-08784" for result in results)


def test_duplicate_event_code_is_error(tmp_path):
    patients = [
        {
            "content": {
                "patient": {"id": "PAT-1", "internalId": "P1", "name": "A", "surname": "B"},
                "event": {"patientId": "P1", "eventId": "EVT-1", "eventCode": "GSO_1"},
            }
        },
        {
            "content": {
                "patient": {"id": "PAT-2", "internalId": "P2", "name": "C", "surname": "D"},
                "event": {"patientId": "P2", "eventId": "EVT-2", "eventCode": "GSO_1"},
            }
        },
    ]
    patients_path = tmp_path / "patients.json"
    patients_path.write_text(json.dumps(patients), encoding="utf-8")

    with pytest.raises(ValueError, match="eventCode duplicato"):
        load_patient_event_index(str(patients_path))
