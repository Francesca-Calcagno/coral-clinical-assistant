import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


sys.modules.setdefault(
    "anthropic",
    types.SimpleNamespace(AsyncAnthropic=object, APIError=Exception),
)

from app import audit as audit_module
from app.pipeline import clear_conversation_memory, run_query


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


class TestAuditLog(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        clear_conversation_memory()
        self._tmp_dir = tempfile.TemporaryDirectory()
        self._audit_path = Path(self._tmp_dir.name) / "audit.jsonl"
        self._patcher = patch.object(audit_module, "AUDIT_LOG_PATH", self._audit_path)
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()
        self._tmp_dir.cleanup()
        clear_conversation_memory()

    async def test_run_query_writes_audit_entry_with_expected_fields(self):
        await run_query(
            FakeClient(),
            FakeMCP(),
            "Domanda generale",
            doctor_id="doctor-audit",
            conversation_id="chat-audit",
        )

        self.assertTrue(self._audit_path.exists())
        lines = self._audit_path.read_text(encoding="utf-8").strip().splitlines()
        entries = [json.loads(line) for line in lines]
        run_query_entries = [entry for entry in entries if entry["action_type"] == "run_query"]

        self.assertEqual(len(run_query_entries), 1)
        entry = run_query_entries[0]
        self.assertEqual(entry["doctor_id"], "doctor-audit")
        self.assertEqual(entry["conversation_id"], "chat-audit")
        self.assertEqual(entry["outcome"], "success")
        self.assertIn("timestamp", entry)
        self.assertIn("patient_id", entry)
        self.assertIn("event_id", entry)
        self.assertIn("detail", entry)
        self.assertIn("iterations", entry["detail"])
        self.assertIn("confidence", entry["detail"])


if __name__ == "__main__":
    unittest.main()
