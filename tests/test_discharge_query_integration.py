import sys
import types
import asyncio
import json
import re
from pathlib import Path

sys.modules.setdefault(
    "anthropic",
    types.SimpleNamespace(AsyncAnthropic=object, APIError=Exception),
)

from app import pipeline
from app.discharge_intent import extract_discharge_identifiers, is_discharge_draft_request
from app.pipeline import run_query


class FakeClient:
    class messages:
        @staticmethod
        async def create(**kwargs):
            return FinalResponse()


class FinalResponse:
    stop_reason = "end_turn"
    model = "standard-test-model"
    content = []


class FakeTextBlock:
    def __init__(self, text):
        self.text = text


class FakeToolResult:
    def __init__(self, payload, is_error=False):
        self.content = [FakeTextBlock(json.dumps(payload))]
        self.isError = is_error


class FakeMCP:
    tools = []

    def __init__(self, search_results=None):
        self.search_results = search_results if search_results is not None else []
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append({"name": name, "arguments": arguments})
        if name == "search_patients_by_name":
            return FakeToolResult(self.search_results)
        return FakeToolResult({}, is_error=True)


class TextBlock:
    type = "text"
    text = "Risposta standard"


FinalResponse.content = [TextBlock()]


def test_discharge_intent_detects_letter_request():
    assert is_discharge_draft_request("Genera la lettera di dimissione per GSO_2021008784")


def test_discharge_intent_does_not_capture_normal_query():
    assert not is_discharge_draft_request("Che DRG ha GSO_2021008784?")


def test_extract_event_code_from_question():
    identifiers = extract_discharge_identifiers("Genera la lettera per GSO_2021008784")

    assert identifiers["event_code"] == "GSO_2021008784"


