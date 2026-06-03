import pytest

from app.rag import discharge_narrative_synthesizer
from app.rag.discharge_field_narrative_synthesizer import synthesize_field_aware_narrative
from app.rag.discharge_field_queries import query_for_target
from app.rag.discharge_field_rag_schema import ClinicalEvidenceChunk, TargetEvidence, TemplateTarget


STRUCTURED_VALUES = {
    "patient_id": "P1",
    "event_id": "E1",
    "event_reason": "Ricovero per dispnea ingravescente.",
    "adt_status": "dimesso",
}


@pytest.fixture(autouse=True)
def fake_claude(monkeypatch):
    monkeypatch.setattr(discharge_narrative_synthesizer, "_call_claude_text", _fake_claude_text)


def _fake_claude_text(prompt: str) -> str:
    lowered = prompt.casefold()
    if "storia cardiologica" in lowered or "anamnesi" in lowered:
        return "In anamnesi si documentano cardiopatia ischemica con pregressa PTCA, pregresso IMA e fibrillazione atriale."
    if "trauma cranico" in lowered:
        return "Il ricovero urgente è stato motivato da trauma cranico e necessità di monitoraggio ospedaliero."
    if "motivo del ricovero" in lowered or "accesso in reparto" in lowered:
        return "Il ricovero è stato motivato da dispnea ingravescente e quadro clinico iniziale meritevole di monitoraggio ospedaliero."
    if "deceduto" in lowered:
        return (
            "Il paziente è stato ricoverato per Shock cardiogeno. "
            "Il quadro clinico era complicato da insufficienza respiratoria acuta. "
            "Durante la degenza è stato mantenuto supporto ventilatorio e monitoraggio intensivo. "
            "L'evento si è concluso con exitus."
        )
    return (
        "Il paziente è stato ricoverato per Scompenso cardiaco acuto. "
        "Il quadro clinico era complicato da insufficienza respiratoria. "
        "Durante la degenza si è osservato progressivo miglioramento della dispnea con supporto ventilatorio NIV e monitoraggio clinico."
    )


def test_narrative_uses_only_patient_event_scoped_evidence():
    evidence = _target_evidence(
        "clinical_course",
        [
            ClinicalEvidenceChunk(
                text="Decorso clinico: durante la degenza progressivo compenso emodinamico e miglioramento della dispnea.",
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category="course",
                target_key="clinical_course",
            ),
            ClinicalEvidenceChunk(
                text="Decorso clinico: dato di altro evento da ignorare.",
                metadata={"patient_id": "P2", "event_id": "E2"},
                clinical_category="course",
                target_key="clinical_course",
            ),
        ],
    )

    narrative = synthesize_field_aware_narrative("clinical_course", "Decorso clinico", STRUCTURED_VALUES, evidence)

    assert narrative is not None
    assert "miglioramento della dispnea" in narrative
    assert "altro evento" not in narrative


def test_reason_for_admission_combines_event_reason_and_scoped_evidence():
    evidence = _target_evidence(
        "reason_for_admission",
        [
            ClinicalEvidenceChunk(
                text="Accesso in PS per dispnea e iniziale instabilita emodinamica.",
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category="admission",
                target_key="reason_for_admission",
            )
        ],
    )

    narrative = synthesize_field_aware_narrative("reason_for_admission", "Motivo del ricovero", STRUCTURED_VALUES, evidence)

    assert narrative is not None
    assert "dispnea" in narrative
    assert "ricovero" in narrative.casefold()


def test_clinical_course_filters_prescriptive_fragments():
    evidence = _target_evidence(
        "clinical_course",
        [
            ClinicalEvidenceChunk(
                text=(
                    "Decorso clinico: durante la degenza progressivo miglioramento del compenso. "
                    "Follow-up consigliato tra 30 giorni. Terapia alla dimissione da rivalutare."
                ),
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category="course",
                target_key="clinical_course",
            )
        ],
    )

    narrative = synthesize_field_aware_narrative("clinical_course", "Decorso clinico", STRUCTURED_VALUES, evidence)

    assert narrative is not None
    assert "miglioramento" in narrative.casefold()
    assert "follow-up" not in narrative.casefold()
    assert "terapia alla dimissione" not in narrative.casefold()


