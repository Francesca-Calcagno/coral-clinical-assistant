import json

from scripts.extract_discharge_templates import extract_discharge_templates


def test_extract_discharge_templates_creates_structured_json_and_preview(tmp_path):
    source_dir = tmp_path / "documents" / "discharge_letters"
    output_dir = tmp_path / "templates" / "discharge_letters_structured"
    example_dir = source_dir / "cardiologia_ragusa"
    example_dir.mkdir(parents=True)
    example_file = example_dir / "lettera_1.txt"
    example_file.write_text(
        """
DATI PAZIENTE
Nome: Mario
Cognome: Rossi
Data di nascita: 01/02/1950
Codice fiscale: RSSMRA50B01H501Z
Codice evento: GSO_2026999999

MOTIVO DEL RICOVERO:
Dolore toracico oppressivo insorto a domicilio con lunga descrizione clinica specifica del paziente esempio.

DECORSO CLINICO:
Il paziente e stato sottoposto a trattamento specifico con dettagli clinici lunghi da non copiare nel template finale.

SEZIONE LOCALE:
Questa sezione non e nota al sistema e contiene contenuto variabile.
""",
        encoding="utf-8",
    )

    reports = extract_discharge_templates(source_dir=source_dir, output_dir=output_dir)

    template_path = output_dir / "cardiologia_ragusa.json"
    preview_path = output_dir / "cardiologia_ragusa.preview.md"
    template = json.loads(template_path.read_text(encoding="utf-8"))
    preview = preview_path.read_text(encoding="utf-8")
    keys = [section["key"] for section in template["sections"]]

    assert output_dir.exists()
    assert template_path.exists()
    assert preview_path.exists()
    assert reports[0]["source_file"] == str(example_file)
    assert reports[0]["department_key"] == "cardiologia_ragusa"
    assert reports[0]["template_path"] == str(template_path)
    assert reports[0]["preview_path"] == str(preview_path)
    assert reports[0]["sections_detected"] == len(template["sections"])
    assert reports[0]["output_created"] is True
    assert "reason_for_admission" in keys
    assert "clinical_course" in keys
    assert "## MOTIVO DEL RICOVERO" in preview
    assert "## DECORSO CLINICO" in preview
    assert "Dolore toracico oppressivo insorto a domicilio" not in preview
    assert "trattamento specifico con dettagli clinici lunghi" not in preview


def test_direct_files_use_filename_as_department_key(tmp_path):
    source_dir = tmp_path / "documents" / "discharge_letters"
    output_dir = tmp_path / "templates" / "discharge_letters_structured"
    source_dir.mkdir(parents=True)
    (source_dir / "medicina_generale.txt").write_text(
        "DECORSO CLINICO:\nContenuto paziente esempio da rimuovere.",
        encoding="utf-8",
    )

    reports = extract_discharge_templates(source_dir=source_dir, output_dir=output_dir)

    assert (output_dir / "medicina_generale.json").exists()
    assert (output_dir / "medicina_generale.preview.md").exists()
    assert reports[0]["department_key"] == "medicina_generale"
