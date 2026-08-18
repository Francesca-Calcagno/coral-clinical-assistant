import sys
import types
import unittest


sys.modules.setdefault(
    "anthropic",
    types.SimpleNamespace(AsyncAnthropic=object, APIError=Exception),
)

from app.pipeline import CONVERSATION_MEMORY, MAX_ITERATIONS, clear_conversation_memory, run_query


class ToolUseBlock:
    type = "tool_use"
    id = "tool-1"
    name = "nonexistent_tool"
    input = {}


class NeverEndingResponse:
    """Risponde sempre con stop_reason='tool_use': il modello non produce mai una risposta finale."""

    stop_reason = "tool_use"
    model = "test-model"
    content = [ToolUseBlock()]


class FakeMessages:
    def __init__(self):
        self.call_count = 0

    async def create(self, **kwargs):
        self.call_count += 1
        return NeverEndingResponse()


class FakeClient:
    def __init__(self):
        self.messages = FakeMessages()


class FakeMCP:
    tools = []


class TestPipelineMaxIterations(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        clear_conversation_memory()

    async def asyncTearDown(self):
        clear_conversation_memory()

    async def test_max_iterations_returns_managed_response_and_saves_memory(self):
        client = FakeClient()
        memory_key = ("doctor-max-iter", "chat-max-iter")
        self.assertNotIn(memory_key, CONVERSATION_MEMORY)

        answer, tool_calls, iterations, model, confidence, quality_checks = await run_query(
            client,
            FakeMCP(),
            "Domanda generale",
            doctor_id=memory_key[0],
            conversation_id=memory_key[1],
        )

        # Il modello non produce mai stop_reason="end_turn": il loop esaurisce MAX_ITERATIONS
        # senza sollevare RuntimeError e senza restare bloccato.
        self.assertEqual(client.messages.call_count, MAX_ITERATIONS)
        self.assertEqual(iterations, MAX_ITERATIONS)
        self.assertEqual(len(tool_calls), MAX_ITERATIONS)

        # Risposta gestita al medico, non un'eccezione.
        self.assertEqual(
            answer,
            "Non sono riuscito a completare la richiesta con i dati disponibili. "
            "Prova a riformulare la domanda in modo più specifico o fornisci un identificativo più preciso del paziente.",
        )

        # Confidence coerente con gli altri rami di fallimento.
        self.assertEqual(confidence, 0.0)

        # Nota di qualità specifica presente.
        self.assertIn("Limite di iterazioni raggiunto senza risposta finale.", quality_checks)

        # La memoria della conversazione è stata salvata con la risposta gestita come ultimo turno.
        self.assertIn(memory_key, CONVERSATION_MEMORY)
        saved_messages = CONVERSATION_MEMORY[memory_key]
        self.assertTrue(saved_messages)
        self.assertEqual(saved_messages[-1], {"role": "assistant", "content": answer})


if __name__ == "__main__":
    unittest.main()
