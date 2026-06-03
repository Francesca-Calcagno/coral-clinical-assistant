from app.rag.discharge_narrative_evidence import score_evidence_snippet, select_narrative_evidence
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
    if "si eseguono" in lowered:
        return "da completare a cura del medico"
    if "agitato" in lowered or "cpap" in lowered:
        return (
            "La degenza è stata caratterizzata da episodi di agitazione notturna con difficoltà "
            "a mantenere il supporto ventilatorio, gestiti con sedazione secondo le note cliniche."
        )
    return "Durante la degenza è stato mantenuto supporto ventilatorio con NIV."


def test_short_narrative_rejects_venous_access_as_reason_for_admission():
    selection = select_narrative_evidence(
        section_key="ward_access",
        section_title="Accesso in reparto",
        generation_mode="short_narrative",
        source_policy="rag",
        evidence_text=(
            "Accesso venoso centrale posizionato in giugulare destra. "
            "Accesso in reparto per dispnea acuta e instabilita emodinamica."
        ),
    )

    assert "Accesso venoso centrale" not in selection.accepted_text
    assert "dispnea acuta" in selection.accepted_text
    assert "snippet_rejected_wrong_section" in selection.rejection_flags


def test_history_narrative_rejects_acute_procedure_as_history():
    selection = select_narrative_evidence(
        section_key="prior_story",
        section_title="Anamnesi patologica",
        generation_mode="history_narrative",
        source_policy="rag",
        evidence_text=(
            "Alla CVG si esegue angioplastica della culprit lesion. "
            "Anamnesi positiva per pregresso IMA e PTCA pregressa."
        ),
    )

    assert "Alla CVG" not in selection.accepted_text
    assert "pregresso IMA" in selection.accepted_text
    assert "snippet_rejected_wrong_section" in selection.rejection_flags


def test_prognosis_rejects_truncated_sentence():
    selection = select_narrative_evidence(
        section_key="prognosis",
        section_title="Prognosi",
        generation_mode=None,
        source_policy="rag",
        evidence_text="Prognosi positiva per.",
    )

    assert selection.accepted_text == ""
    assert "snippet_rejected_as_incomplete" in selection.rejection_flags


def test_prognosis_rejects_reason_for_admission_fallback():
    selection = select_narrative_evidence(
        section_key="prognosis",
        section_title="Prognosi",
        generation_mode="short_narrative",
        source_policy="rag",
        evidence_text="Il ricovero è stato motivato da shock cardiogeno e necessità di monitoraggio intensivo.",
    )

    assert selection.accepted_text == ""
    assert "snippet_rejected_wrong_section" in selection.rejection_flags


def test_prognosis_rejects_dirty_administrative_fragment():
    selection = select_narrative_evidence(
        section_key="outcome",
        section_title="Esito",
        generation_mode=None,
        source_policy="rag",
        evidence_text="Ragusa, perché altrimenti impossibile nuova accettazione.",
    )

    assert selection.accepted_text == ""
    assert "snippet_rejected_wrong_section" in selection.rejection_flags


def test_prognosis_accepts_explicit_outcome_or_death_evidence():
    selection = select_narrative_evidence(
        section_key="prognosis",
        section_title="Prognosi",
        generation_mode=None,
        source_policy="rag",
        evidence_text="Alle ore 23:30 si constata l'exitus.",
    )

    assert "exitus" in selection.accepted_text.casefold()
    assert selection.rejected_count == 0


def test_prognosis_infausta_is_not_rejected_as_wrong_section():
    selection = select_narrative_evidence(
        section_key="prognosis",
        section_title="Prognosi",
        generation_mode=None,
        source_policy="rag",
        evidence_text="Prognosi infausta a breve termine.",
    )
    scored = selection.scored_snippets[0]

    assert scored["evidence_tier"] in {"accepted", "partial"}
    assert scored["explicit_term_boost"] is True
    assert scored.get("rejection_reason", "") != "snippet_rejected_wrong_section"


