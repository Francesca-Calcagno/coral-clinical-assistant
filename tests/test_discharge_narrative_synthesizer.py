from app.rag import discharge_narrative_synthesizer
from app.rag.discharge_narrative_synthesizer import (
    EXITUS_INSTRUCTIONS,
    build_section_synthesis_prompt,
    generate_synthesized_discharge_draft,
    synthesize_narrative_section,
    synthesize_discharge_draft_sections,
)


def test_prompt_contains_safety_rules():
    prompt = build_section_synthesis_prompt(
        "Decorso clinico",
        "Testo clinico RAG",
        _structured_values(),
    )

    assert "non inventare" in prompt.casefold()
    assert "I dati strutturati prevalgono sempre sul RAG" in prompt
    assert "da completare a cura del medico" in prompt
    assert EXITUS_INSTRUCTIONS in prompt
    assert "senza ripetere il titolo" in prompt


def test_prompt_contains_discharge_letter_instructions():
    prompt = build_section_synthesis_prompt(
        "Motivo del ricovero",
        "Testo clinico RAG",
        _structured_values(),
    )

    assert "lettera di dimissione clinica reale" in prompt.casefold()
    assert "elimina frasi amministrative" in prompt.casefold()
    assert "non riscrivere in 'decorso clinico' il motivo del ricovero" in prompt.casefold()
    assert "motivo/eventreason" in prompt.casefold()
    assert "reparto/utic" not in prompt.casefold()
    assert "ambito ospedaliero specialistico" in prompt.casefold()


def test_reason_for_admission_event_reason_is_rendered_as_full_sentence():
    rendered = discharge_narrative_synthesizer._event_reason_sentence("Ricovero per shock cardiogeno")

    assert rendered == "Il ricovero è stato motivato da shock cardiogeno."


def test_normalize_affirmative_si_only_accents_boolean_yes_answers():
    cleaned = discharge_narrative_synthesizer._normalize_affirmative_si(
        "Si segnala dolore toracico. Si."
    )

    assert cleaned == "Si segnala dolore toracico. Sì."


def test_section_llm_prompt_contains_role_evidence_and_constraints():
    prompt = discharge_narrative_synthesizer.build_narrative_section_llm_prompt(
        "ward_evolution",
        "Evoluzione clinica",
        "extended_narrative",
        _structured_values(),
        "Durante la degenza supporto ventilatorio con NIV.",
    )

    lowered = prompt.casefold()
    assert "ruolo clinico della sezione" in lowered
    assert "chunk rag accettati" in lowered
    assert "non copiare testo grezzo" in lowered
    assert "non usare abbreviazioni" in lowered
    assert "2-5 frasi" not in lowered
    assert "4-8 frasi" in lowered


def test_clean_clinical_note_for_narrative_removes_admin_and_keeps_clinical_info():
    cleaned = discharge_narrative_synthesizer.clean_clinical_note_for_narrative(
        "Ingresso in UTIC per shock cardiogeno.\n"
        "Compilazione a posteriori per procedura in sala.\n"
        "Vedi allegato referto.\n"
    )

    assert "Compilazione a posteriori" not in cleaned
    assert "Vedi allegato" not in cleaned
    assert "Ingresso in UTIC" in cleaned


def test_motivo_del_ricovero_locally_synthesized_has_minimum_admission_content():
    source = (
        "Data 01/01/2024 Ingresso da pronto soccorso per dolore toracico acuto, ipotensione e dispnea, "
        "con sospetto shock cardiogeno. Procedura urgente in sala di emodinamica e trasferimento in UTIC per "
        "supporto emodinamico e monitoraggio intensivo. Il motivo del ricovero era una sindrome coronarica acuta con "
        "instabilita emodinamica e necessità di terapia invasiva. L'accesso in ospedale è avvenuto da pronto soccorso con "
        "aggravamento rapido dei parametri vitali e un quadro iniziale di insufficienza cardiaca acuta."
    )
    result = discharge_narrative_synthesizer.synthesize_section_locally(
        "Motivo del ricovero",
        source,
        {},
    )

    assert "compilazione a posteriori" not in result.casefold()
    assert len(result) >= 250
    assert "Il ricovero in UTIC" not in result
    assert (
        "gestione ospedaliera specialistica del quadro clinico acuto" in result
        or "gestione ospedaliera specialistica" in result
    )


