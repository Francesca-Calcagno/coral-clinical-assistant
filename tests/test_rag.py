import tempfile
import unittest
from pathlib import Path

from pypdf import PdfWriter

from app.rag import build_rag_context, chunk_documents, load_documents, retrieve_relevant_chunks


class TestRagSkeleton(unittest.TestCase):
    def test_load_documents_from_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            department = Path(temp_dir) / "Cardiologia"
            department.mkdir()
            document = department / "lettera_cardiologia.txt"
            note = department / "followup.md"
            document.write_text("Lettera di dimissione cardiologica.", encoding="utf-8")
            note.write_text("Follow-up cardiologico.", encoding="utf-8")
            (department / "ignored.csv").write_text("non caricare", encoding="utf-8")

            documents = load_documents(temp_dir)

        self.assertEqual(len(documents), 2)
        by_filename = {document["filename"]: document for document in documents}
        self.assertEqual(by_filename["lettera_cardiologia.txt"]["text"], "Lettera di dimissione cardiologica.")
        self.assertEqual(by_filename["lettera_cardiologia.txt"]["department"], "Cardiologia")
        self.assertEqual(by_filename["lettera_cardiologia.txt"]["document_type"], "discharge_letter")
        self.assertTrue(by_filename["lettera_cardiologia.txt"]["source"].endswith("lettera_cardiologia.txt"))
        self.assertEqual(by_filename["followup.md"]["department"], "Cardiologia")

    def test_pdf_without_extractable_text_emits_warning_and_is_skipped(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            department = Path(temp_dir) / "Ortopedia"
            department.mkdir()
            pdf_path = department / "dimissione_vuota.pdf"

            writer = PdfWriter()
            writer.add_blank_page(width=72, height=72)
            with pdf_path.open("wb") as pdf_file:
                writer.write(pdf_file)

            with self.assertWarnsRegex(RuntimeWarning, "non contiene testo estraibile"):
                documents = load_documents(temp_dir)

        self.assertEqual(documents, [])

    def test_chunk_documents_splits_text(self):
        documents = [{"id": "doc-1", "source": "mock.txt", "text": "a" * 120}]

        chunks = chunk_documents(documents, chunk_size=50, overlap=10)

        self.assertEqual(len(chunks), 3)
        self.assertEqual(chunks[0]["chunk_index"], 0)
        self.assertEqual(chunks[0]["source"], "mock.txt")

    def test_keyword_retriever_returns_relevant_chunks(self):
        chunks = [
            {"id": "1", "source": "cardio.txt", "text": "Paziente con scompenso cardiaco stabile.", "chunk_index": 0},
            {"id": "2", "source": "orto.txt", "text": "Frattura del femore trattata chirurgicamente.", "chunk_index": 0},
        ]

        results = retrieve_relevant_chunks("scompenso cardiaco", chunks)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["source"], "cardio.txt")
        self.assertEqual(results[0]["score"], 2)

    def test_build_rag_context_includes_sources(self):
        context = build_rag_context([
            {"source": "cardio.txt", "text": "Follow-up cardiologico consigliato."}
        ])

        self.assertIn("Fonte: cardio.txt", context)
        self.assertIn("Follow-up cardiologico consigliato.", context)


if __name__ == "__main__":
    unittest.main()
