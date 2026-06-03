from app.rag.discharge_temporal_reasoner import (
    extract_temporal_numeric_candidates,
    select_compatible_numeric_value,
)


def test_discharge_field_rejects_admission_value():
    selection = select_compatible_numeric_value(
        "creatinine_discharge",
        "All'ingresso creatinina 2.3 mg/dL.",
        section_key="blood_tests",
        field_label="Creatinina in dimissione",
    )

    assert selection.value is None
    assert selection.source == "missing_after_search"
    assert "temporal_context_not_compatible" in selection.safety_flags


def test_discharge_field_accepts_explicit_final_value():
    selection = select_compatible_numeric_value(
        "creatinine_discharge",
        "Esami ematici in dimissione: creatinina 1.1 mg/dL.",
        section_key="blood_tests",
        field_label="Creatinina in dimissione",
    )

    assert selection.value == "1.1 mg/dL"
    assert selection.source == "numeric_extractor"
    assert selection.compatible is True


def test_vital_sign_rejects_shock_or_procedure_context():
    heart_rate = select_compatible_numeric_value(
        "heart_rate",
        "Ingresso in shock: FC 125 bpm.",
        section_key="clinical_status",
        field_label="Frequenza cardiaca",
    )
    blood_pressure = select_compatible_numeric_value(
        "blood_pressure",
        "Procedura urgente in sala emodinamica: PA 80/50 mmHg.",
        section_key="clinical_status",
        field_label="P.A.",
    )

    assert heart_rate.value is None
    assert blood_pressure.value is None


def test_ejection_fraction_discharge_requires_final_context():
    acute = select_compatible_numeric_value(
        "ejection_fraction_discharge",
        "Ecocardiogramma in fase acuta: FE 25%.",
        section_key="clinical_status",
        field_label="FE alla dimissione",
    )
    final = select_compatible_numeric_value(
        "ejection_fraction_discharge",
        "Ecocardiogramma di controllo alla dimissione: FE 40%.",
        section_key="clinical_status",
        field_label="FE alla dimissione",
    )

    assert acute.value is None
    assert final.value == "40%"


def test_temporal_candidates_expose_context():
    candidates = extract_temporal_numeric_candidates(
        "pro_bnp_discharge",
        "Accesso: ProBNP 9000 pg/mL. Controllo in dimissione: ProBNP 1200 pg/mL.",
        section_key="blood_tests",
        field_label="ProBNP in dimissione",
    )

    contexts = {candidate.context for candidate in candidates}
    assert "admission" in contexts
    assert "final" in contexts