def test_high_acuity_context_does_not_require_department_name():
    source = (
        "Accesso da pronto soccorso per shock cardiogeno con instabilita emodinamica. "
        "Avviato supporto ventilatorio con NIV e inotropi per procedura urgente di emodinamica."
    )

    result = discharge_narrative_synthesizer.synthesize_section_locally(
        "Motivo del ricovero",
        source,
        {},
    )

    assert discharge_narrative_synthesizer.has_high_acuity_context(source) is True
    assert "UTIC" not in result
    assert "gestione ospedaliera specialistica del quadro clinico acuto" in result


def test_non_high_acuity_reason_uses_general_admission_sentence():
    source = "Accesso in ospedale per dolore toracico e necessita di inquadramento diagnostico."

    result = discharge_narrative_synthesizer.synthesize_section_locally(
        "Motivo del ricovero",
        source,
        {},
    )

    assert "Il ricovero in UTIC" not in result
    assert "inquadramento e trattamento ospedaliero del quadro clinico acuto" in result


def test_reason_for_admission_narrative_section_removes_raw_operational_note():
    original_call = discharge_narrative_synthesizer._call_claude_text
    discharge_narrative_synthesizer._call_claude_text = lambda prompt: (
        "Il ricovero in UTIC è stato motivato da shock cardiogeno e procedura emodinamica urgente."
    )
    source = (
        "Data 03/04/2022 09:10\n"
        "Descrizione\n"
        "Compilazione a posteriori.\n"
        "09:10 Ingresso in sala ore 9.10. Procedura con assistenza rianimatoria. Infusione di inotropi."
    )

    try:
        result = synthesize_narrative_section(
            "reason_for_admission",
            "Motivo del ricovero",
            {
                "event_reason": "Ricovero in UTIC per shock cardiogeno, procedura emodinamica e successivo decorso critico",
                "adt_status": "dimesso",
            },
            source,
            generation_mode="short_narrative",
        )
    finally:
        discharge_narrative_synthesizer._call_claude_text = original_call

    assert "09:10 Ingresso in sala" not in result
    assert "compilazione a posteriori" not in result.casefold()
    assert "Ingresso in sala ore" not in result
    assert "Ingresso in sala" not in result
    assert "Dalle evidenze iniziali risultano" not in result
    assert "successivo decorso critico" not in result
    assert ";" not in result
    assert "Il ricovero in UTIC" not in result
    assert result.strip() != "Ingresso in sala ore 9.10. Procedura con assistenza rianimatoria. Infusione di inotropi."


def test_narrative_section_fallback_without_llm_does_not_copy_chunks(monkeypatch):
    monkeypatch.setattr(
        discharge_narrative_synthesizer,
        "_call_claude_text",
        lambda prompt: (_ for _ in ()).throw(RuntimeError("Claude non disponibile")),
    )

    result = synthesize_narrative_section(
        "ward_evolution",
        "Evoluzione clinica",
        {"adt_status": "dimesso"},
        "Durante la degenza pz agitato con note grezze e dettagli di diario.",
        generation_mode="extended_narrative",
    )

    assert result == "da completare a cura del medico"
    assert "pz agitato" not in result


def test_decorso_clinico_locally_synthesized_avoids_duplicate_admission_reason():
    source = (
        "Data 01/02/2024 Ingresso da PS per dolore toracico acuto e shock cardiogeno. "
        "Successivo decorso caratterizzato da stabilizzazione emodinamica e miglioramento della funzione ventricolare sinistra.\n"
        "Data 05/02/2024 Il paziente ha proseguito con terapia medica e recupero funzionale."
    )
    result = discharge_narrative_synthesizer.synthesize_section_locally(
        "Decorso clinico",
        source,
        {},
    )

    assert "ingresso da ps" not in result.casefold()
    assert "motivo del ricovero" not in result.casefold()