def test_clinical_course_is_discursive_and_not_raw_fragment():
    values = dict(
        STRUCTURED_VALUES,
        primary_diagnosis="Scompenso cardiaco acuto",
        secondary_diagnoses="Insufficienza respiratoria",
        surgeries_summary="Supporto ventilatorio non invasivo",
    )
    evidence = _target_evidence(
        "clinical_course",
        [
            ClinicalEvidenceChunk(
                text=(
                    "evoluzione, QTc nei limiti Mantenuta NIV durante la notte. "
                    "Episodio di intenso distress respiratorio associato a dolore toracico e sudorazione profusa durante colazione in O2 terapia con occhialini;"
                ),
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category="course",
                target_key="clinical_course",
            )
        ],
    )

    narrative = synthesize_field_aware_narrative("clinical_course", "Decorso clinico", values, evidence)

    assert narrative is not None
    assert not narrative.rstrip().endswith(";")
    assert not narrative.casefold().startswith("evoluzione,")
    assert "si e'" not in narrative
    assert "Tra le condizioni associate risultano" not in narrative
    assert "Il paziente è stato ricoverato" in narrative
    assert "ricoverato per." not in narrative
    assert "complicato da." not in narrative
    assert narrative.count(".") >= 3
    assert "Scompenso cardiaco acuto" in narrative


def test_clinical_course_exitus_closes_with_deceased_outcome():
    values = dict(
        STRUCTURED_VALUES,
        adt_status="deceduto",
        primary_diagnosis="Shock cardiogeno",
        secondary_diagnoses="Insufficienza respiratoria acuta",
        surgeries_summary="Trattamento intensivo in UTIC",
    )
    evidence = _target_evidence(
        "clinical_course",
        [
            ClinicalEvidenceChunk(
                text=(
                    "Durante la degenza mantenuto supporto ventilatorio e monitoraggio intensivo. "
                    "Successivamente peggioramento del quadro emodinamico con evoluzione sfavorevole fino a decesso."
                ),
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category="course",
                target_key="clinical_course",
            )
        ],
    )

    narrative = synthesize_field_aware_narrative("clinical_course", "Decorso clinico", values, evidence)

    assert narrative is not None
    assert any(term in narrative.casefold() for term in ["exitus", "decesso"])
    assert "l'evento si è concluso con exitus" in narrative.casefold()
    assert "si e'" not in narrative
    assert "stabile" not in narrative.casefold()
    assert "contattabile" not in narrative.casefold()
    assert narrative.count(".") >= 3


def test_narrative_style_removes_metadata_and_raw_endings():
    values = dict(STRUCTURED_VALUES, primary_diagnosis="Shock cardiogeno")
    evidence = _target_evidence(
        "clinical_course",
        [
            ClinicalEvidenceChunk(
                text=(
                    "source_file: diario.txt\n"
                    "score: 9\n"
                    "Decorso clinico: Durante la degenza monitoraggio intensivo. "
                    "Mantenuta NIV durante la notte;"
                ),
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category="course",
                target_key="clinical_course",
            )
        ],
    )

    narrative = synthesize_field_aware_narrative("clinical_course", "Decorso clinico", values, evidence)

    assert narrative is not None
    assert "source_file" not in narrative
    assert "score:" not in narrative
    assert not narrative.rstrip().endswith(";")


def test_cardiovascular_history_keeps_prior_history_only():
    evidence = _target_evidence(
        "cardiovascular_history",
        [
            ClinicalEvidenceChunk(
                text=(
                    "Anamnesi cardiovascolare: storia di cardiopatia ischemica con pregressa PTCA. "
                    "Motivo del ricovero: shock in fase acuta. Terapia: inotropi."
                ),
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category="history",
                target_key="cardiovascular_history",
            )
        ],
    )

    narrative = synthesize_field_aware_narrative(
        "cardiovascular_history",
        "Anamnesi cardiovascolare",
        STRUCTURED_VALUES,
        evidence,
    )

    assert narrative is not None
    assert "cardiopatia ischemica" in narrative.casefold()
    assert "ptca" in narrative.casefold()
    assert "shock" not in narrative.casefold()
    assert "inotrop" not in narrative.casefold()


