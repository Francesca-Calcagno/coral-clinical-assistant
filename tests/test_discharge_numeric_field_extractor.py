from app.rag.discharge_numeric_field_extractor import extract_numeric_field_value


def test_extracts_numeric_lab_values_only_when_explicit():
    evidence = """
Esami ematochimici alla dimissione:
Creatinina in dimissione: 1,1 mg/dL
Hb: 12.4 g/dL
ProBNP ingresso: 3400 pg/mL
ProBNP in dimissione: 980 pg/mL
Clearance in dimissione: 62 ml/min
"""

    assert extract_numeric_field_value("creatinine_discharge", evidence) == "1.1 mg/dL"
    assert extract_numeric_field_value("hemoglobin", evidence) == "12.4 g/dL"
    assert extract_numeric_field_value("pro_bnp_admission", evidence) == "3400 pg/mL"
    assert extract_numeric_field_value("pro_bnp_discharge", evidence) == "980 pg/mL"
    assert extract_numeric_field_value("creatinine_clearance_discharge", evidence) == "62 mL/min"


def test_pro_bnp_does_not_use_reason_for_admission_text():
    evidence = "Motivo del ricovero: paziente ricoverato per dispnea e scompenso cardiaco."

    assert extract_numeric_field_value("pro_bnp_admission", evidence) is None


def test_numeric_field_without_explicit_value_returns_none():
    evidence = "Esami ematici compatibili con lieve insufficienza renale, in miglioramento."

    assert extract_numeric_field_value("creatinine_discharge", evidence) is None
    assert extract_numeric_field_value("hemoglobin", evidence) is None


def test_extracts_vital_and_ejection_fraction_values():
    evidence = "Parametri alla dimissione: PA 120/70 mmHg, FC 68 bpm. Ecocardiogramma: FE 45%."

    assert extract_numeric_field_value("blood_pressure", evidence) == "120/70 mmHg"
    assert extract_numeric_field_value("heart_rate", evidence) == "68 bpm"
    assert extract_numeric_field_value("ejection_fraction_discharge", evidence) == "45%"
