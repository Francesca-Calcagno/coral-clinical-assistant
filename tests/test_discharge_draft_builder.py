import json
import re

import pytest

from app.rag import discharge_draft_builder
from app.rag.discharge_draft_builder import (
    EXITUS_INSTRUCTIONS,
    FALLBACK_TEMPLATE,
    MISSING_NARRATIVE,
    NARRATIVE_PLACEHOLDER_QUERIES,
    build_rag_section_values,
    build_structured_values,
    extract_template_placeholders,
    infer_narrative_placeholder_from_section_title,
    generate_discharge_draft,
    build_template_key_candidates,
    load_discharge_template_info,
    load_patient_event_record,
    merge_structured_and_rag_values,
    render_discharge_draft,
)
from app.rag.section_queries import SECTION_QUERIES


def test_load_patient_event_record_by_event_code():
    record = load_patient_event_record(event_code="GSO_2021008784")

    assert record["content"]["event"]["eventId"] == "EVT-2021-08784"
    assert record["content"]["patient"]["internalId"] == "P_RAG_CARD_001"


def test_load_patient_event_record_not_found():
    with pytest.raises(ValueError, match="Nessun record"):
        load_patient_event_record(event_code="GSO_NOT_FOUND")


def test_build_structured_values_contains_core_fields():
    record = load_patient_event_record(event_code="GSO_2021008784")

    values = build_structured_values(record)

    assert values["patient_full_name"] == "Carlo Cardiologia"
    assert values["event_code"] == "GSO_2021008784"
    assert values["patient_id"] == "P_RAG_CARD_001"
    assert values["event_id"] == "EVT-2021-08784"
    assert values["department"] == "Cardiologia Ragusa"
    assert values["primary_diagnosis"] == "Decorso cardiologico complesso"
    assert values["adt_status"] == "dimesso"
    assert values["patient_record_id"] == "PAT-RAG-CARD-001"
    assert values["patient_internal_id"] == "P_RAG_CARD_001"
    assert values["surgeries_summary"] == "dato non disponibile"


def test_build_rag_section_values_contains_canonical_sections(monkeypatch):
    monkeypatch.setattr(
        discharge_draft_builder,
        "get_patient_clinical_note_sections",
        lambda patient_id, event_id: {section: f"contenuto {section}" for section in SECTION_QUERIES},
    )

    values = build_rag_section_values("P_RAG_CARD_001", "EVT-2021-08784")

    assert set(values) == set(SECTION_QUERIES)


def test_deceased_event_has_non_applicable_discharge_instructions(monkeypatch):
    monkeypatch.setattr(
        discharge_draft_builder,
        "get_patient_clinical_note_sections",
        lambda patient_id, event_id: {section: "" for section in SECTION_QUERIES},
    )

    values = build_rag_section_values(
        "P_RAG_UTIC_001",
        "EVT-2022-03045",
        adt_status="deceduto",
        include_sources=True,
    )

    assert values["discharge_instructions"] == EXITUS_INSTRUCTIONS
    assert values["discharge_status"] == "Stato ADT strutturato: deceduto."


def test_extract_template_placeholders():
    template = "Nome: {patient_full_name}\nEvento: {event_code}\nDecorso: {clinical_course}"

    placeholders = extract_template_placeholders(template)

    assert placeholders == {"patient_full_name", "event_code", "clinical_course"}


def test_template_controls_output_sections(monkeypatch):
    _patch_template_retriever(monkeypatch, text="Decorso clinico recuperato dal RAG")
    record = load_patient_event_record(event_code="GSO_2021008784")
    template = "Paziente: {patient_full_name}\nEvento: {event_code}\nDecorso:\n{clinical_course}"

    draft = render_discharge_draft(record, template, include_sources=False)

    assert "Carlo Cardiologia" in draft
    assert "GSO_2021008784" in draft
    assert "Decorso clinico recuperato dal RAG" in draft
    assert "Indicazioni alla dimissione" not in draft
    assert "discharge_instructions" not in draft
    assert EXITUS_INSTRUCTIONS not in draft