def test_synthesized_draft_keeps_template_headings(monkeypatch):
    monkeypatch.setattr(
        discharge_narrative_synthesizer,
        "_call_claude_text",
        lambda prompt: "Sezione sintetizzata.",
    )
    draft = "# Lettera\n\n## Diagnosi\n\nDiagnosi strutturata\n\n## Decorso clinico\n\nDecorso lungo"

    result = synthesize_discharge_draft_sections(draft, _structured_values())

    assert "# Lettera" in result
    assert "## Diagnosi" in result
    assert "## Decorso clinico" in result
    assert "Sezione sintetizzata." in result


def test_synthesized_draft_does_not_modify_structured_sections(monkeypatch):
    monkeypatch.setattr(
        discharge_narrative_synthesizer,
        "_call_claude_text",
        lambda prompt: "Testo sintetizzato",
    )
    draft = (
        "# Lettera\n\n"
        "## Dati paziente\n\nNome: Carlo Cardiologia\n\n"
        "## Evento\n\nCodice evento: GSO_2021008784\n\n"
        "## Diagnosi di dimissione\n\nDecorso cardiologico complesso\n\n"
        "## Decorso clinico\n\nDecorso da sintetizzare"
    )

    result = synthesize_discharge_draft_sections(draft, _structured_values())

    assert "Nome: Carlo Cardiologia" in result
    assert "Codice evento: GSO_2021008784" in result
    assert "Decorso cardiologico complesso" in result
    assert "Testo sintetizzato" in result


def test_synthesized_draft_no_debug_metadata(monkeypatch):
    monkeypatch.setattr(
        discharge_narrative_synthesizer,
        "_call_claude_text",
        lambda prompt: "Decorso sintetizzato senza metadata.",
    )
    draft = (
        "# Lettera\n\n"
        "## Decorso clinico\n\n"
        "source_file: test.pdf\nscore: 5\nscore_reason: test\nentry_index: 0\ntext:\nDecorso clinico"
    )

    result = synthesize_discharge_draft_sections(draft, _structured_values())

    assert "source_file" not in result
    assert "score:" not in result
    assert "score_reason" not in result
    assert "entry_index" not in result
    assert "text:" not in result


def test_deceased_event_synthesized_keeps_non_applicable_instructions(monkeypatch):
    monkeypatch.setattr(
        discharge_narrative_synthesizer,
        "_call_claude_text",
        lambda prompt: "Controllo ambulatoriale inventato",
    )
    draft = (
        "# Lettera\n\n"
        "## Follow-up consigliato presso ambulatorio ospedaliero\n\n"
        "Non applicabile: evento concluso con exitus."
    )

    result = synthesize_discharge_draft_sections(draft, _structured_values(adt_status="deceduto"))

    assert EXITUS_INSTRUCTIONS in result
    assert "Controllo ambulatoriale inventato" not in result


def test_no_cross_patient_leakage(monkeypatch):
    monkeypatch.setattr(
        discharge_narrative_synthesizer,
        "_call_claude_text",
        lambda prompt: "Decorso sintetizzato per GSO_2021008784.",
    )

    draft = generate_synthesized_discharge_draft(event_code="GSO_2021008784")

    assert "GSO_2022004399" not in draft
    assert "GSO_2022003045" not in draft


def _structured_values(adt_status="dimesso"):
    return {
        "patient_full_name": "Carlo Cardiologia",
        "patient_id": "P_RAG_CARD_001",
        "event_id": "EVT-2021-08784",
        "event_code": "GSO_2021008784",
        "department": "Cardiologia Ragusa",
        "primary_diagnosis": "Decorso cardiologico complesso",
        "drg_code": "127",
        "drg_description": "Insufficienza cardiaca e shock",
        "adt_status": adt_status,
        "admission_date": "2021-10-18T15:00:00",
        "discharge_date": "2021-11-23T10:05:00",
        "surgeries_summary": "dato non disponibile",
    }
