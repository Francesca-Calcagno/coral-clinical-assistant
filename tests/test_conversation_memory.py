import sys
import types
import unittest


sys.modules.setdefault(
    "anthropic",
    types.SimpleNamespace(AsyncAnthropic=object, APIError=Exception),
)

from app.pipeline import clear_conversation_memory, run_query


class TextBlock:
    type = "text"

    def __init__(self, text):
        self.text = text


class FinalResponse:
    stop_reason = "end_turn"
    model = "test-model"

    def __init__(self, text):
        self.content = [TextBlock(text)]


class FakeMessages:
    def __init__(self):
        self.message_counts = []

    async def create(self, **kwargs):
        count = len(kwargs["messages"])
        self.message_counts.append(count)
        return FinalResponse(f"messages={count}")


class FakeClient:
    def __init__(self):
        self.messages = FakeMessages()


class FakeMCP:
    tools = []


class TestConversationMemory(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        clear_conversation_memory()

    async def asyncTearDown(self):
        clear_conversation_memory()

    async def test_different_doctors_same_conversation_id_have_separate_memory(self):
        client = FakeClient()

        first, *_ = await run_query(
            client,
            FakeMCP(),
            "Domanda generale",
            doctor_id="doctor-1",
            conversation_id="chat-1",
        )
        second, *_ = await run_query(
            client,
            FakeMCP(),
            "Domanda generale",
            doctor_id="doctor-2",
            conversation_id="chat-1",
        )

        self.assertEqual(first, "messages=1")
        self.assertEqual(second, "messages=1")
        self.assertEqual(client.messages.message_counts, [1, 1])

    async def test_same_doctor_same_conversation_id_shares_memory(self):
        client = FakeClient()

        first, *_ = await run_query(
            client,
            FakeMCP(),
            "Domanda generale",
            doctor_id="doctor-1",
            conversation_id="chat-1",
        )
        second, *_ = await run_query(
            client,
            FakeMCP(),
            "Domanda generale",
            doctor_id="doctor-1",
            conversation_id="chat-1",
        )

        self.assertEqual(first, "messages=1")
        self.assertEqual(second, "messages=3")
        self.assertEqual(client.messages.message_counts, [1, 3])


if __name__ == "__main__":
    unittest.main()
