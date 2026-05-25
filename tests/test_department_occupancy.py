import json
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.modules.setdefault(
    "anthropic",
    types.SimpleNamespace(AsyncAnthropic=object, APIError=Exception),
)

import server
from app.department_queries import answer_department_occupancy_query, detect_department_occupancy_department
from app.pipeline import run_query


class TextBlock:
    def __init__(self, text):
        self.text = text


class ToolResult:
    isError = False

    def __init__(self, payload):
        self.content = [TextBlock(json.dumps(payload))]


class FakeMCP:
    tools = [SimpleNamespace(name="get_department_occupancy")]

    def __init__(self, payload=None):
        self.payload = payload or {
            "department": "0801",
            "department_name": "Cardiologia",
            "legacy_department_code": "cardiology",
            "uo_code": "0801",
            "active_patients": 2,
            "patient_ids": ["P001", "P005"],
            "beds_total": 30,
            "beds_available": 6,
            "occupancy_note": "Posti letto letti da departments.json.",
        }
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return ToolResult(self.payload)


class FailingMessages:
    async def create(self, **kwargs):
        raise AssertionError("LLM/RAG path should not be called for structured bed availability queries")


class FakeClient:
    messages = FailingMessages()


def test_department_0801_returns_cardiology_beds():
    result = server.get_department_occupancy("0801")

    assert result["department_name"] == "Cardiologia"
    assert result["legacy_department_code"] == "cardiology"
    assert result["uo_code"] == "0801"
    assert result["beds_total"] == 30
    assert result["beds_available"] == 6
    assert result["active_patients"] == 2
    assert result["patient_ids"] == ["P001", "P005"]


def test_department_legacy_code_returns_same_cardiology_beds():
    result = server.get_department_occupancy("cardiology")

    assert result["department_name"] == "Cardiologia"
    assert result["legacy_department_code"] == "cardiology"
    assert result["uo_code"] == "0801"
    assert result["beds_total"] == 30
    assert result["beds_available"] == 6
    assert result["active_patients"] == 2


def test_department_description_returns_same_cardiology_beds():
    result = server.get_department_occupancy("Reparto Cardiologia")

    assert result["department_name"] == "Cardiologia"
    assert result["legacy_department_code"] == "cardiology"
    assert result["uo_code"] == "0801"
    assert result["beds_total"] == 30
    assert result["beds_available"] == 6
    assert result["active_patients"] == 2


def test_department_occupancy_does_not_invent_missing_beds(monkeypatch, tmp_path):
    departments_file = tmp_path / "departments.json"
    departments_file.write_text(
        json.dumps([{"code": "cardiology", "name": "Cardiologia", "beds_total": 30}]),
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "DEPARTMENTS_FILE", Path(departments_file))

    result = server.get_department_occupancy("0801")

    assert result["beds_total"] == 30
    assert result["beds_available"] is None
    assert "non disponibili" in result["occupancy_note"]
    assert "non vengono stimati" in result["occupancy_note"]


class TestDepartmentOccupancyPipeline(unittest.IsolatedAsyncioTestCase):
    async def test_bed_availability_query_uses_department_occupancy_without_llm_or_rag(self):
        answer, tool_calls, iterations, _model, confidence, checks = await run_query(
            FakeClient(),
            FakeMCP(),
            "Quanti posti disponibili ci sono in Cardiologia?",
        )

        self.assertIn("6 posti letto disponibili su 30 totali", answer)
        self.assertIn("2 pazienti attivi", answer)
        self.assertEqual(tool_calls[0]["name"], "get_department_occupancy")
        self.assertEqual(tool_calls[0]["arguments"], {"department": "0801"})
        self.assertEqual(iterations, 0)
        self.assertEqual(confidence, 1.0)
        self.assertIn("senza RAG", checks[0])

    async def test_standard_non_bed_queries_are_not_captured_by_occupancy_shortcut(self):
        self.assertIsNone(detect_department_occupancy_department("Mostrami i pazienti in Cardiologia"))
        self.assertIsNone(await answer_department_occupancy_query(FakeMCP(), "Mostrami i pazienti in Cardiologia"))
