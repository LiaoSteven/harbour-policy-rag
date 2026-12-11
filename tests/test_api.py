import importlib
from io import BytesIO
import tempfile
import unittest
from unittest.mock import patch

from docx import Document
from fastapi.testclient import TestClient
from PIL import Image


class PolicyAPI(unittest.TestCase):
    def setUp(self):
        path = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict("os.environ", {
            "POLICY_DATA_DIR": path, "POLICY_DEMO": "1", "POLICY_LLM_MODEL": "", "POLICY_OCR": "0",
        }))
        app = importlib.import_module("policy_rag.api").create_app()
        self.client = self.enterContext(TestClient(app))

    def headers(self, role):
        response = self.client.post("/api/login", json={"user": role, "password": f"{role}-demo"})
        self.assertEqual(response.status_code, 200)
        return {"Authorization": "Bearer " + response.json()["token"]}

    def ask(self, question, role="staff"):
        result = self.client.post("/api/ask", headers=self.headers(role), json={"question": question})
        self.assertEqual(result.status_code, 200)
        return result.json()

    def test_staff_can_get_cited_answer(self):
        for question in ("What's the taxi reimbursement limit?", "How much can I claim for a cab ride?", "的士報銷上限是多少？"):
            with self.subTest(question=question):
                answer = self.ask(question)
                self.assertFalse(answer["abstained"])
                self.assertIn("HK$250", answer["answer"])
                self.assertEqual(answer["citations"][0]["document"], "travel-policy.md")

    def test_restricted_document_cannot_leak_into_staff_results(self):
        question = "What is the Project Seaglass wire transfer threshold?"
        analyst = self.ask(question, "analyst")
        self.assertIn("HK$480,000", analyst["answer"])
        chunk_id = analyst["citations"][0]["id"]
        self.assertEqual(self.client.get(f"/api/chunks/{chunk_id}", headers=self.headers("staff")).status_code, 404)
        staff = self.ask(question)
        self.assertTrue(staff["abstained"])
        self.assertNotIn("payments-review.md", str(staff))
        docs = self.client.get("/api/documents", headers=self.headers("staff")).json()
        self.assertNotIn("payments-review.md", str(docs))

    def test_unrelated_and_nearby_questions_abstain(self):
        for question in ("What is the taxi fare to the airport?", "酒店報銷上限是多少？",
                         "What are the operating hours for the staff expense portal?"):
            with self.subTest(question=question):
                result = self.ask(question)
                self.assertTrue(result["abstained"])
                self.assertEqual(result["citations"], [])

    def test_analyst_ingest_and_repeat_docx_with_single_table_row(self):
        doc = Document()
        row = doc.add_table(rows=1, cols=2).rows[0]
        row.cells[0].text = "Visitor badge deposit"
        row.cells[1].text = "HK$35"
        buffer = BytesIO()
        doc.save(buffer)
        params = {"filename": "visitor.docx"}
        staff = self.client.post("/api/documents", headers=self.headers("staff"), params=params, content=buffer.getvalue())
        self.assertEqual(staff.status_code, 403)
        headers = self.headers("analyst")
        first = self.client.post("/api/documents", headers=headers, params=params, content=buffer.getvalue())
        self.assertEqual(first.status_code, 200, first.text)
        again = self.client.post("/api/documents", headers=headers, params=params, content=buffer.getvalue())
        self.assertTrue(first.json()["created"])
        self.assertFalse(again.json()["created"])
        self.assertEqual(first.json()["id"], again.json()["id"])
        self.assertIn("HK$35", self.ask("What is the visitor badge deposit?")["answer"])

    def test_invalid_and_image_only_pdfs_have_actionable_errors(self):
        pdf = BytesIO()
        Image.new("RGB", (100, 60), "white").save(pdf, format="PDF")
        for content, detail in ((pdf.getvalue(), "Enable Tesseract OCR"), (b"broken PDF", "Re-export")):
            result = self.client.post(
                "/api/documents", headers=self.headers("analyst"), params={"filename": "scan.pdf"}, content=content
            )
            self.assertEqual(result.status_code, 422, result.text)
            self.assertIn(detail, result.json()["detail"])