def test_query_discharge_workflow_returns_markdown():
    mcp = FakeMCP()
    result = asyncio.run(run_query(
        FakeClient(),
        mcp,
        "Genera la lettera di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))
    answer, tool_calls, iterations, model, confidence, quality_checks = result

    assert "# Lettera di dimissione" in answer
    assert "GSO_2021008784" in answer
    assert "cardiologia" in answer.casefold()
    assert tool_calls == []
    assert mcp.calls == []
    assert iterations == 0
    assert model == "discharge-draft-builder"
    assert confidence == 0.85
    assert "Workflow dimissione attivato." in quality_checks
    assert result.extra_response["draft_markdown"] == answer
    assert result.extra_response["draft_type"] == "discharge_letter"
    assert result.extra_response["draft_format"] == "markdown"
    assert result.extra_response["workflow"] == "discharge_draft"
    assert result.extra_response["workflow_steps"] == [
        "intent_detection",
        "identifier_extraction",
        "structured_data_loading",
        "template_loading",
        "rag_retrieval",
        "draft_generation",
    ]


def test_discharge_with_event_code_does_not_need_mcp_lookup():
    mcp = FakeMCP()

    result = asyncio.run(run_query(
        FakeClient(),
        mcp,
        "Genera la lettera di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))

    assert result.tool_calls == []
    assert mcp.calls == []
    assert "# Lettera di dimissione" in result.answer


def test_discharge_with_patient_name_uses_mcp_lookup():
    mcp = FakeMCP(search_results=[_patient_match()])

    result = asyncio.run(run_query(
        FakeClient(),
        mcp,
        "Genera la lettera di dimissione di Carlo Cardiologia",
        doctor_id="DOC-1",
    ))

    assert mcp.calls == [{"name": "search_patients_by_name", "arguments": {"name": "Carlo Cardiologia"}}]
    assert result.tool_calls[0]["name"] == "search_patients_by_name"
    assert result.tool_calls[0]["arguments"] == {"name": "Carlo Cardiologia"}
    assert "GSO_2021008784" in result.answer
    assert result.extra_response["workflow_steps"][:3] == [
        "intent_detection",
        "identifier_extraction",
        "patient_lookup_mcp",
    ]


def test_discharge_with_ambiguous_name_asks_clarification():
    mcp = FakeMCP(search_results=[_patient_match(), _patient_match(event_code="GSO_2022004399")])

    answer, tool_calls, iterations, model, confidence, quality_checks = asyncio.run(run_query(
        FakeClient(),
        mcp,
        "Genera la lettera di dimissione di Carlo Cardiologia",
        doctor_id="DOC-1",
    ))

    assert "più pazienti compatibili" in answer
    assert "eventCode" in answer or "patientId" in answer
    assert tool_calls[0]["name"] == "search_patients_by_name"
    assert iterations == 0
    assert model == "discharge-draft-builder"
    assert confidence == 0.0
    assert "ambigua" in " ".join(quality_checks)


def test_discharge_with_unknown_name_asks_clarification():
    mcp = FakeMCP(search_results=[])

    answer, tool_calls, iterations, model, confidence, quality_checks = asyncio.run(run_query(
        FakeClient(),
        mcp,
        "Genera la lettera di dimissione di Nome Inesistente",
        doctor_id="DOC-1",
    ))

    assert "ho bisogno di un identificativo univoco" in answer
    assert tool_calls[0]["name"] == "search_patients_by_name"
    assert iterations == 0
    assert model == "discharge-draft-builder"
    assert confidence == 0.0
    assert "senza risultato univoco" in " ".join(quality_checks)


def test_discharge_workflow_returns_structured_json():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))

    draft_json = result.extra_response["draft_json"]

    assert draft_json["document_type"] == "discharge_letter"
    assert "patient" in draft_json
    assert "event" in draft_json
    assert "diagnosis" in draft_json
    assert "sections" in draft_json
    assert draft_json["event"]["event_code"] == "GSO_2021008784"
    assert draft_json["patient"]["patient_id"] == "P_RAG_CARD_001"
    assert isinstance(draft_json["sections"], list)
    assert draft_json["safety"]["uses_patient_scoped_rag"] is True
    assert draft_json["safety"]["uses_field_aware_rag"] is True
    assert draft_json["safety"]["legacy_rag_available"] is True
    assert draft_json["field_aware_rag"]["targets_total"] > 0
    assert draft_json["field_aware_rag"]["targets_with_evidence"] > 0


def test_utic_structured_template_sections():
    template = json.loads(Path("templates/discharge_letters_structured/utic.json").read_text(encoding="utf-8"))
    titles = [section["title"] for section in template["sections"]]

    assert titles == [
        "Diagnosi ed interventi",
        "Fattori di rischio",
        "Motivo del ricovero",
        "Anamnesi patologica Cardiovascolare",
        "Comorbidità",
        "Storia di intolleranze farmacologiche e di allergie",
        "Decorso clinico",
        "Stato clinico",
        "Esami eseguiti",
        "Esami Ematici",
        "Follow-up consigliato presso ambulatorio ospedaliero",
    ]


def test_discharge_diagnosis_section_is_structured():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))

    section = _section_by_title(
        result.extra_response["draft_json"]["sections"],
        "Diagnosi di dimissione",
    )

    assert section["source"] == "structured"
    assert section["requires_completion"] is False
    assert section["content"] == "Decorso cardiologico complesso"


def test_prescriptive_sections_without_specific_evidence_are_manual_required():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))

    sections = result.extra_response["draft_json"]["sections"]
    therapy = _section_by_title(sections, "Terapia consigliata")
    follow_up = _section_by_title(sections, "Controlli previsti")

    assert therapy["content"] == "da completare a cura del medico"
    assert therapy["source"] == "manual_required"
    assert therapy["requires_completion"] is True
    assert follow_up["content"] == "da completare a cura del medico"
    assert follow_up["source"] == "manual_required"
    assert follow_up["requires_completion"] is True


def test_reason_for_admission_includes_structured_reason_and_initial_notes():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))

    reason = _section_by_title(result.extra_response["draft_json"]["sections"], "Motivo del ricovero")

    assert reason["source"] == "mixed"
    assert "Ricovero cardiologico complesso" in reason["content"]
    assert len(reason["content"]) <= 1200
    assert "Data 31/10/2021" not in reason["content"]
    assert "compilazione a posteriori" not in reason["content"].casefold()
    assert len(reason["content"]) >= 250


def test_template_coverage_utic():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))

    coverage = result.extra_response["draft_json"]["template_coverage"]

    assert coverage["template_sections_total"] > 0
    assert coverage["all_template_sections_present"] is True
    assert coverage["missing_sections"] == []


