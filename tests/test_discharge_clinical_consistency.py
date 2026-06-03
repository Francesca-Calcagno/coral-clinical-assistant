from app.rag.discharge_clinical_consistency import (
    EXITUS_NOT_APPLICABLE_TEXT,
    content_is_inconsistent_for_exitus,
    section_consistency_decision,
)


def test_deceased_event_blocks_alive_clinical_status_generation():
    decision = section_consistency_decision(
        "clinical_status",
        "Stato clinico alla dimissione",
        {"adt_status": "deceduto"},
    )

    assert decision.allowed is False
    assert decision.replacement_text == EXITUS_NOT_APPLICABLE_TEXT
    assert "blocked_alive_status_for_exitus" in decision.safety_flags


def test_deceased_event_follow_up_is_not_applicable():
    decision = section_consistency_decision(
        "follow_up",
        "Follow-up consigliato",
        {"adt_status": "deceduto"},
    )

    assert decision.allowed is False
    assert "Non applicabile" in str(decision.replacement_text)
    assert "blocked_ordinary_follow_up" in decision.safety_flags


def test_prescriptive_sections_are_blocked_from_free_generation_for_deceased_event():
    decision = section_consistency_decision(
        "recommendations",
        "Raccomandazioni alla dimissione",
        {"adt_status": "deceduto"},
    )

    assert decision.allowed is False
    assert decision.source == "manual_required"
    assert decision.requires_completion is True
    assert "blocked_prescriptive_generation" in decision.safety_flags


def test_alive_stable_text_is_inconsistent_for_deceased_event():
    assert content_is_inconsistent_for_exitus(
        "Paziente sveglio, stabile e contattabile.",
        {"adt_status": "deceduto"},
    )
