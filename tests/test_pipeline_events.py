import sys
import types
import unittest


sys.modules.setdefault(
    "anthropic",
    types.SimpleNamespace(AsyncAnthropic=object, APIError=Exception),
)

from app.pipeline import run_query


class TextBlock:
    type = "text"
    text = "Risposta clinica pronta."


class FinalResponse:
    stop_reason = "end_turn"
    model = "test-model"
    content = [TextBlock()]


class FakeMessages:
    async def create(self, **kwargs):
        return FinalResponse()


class FakeClient:
    messages = FakeMessages()


class FakeMCP:
    tools = []


class TestPipelineEvents(unittest.IsolatedAsyncioTestCase):
    async def test_run_query_emits_real_pipeline_statuses(self):
        events = []

        async def emit(event, message, metadata=None):
            events.append((event, message, metadata))

        answer, _tool_calls, _iterations, _model, _confidence, _quality_checks = await run_query(
            FakeClient(),
            FakeMCP(),
            "Domanda generale",
            emit_event=emit,
        )

        self.assertEqual(answer, "Risposta clinica pronta.")
        self.assertIn(("status", "Sto interpretando la domanda...", None), events)
        self.assertIn(("status", "Sto verificando l'identificazione del paziente...", None), events)
        self.assertTrue(any(message == "Sto preparando la risposta clinica..." for _, message, _ in events))

    async def test_run_query_emits_identity_stop_status(self):
        events = []

        async def emit(event, message, metadata=None):
            events.append((event, message, metadata))

        answer, tool_calls, _iterations, _model, _confidence, quality_checks = await run_query(
            FakeClient(),
            FakeMCP(),
            "Come sta Mario?",
            emit_event=emit,
        )

        self.assertIn("solo il nome", answer)
        self.assertEqual(tool_calls, [])
        self.assertIn("Identificazione paziente insufficiente", quality_checks[0])
        self.assertTrue(
            any(
                event == "status"
                and message == "Identificazione paziente insufficiente: richiesta integrazione dati."
                and metadata == {"reason": "patient_identity_insufficient"}
                for event, message, metadata in events
            )
        )


if __name__ == "__main__":
    unittest.main()
