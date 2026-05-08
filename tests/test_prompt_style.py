import unittest

from app.pipeline import SYSTEM_PROMPT


class TestPromptStyle(unittest.TestCase):
    def test_final_answer_style_rules_are_present(self):
        prompt = SYSTEM_PROMPT.lower()

        self.assertIn("stile della risposta finale", prompt)
        self.assertIn("linguaggio naturale", prompt)
        self.assertIn("evita tabelle", prompt)
        self.assertIn("non mostrare json", prompt)
        self.assertIn("nomi dei tool", prompt)
        self.assertIn("mcp", prompt)
        self.assertIn("llm", prompt)
        self.assertIn("diagnosi principale", prompt)
        self.assertIn("allergie", prompt)
        self.assertIn("senza inventarlo", prompt)


if __name__ == "__main__":
    unittest.main()
