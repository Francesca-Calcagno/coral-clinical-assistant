import json
import sys
import types
import unittest
from datetime import date
from types import SimpleNamespace


sys.modules.setdefault(
    "anthropic",
    types.SimpleNamespace(AsyncAnthropic=object, APIError=Exception),
)

from app.pipeline import run_query
from app.temporal_queries import answer_temporal_query, parse_tool_result_safely


EVENTS = [
    {
        "patient_id": "P001",
        "name": "Mario",
        "surname": "Rossi",
        "dateStart": "2026-05-10T09:00:00",
        "dateEnd": None,
        "uoDescription": "Reparto Cardiologia",
        "diagnosis_primary": "Infarto",
        "eventReason": "Dolore toracico",
    },
    {
        "patient_id": "P002",
        "name": "Lucia",
        "surname": "Ferrari",
        "dateStart": "2026-05-12T14:00:00",
        "dateEnd": "2026-05-12T18:00:00",
        "uoDescription": "Reparto Neurologia",
        "diagnosis_primary": "TIA",
        "eventReason": "Deficit transitorio",
    },
    {
        "patient_id": "P003",
        "name": "Sara",
        "surname": "Bianchi",
        "dateStart": "2026-05-13T08:30:00",
        "dateEnd": None,
        "uoDescription": "Reparto Pediatria",
        "diagnosis_primary": "Bronchiolite",
        "eventReason": "Monitoraggio respiratorio",
    },
]


class TextBlock:
    def __init__(self, text):
        self.text = text


class ToolResult:
    isError = False

    def __init__(self, records):
        self.content = [TextBlock(json.dumps(records))]


class RawToolResult:
    isError = False

    def __init__(self, content):
        self.content = content


class FakeMCP:
    tools = [SimpleNamespace(name="list_clinical_events")]

    def __init__(self, records=None):
        self.records = records if records is not None else EVENTS
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return ToolResult(self.records)


class FakeMCPWithoutTemporalTool:
    tools = []

    async def call_tool(self, name, arguments):
        raise AssertionError("MCP should not be called without a sufficient temporal tool")


class FailingMessages:
    async def create(self, **kwargs):
        raise AssertionError("LLM should not be called for temporal clinical queries")


class FakeClient:
    messages = FailingMessages()


class TestParseToolResultSafely(unittest.TestCase):
    def test_result_dict(self):
        self.assertEqual(parse_tool_result_safely(EVENTS[0]), [EVENTS[0]])

    def test_result_list(self):
        self.assertEqual(parse_tool_result_safely(EVENTS), EVENTS)

    def test_valid_json_string(self):
        self.assertEqual(parse_tool_result_safely(json.dumps(EVENTS)), EVENTS)

    def test_json_wrapper(self):
        wrapped = {"events": EVENTS}
        self.assertEqual(parse_tool_result_safely(wrapped), EVENTS)

    def test_text_with_multiple_json_values(self):
        raw = json.dumps(EVENTS[0]) + "\n" + json.dumps({"events": [EVENTS[1]]})
        self.assertEqual(parse_tool_result_safely(RawToolResult([TextBlock(raw)])), [EVENTS[0], EVENTS[1]])

    def test_multiple_mcp_text_blocks(self):
        result = RawToolResult([TextBlock(json.dumps(EVENTS[0])), TextBlock(json.dumps(EVENTS[1]))])
        self.assertEqual(parse_tool_result_safely(result), [EVENTS[0], EVENTS[1]])

    def test_unparsable_result_raises_clear_error(self):
        with self.assertRaises(ValueError):
            parse_tool_result_safely("non contiene eventi clinici parsabili")


class TestTemporalQueries(unittest.IsolatedAsyncioTestCase):
    async def test_latest_admission_is_deterministic(self):
        answer, tool_calls, confidence, checks = await answer_temporal_query(
            FakeMCP(),
            "Chi e stato l'ultimo paziente ricoverato?",
            date(2026, 5, 13),
        )

        self.assertIn("Sara Bianchi", answer)
        self.assertEqual(tool_calls[0]["name"], "list_clinical_events")
        self.assertEqual(confidence, 1.0)
        self.assertIn("deterministicamente", checks[0])

    async def test_currently_admitted_today_uses_today(self):
        answer, _tool_calls, _confidence, _checks = await answer_temporal_query(
            FakeMCP(),
            "Chi e ricoverato oggi?",
            date(2026, 5, 13),
        )

        self.assertIn("2026-05-13", answer)
        self.assertIn("Mario Rossi", answer)
        self.assertIn("Sara Bianchi", answer)
        self.assertNotIn("Lucia Ferrari", answer)

    async def test_discharged_yesterday_uses_yesterday(self):
        answer, _tool_calls, _confidence, _checks = await answer_temporal_query(
            FakeMCP(),
            "Chi e stato dimesso ieri?",
            date(2026, 5, 13),
        )

        self.assertIn("dimessi del 2026-05-12", answer)
        self.assertIn("Lucia Ferrari", answer)

    async def test_missing_temporal_tool_does_not_invent(self):
        answer, tool_calls, confidence, checks = await answer_temporal_query(
            FakeMCPWithoutTemporalTool(),
            "Chi e stato l'ultimo paziente ricoverato?",
            date(2026, 5, 13),
        )

        self.assertEqual(tool_calls, [])
        self.assertEqual(confidence, 0.0)
        self.assertIn("Non posso rispondere in modo sicuro", answer)
        self.assertIn("tool eventi non disponibile", checks[0])

    async def test_unparsable_tool_result_returns_controlled_error(self):
        class BadMCP(FakeMCP):
            async def call_tool(self, name, arguments):
                self.calls.append((name, arguments))
                return RawToolResult([TextBlock("non contiene eventi clinici parsabili")])

        answer, tool_calls, confidence, checks = await answer_temporal_query(
            BadMCP(),
            "Chi e stato l'ultimo paziente ricoverato?",
            date(2026, 5, 13),
        )

        self.assertEqual(tool_calls, [])
        self.assertEqual(confidence, 0.0)
        self.assertIn("Non posso rispondere in modo sicuro", answer)
        self.assertIn("errore recupero eventi", checks[0])

    async def test_pipeline_temporal_query_does_not_call_llm(self):
        answer, tool_calls, iterations, _model, confidence, _checks = await run_query(
            FakeClient(),
            FakeMCP(),
            "Chi e stato l'ultimo paziente ricoverato?",
        )

        self.assertIn("Sara Bianchi", answer)
        self.assertEqual(tool_calls[0]["name"], "list_clinical_events")
        self.assertEqual(iterations, 0)
        self.assertEqual(confidence, 1.0)


if __name__ == "__main__":
    unittest.main()
