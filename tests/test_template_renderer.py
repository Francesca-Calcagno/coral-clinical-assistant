from pathlib import Path

import pytest

from app.rag import template_extractor
from app.rag.template_extractor import save_department_template
from app.rag.template_renderer import render_department_template


TEMPLATE = """# Lettera di dimissione - cardiologia

## DATI PAZIENTE

Nome: {patient_name}
Cognome: {patient_surname}
Nato il: {birth_date}
Evento: {event_code}
Reparto: {uo_description}

## DIAGNOSI DI DIMISSIONE

{discharge_diagnosis}

## DATI CLINICI RILEVANTI

{clinical_relevant_data}

## MOTIVO DEL RICOVERO

{admission_reason}

## DECORSO CLINICO

{hospital_course}

## TERAPIA ALLA DIMISSIONE

{therapy}

## RACCOMANDAZIONI

{recommendations}

## FOLLOW-UP

{follow_up}

## PROGNOSI

{prognosis}
"""


def setup_template_root(tmp_path):
    template_extractor.TEMPLATE_ROOT = Path(tmp_path) / "templates" / "discharge_letters"


def complete_record():
    return {
        "content": {
            "patient": {
                "name": "Mario",
                "surname": "Rossi",
                "birthDate": "1958-03-15",
                "allergy": "Penicillina",
            },
            "event": {
                "eventCode": "GSO_2026000001",
                "uoDescription": "Reparto Cardiologia",
                "eventReason": "Dolore toracico e sospetto infarto miocardico acuto",
                "dateStart": "2026-04-20T09:15:00",
                "dateArchived": "2026-04-27T10:00:00",
                "diagnosis": {
                    "primary": "Infarto miocardico acuto",
                    "primaryCode": "I21.9",
                    "secondary": ["Ipertensione essenziale"],
                },
                "surgeries": {
                    "items": [
                        {
                            "description": "Angioplastica coronarica transluminale percutanea",
                            "date": "2026-04-21",
                        }
                    ]
                },
                "drg": {"code": "247", "description": "Stent coronarico con infarto miocardico acuto"},
                "adt": {"status": "ricoverato", "admissionType": "ordinario"},
                "therapy": ["ASA 100 mg", "Bisoprololo 2.5 mg"],
                "recommendations": "Monitorare pressione arteriosa e sintomi.",
                "follow_up": "Controllo cardiologico a 30 giorni.",
                "prognosis": "Favorevole salvo complicanze.",
            },
        }
    }


def test_rendering_with_complete_data(tmp_path):
    setup_template_root(tmp_path)
    save_department_template("cardiologia", TEMPLATE)

    rendered = render_department_template("cardiologia", complete_record())

    assert "Mario" in rendered
    assert "Rossi" in rendered
    assert "1958-03-15" in rendered
    assert "GSO_2026000001" in rendered
    assert "Reparto Cardiologia" in rendered
    assert "Infarto miocardico acuto (I21.9)" in rendered
    assert "Allergie: Penicillina" in rendered
    assert "Dolore toracico" in rendered
    assert "Angioplastica coronarica" in rendered
    assert "ASA 100 mg" in rendered
    assert "Controllo cardiologico a 30 giorni" in rendered


def test_rendering_with_missing_data_uses_clear_fallbacks(tmp_path):
    setup_template_root(tmp_path)
    save_department_template("cardiologia", TEMPLATE)

    rendered = render_department_template("cardiologia", {"content": {"patient": {"name": "Lucia"}, "event": {}}})

    assert "Nome: Lucia" in rendered
    assert "Cognome: dato non disponibile" in rendered
    assert "Evento: dato non disponibile" in rendered
    assert "da completare a cura del medico" in rendered


def test_no_main_placeholder_remains_uncompiled(tmp_path):
    setup_template_root(tmp_path)
    save_department_template("cardiologia", TEMPLATE)

    rendered = render_department_template("cardiologia", complete_record())

    assert "{patient_name}" not in rendered
    assert "{patient_surname}" not in rendered
    assert "{birth_date}" not in rendered
    assert "{event_code}" not in rendered
    assert "{discharge_diagnosis}" not in rendered
    assert "{hospital_course}" not in rendered
    assert "{follow_up}" not in rendered


def test_renderer_does_not_use_example_patient_data(tmp_path):
    setup_template_root(tmp_path)
    save_department_template(
        "cardiologia",
        TEMPLATE + "\n## SEZIONE NON RICONOSCIUTA\n\n{section_content_sezione_non_riconosciuta}\n",
    )

    rendered = render_department_template("cardiologia", complete_record())

    assert "TEST TEST" not in rendered
    assert "TSTTST70B01H501Z" not in rendered
    assert "Infarto esempio" not in rendered
    assert "{section_content_sezione_non_riconosciuta}" not in rendered
    assert "da completare a cura del medico" in rendered


def test_missing_department_template_has_clear_error(tmp_path):
    setup_template_root(tmp_path)

    with pytest.raises(FileNotFoundError, match="Template Markdown legacy per reparto 'utic' non trovato"):
        render_department_template("utic", complete_record())