def test_relevant_course_chunk_gets_high_score_and_is_accepted():
    score = score_evidence_snippet(
        "Durante la degenza supporto ventilatorio con NIV e progressivo miglioramento clinico.",
        "extended_narrative",
        "clinical_course",
        "Decorso clinico",
        "rag",
    )
    selection = select_narrative_evidence(
        section_key="clinical_course",
        section_title="Decorso clinico",
        generation_mode="extended_narrative",
        source_policy="rag",
        evidence_text="Durante la degenza supporto ventilatorio con NIV e progressivo miglioramento clinico.",
    )

    assert score["evidence_score"] >= 0.65
    assert score["evidence_tier"] == "accepted"
    assert selection.accepted_snippets


def test_truncated_chunk_gets_completeness_penalty_and_is_rejected():
    score = score_evidence_snippet(
        "Durante la degenza supporto ventilatorio con",
        "extended_narrative",
        "clinical_course",
        "Decorso clinico",
        "rag",
    )

    assert score["evidence_tier"] == "rejected"
    assert score["score_components"]["completeness"] < 0.4
    assert score["rejection_reason"] == "snippet_rejected_as_incomplete"


def test_extended_narrative_accepts_rough_course_evidence_for_rewriting():
    narrative = synthesize_field_aware_narrative(
        "ward_evolution",
        "Evoluzione clinica",
        dict(STRUCTURED_VALUES, primary_diagnosis="Insufficienza respiratoria acuta"),
        _target_evidence(
            "ward_evolution",
            "Durante la degenza mantenuta NIV durante la notte. Follow-up consigliato dopo dimissione.",
        ),
        generation_mode="extended_narrative",
    )

    assert narrative is not None
    assert "NIV" in narrative
    assert "follow-up" not in narrative.casefold()
    assert not narrative.rstrip().endswith((";", ":"))


def test_extended_narrative_rewrites_raw_agitation_cpap_note():
    narrative = synthesize_field_aware_narrative(
        "ward_evolution",
        "Evoluzione clinica",
        STRUCTURED_VALUES,
        _target_evidence(
            "ward_evolution",
            (
                "Durante la degenza pz durante la notte agitato, ha più volte provato a rimuoversi il casco di cpap "
                "praticati durante la notte 3 boli da 1 mg di midazolam e aumentata la velocità di infusione del midazolam a 12 ml/ora."
            ),
        ),
        generation_mode="extended_narrative",
    )

    assert narrative is not None
    normalized = narrative.casefold()
    assert "pz" not in normalized
    assert "ha più volte provato a" not in normalized
    assert "praticati durante la notte" not in normalized
    assert "12 ml/ora" not in normalized
    assert "agitazione notturna" in normalized
    assert "supporto ventilatorio" in normalized


def test_unreformulable_raw_note_is_not_used():
    narrative = synthesize_field_aware_narrative(
        "ward_evolution",
        "Evoluzione clinica",
        STRUCTURED_VALUES,
        _target_evidence("ward_evolution", "Durante la degenza si eseguono."),
        generation_mode="extended_narrative",
    )

    assert narrative is None


def test_narrative_rejects_metadata_and_suspended_endings_for_new_key():
    selection = select_narrative_evidence(
        section_key="free_text_course",
        section_title="Sintesi del decorso",
        generation_mode="extended_narrative",
        source_policy="rag",
        evidence_text="source_file: note.txt\nDurante la degenza supporto ventilatorio con",
    )

    assert selection.accepted_text == ""
    assert "snippet_rejected_low_quality" in selection.rejection_flags
    assert "snippet_rejected_as_incomplete" in selection.rejection_flags


def _target_evidence(target_id: str, text: str) -> TargetEvidence:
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
                clinical_category="course",
                target_key=target_id,
            ),
        ),
    )
