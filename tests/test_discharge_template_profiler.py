from app.rag.discharge_template_profiler import profile_discharge_template


def test_profiles_core_narrative_sections():
    template = {
        "sections": [
            {"key": "clinical_course", "title": "Decorso clinico"},
            {"key": "reason_for_admission", "title": "Motivo del ricovero"},
            {"key": "cardiovascular_history", "title": "Anamnesi cardiovascolare"},
        ]
    }

    policies = profile_discharge_template(template)

    assert policies["clinical_course"].generation_mode == "extended_narrative"
    assert policies["clinical_course"].min_sentences == 4
    assert policies["reason_for_admission"].generation_mode == "short_narrative"
    assert policies["cardiovascular_history"].generation_mode == "history_narrative"


def test_profiles_numeric_fields():
    template = {
        "sections": [
            {
                "key": "blood_tests",
                "title": "Esami ematici",
                "fields": [
                    {"key": "creatinine_discharge", "label": "Creatinina in dimissione"},
                    {"key": "hemoglobin", "label": "Hb"},
                    {"key": "pro_bnp_discharge", "label": "ProBNP in dimissione"},
                    {"key": "heart_rate", "label": "Frequenza cardiaca"},
                    {"key": "blood_pressure", "label": "P.A."},
                    {"key": "ejection_fraction_discharge", "label": "FE alla dimissione"},
                ],
            }
        ]
    }

    policies = profile_discharge_template(template)

    for target_id in [
        "blood_tests.creatinine_discharge",
        "blood_tests.hemoglobin",
        "blood_tests.pro_bnp_discharge",
        "blood_tests.heart_rate",
        "blood_tests.blood_pressure",
        "blood_tests.ejection_fraction_discharge",
    ]:
        assert policies[target_id].generation_mode == "numeric_value"
        assert policies[target_id].allow_free_text is False


def test_profiles_clinical_boolean_fields():
    template = {
        "sections": [
            {
                "key": "risk_factors",
                "title": "Fattori di rischio",
                "fields": [
                    {"key": "diabetes", "label": "Diabete"},
                    {"key": "hypertension", "label": "Ipertensione"},
                    {"key": "smoking", "label": "Fumo"},
                    {"key": "copd", "label": "BPCO"},
                ],
            }
        ]
    }

    policies = profile_discharge_template(template)

    for target_id in [
        "risk_factors.diabetes",
        "risk_factors.hypertension",
        "risk_factors.smoking",
        "risk_factors.copd",
    ]:
        assert policies[target_id].generation_mode == "boolean_clinical_field"
        assert policies[target_id].expected_value_type == "boolean"


def test_profiles_prescriptive_sections_as_blocked_manual_or_structured():
    template = {
        "sections": [
            {"key": "therapy", "title": "Terapia alla dimissione"},
            {"key": "follow_up", "title": "Follow-up consigliato"},
            {"key": "recommendations", "title": "Raccomandazioni"},
        ]
    }

    policies = profile_discharge_template(template)

    for target_id in ["therapy", "follow_up", "recommendations"]:
        assert policies[target_id].generation_mode in {"manual_or_structured_only", "prescriptive_manual"}
        assert policies[target_id].allow_rag_generation is False
        assert policies[target_id].allow_prescriptive_generation is False


def test_profiles_new_department_with_similar_non_identical_names():
    template = {
        "sections": [
            {"key": "ward_evolution", "title": "Evoluzione durante la degenza"},
            {"key": "ward_access", "title": "Accesso in reparto"},
            {"key": "prior_cardiology_story", "title": "Storia cardiologica pregressa"},
            {"key": "next_steps", "title": "Indicazioni successive alla dimissione"},
        ]
    }

    policies = profile_discharge_template(template)

    assert policies["ward_evolution"].generation_mode == "extended_narrative"
    assert policies["ward_access"].generation_mode == "short_narrative"
    assert policies["prior_cardiology_story"].generation_mode == "history_narrative"
    assert policies["next_steps"].generation_mode in {"manual_or_structured_only", "prescriptive_manual"}


def test_deceased_event_profiles_exitus_sensitive_sections_as_structured_only():
    template = {
        "sections": [
            {"key": "clinical_status", "title": "Stato clinico alla dimissione"},
            {"key": "follow_up", "title": "Follow-up consigliato"},
        ]
    }

    policies = profile_discharge_template(template, adt_status="deceduto")

    assert policies["clinical_status"].generation_mode == "structured_only"
    assert policies["follow_up"].generation_mode == "structured_only"