def test_motivo_del_ricovero_title_maps_to_reason_for_admission():
    assert infer_narrative_placeholder_from_section_title("Motivo del ricovero") == "reason_for_admission"
    assert infer_narrative_placeholder_from_section_title("Anamnesi e motivo dell'accesso") == "reason_for_admission"


def test_generic_placeholder_under_motivo_del_ricovero_uses_reason_for_admission(monkeypatch):
    monkeypatch.setattr(
        discharge_draft_builder,
        "build_clinical_notes_index",
        lambda: [
            _chunk("Data 18/10/2021 15:00\nDescrizione\nNota iniziale accesso", "P_RAG_CARD_001", "EVT-2021-08784", 0),
        ],
    )
    record = load_patient_event_record(event_code="GSO_2021008784")
    template = "# Template\n\n## Motivo del ricovero\n\n{da_completare_a_cura_del_medico}"

    draft = render_discharge_draft(record, template, include_sources=False)

    assert "Ricovero cardiologico complesso" in draft
    assert "Nota iniziale accesso" in draft
    assert MISSING_NARRATIVE not in draft


def test_reason_for_admission_prefers_event_reason_and_initial_notes(monkeypatch):
    monkeypatch.setattr(
        discharge_draft_builder,
        "build_clinical_notes_index",
        lambda: [
            _chunk("Data 18/10/2021 15:00\nDescrizione\nPrima nota di ingresso", "P_RAG_CARD_001", "EVT-2021-08784", 0),
            _chunk("Data 18/10/2021 18:00\nDescrizione\nSeconda nota iniziale", "P_RAG_CARD_001", "EVT-2021-08784", 1),
            _chunk("Data 31/10/2021 11:50\nDescrizione\nNota tardiva da non usare", "P_RAG_CARD_001", "EVT-2021-08784", 10),
            _chunk("Data 18/10/2021 15:00\nDescrizione\nAltro paziente", "P_RAG_MED_001", "EVT-2022-04399", 0),
        ],
    )
    record = load_patient_event_record(event_code="GSO_2021008784")

    draft = render_discharge_draft(record, "{reason_for_admission}", include_sources=False)

    assert draft.startswith("Ricovero cardiologico complesso")
    assert "Prima nota di ingresso" in draft
    assert "Seconda nota iniziale" not in draft
    assert "Nota tardiva da non usare" not in draft
    assert "Altro paziente" not in draft


def test_structured_placeholders_from_structured_data(monkeypatch):
    _patch_template_retriever(monkeypatch)
    record = load_patient_event_record(event_code="GSO_2021008784")
    template = (
        "{patient_full_name}\n"
        "{event_code}\n"
        "{primary_diagnosis}\n"
        "{adt_status}\n"
    )

    draft = render_discharge_draft(record, template)

    assert "Carlo Cardiologia" in draft
    assert "GSO_2021008784" in draft
    assert "Decorso cardiologico complesso" in draft
    assert "dimesso" in draft


def test_narrative_placeholder_uses_rag(monkeypatch):
    calls = []

    def fake_retrieve(patient_id, event_id, query, top_k=5):
        calls.append((patient_id, event_id, query, top_k))
        return [_rag_result("Decorso clinico del solo evento richiesto", patient_id, event_id)]

    monkeypatch.setattr(discharge_draft_builder, "retrieve_patient_clinical_notes", fake_retrieve)

    record = load_patient_event_record(event_code="GSO_2021008784")
    draft = render_discharge_draft(record, "{clinical_course}", include_sources=False)

    assert "Decorso clinico del solo evento richiesto" in draft
    assert calls == [
        (
            "P_RAG_CARD_001",
            "EVT-2021-08784",
            NARRATIVE_PLACEHOLDER_QUERIES["clinical_course"],
            5,
        )
    ]


def test_unknown_placeholder_is_not_invented(monkeypatch):
    _patch_template_retriever(monkeypatch)
    record = load_patient_event_record(event_code="GSO_2021008784")

    draft = render_discharge_draft(record, "{unknown_placeholder}", {})

    assert draft == MISSING_NARRATIVE


def test_deceased_event_template_discharge_instructions_not_applicable(monkeypatch):
    _patch_template_retriever(monkeypatch, text="non dovrebbe comparire")
    record = load_patient_event_record(event_code="GSO_2022003045")

    draft = render_discharge_draft(record, "{discharge_instructions}", include_sources=False)

    assert draft == EXITUS_INSTRUCTIONS
    assert "non dovrebbe comparire" not in draft


