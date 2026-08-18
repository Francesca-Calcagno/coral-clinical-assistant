from app.rag.discharge_clinical_field_extractor import extract_clinical_field_value


def test_clinical_field_prefers_structured_data():
    value, source = extract_clinical_field_value(
        "risk_factors.diabetes",
        {"diabetes": "Diabete mellito tipo 2"},
        "Anamnesi: nega diabete.",
    )

    assert value == "Diabete mellito tipo 2"
    assert source == "structured"


def test_clinical_field_uses_safe_evidence_when_structured_missing():
    value, source = extract_clinical_field_value(
        "risk_factors.hypertension",
        {},
        "Anamnesi patologica: ipertensione arteriosa in trattamento.",
    )

    assert value == "Presente"
    assert source == "field_aware_rag"


def test_clinical_field_recognizes_negated_smoking_evidence():
    value, source = extract_clinical_field_value(
        "risk_factors.smoking",
        {},
        "Fattori di rischio: nega fumo attivo.",
    )

    assert value == "Assente"
    assert source == "field_aware_rag"


def test_clinical_field_missing_after_structured_and_evidence_search():
    value, source = extract_clinical_field_value("risk_factors.diabetes", {}, "Nessun dato sui fattori di rischio.")

    assert value is None
    assert source is None


def test_chronic_kidney_disease_does_not_match_irc_inside_circonflessa():
    value, source = extract_clinical_field_value(
        "risk_factors.chronic_kidney_disease",
        {},
        "Alla CVG occlusione completa dell'arteria circonflessa prossimale.",
    )

    assert value is None
    assert source is None


def test_chronic_kidney_disease_matches_standalone_irc():
    value, source = extract_clinical_field_value(
        "risk_factors.chronic_kidney_disease",
        {},
        "Anamnesi patologica: IRC nota.",
    )

    assert value == "Presente"
    assert source == "field_aware_rag"


def test_chronic_kidney_disease_matches_full_phrase():
    value, source = extract_clinical_field_value(
        "risk_factors.chronic_kidney_disease",
        {},
        "Anamnesi patologica positiva per insufficienza renale cronica.",
    )

    assert value == "Presente"
    assert source == "field_aware_rag"


def test_diabetes_not_negated_by_unrelated_negation_earlier_in_sentence():
    value, source = extract_clinical_field_value(
        "risk_factors.diabetes",
        {},
        "Il paziente nega allergie note, presenta diabete mellito in trattamento.",
    )

    assert value == "Presente"
    assert source == "field_aware_rag"
