from app.rag.discharge_field_queries import query_for_target
from app.rag.discharge_field_rag_schema import ClinicalEvidenceChunk, TargetEvidence, TemplateTarget
from app.rag.structured_discharge_template import build_sections_from_structured_template


STRUCTURED_VALUES = {
    "patient_id": "P1",
    "event_id": "E1",
    "event_reason": "Ricovero per dispnea ingravescente.",
    "adt_status": "dimesso",
    "primary_diagnosis": "Diagnosi strutturata",
    "secondary_diagnoses": "dato non disponibile",
    "surgeries_summary": "dato non disponibile",
}


def test_non_hardcoded_access_section_uses_short_narrative_policy():
    template = {
        "sections": [
            {
                "key": "ward_access",
                "title": "Accesso in reparto",
                "section_type": "structured_or_manual",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "ward_access": _target_evidence(
            "ward_access",
            "admission",
            "Accesso in reparto per dispnea e instabilita emodinamica. Durante la degenza progressivo miglioramento. Follow-up consigliato.",
        )
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["generation_policy"]["generation_mode"] == "short_narrative"
    assert section["source"] in {"mixed", "rag"}
    assert "dispnea" in section["content"].casefold()
    assert "follow-up" not in section["content"].casefold()
    assert not section["content"].rstrip().endswith(";")


def test_non_hardcoded_evolution_section_uses_extended_narrative_policy():
    template = {
        "sections": [
            {
                "key": "postop_course",
                "title": "Decorso post-operatorio",
                "section_type": "structured_or_manual",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ]
    }
    values = dict(STRUCTURED_VALUES, primary_diagnosis="Esiti di intervento chirurgico")
    field_evidence = {
        "postop_course": _target_evidence(
            "postop_course",
            "course",
            "Durante la degenza post-operatoria monitoraggio clinico. Successivamente progressivo miglioramento del quadro.",
        )
    }

    section = build_sections_from_structured_template(template, values, field_evidence=field_evidence)[0]

    assert section["generation_policy"]["generation_mode"] == "extended_narrative"
    assert section["source"] == "rag"
    assert section["content"].count(".") >= 2
    assert "source_file" not in section["content"]


def test_cardiovascular_history_uses_history_narrative_when_evidence_exists():
    template = {
        "sections": [
            {
                "key": "cardiovascular_history",
                "title": "Anamnesi patologica cardiovascolare",
                "section_type": "narrative",
                "source_policy": "specific_rag_or_manual",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "cardiovascular_history": _target_evidence(
            "cardiovascular_history",
            "history",
            "Anamnesi cardiovascolare: pregresso IMA, cardiopatia ischemica e PTCA pregressa. Terapia alla dimissione da rivalutare.",
        )
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["generation_policy"]["generation_mode"] == "history_narrative"
    assert section["source"] == "rag"
    assert "cardiopatia ischemica" in section["content"].casefold()
    assert "ptca" in section["content"].casefold()
    assert "terapia alla dimissione" not in section["content"].casefold()


def test_cardiovascular_history_uses_structured_base_and_rag_enrichment():
    template = {
        "sections": [
            {
                "key": "cardiovascular_history",
                "title": "Anamnesi patologica cardiovascolare",
                "section_type": "narrative",
                "source_policy": "specific_rag_or_manual",
                "fields": [],
            }
        ]
    }
    values = dict(
        STRUCTURED_VALUES,
        patient_id="P_RAG_UTIC_001",
        event_id="EVT-2022-03045",
        event_code="GSO_2022003045",
    )
    field_evidence = {
        "cardiovascular_history": _target_evidence(
            "cardiovascular_history",
            "history",
            "APR: coronaropatia nota, con stenosi gia descritte nel 2015. Durante la degenza shock trattato in urgenza.",
        )
    }

    section = build_sections_from_structured_template(template, values, field_evidence=field_evidence)[0]

    assert section["source"] == "structured_plus_rag"
    assert section["requires_completion"] is False
    assert section["safety_flag"] == "mock_structured_data"
    assert "ipertensione arteriosa" in section["content"].casefold()
    assert "dislipidemia" in section["content"].casefold()
    assert "esposizione tabagica pregressa" in section["content"].casefold()
    assert "non documentata pregressa ptca" in section["content"].casefold()
    assert "stenosi" in section["content"].casefold()
    assert "2015" in section["content"]
    assert "shock trattato" not in section["content"].casefold()


def test_cardiovascular_history_ignores_acute_course_when_structured_base_exists():
    template = {
        "sections": [
            {
                "key": "cardiovascular_history",
                "title": "Anamnesi patologica cardiovascolare",
                "section_type": "narrative",
                "source_policy": "specific_rag_or_manual",
                "fields": [],
            }
        ]
    }
    values = dict(
        STRUCTURED_VALUES,
        patient_id="P_RAG_UTIC_001",
        event_id="EVT-2022-03045",
        event_code="GSO_2022003045",
    )
    field_evidence = {
        "cardiovascular_history": _target_evidence(
            "cardiovascular_history",
            "course",
            "Durante la degenza procedura urgente in sala emodinamica per shock.",
        )
    }

    section = build_sections_from_structured_template(template, values, field_evidence=field_evidence)[0]

    assert section["source"] == "structured_derived"
    assert section["content"] != "da completare a cura del medico"
    assert "procedura urgente" not in section["content"].casefold()


def test_cardiovascular_history_missing_evidence_has_debug_flag(monkeypatch):
    import app.rag.structured_discharge_template as module

    monkeypatch.setattr(module, "retrieve_patient_clinical_notes", lambda *args, **kwargs: [])
    template = {
        "sections": [
            {
                "key": "cardiovascular_history",
                "title": "Anamnesi patologica cardiovascolare",
                "section_type": "narrative",
                "source_policy": "specific_rag_or_manual",
                "fields": [],
            }
        ]
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence={})[0]

    assert section["content"] == "da completare a cura del medico"
    assert section["source"] == "missing_after_search"
    assert "structured_cardiovascular_history_not_found" in section["safety_flags"]


def test_allergy_nega_is_compiled_from_structured_data():
    template = {
        "sections": [
            {
                "key": "drug_intolerances_allergies",
                "title": "Storia di intolleranze farmacologiche e di allergie",
                "section_type": "structured_or_manual",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ]
    }

    section = build_sections_from_structured_template(template, dict(STRUCTURED_VALUES, allergy="nega"))[0]

    assert section["source"] == "structured_event"
    assert section["requires_completion"] is False
    assert "nega allergie" in section["content"].casefold()


def test_comorbidities_use_only_safe_structured_values():
    template = {
        "sections": [
            {
                "key": "comorbidities",
                "title": "Comorbidita",
                "section_type": "structured_or_manual",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ]
    }

    section = build_sections_from_structured_template(
        template,
        dict(STRUCTURED_VALUES, chronic_kidney_disease="Presente", diabetes="nega"),
    )[0]

    assert section["source"] == "structured_event"
    assert "insufficienza renale cronica" in section["content"].casefold()
    assert "diabete" not in section["content"].casefold()


def test_prognosis_does_not_use_reason_for_admission_as_fallback(monkeypatch):
    import app.rag.structured_discharge_template as module

    monkeypatch.setattr(
        module,
        "build_rag_values_for_template_placeholders",
        lambda *args, **kwargs: {"discharge_status": "Il ricovero è stato motivato da dispnea acuta."},
    )
    template = {
        "sections": [
            {
                "key": "prognosis",
                "title": "Prognosi",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            }
        ]
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence={})[0]

    assert section["content"] == "da completare a cura del medico"
    assert section["source"] == "missing_after_search"
    assert "Il ricovero è stato motivato" not in section["content"]


def test_prognosis_can_use_explicit_outcome_evidence():
    template = {
        "sections": [
            {
                "key": "prognosis",
                "title": "Prognosi",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "prognosis": _target_evidence(
            "prognosis",
            "discharge_status",
            "Alle ore 23:30 si constata l'exitus.",
        )
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["source"] == "rag"
    assert "exitus" in section["content"].casefold()


def _target_evidence(target_id: str, category: str, text: str) -> TargetEvidence:
    target = TemplateTarget(
        target_id=target_id,
        kind="section",
        section_key=target_id,
        section_title="Sezione",
        section_type="narrative",
        source_policy="rag",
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