def test_generate_discharge_draft_contains_structured_data(monkeypatch):
    _patch_template_retriever(monkeypatch, text="decorso clinico da diario")
    monkeypatch.setattr(discharge_draft_builder, "load_discharge_template", lambda department: FALLBACK_TEMPLATE)

    draft = generate_discharge_draft(event_code="GSO_2021008784", include_sources=True)

    assert draft.startswith("# Lettera di dimissione")
    assert "Carlo Cardiologia" in draft
    assert "GSO_2021008784" in draft
    assert "Cardiologia Ragusa" in draft
    assert "Decorso cardiologico complesso" in draft


def test_generate_discharge_draft_contains_rag_sections(monkeypatch):
    monkeypatch.setattr(
        discharge_draft_builder,
        "build_clinical_notes_index",
        lambda: [
            _chunk("Data 18/10/2021 15:00\nmotivo narrativo dal diario", "P_RAG_CARD_001", "EVT-2021-08784", 0),
        ],
    )

    def fake_retrieve(patient_id, event_id, query, top_k=5):
        if query == NARRATIVE_PLACEHOLDER_QUERIES["hospital_course"]:
            return [_rag_result("decorso narrativo dal diario", patient_id, event_id)]
        return []

    monkeypatch.setattr(discharge_draft_builder, "retrieve_patient_clinical_notes", fake_retrieve)

    draft = generate_discharge_draft(event_code="GSO_2021008784", include_sources=False)

    assert "motivo narrativo dal diario" in draft
    assert "decorso narrativo dal diario" in draft


def test_empty_rag_section_uses_medical_completion_placeholder(monkeypatch):
    monkeypatch.setattr(
        discharge_draft_builder,
        "get_patient_clinical_note_sections",
        lambda patient_id, event_id: {
            "reason_for_admission": "",
            "hospital_course": "decorso",
            "procedures_and_consultations": "procedure",
            "discharge_status": "stato",
            "discharge_instructions": "",
        },
    )

    values = build_rag_section_values("P_RAG_CARD_001", "EVT-2021-08784", include_sources=True)

    assert values["reason_for_admission"] == MISSING_NARRATIVE
    assert values["discharge_instructions"] == MISSING_NARRATIVE


def test_no_cross_patient_leakage(monkeypatch):
    _patch_template_retriever(monkeypatch, text="contenuto solo per cardiologia GSO_2021008784")

    draft = generate_discharge_draft(event_code="GSO_2021008784")

    assert "GSO_2022004399" not in draft
    assert "GSO_2022003045" not in draft


def test_structured_values_prevale_over_rag_conflicts():
    merged = merge_structured_and_rag_values(
        {"event_code": "GSO_STRUCTURED", "department": "Cardiologia Ragusa"},
        {"event_code": "GSO_RAG", "department": "Altro", "hospital_course": "decorso"},
    )

    assert merged["event_code"] == "GSO_STRUCTURED"
    assert merged["department"] == "Cardiologia Ragusa"
    assert merged["hospital_course"] == "decorso"


def test_load_patient_event_record_raises_on_duplicate_match(tmp_path):
    record = load_patient_event_record(event_code="GSO_2021008784")
    patients_path = tmp_path / "patients.json"
    patients_path.write_text(json.dumps([record, record]), encoding="utf-8")

    with pytest.raises(ValueError, match="ambigui"):
        load_patient_event_record(event_code="GSO_2021008784", patients_path=str(patients_path))


def test_no_unreplaced_placeholders_in_fallback(monkeypatch):
    _patch_template_retriever(monkeypatch, text="testo sezione")
    record = load_patient_event_record(event_code="GSO_2021008784")

    draft = render_discharge_draft(record, FALLBACK_TEMPLATE, include_sources=False)

    assert not re.search(r"\{[a-zA-Z0-9_]+\}", draft)


