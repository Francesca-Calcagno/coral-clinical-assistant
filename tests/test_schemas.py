import unittest

from app.schemas import QueryResponse, ToolCall


class TestSchemas(unittest.TestCase):
    def test_query_response_has_quality_fields(self):
        response = QueryResponse(
            answer="Ok",
            tool_calls=[ToolCall(name="get_patients_by_uo", arguments={})],
            iterations=1,
            model="claude-haiku-4-5-20251001",
            confidence=0.85,
            quality_checks=["Nessuna anomalia rilevata."],
        )

        self.assertEqual(response.confidence, 0.85)
        self.assertEqual(response.quality_checks[0], "Nessuna anomalia rilevata.")

    def test_query_response_allows_optional_discharge_draft_fields(self):
        response = QueryResponse(
            answer="# Lettera di dimissione",
            tool_calls=[],
            iterations=0,
            model="discharge-draft-builder",
            confidence=0.85,
            quality_checks=["Workflow dimissione attivato."],
            draft_markdown="# Lettera di dimissione",
            draft_json={"document_type": "discharge_letter"},
            draft_type="discharge_letter",
            draft_format="markdown",
            workflow="discharge_draft",
            workflow_steps=["intent_detection", "identifier_extraction"],
        )

        self.assertEqual(response.draft_markdown, response.answer)
        self.assertEqual(response.draft_json["document_type"], "discharge_letter")
        self.assertEqual(response.workflow, "discharge_draft")
        self.assertEqual(response.workflow_steps[0], "intent_detection")


if __name__ == "__main__":
    unittest.main()
