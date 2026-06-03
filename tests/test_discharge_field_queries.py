from app.rag.discharge_field_queries import queries_for_targets, query_for_target
from app.rag.discharge_field_rag_schema import TemplateTarget


def test_query_for_ecg_target_has_ecg_terms_and_category_hint():
    target = TemplateTarget(
        target_id="performed_exams.ecg",
        kind="field",
        section_key="performed_exams",
        section_title="Esami eseguiti",
        section_type="structured_fields_or_rag",
        source_policy="diagnostic_rag_or_manual",
        field_key="ecg",
        field_label="ECG",
    )

    query = query_for_target(target)

    assert "ecg" in query.query
    assert "elettrocardiogramma" in query.query
    assert "ecg" in query.required_terms
    assert query.category_hints == ("ecg",)


def test_query_for_unknown_target_falls_back_to_template_labels():
    target = TemplateTarget(
        target_id="custom_section.custom_field",
        kind="field",
        section_key="custom_section",
        section_title="Sezione personalizzata",
        section_type="structured_fields",
        source_policy="structured_or_manual",
        field_key="custom_field",
        field_label="Parametro respiratorio",
    )

    query = query_for_target(target)

    assert "sezione" in query.query
    assert "parametro" in query.query
    assert "respiratorio" in query.query


def test_queries_for_targets_preserves_target_ids():
    targets = [
        TemplateTarget("reason_for_admission", "section", "reason_for_admission", "Motivo del ricovero", "narrative", "structured_plus_rag"),
        TemplateTarget("performed_exams.echocardiogram", "field", "performed_exams", "Esami eseguiti", "structured_fields_or_rag", "diagnostic_rag_or_manual", "echocardiogram", "Ecocardiogramma"),
    ]

    queries = queries_for_targets(targets)

    assert set(queries) == {"reason_for_admission", "performed_exams.echocardiogram"}
    assert "motivo" in queries["reason_for_admission"].query
    assert "ecocardiogramma" in queries["performed_exams.echocardiogram"].query


def test_subtarget_queries_include_section_specific_terms():
    targets = [
        TemplateTarget("reason_for_admission.initial_symptoms", "section", "reason_for_admission", "Motivo del ricovero", "narrative", "rag", "initial_symptoms", "sintomi iniziali"),
        TemplateTarget("clinical_course.complications", "section", "clinical_course", "Decorso clinico", "narrative", "rag", "complications", "complicanze"),
        TemplateTarget("prognosis.hospital_outcome", "section", "prognosis", "Prognosi", "narrative", "rag", "hospital_outcome", "esito del ricovero"),
    ]

    queries = queries_for_targets(targets)

    assert "sintomi" in queries["reason_for_admission.initial_symptoms"].query
    assert "quadro" not in queries["prognosis.hospital_outcome"].query
    assert "complicanze" in queries["clinical_course.complications"].query
    assert "esito" in queries["prognosis.hospital_outcome"].query
    assert "motivo del ricovero" not in queries["prognosis.hospital_outcome"].query


def test_queries_use_structured_diagnoses_for_expansion():
    targets = [
        TemplateTarget("reason_for_admission.acute_picture", "section", "reason_for_admission", "Motivo del ricovero", "narrative", "rag", "acute_picture", "quadro acuto"),
        TemplateTarget("clinical_relevant_data.lab_tests", "section", "clinical_relevant_data", "Dati clinici e laboratorio", "narrative", "rag", "lab_tests", "esami laboratorio"),
    ]
    structured_values = {
        "primary_diagnosis": "Insufficienza respiratoria cronica riacutizzata",
        "secondary_diagnoses": "Anemia, fibrillazione atriale",
    }

    queries = queries_for_targets(targets, structured_values=structured_values)

    assert "insufficienza respiratoria" in queries["reason_for_admission.acute_picture"].query
    assert "NIV" in queries["reason_for_admission.acute_picture"].query
    assert "emoglobina" in queries["clinical_relevant_data.lab_tests"].query
    assert "fibrillazione atriale" in queries["clinical_relevant_data.lab_tests"].query
