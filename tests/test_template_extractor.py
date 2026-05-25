from pathlib import Path

from app.rag import template_extractor
from app.rag.template_extractor import (
    extract_template_from_example,
    extract_template_from_text,
    load_department_template,
    save_department_template,
)


CARDIOLOGY_EXAMPLE = """
DATI PAZIENTE
Nome: TEST
Cognome: TEST
Data di nascita: 01/02/1970
Codice fiscale: TSTTST70B01H501Z
Codice evento: GSO_2026000001

MOTIVO DEL RICOVERO:
Dolore toracico oppressivo con rialzo troponinico.

DIAGNOSI DI DIMISSIONE:
Infarto miocardico acuto NSTEMI.

DECORSO CLINICO:
Il paziente TEST TEST e stato sottoposto a coronarografia.

TERAPIA ALLA DIMISSIONE:
Acido acetilsalicilico e beta bloccante.

FOLLOW-UP:
Controllo cardiologico a 30 giorni.
"""


def test_extract_template_from_cardiology_text_keeps_real_sections_and_placeholders():
    template = extract_template_from_text(CARDIOLOGY_EXAMPLE)

    assert "## DATI PAZIENTE" in template
    assert "## MOTIVO DEL RICOVERO" in template
    assert "## DIAGNOSI DI DIMISSIONE" in template
    assert "## DECORSO CLINICO" in template
    assert "## TERAPIA ALLA DIMISSIONE" in template
    assert "## FOLLOW-UP" in template
    assert "{patient_name}" in template
    assert "{patient_surname}" in template
    assert "{birth_date}" in template
    assert "{event_code}" in template
    assert "{reason_for_admission}" in template
    assert "{primary_diagnosis}" in template
    assert "{hospital_course}" in template
    assert "{discharge_therapy}" in template
    assert "{discharge_instructions}" in template


def test_template_does_not_keep_example_patient_data_or_fiscal_code():
    template = extract_template_from_text(CARDIOLOGY_EXAMPLE)

    assert "TEST TEST" not in template
    assert "TSTTST70B01H501Z" not in template
    assert "GSO_2026000001" not in template
    assert "Infarto miocardico acuto NSTEMI" not in template


def test_unknown_section_is_kept_with_generic_placeholder():
    template = extract_template_from_text("""
SEZIONE LOCALE CARDIOLOGIA:
Contenuto variabile del reparto.
""")

    assert "## SEZIONE LOCALE CARDIOLOGIA" in template
    assert "{da_completare_a_cura_del_medico}" in template
    assert "Contenuto variabile del reparto" not in template


def test_save_and_load_department_template(tmp_path):
    template_extractor.TEMPLATE_ROOT = Path(tmp_path) / "templates" / "discharge_letters"
    template = extract_template_from_example("cardiologia", CARDIOLOGY_EXAMPLE)

    saved_path = save_department_template("cardiologia", template)
    loaded = load_department_template("cardiologia")

    assert saved_path.name == "cardiologia.md"
    assert saved_path.exists()
    assert loaded == template


def test_allows_different_templates_for_cardiologia_medicina_and_utic(tmp_path):
    template_extractor.TEMPLATE_ROOT = Path(tmp_path) / "templates" / "discharge_letters"

    cardiologia = extract_template_from_example("cardiologia", "DIAGNOSI DI DIMISSIONE:\nDato variabile")
    medicina = extract_template_from_example("medicina", "ANAMNESI:\nDato variabile")
    utic = extract_template_from_example("utic", "PROGNOSI:\nDato variabile")

    save_department_template("cardiologia", cardiologia)
    save_department_template("medicina", medicina)
    save_department_template("utic", utic)

    assert load_department_template("cardiologia") != load_department_template("medicina")
    assert load_department_template("medicina") != load_department_template("utic")
    assert "{primary_diagnosis}" in load_department_template("cardiologia")
    assert "{reason_for_admission}" in load_department_template("medicina")
    assert "{discharge_status}" in load_department_template("utic")