def test_anamnesi_cardiovascolare_not_reason_for_admission():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))

    section = _section_by_title(result.extra_response["draft_json"]["sections"], "Anamnesi patologica Cardiovascolare")

    assert section["key"] != "reason_for_admission"
    assert section["source"] == "manual_required"
    assert section["requires_completion"] is True
    assert section["content"] == "da completare a cura del medico"
    reason = _section_by_title(result.extra_response["draft_json"]["sections"], "Motivo del ricovero")
    assert section["content"] != reason["content"]


def test_reason_for_admission_is_short_and_mixed():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))

    section = _section_by_title(result.extra_response["draft_json"]["sections"], "Motivo del ricovero")

    assert section["source"] == "mixed"
    assert "Ricovero cardiologico complesso" in section["content"]
    assert len(section["content"]) <= 1200


def test_utic_reason_for_admission_is_controlled_narrative():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))

    section = _section_by_title(result.extra_response["draft_json"]["sections"], "Motivo del ricovero")

    assert section["source"] == "mixed"
    assert "09:10 Ingresso in sala" not in section["content"]
    assert "compilazione a posteriori" not in section["content"].casefold()
    assert "Ingresso in sala ore" not in section["content"]
    assert "Ingresso in sala" not in section["content"]
    assert "Dalle evidenze iniziali risultano" not in section["content"]
    assert "successivo decorso critico" not in section["content"]
    assert ";" not in section["content"]
    assert len(section["content"]) >= 250
    assert len(section["content"]) <= 900


def test_hospital_course_is_synthesized_not_raw_notes():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))

    section = _section_by_title(result.extra_response["draft_json"]["sections"], "Sintesi del decorso")

    assert section["source"] == "rag"
    assert section["content"].count("Data ") <= 1
    assert len(section["content"]) <= 1600
    assert "09:10 Ingresso in sala" not in section["content"]


def test_deceased_followup_non_applicable():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))

    section = _section_by_title(result.extra_response["draft_json"]["sections"], "Follow-up")

    assert section["content"] == "Non applicabile: evento concluso con exitus."
    assert section["source"] == "structured"
    assert section["requires_completion"] is False


def test_manual_required_sections():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))

    sections = result.extra_response["draft_json"]["sections"]
    risk_factors = _section_by_title(sections, "Fattori di rischio")
    exams = _section_by_title(sections, "Esami eseguiti")
    fields = {field["label"]: field for field in risk_factors["fields"] + exams["fields"]}

    for label in ["BPCO", "ECG", "Ecocardiogramma"]:
        assert fields[label]["value"]
        assert fields[label]["requires_completion"] is True


def test_validation_summary_exists():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))

    summary = result.extra_response["draft_json"]["validation_summary"]

    assert summary["sections_total"] == len(result.extra_response["draft_json"]["sections"])
    assert "overall_confidence" in summary
    assert summary["safe_for_review"] is True


def test_draft_markdown_does_not_put_generic_chunks_in_prescriptive_sections():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))

    markdown = result.extra_response["draft_markdown"]

    for title in [
        "Terapia consigliata",
        "Controlli previsti in ospedale",
        "Eventuali segnalazioni al medico curante",
    ]:
        section_text = _markdown_section(markdown, title)
        assert section_text == "da completare a cura del medico"


def test_normal_query_still_uses_standard_pipeline(monkeypatch):
    called = False

    async def fake_discharge_service(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("Il workflow dimissione non doveva essere chiamato")

    monkeypatch.setattr(pipeline, "handle_discharge_draft_request", fake_discharge_service)

    answer, _tool_calls, _iterations, model, _confidence, _quality_checks = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Che DRG ha GSO_2021008784?",
        doctor_id="DOC-1",
    ))

    assert called is False
    assert answer == "Risposta standard"
    assert model == "standard-test-model"
    assert not hasattr(
        asyncio.run(run_query(FakeClient(), FakeMCP(), "Che DRG ha GSO_2021008784?", doctor_id="DOC-1")),
        "extra_response",
    )


def test_missing_identifier_asks_clarification():
    answer, tool_calls, iterations, model, confidence, quality_checks = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione di Carlo",
        doctor_id="DOC-1",
    ))

    assert "ho bisogno di un identificativo univoco" in answer
    assert tool_calls == []
    assert iterations == 0
    assert model == "discharge-draft-builder"
    assert confidence == 0.0
    assert "Identificativo univoco mancante" in " ".join(quality_checks)


