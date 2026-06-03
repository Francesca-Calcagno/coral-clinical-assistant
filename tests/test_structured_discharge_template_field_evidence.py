from app.rag.discharge_field_queries import query_for_target
from app.rag.discharge_field_rag_schema import ClinicalEvidenceChunk, TargetEvidence, TemplateTarget
from app.rag.structured_discharge_template import build_sections_from_structured_template, render_structured_sections_markdown


STRUCTURED_VALUES = {
    "patient_id": "P1",
    "event_id": "E1",
    "event_code": "GSO1",
    "event_reason": "Ricovero per dispnea.",
    "adt_status": "dimesso",
    "primary_diagnosis": "Diagnosi strutturata",
    "secondary_diagnoses": "dato non disponibile",
    "surgeries_summary": "dato non disponibile",
}


def test_structured_template_uses_field_evidence_for_ecg_and_echo_without_mixing():
    template = {
        "sections": [
            {
                "key": "performed_exams",
                "title": "Esami eseguiti",
                "section_type": "structured_fields_or_rag",
                "source_policy": "diagnostic_rag_or_manual",
                "fields": [
                    {"key": "ecg", "label": "ECG"},
                    {"key": "echocardiogram", "label": "Ecocardiogramma"},
                ],
            }
        ]
    }
    field_evidence = {
        "performed_exams.ecg": _target_evidence("performed_exams.ecg", "ecg", "ECG: ritmo sinusale."),
        "performed_exams.echocardiogram": _target_evidence(
            "performed_exams.echocardiogram",
            "echocardiogram",
            "Ecocardiogramma: FE 45%.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]
    fields = {field["key"]: field for field in section["fields"]}

    assert fields["ecg"]["source"] == "field_aware_rag"
    assert "ritmo sinusale" in fields["ecg"]["value"]
    assert "FE 45" not in fields["ecg"]["value"]
    assert fields["echocardiogram"]["source"] == "field_aware_rag"
    assert "FE 45" in fields["echocardiogram"]["value"]
    assert "ritmo sinusale" not in fields["echocardiogram"]["value"]


def test_diagnostic_field_values_do_not_repeat_rendered_label():
    template = {
        "sections": [
            {
                "key": "performed_exams",
                "title": "Esami eseguiti",
                "section_type": "structured_fields_or_rag",
                "source_policy": "diagnostic_rag_or_manual",
                "fields": [
                    {"key": "ecg", "label": "ECG"},
                ],
            }
        ]
    }
    field_evidence = {
        "performed_exams.ecg": _target_evidence(
            "performed_exams.ecg",
            "ecg",
            "ECG: ECG: ritmo sinusale con QTc nei limiti.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]
    rendered = render_structured_sections_markdown("Lettera", [section])

    assert "ECG: ECG:" not in rendered
    assert "- ECG: ritmo sinusale" in rendered
    assert "QTc nei limiti" in rendered


def test_performed_exams_with_compiled_fields_does_not_render_missing_content():
    template = {
        "sections": [
            {
                "key": "performed_exams",
                "title": "Esami eseguiti",
                "section_type": "structured_fields_or_rag",
                "source_policy": "diagnostic_rag_or_manual",
                "fields": [
                    {"key": "ecg", "label": "ECG"},
                    {"key": "echocardiogram", "label": "Ecocardiogramma"},
                ],
            }
        ]
    }
    field_evidence = {
        "performed_exams.ecg": _target_evidence("performed_exams.ecg", "ecg", "ECG: ritmo sinusale."),
        "performed_exams.echocardiogram": _target_evidence(
            "performed_exams.echocardiogram",
            "echocardiogram",
            "Ecocardiogramma: FE 45%.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]
    rendered = render_structured_sections_markdown("Lettera", [section])

    assert section["content"] == ""
    assert "da completare a cura del medico" not in rendered
    assert "- ECG: ritmo sinusale" in rendered
    assert "- Ecocardiogramma: FE 45%" in rendered


def test_diagnostic_field_value_removes_repeated_label_inside_value():
    template = {
        "sections": [
            {
                "key": "performed_exams",
                "title": "Esami eseguiti",
                "section_type": "structured_fields_or_rag",
                "source_policy": "diagnostic_rag_or_manual",
                "fields": [{"key": "ecg", "label": "ECG"}],
            }
        ]
    }
    field_evidence = {
        "performed_exams.ecg": _target_evidence(
            "performed_exams.ecg",
            "ecg",
            "Riferito dolore toracico ECG invariato. ECG: ritmo sinusale con QTc nei limiti.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]
    rendered = render_structured_sections_markdown("Lettera", [section])

    assert "ECG: ritmo sinusale" not in section["fields"][0]["value"]
    assert "- ECG: Riferito dolore toracico ECG invariato. ritmo sinusale" in rendered


def test_blood_tests_diagnostic_audit_accepts_lab_chunks():
    template = {
        "sections": [
            {
                "key": "blood_tests",
                "title": "Esami ematici",
                "section_type": "structured_fields",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "blood_tests": _target_evidence(
            "blood_tests",
            "blood_tests",
            "Agli esami ematici PCR ed nt-proBNP in calo. Stabili valori di creatinina ed Hb durante il decorso.",
        )
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["narrative_debug"]["detected_section_role"] == "diagnostic_text"
    assert section["narrative_debug"]["accepted_chunks_count"] == 1
    assert section["narrative_debug"]["rejected_chunks_count"] == 0
    assert "nt-proBNP" in section["narrative_debug"]["accepted_evidence_preview"][0]["preview"]


def test_debug_target_accepted_chunk_is_not_rejected_ambiguously():
    template = {
        "sections": [
            {
                "key": "blood_tests",
                "title": "Esami ematici",
                "section_type": "structured_fields",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "blood_tests.lab_tests": _target_evidence(
            "blood_tests.lab_tests",
            "blood_tests",
            "Agli esami ematici PCR ed nt-proBNP in calo.",
        ),
        "blood_tests.blood_markers": _target_evidence(
            "blood_tests.blood_markers",
            "blood_tests",
            "Agli esami ematici PCR ed nt-proBNP in calo.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]
    debug = section["narrative_debug"]

    assert all(item["query_target"] for item in debug["accepted_evidence_preview"])
    assert all("target_key" in item for item in debug["accepted_evidence_preview"])
    accepted_previews = {item["preview"] for item in debug["accepted_evidence_preview"]}
    rejected_previews = {item["preview"] for item in debug["rejected_evidence_preview"]}
    assert accepted_previews.isdisjoint(rejected_previews)


def test_clinical_course_aggregates_multiple_accepted_subtarget_evidences(monkeypatch):
    import app.rag.structured_discharge_template as module

    captured = {}

    def fake_synthesizer(key, title, values, evidence, generation_mode=None):
        captured["evidence"] = evidence
        return "Decorso sintetizzato con piu evidenze."

    monkeypatch.setattr(module, "synthesize_field_aware_narrative", fake_synthesizer)
    template = {
        "sections": [
            {
                "key": "clinical_course",
                "title": "Decorso clinico",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "clinical_course.clinical_evolution": _target_evidence(
            "clinical_course.clinical_evolution",
            "course",
            "Durante la degenza progressivo miglioramento clinico.",
        ),
        "clinical_course.respiratory_support": _target_evidence(
            "clinical_course.respiratory_support",
            "course",
            "Durante il ricovero supporto ventilatorio con NIV.",
        ),
        "clinical_course.complications": _target_evidence(
            "clinical_course.complications",
            "course",
            "Successivamente peggioramento respiratorio monitorato.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["source"] == "rag"
    assert "progressivo miglioramento" in captured["evidence"]
    assert "supporto ventilatorio" in captured["evidence"]
    assert "peggioramento respiratorio" in captured["evidence"]
    assert section["narrative_debug"]["accepted_chunks_count"] == 3


def test_extended_narrative_promotes_best_partial_when_accepted_are_few(monkeypatch):
    import app.rag.structured_discharge_template as module

    captured = {}

    def fake_synthesizer(key, title, values, evidence, generation_mode=None):
        captured["evidence"] = evidence
        return "Decorso sintetizzato con evidenze accettate e parziali."

    monkeypatch.setattr(module, "synthesize_field_aware_narrative", fake_synthesizer)
    template = {
        "sections": [
            {
                "key": "clinical_course",
                "title": "Decorso clinico",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "clinical_course.clinical_evolution": _target_evidence(
            "clinical_course.clinical_evolution",
            "course",
            "Durante la degenza miglioramento clinico.",
        ),
        "clinical_course.infections": _target_evidence(
            "clinical_course.infections",
            "course",
            "Si segnala infezione.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]
    debug = section["narrative_debug"]

    assert "miglioramento clinico" in captured["evidence"]
    assert "infezione" in captured["evidence"]
    assert debug["used_partial_evidence_count"] >= 1
    assert debug["partial_promotion_reason"] == "accepted_evidence_below_minimum_support"
    assert any(item["evidence_tier"] == "partial" for item in debug["selected_evidence_preview"])


def test_blood_tests_qualitative_evidence_is_partial_without_numeric_invention():
    template = {
        "sections": [
            {
                "key": "blood_tests",
                "title": "Esami ematici",
                "section_type": "structured_fields",
                "source_policy": "structured_or_manual",
                "fields": [
                    {"key": "creatinine_discharge", "label": "Creatinina in dimissione"},
                    {"key": "hemoglobin", "label": "Hb"},
                ],
            }
        ]
    }
    field_evidence = {
        "blood_tests.creatinine_discharge": _target_evidence(
            "blood_tests.creatinine_discharge",
            "blood_tests",
            "Stabili valori di creatinina durante il decorso.",
        ),
        "blood_tests.hemoglobin": _target_evidence(
            "blood_tests.hemoglobin",
            "blood_tests",
            "Hb in calo senza valore numerico riportato.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]
    fields = {field["key"]: field for field in section["fields"]}

    assert section["source"] == "field_aware_rag_partial"
    assert section["requires_completion"] is True
    assert "partial_rag_evidence" in section["safety_flags"]
    assert fields["creatinine_discharge"]["value"] == "da completare a cura del medico"
    assert fields["hemoglobin"]["value"] == "da completare a cura del medico"
    assert section["narrative_debug"]["accepted_chunks_count"] == 0
    assert section["narrative_debug"]["partial_chunks_count"] == 2
    assert all(item["evidence_tier"] == "partial" for item in section["narrative_debug"]["partial_evidence_preview"])


def test_performed_exams_debug_distinguishes_fields_and_final_source():
    template = {
        "sections": [
            {
                "key": "performed_exams",
                "title": "Esami eseguiti",
                "section_type": "structured_fields_or_rag",
                "source_policy": "diagnostic_rag_or_manual",
                "fields": [
                    {"key": "ecg", "label": "ECG"},
                    {"key": "echocardiogram", "label": "Ecocardiogramma"},
                ],
            }
        ]
    }
    field_evidence = {
        "performed_exams.ecg": _target_evidence("performed_exams.ecg", "ecg", "ECG: ritmo sinusale."),
        "performed_exams.echocardiogram": _target_evidence(
            "performed_exams.echocardiogram",
            "echocardiogram",
            "Ecocardiogramma: FE 45%.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]
    debug = section["narrative_debug"]

    assert section["source"] == "field_aware_rag"
    assert debug["fields_source"] == "field_aware_rag"
    assert debug["narrative_source"] == "none"
    assert debug["final_source"] == "field_aware_rag"


def test_manual_required_section_ignores_field_evidence():
    template = {
        "sections": [
            {
                "key": "monitoring_indications",
                "title": "Indici di tempi di monitoraggio",
                "section_type": "narrative",
                "source_policy": "manual_required",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "monitoring_indications": _target_evidence("monitoring_indications", "course", "Controllare ECG tra 30 giorni.")
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["content"] == "da completare a cura del medico"
    assert section["source"] == "manual_required"
    assert section["requires_completion"] is True


def test_existing_therapy_section_uses_structured_discharge_therapy(monkeypatch):
    import app.rag.structured_discharge_template as module

    monkeypatch.setattr(module, "_load_discharge_therapy_records", lambda: [_therapy_record()])
    template = {
        "sections": [
            {
                "key": "recommended_therapy",
                "title": "Terapia consigliata",
                "section_type": "prescriptive",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ]
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=None)[0]

    assert section["source"] == "structured_therapy"
    assert section["requires_completion"] is False
    assert "Terapia consigliata alla dimissione" in section["content"]
    assert "Acido acetilsalicilico / Cardioaspirin 100 mg" in section["content"]
    assert "ore 08:00" in section["content"]
    assert "al bisogno" in section["content"]
    assert "somministrazione effettuata" not in section["content"].casefold()


def test_therapy_is_not_added_when_template_has_no_therapy_section(monkeypatch):
    import app.rag.structured_discharge_template as module

    monkeypatch.setattr(module, "_load_discharge_therapy_records", lambda: [_therapy_record()])
    template = {
        "sections": [
            {
                "key": "clinical_course",
                "title": "Decorso clinico",
                "section_type": "narrative",
                "source_policy": "manual_required",
                "fields": [],
            }
        ]
    }

    sections = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=None)
    rendered = render_structured_sections_markdown("Lettera", sections)

    assert [section["key"] for section in sections] == ["clinical_course"]
    assert "Terapia consigliata" not in rendered
    assert "Cardioaspirin" not in rendered


def test_therapy_requires_matching_patient_event_and_code(monkeypatch):
    import app.rag.structured_discharge_template as module

    mismatched = _therapy_record()
    mismatched["event"]["eventCode"] = "OTHER"
    monkeypatch.setattr(module, "_load_discharge_therapy_records", lambda: [mismatched])
    template = {
        "sections": [
            {
                "key": "recommended_therapy",
                "title": "Terapia consigliata",
                "section_type": "prescriptive",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ]
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=None)[0]

    assert section["content"] == "da completare a cura del medico"
    assert section["source"] == "manual_required"


def test_transferred_therapy_is_worded_as_transfer_continuation(monkeypatch):
    import app.rag.structured_discharge_template as module

    monkeypatch.setattr(module, "_load_discharge_therapy_records", lambda: [_therapy_record()])
    template = {
        "sections": [
            {
                "key": "recommended_therapy",
                "title": "Terapia alla dimissione",
                "section_type": "prescriptive",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ]
    }
    values = dict(STRUCTURED_VALUES, adt_status="trasferito")

    section = build_sections_from_structured_template(template, values, field_evidence=None)[0]

    assert "Terapia da proseguire al trasferimento" in section["content"]
    assert "prescrizione definitiva" not in section["content"].casefold()


def test_deceased_therapy_section_is_not_applicable(monkeypatch):
    import app.rag.structured_discharge_template as module

    monkeypatch.setattr(module, "_load_discharge_therapy_records", lambda: [_therapy_record()])
    template = {
        "sections": [
            {
                "key": "recommended_therapy",
                "title": "Terapia consigliata",
                "section_type": "prescriptive",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ]
    }
    values = dict(STRUCTURED_VALUES, adt_status="deceduto")

    section = build_sections_from_structured_template(template, values, field_evidence=None)[0]

    assert section["content"] == "Non applicabile: evento concluso con exitus."
    assert section["source"] == "structured_therapy"
    assert section["requires_completion"] is False


def test_without_field_evidence_legacy_path_still_runs(monkeypatch):
    import app.rag.structured_discharge_template as module

    monkeypatch.setattr(module, "build_rag_values_for_template_placeholders", lambda *args, **kwargs: {"hospital_course": "Decorso legacy"})
    monkeypatch.setattr(module, "synthesize_narrative_section", lambda key, title, values, content: content)
    template = {
        "sections": [
            {
                "key": "clinical_course",
                "title": "Decorso clinico",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            }
        ]
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES)[0]

    assert section["content"] == "Decorso legacy"
    assert section["source"] == "rag"


def test_numeric_fields_use_exact_values_and_missing_after_search():
    template = {
        "sections": [
            {
                "key": "blood_tests",
                "title": "Esami ematochimici",
                "section_type": "field_group",
                "source_policy": "field_rag_or_manual",
                "fields": [
                    {"key": "creatinine_discharge", "label": "Creatinina in dimissione"},
                    {"key": "hemoglobin", "label": "Hb"},
                    {"key": "pro_bnp_admission", "label": "ProBNP ingresso"},
                ],
            }
        ]
    }
    field_evidence = {
        "blood_tests.creatinine_discharge": _target_evidence(
            "blood_tests.creatinine_discharge",
            "blood_tests",
            "Esami ematici: creatinina in dimissione 1.1 mg/dL.",
        ),
        "blood_tests.hemoglobin": _target_evidence(
            "blood_tests.hemoglobin",
            "blood_tests",
            "Emocromo stabile senza valore Hb esplicito.",
        ),
        "blood_tests.pro_bnp_admission": _target_evidence(
            "blood_tests.pro_bnp_admission",
            "admission",
            "Motivo del ricovero: dispnea e scompenso cardiaco.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]
    fields = {field["key"]: field for field in section["fields"]}

    assert fields["creatinine_discharge"]["value"] == "1.1 mg/dL"
    assert fields["creatinine_discharge"]["source"] == "numeric_extractor"
    assert fields["creatinine_discharge"]["requires_completion"] is False
    assert fields["hemoglobin"]["value"] == "da completare a cura del medico"
    assert fields["hemoglobin"]["source"] == "missing_after_search"
    assert fields["pro_bnp_admission"]["source"] == "missing_after_search"


def test_risk_factors_prefer_structured_then_field_evidence_then_missing():
    template = {
        "sections": [
            {
                "key": "risk_factors",
                "title": "Fattori di rischio",
                "section_type": "field_group",
                "source_policy": "structured_or_field_rag",
                "fields": [
                    {"key": "diabetes", "label": "Diabete"},
                    {"key": "hypertension", "label": "Ipertensione"},
                    {"key": "smoking", "label": "Fumo"},
                ],
            }
        ]
    }
    structured_values = dict(STRUCTURED_VALUES, diabetes="Diabete mellito tipo 2")
    field_evidence = {
        "risk_factors.diabetes": _target_evidence(
            "risk_factors.diabetes",
            "risk_factors",
            "Anamnesi: nega diabete.",
        ),
        "risk_factors.hypertension": _target_evidence(
            "risk_factors.hypertension",
            "risk_factors",
            "Fattori di rischio: ipertensione arteriosa.",
        ),
        "risk_factors.smoking": _target_evidence(
            "risk_factors.smoking",
            "risk_factors",
            "Nessun riferimento al tabagismo.",
        ),
    }

    section = build_sections_from_structured_template(template, structured_values, field_evidence=field_evidence)[0]
    fields = {field["key"]: field for field in section["fields"]}

    assert fields["diabetes"]["value"] == "Diabete mellito tipo 2"
    assert fields["diabetes"]["source"] == "structured_event"
    assert fields["hypertension"]["value"] == "Presente"
    assert fields["hypertension"]["source"] == "field_aware_rag"
    assert fields["smoking"]["value"] == "da completare a cura del medico"
    assert fields["smoking"]["source"] == "missing_after_search"


def test_field_aware_narrative_keeps_clinical_course_discursive_and_scoped(monkeypatch):
    import app.rag.discharge_narrative_synthesizer as narrative_module

    monkeypatch.setattr(
        narrative_module,
        "_call_claude_text",
        lambda prompt: "Durante la degenza si è osservato miglioramento della dispnea con compenso emodinamico.",
    )
    template = {
        "sections": [
            {
                "key": "clinical_course",
                "title": "Decorso clinico",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "clinical_course": _target_evidence(
            "clinical_course",
            "course",
            "Decorso clinico: durante la degenza progressivo compenso emodinamico; terapia diuretica con miglioramento della dispnea.",
        )
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["source"] == "rag"
    assert "miglioramento della dispnea" in section["content"]
    assert section["requires_completion"] is False
    assert "field_aware_patient_scoped" in section["safety_flags"]


def test_manual_prescriptive_section_remains_blocked_even_with_evidence():
    template = {
        "sections": [
            {
                "key": "recommended_therapy",
                "title": "Terapia consigliata",
                "section_type": "narrative",
                "source_policy": "manual_required",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "recommended_therapy": _target_evidence("recommended_therapy", "therapy", "Terapia: aggiunge farmaco X.")
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["content"] == "da completare a cura del medico"
    assert section["source"] == "manual_required"


def test_deceased_event_does_not_generate_alive_stable_clinical_status():
    template = {
        "sections": [
            {
                "key": "clinical_status",
                "title": "Stato clinico alla dimissione",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            }
        ]
    }
    structured_values = dict(STRUCTURED_VALUES, adt_status="deceduto")
    field_evidence = {
        "clinical_status": _target_evidence(
            "clinical_status",
            "status",
            "Stato clinico: paziente sveglio, stabile, contattabile.",
        )
    }

    section = build_sections_from_structured_template(template, structured_values, field_evidence=field_evidence)[0]

    assert section["source"] == "structured_event"
    assert section["content"] == "Non applicabile: evento concluso con exitus."
    assert "stabile" not in section["content"].casefold()
    assert "not_applicable_exitus" in section["safety_flags"]


def test_discharge_numeric_fields_require_temporally_compatible_evidence():
    template = {
        "sections": [
            {
                "key": "clinical_status",
                "title": "Stato clinico",
                "section_type": "structured_fields",
                "source_policy": "structured_or_rag",
                "fields": [
                    {"key": "heart_rate", "label": "Frequenza cardiaca"},
                    {"key": "blood_pressure", "label": "P.A."},
                    {"key": "ejection_fraction_discharge", "label": "FE alla dimissione"},
                ],
            },
            {
                "key": "blood_tests",
                "title": "Esami ematici",
                "section_type": "structured_fields",
                "source_policy": "structured_or_manual",
                "fields": [
                    {"key": "creatinine_discharge", "label": "Creatinina in dimissione"},
                    {"key": "pro_bnp_discharge", "label": "ProBNP in dimissione"},
                ],
            },
        ]
    }
    field_evidence = {
        "clinical_status.heart_rate": _target_evidence(
            "clinical_status.heart_rate",
            "status",
            "Ingresso in shock: FC 125 bpm.",
        ),
        "clinical_status.blood_pressure": _target_evidence(
            "clinical_status.blood_pressure",
            "status",
            "Procedura urgente: PA 80/50 mmHg.",
        ),
        "clinical_status.ejection_fraction_discharge": _target_evidence(
            "clinical_status.ejection_fraction_discharge",
            "status",
            "Ecocardiogramma in fase acuta: FE 25%.",
        ),
        "blood_tests.creatinine_discharge": _target_evidence(
            "blood_tests.creatinine_discharge",
            "blood_tests",
            "All'ingresso creatinina 2.3 mg/dL.",
        ),
        "blood_tests.pro_bnp_discharge": _target_evidence(
            "blood_tests.pro_bnp_discharge",
            "blood_tests",
            "Accesso per dispnea con ProBNP 9000 pg/mL.",
        ),
    }

    sections = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)
    fields = {
        field["key"]: field
        for section in sections
        for field in section["fields"]
    }

    for key in ["heart_rate", "blood_pressure", "ejection_fraction_discharge", "creatinine_discharge", "pro_bnp_discharge"]:
        assert fields[key]["value"] == "da completare a cura del medico"
        assert fields[key]["source"] == "missing_after_search"


def test_discharge_numeric_fields_accept_explicit_final_context():
    template = {
        "sections": [
            {
                "key": "clinical_status",
                "title": "Stato clinico",
                "section_type": "structured_fields",
                "source_policy": "structured_or_rag",
                "fields": [
                    {"key": "heart_rate", "label": "Frequenza cardiaca"},
                    {"key": "ejection_fraction_discharge", "label": "FE alla dimissione"},
                ],
            }
        ]
    }
    field_evidence = {
        "clinical_status.heart_rate": _target_evidence(
            "clinical_status.heart_rate",
            "status",
            "Stato clinico alla dimissione: FC 72 bpm.",
        ),
        "clinical_status.ejection_fraction_discharge": _target_evidence(
            "clinical_status.ejection_fraction_discharge",
            "status",
            "Ecocardiogramma di controllo in dimissione: FE 40%.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]
    fields = {field["key"]: field for field in section["fields"]}

    assert fields["heart_rate"]["value"] == "72 bpm"
    assert fields["heart_rate"]["source"] == "numeric_extractor"
    assert fields["ejection_fraction_discharge"]["value"] == "40%"
    assert fields["ejection_fraction_discharge"]["source"] == "numeric_extractor"


def test_new_narrative_section_uses_policy_and_synthesizer(monkeypatch):
    import app.rag.structured_discharge_template as module

    monkeypatch.setattr(
        module,
        "synthesize_field_aware_narrative",
        lambda key, title, values, evidence, generation_mode=None: "Sintesi narrativa del decorso clinico.",
    )
    template = {
        "sections": [
            {
                "key": "ward_evolution",
                "title": "Evoluzione clinica in reparto",
                "section_type": "structured_or_manual",
                "source_policy": "structured_or_manual",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "ward_evolution": _target_evidence(
            "ward_evolution",
            "course",
            "Decorso clinico: progressivo compenso.",
        )
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["generation_policy"]["generation_mode"] == "extended_narrative"
    assert section["content"] == "Sintesi narrativa del decorso clinico."
    assert section["source"] == "rag"


def test_narrative_section_uses_subtarget_evidence_and_exposes_debug(monkeypatch):
    import app.rag.structured_discharge_template as module

    captured = {}

    def fake_synthesizer(key, title, values, evidence, generation_mode=None):
        captured["evidence"] = evidence
        return "Decorso sintetizzato da evidenze section-aware."

    monkeypatch.setattr(module, "synthesize_field_aware_narrative", fake_synthesizer)
    template = {
        "sections": [
            {
                "key": "ward_evolution",
                "title": "Evoluzione clinica in reparto",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "ward_evolution.clinical_evolution": _target_evidence(
            "ward_evolution.clinical_evolution",
            "course",
            "Durante la degenza progressivo miglioramento clinico.",
        ),
        "ward_evolution.complications": _target_evidence(
            "ward_evolution.complications",
            "course",
            "Durante il ricovero episodio di insufficienza respiratoria.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["content"] == "Decorso sintetizzato da evidenze section-aware."
    assert "progressivo miglioramento" in captured["evidence"]
    assert "insufficienza respiratoria" in captured["evidence"]
    assert section["narrative_debug"]["retrieved_chunks_count"] == 2
    assert "ward_evolution.clinical_evolution" in section["narrative_debug"]["generated_targets"]


def test_final_narrative_cleanup_removes_immediate_formula_repetitions(monkeypatch):
    import app.rag.structured_discharge_template as module

    monkeypatch.setattr(
        module,
        "synthesize_field_aware_narrative",
        lambda key, title, values, evidence, generation_mode=None: (
            "Durante la degenza, la degenza è stata caratterizzata da supporto ventilatorio con NIV. "
            "ECG: ECG: ritmo sinusale."
        ),
    )
    template = {
        "sections": [
            {
                "key": "clinical_evolution",
                "title": "Evoluzione clinica",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "clinical_evolution.clinical_evolution": _target_evidence(
            "clinical_evolution.clinical_evolution",
            "course",
            "Durante la degenza supporto ventilatorio con NIV.",
        ),
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert "Durante la degenza, la degenza" not in section["content"]
    assert "ECG: ECG:" not in section["content"]
    assert "supporto ventilatorio con NIV" in section["content"]
    assert "ritmo sinusale" in section["content"]


def test_structured_diagnosis_section_preserves_readable_newlines():
    template = {
        "sections": [
            {
                "key": "diagnosis_and_interventions",
                "title": "Diagnosi ed interventi",
                "section_type": "structured",
                "source_policy": "structured",
                "fields": [],
            }
        ]
    }
    values = dict(
        STRUCTURED_VALUES,
        primary_diagnosis="Politrauma",
        secondary_diagnoses="Insufficienza respiratoria",
        surgeries_summary="2026-01-01 - 00.00 - Procedura chirurgica",
    )

    section = build_sections_from_structured_template(template, values)[0]

    assert "Diagnosi principale: Politrauma\nDiagnosi secondarie: Insufficienza respiratoria" in section["content"]
    assert "\nInterventi/procedure codificate:" in section["content"]


def test_generic_outcome_section_does_not_use_reason_fallback_when_evidence_is_empty():
    template = {
        "sections": [
            {
                "key": "surgical_outcome",
                "title": "Esito clinico",
                "section_type": "narrative",
                "source_policy": "rag",
                "fields": [],
            }
        ]
    }
    field_evidence = {
        "surgical_outcome.hospital_outcome": _target_evidence(
            "surgical_outcome.hospital_outcome",
            "discharge_status",
            "",
        )
    }

    section = build_sections_from_structured_template(template, STRUCTURED_VALUES, field_evidence=field_evidence)[0]

    assert section["source"] == "missing_after_search"
    assert section["content"] == "da completare a cura del medico"
    assert "Il ricovero" not in section["content"]


def _target_evidence(target_id: str, category: str, text: str) -> TargetEvidence:
    field_key = target_id.split(".")[-1] if "." in target_id else None
    target = TemplateTarget(
        target_id=target_id,
        kind="field" if field_key else "section",
        section_key=target_id.split(".")[0],
        section_title="Sezione",
        section_type="narrative",
        source_policy="rag",
        field_key=field_key,
        field_label=field_key,
    )
    return TargetEvidence(
        target=target,
        query=query_for_target(target),
        evidence=(
            ClinicalEvidenceChunk(
                text=text,
                metadata={"patient_id": "P1", "event_id": "E1"},
                clinical_category=category,
                target_key=target_id,
            ),
        ),
    )


def _therapy_record() -> dict:
    return {
        "event": {
            "eventId": "E1",
            "eventCode": "GSO1",
            "patientId": "P1",
        },
        "therapy": [
            {
                "notes": "Proseguire secondo indicazione clinica.",
                "drugs": [
                    {
                        "name": "Cardioaspirin 100 mg",
                        "activeIngredient": "Acido acetilsalicilico",
                        "administrationRoute": "orale",
                        "administrationMethod": "orale",
                        "scheduledTimes": ["08:00"],
                        "qta": "100",
                        "um": "mg",
                        "asNeeded": False,
                        "administrations": [
                            {
                                "notes": "Somministrazione effettuata durante il ricovero.",
                                "startedAt": "2024-01-01 08:00:00",
                            }
                        ],
                    },
                    {
                        "name": "Paracetamolo 500 mg",
                        "activeIngredient": "Paracetamolo",
                        "administrationRoute": "orale",
                        "administrationMethod": "orale",
                        "scheduledTimes": [],
                        "qta": "500",
                        "um": "mg",
                        "asNeeded": True,
                    },
                ],
            }
        ],
    }