def test_cleanup_final_narrative_text_removes_truncated_and_yes_no_sentences():
    cleaned = discharge_narrative_synthesizer._cleanup_final_narrative_text(
        "Il decorso ha richiesto supporto respiratorio. ulteriore miglioramento in paziente che rifiuta tracheostomia. "
        "Sì richiede consulenza specialistica. Il quadro clinico era complesso da."
    )

    assert "Il decorso ha richiesto supporto respiratorio." in cleaned
    assert "ulteriore miglioramento" not in cleaned
    assert "Sì richiede" not in cleaned
    assert not cleaned.endswith("da.")
    assert not cleaned.endswith("di.")


def test_cardiovascular_history_excludes_current_event_acute_diagnosis_without_history_cue():
    narrative = discharge_narrative_synthesizer._synthesize_cardiovascular_history_rule_based(
        "Infarto miocardico acuto in corso. Anamnesi cardiovascolare: ipertensione arteriosa in trattamento.",
        "Anamnesi cardiovascolare",
    )

    assert narrative is not None
    assert "ipertensione arteriosa" in narrative.casefold()
    assert "infarto miocardico acuto" not in narrative.casefold()


def test_history_narrative_generation_mode_works_for_non_hardcoded_key():
    evidence = _target_evidence(
        "prior_cardio_story",
        [
            ClinicalEvidenceChunk(
                text="Storia cardiologica pregressa: pregresso IMA e fibrillazione atriale. Follow-up consigliato.",
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category="history",
                target_key="prior_cardio_story",
            )
        ],
    )

    narrative = synthesize_field_aware_narrative(
        "prior_cardio_story",
        "Storia cardiologica pregressa",
        STRUCTURED_VALUES,
        evidence,
        generation_mode="history_narrative",
    )

    assert narrative is not None
    assert "pregresso ima" in narrative.casefold()
    assert "fibrillazione atriale" in narrative.casefold()
    assert "follow-up" not in narrative.casefold()


def test_generic_evidence_composition_dedupes_and_normalizes_non_department_key():
    evidence = _target_evidence(
        "postoperative_summary",
        [
            ClinicalEvidenceChunk(
                text="Durante la degenza pz mantenuto in NIV con progressivo miglioramento clinico.",
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category="course",
                target_key="postoperative_summary.clinical_evolution",
            ),
            ClinicalEvidenceChunk(
                text="Durante la degenza pz mantenuto in NIV con progressivo miglioramento clinico.",
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category="course",
                target_key="postoperative_summary.hospital_course",
            ),
        ],
    )

    narrative = synthesize_field_aware_narrative(
        "postoperative_summary",
        "Decorso post-operatorio",
        STRUCTURED_VALUES,
        evidence,
        generation_mode="extended_narrative",
    )

    assert narrative is not None
    assert "pz" not in narrative.casefold()
    assert "paziente" in narrative.casefold()
    assert narrative.casefold().count("progressivo miglioramento") == 1


def test_reason_for_admission_does_not_render_ricovero_twice():
    values = dict(STRUCTURED_VALUES, event_reason="Ricovero urgente per trauma cranico.")

    narrative = synthesize_field_aware_narrative(
        "generic_access",
        "Accesso in reparto",
        values,
        None,
        generation_mode="short_narrative",
    )

    assert narrative is not None
    assert "motivato da ricovero" not in narrative.casefold()
    assert "trauma cranico" in narrative.casefold()


def _target_evidence(target_id: str, chunks: list[ClinicalEvidenceChunk]) -> TargetEvidence:
    target = TemplateTarget(
        target_id=target_id,
        kind="section",
        section_key=target_id,
        section_title="Sezione",
        section_type="narrative",
        source_policy="rag",
    )
    return TargetEvidence(target=target, query=query_for_target(target), evidence=tuple(chunks))