def test_no_debug_metadata_in_query_answer():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Crea una bozza di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))
    answer = result.answer

    assert "source_file:" not in answer
    assert "score:" not in answer
    assert "score_reason:" not in answer
    assert "entry_index:" not in answer
    assert "source_file:" not in result.extra_response["draft_markdown"]


def test_no_cross_patient_leakage():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Prepara la relazione di dimissione per GSO_2021008784",
        doctor_id="DOC-1",
    ))
    answer = result.answer

    assert "GSO_2022004399" not in answer
    assert "GSO_2022003045" not in answer


def test_no_cross_patient_leakage_utic():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Prepara la relazione di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))
    answer = result.answer

    assert "GSO_2021008784" not in answer
    assert "GSO_2022004399" not in answer


def test_deceased_utic_discharge_instructions_non_applicable_in_json():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))

    sections = result.extra_response["draft_json"]["sections"]
    instruction_sections = [
        section
        for section in sections
        if section["key"] in {"discharge_instructions", "discharge_therapy", "follow_up"}
    ]

    assert instruction_sections
    assert all(section["content"] == "Non applicabile: evento concluso con exitus." for section in instruction_sections)


def test_utic_no_subfields_as_sections():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))
    titles = {section["title"] for section in result.extra_response["draft_json"]["sections"]}

    assert "BPCO" not in titles
    assert "- ECG" not in titles
    assert "- Ecocardiogramma" not in titles


def test_ecg_and_echo_are_fields_under_performed_exams():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))

    section = _section_by_title(result.extra_response["draft_json"]["sections"], "Esami eseguiti")
    field_labels = {field["label"] for field in section["fields"]}

    assert {"ECG", "Ecocardiogramma"} <= field_labels
    fields = {field["label"]: field for field in section["fields"]}
    assert fields["ECG"]["source"] == "field_aware_rag"
    assert fields["Ecocardiogramma"]["source"] == "field_aware_rag"
    assert "Ecocardiogramma" not in fields["ECG"]["value"]
    assert "ECG:" not in fields["Ecocardiogramma"]["value"]


def test_risk_factors_are_fields():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))

    section = _section_by_title(result.extra_response["draft_json"]["sections"], "Fattori di rischio")
    field_labels = {field["label"] for field in section["fields"]}

    assert {"Diabete Mellito", "Ipertensione Arteriosa", "Fumo", "BPCO"} <= field_labels


def test_diagnosis_and_interventions_is_mixed():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))

    section = _section_by_title(result.extra_response["draft_json"]["sections"], "Diagnosi ed interventi")
    field_sources = {field["source"] for field in section["fields"]}

    assert section["source"] == "mixed"
    assert "structured" in field_sources


def test_markdown_no_heading_for_subfields():
    result = asyncio.run(run_query(
        FakeClient(),
        FakeMCP(),
        "Genera la lettera di dimissione per GSO_2022003045",
        doctor_id="DOC-1",
    ))
    markdown = result.extra_response["draft_markdown"]

    assert "## - ECG" not in markdown
    assert "## - Ecocardiogramma" not in markdown
    assert "## BPCO" not in markdown
    assert "- ECG:" in markdown
    assert "- BPCO:" in markdown


def _patient_match(event_code="GSO_2021008784"):
    return {
        "patient_id": "P_RAG_CARD_001",
        "internalId": "P_RAG_CARD_001",
        "name": "Carlo",
        "surname": "Cardiologia",
        "eventId": "EVT-2021-08784",
        "eventCode": event_code,
        "uoDescription": "Cardiologia Ragusa",
    }


def _section_by_title(sections, title_prefix):
    for section in sections:
        if section["title"].startswith(title_prefix):
            return section
    raise AssertionError(f"Section not found: {title_prefix}")


def _markdown_section(markdown, title_prefix):
    pattern = re.compile(r"^##\s+(.+?)\s*$", flags=re.MULTILINE)
    matches = list(pattern.finditer(markdown))
    for index, match in enumerate(matches):
        if not match.group(1).startswith(title_prefix):
            continue
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        return markdown[start:end].strip()
    raise AssertionError(f"Markdown section not found: {title_prefix}")
