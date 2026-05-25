from app.rag import clinical_note_sections
from app.rag.clinical_note_sections import (
    build_section_context_text,
    get_patient_clinical_note_sections,
    retrieve_section_contexts,
)
from app.rag.section_queries import SECTION_QUERIES


def test_retrieve_section_contexts_returns_all_section_keys(monkeypatch):
    _patch_section_index(monkeypatch)

    results = retrieve_section_contexts("P_RAG_CARD_001", "EVT-2021-08784")

    assert set(results) == set(SECTION_QUERIES)


def test_retrieve_section_contexts_sections_are_lists(monkeypatch):
    _patch_section_index(monkeypatch, chunks=[])

    results = retrieve_section_contexts("P_RAG_CARD_001", "EVT-2021-08784")

    assert all(isinstance(section_results, list) for section_results in results.values())


def test_retrieve_section_contexts_chunks_respect_patient_and_event(monkeypatch):
    _patch_section_index(monkeypatch)

    results = retrieve_section_contexts("P_RAG_CARD_001", "EVT-2021-08784")

    for section_results in results.values():
        for result in section_results:
            assert result["metadata"]["patient_id"] == "P_RAG_CARD_001"
            assert result["metadata"]["event_id"] == "EVT-2021-08784"


def test_build_section_context_text_returns_strings_and_respects_limit():
    section_results = {
        section_name: [
            {
                "text": "testo clinico " * 50,
                "metadata": {
                    "source_file": "Cardiologia_Ragusa.pdf",
                    "note_datetime": "2021-10-18T15:00:00",
                    "event_code": "GSO_2021008784",
                },
                "score": 3,
            }
        ]
        for section_name in SECTION_QUERIES
    }

    contexts = build_section_context_text(section_results, max_chars_per_section=120)

    assert set(contexts) == set(SECTION_QUERIES)
    assert all(isinstance(context, str) for context in contexts.values())
    assert all(len(context) <= 120 for context in contexts.values())


def test_get_patient_clinical_note_sections_uses_only_defined_sections(monkeypatch):
    _patch_section_index(monkeypatch)

    contexts = get_patient_clinical_note_sections("P_RAG_CARD_001", "EVT-2021-08784")

    assert set(contexts) == set(SECTION_QUERIES)


def test_reason_for_admission_prefers_low_entry_index(monkeypatch):
    chunks = [
        _chunk("motivo ricovero accesso sintomi ingresso ospedale", entry_index=1),
        _chunk("motivo ricovero accesso sintomi ingresso ospedale", entry_index=90),
    ]
    _patch_section_index(monkeypatch, chunks=chunks)

    results = retrieve_section_contexts("P_RAG_CARD_001", "EVT-2021-08784")["reason_for_admission"]

    assert results
    assert results[0]["metadata"]["entry_index"] == 1


def test_discharge_status_prefers_high_entry_index(monkeypatch):
    chunks = [
        _chunk("trasferimento compenso miglioramento", entry_index=1),
        _chunk("trasferimento compenso miglioramento", entry_index=90),
    ]
    _patch_section_index(monkeypatch, chunks=chunks)

    results = retrieve_section_contexts("P_RAG_CARD_001", "EVT-2021-08784")["discharge_status"]

    assert results
    assert results[0]["metadata"]["entry_index"] == 90


def test_discharge_instructions_can_return_empty_without_instruction_terms(monkeypatch):
    chunks = [
        _chunk("decorso clinico stabile senza indicazioni specifiche".replace("indicazioni", "note"), entry_index=20),
    ]
    _patch_section_index(monkeypatch, chunks=chunks)

    results = retrieve_section_contexts("P_RAG_CARD_001", "EVT-2021-08784")["discharge_instructions"]

    assert results == []


def test_discharge_instructions_excludes_generic_therapy_and_rivalutazione(monkeypatch):
    chunks = [
        _chunk("si modifica terapia e si richiede rivalutazione rianimatoria", entry_index=20),
        _chunk("si richiede inserzione PICC ed esami per domani", entry_index=21),
    ]
    _patch_section_index(monkeypatch, chunks=chunks)

    results = retrieve_section_contexts("P_RAG_CARD_001", "EVT-2021-08784")["discharge_instructions"]

    assert results == []


def test_discharge_instructions_for_deceased_utic_event_is_empty(monkeypatch):
    chunks = [
        _chunk(
            "si richiede rivalutazione rianimatoria, si modifica terapia e si richiede inserzione PICC",
            entry_index=56,
            patient_id="P_RAG_UTIC_001",
            event_id="EVT-2022-03045",
        ),
        _chunk(
            "terapia alla dimissione e controllo ambulatoriale",
            entry_index=90,
            patient_id="P_RAG_UTIC_001",
            event_id="EVT-2022-03045",
        ),
    ]
    _patch_section_index(monkeypatch, chunks=chunks)

    results = retrieve_section_contexts("P_RAG_UTIC_001", "EVT-2022-03045")["discharge_instructions"]

    assert results == []


def test_empty_discharge_instructions_context_stays_empty(monkeypatch):
    chunks = [_chunk("si modifica terapia", entry_index=20)]
    _patch_section_index(monkeypatch, chunks=chunks)

    contexts = get_patient_clinical_note_sections("P_RAG_CARD_001", "EVT-2021-08784")

    assert contexts["discharge_instructions"] == ""


def test_out_of_scope_chunks_are_not_returned(monkeypatch):
    chunks = [
        _chunk("decorso clinico terapia", entry_index=1),
        _chunk(
            "decorso clinico terapia",
            entry_index=1,
            patient_id="P_RAG_MED_001",
            event_id="EVT-2022-04399",
        ),
    ]
    _patch_section_index(monkeypatch, chunks=chunks)

    results = retrieve_section_contexts("P_RAG_CARD_001", "EVT-2021-08784")

    for section_results in results.values():
        for result in section_results:
            assert result["metadata"]["patient_id"] == "P_RAG_CARD_001"
            assert result["metadata"]["event_id"] == "EVT-2021-08784"


def test_zero_score_chunks_are_not_included(monkeypatch):
    chunks = [_chunk("testo senza parole pertinenti", entry_index=1)]
    _patch_section_index(monkeypatch, chunks=chunks)

    results = retrieve_section_contexts("P_RAG_CARD_001", "EVT-2021-08784")

    assert all(result["score"] > 0 for section_results in results.values() for result in section_results)


def _patch_section_index(monkeypatch, chunks=None):
    monkeypatch.setattr(
        clinical_note_sections,
        "build_clinical_notes_index",
        lambda: list(chunks if chunks is not None else [_chunk("Data 18/10/2021 15:00 decorso clinico terapia", 1)]),
    )


def _chunk(
    text,
    entry_index,
    patient_id="P_RAG_CARD_001",
    event_id="EVT-2021-08784",
):
    return {
        "text": f"Data 18/10/2021 15:00 {text}",
        "metadata": {
            "source_file": "Cardiologia_Ragusa.pdf",
            "event_code": "GSO_2021008784",
            "event_id": event_id,
            "patient_id": patient_id,
            "note_datetime": f"2021-10-{min(entry_index, 28):02d}T15:00:00",
            "entry_index": entry_index,
        },
    }