def test_fallback_template_still_works(tmp_path, monkeypatch):
    _patch_template_retriever(monkeypatch, text="decorso fallback")
    record = load_patient_event_record(event_code="GSO_2021008784")
    template_info = load_discharge_template_info("Reparto Inesistente", templates_dir=str(tmp_path))

    draft = render_discharge_draft(record, template_info["template"], include_sources=False)

    assert template_info["is_fallback"] is True
    assert template_info["template_path"] is None
    assert draft.startswith("# Lettera di dimissione")
    assert "Carlo Cardiologia" in draft
    assert "decorso fallback" in draft


def test_template_candidates_include_full_and_simplified_department():
    assert build_template_key_candidates("Cardiologia Ragusa") == ["cardiologia_ragusa", "cardiologia"]
    assert build_template_key_candidates("Medicina Generale") == ["medicina_generale", "medicina"]
    assert build_template_key_candidates("UTIC Ragusa") == ["utic_ragusa", "utic"]


def test_cardiologia_ragusa_finds_simplified_template(tmp_path):
    (tmp_path / "cardiologia.md").write_text("Template {hospital_course}", encoding="utf-8")

    template_info = load_discharge_template_info("Cardiologia Ragusa", templates_dir=str(tmp_path))

    assert template_info["template"] == "Template {hospital_course}"
    assert template_info["template_key"] == "cardiologia"
    assert template_info["template_candidates"] == ["cardiologia_ragusa", "cardiologia"]
    assert template_info["template_type"] == "legacy_markdown_template"
    assert template_info["is_fallback"] is False


def test_medicina_generale_finds_simplified_template(tmp_path):
    (tmp_path / "medicina.md").write_text("Template {reason_for_admission}", encoding="utf-8")

    template_info = load_discharge_template_info("Medicina Generale", templates_dir=str(tmp_path))

    assert template_info["template"] == "Template {reason_for_admission}"
    assert template_info["template_key"] == "medicina"
    assert template_info["template_candidates"] == ["medicina_generale", "medicina"]
    assert template_info["template_type"] == "legacy_markdown_template"


def test_utic_ragusa_finds_simplified_template(tmp_path):
    (tmp_path / "utic.md").write_text("Template {discharge_status}", encoding="utf-8")

    template_info = load_discharge_template_info("UTIC Ragusa", templates_dir=str(tmp_path))

    assert template_info["template"] == "Template {discharge_status}"
    assert template_info["template_key"] == "utic"
    assert template_info["template_candidates"] == ["utic_ragusa", "utic"]
    assert template_info["template_type"] == "legacy_markdown_template"


def test_missing_template_uses_fallback_with_candidates(tmp_path):
    template_info = load_discharge_template_info("Cardiologia Ragusa", templates_dir=str(tmp_path))

    assert template_info["template"] == FALLBACK_TEMPLATE
    assert template_info["template_path"] is None
    assert template_info["template_key"] is None
    assert template_info["template_candidates"] == ["cardiologia_ragusa", "cardiologia"]
    assert template_info["template_type"] == "fallback_template"
    assert template_info["is_fallback"] is True


def test_builder_does_not_add_sections_outside_real_template(tmp_path, monkeypatch):
    _patch_template_retriever(monkeypatch, text="Decorso dal template reale")
    (tmp_path / "cardiologia.md").write_text(
        "# Template reale\n\nPaziente: {patient_full_name}\n\nDecorso:\n{hospital_course}",
        encoding="utf-8",
    )
    record = load_patient_event_record(event_code="GSO_2021008784")
    template_info = load_discharge_template_info("Cardiologia Ragusa", templates_dir=str(tmp_path))

    draft = render_discharge_draft(record, template_info["template"], include_sources=False)

    assert "Template reale" in draft
    assert "Carlo Cardiologia" in draft
    assert "Decorso dal template reale" in draft
    assert "Indicazioni alla dimissione" not in draft
    assert "Procedure e consulenze" not in draft
    assert "## Diagnosi" not in draft


def test_clean_draft_does_not_contain_debug_metadata(monkeypatch):
    _patch_template_retriever(monkeypatch, text="Data 18/10/2021 15:00\nDescrizione clinica pulita")

    draft = generate_discharge_draft(event_code="GSO_2021008784", include_sources=False)

    assert "source_file:" not in draft
    assert "score:" not in draft
    assert "score_reason:" not in draft
    assert "entry_index:" not in draft
    assert "text:" not in draft
    assert "Data 18/10/2021 15:00\nDescrizione clinica pulita" in draft


def test_clean_draft_removes_rivalutare_entro(monkeypatch):
    monkeypatch.setattr(
        discharge_draft_builder,
        "build_clinical_notes_index",
        lambda: [
            _chunk(
                "Data 18/10/2021 15:00\nDescrizione\nAccesso in reparto\nNote\nRivalutare entro:   Ore\n18/10/2021 15:20:39",
                "P_RAG_CARD_001",
                "EVT-2021-08784",
                0,
            )
        ],
    )

    draft = render_discharge_draft(
        load_patient_event_record(event_code="GSO_2021008784"),
        "{reason_for_admission}",
        include_sources=False,
    )

    assert "Accesso in reparto" in draft
    assert "Rivalutare entro" not in draft
    assert "18/10/2021 15:20:39" not in draft


def test_clean_draft_removes_isolated_note_and_descrizione_lines(monkeypatch):
    _patch_template_retriever(
        monkeypatch,
        text="Data 18/10/2021 15:00\nDescrizione\nContenuto clinico\nNote\nUlteriore contenuto",
    )

    draft = render_discharge_draft(
        load_patient_event_record(event_code="GSO_2021008784"),
        "{hospital_course}",
        include_sources=False,
    )

    assert "Contenuto clinico" in draft
    assert "Ulteriore contenuto" in draft
    assert "\nDescrizione\n" not in f"\n{draft}\n"
    assert "\nNote\n" not in f"\n{draft}\n"


def test_debug_draft_contains_sources(monkeypatch):
    _patch_template_retriever(monkeypatch, text="Data 18/10/2021 15:00\nDescrizione clinica pulita")

    draft = generate_discharge_draft(event_code="GSO_2021008784", include_sources=True)

    assert "source_file:" in draft
    assert "score:" in draft


def test_clean_draft_keeps_structured_data(monkeypatch):
    _patch_template_retriever(monkeypatch)
    monkeypatch.setattr(discharge_draft_builder, "load_discharge_template", lambda department: FALLBACK_TEMPLATE)

    draft = generate_discharge_draft(event_code="GSO_2021008784", include_sources=False)

    assert "Carlo Cardiologia" in draft
    assert "GSO_2021008784" in draft
    assert "Cardiologia Ragusa" in draft
    assert "Decorso cardiologico complesso" in draft
    assert "Stato ADT: dimesso" in draft


def test_deceased_event_clean_draft_has_non_applicable_discharge_instructions(monkeypatch):
    _patch_template_retriever(monkeypatch)

    draft = generate_discharge_draft(event_code="GSO_2022003045", include_sources=False)

    assert EXITUS_INSTRUCTIONS in draft


def test_clean_draft_no_cross_patient_leakage(monkeypatch):
    _patch_template_retriever(monkeypatch)

    draft = generate_discharge_draft(event_code="GSO_2021008784", include_sources=False)

    assert "GSO_2022004399" not in draft
    assert "GSO_2022003045" not in draft


def _patch_template_retriever(monkeypatch, text="Data 18/10/2021 15:00\nDescrizione clinica pulita"):
    def fake_retrieve(patient_id, event_id, query, top_k=5):
        return [_rag_result(text, patient_id, event_id)]

    monkeypatch.setattr(discharge_draft_builder, "retrieve_patient_clinical_notes", fake_retrieve)


def _rag_result(text, patient_id, event_id):
    return {
        "text": text,
        "metadata": {
            "patient_id": patient_id,
            "event_id": event_id,
            "source_file": "Cardiologia_Ragusa.pdf",
            "note_datetime": "2021-10-18T15:00:00",
            "entry_index": 0,
            "event_code": "GSO_2021008784",
        },
        "score": 5,
        "score_reason": "test",
    }


def _chunk(text, patient_id, event_id, entry_index):
    return {
        "text": text,
        "metadata": {
            "patient_id": patient_id,
            "event_id": event_id,
            "source_file": "test.pdf",
            "entry_index": entry_index,
            "note_datetime": f"2021-10-18T15:{entry_index:02d}:00",
            "event_code": "GSO_2021008784",
        },
    }
