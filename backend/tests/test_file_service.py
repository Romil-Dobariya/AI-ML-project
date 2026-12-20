"""Unit tests for secure document extraction and image vision processing."""

import io
from pathlib import Path
import sys
import unittest

import docx
import openpyxl
from PIL import Image
from pptx import Presentation

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from file_service import (
    FileValidationError,
    build_document_context_block,
    process_document_upload,
    process_image_upload,
)


class FileServiceTests(unittest.TestCase):
    def test_docx_paragraphs_and_tables_extraction(self) -> None:
        buf = io.BytesIO()
        doc = docx.Document()
        doc.add_heading("Project Overview", level=1)
        doc.add_paragraph("Gemini AI Assistant 2.0 supports multimodal documents.")
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "Feature"
        table.cell(0, 1).text = "Status"
        table.cell(1, 0).text = "Vision"
        table.cell(1, 1).text = "Active"
        doc.save(buf)

        res = process_document_upload(
            "overview.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            buf.getvalue(),
        )
        self.assertEqual(res["kind"], "document")
        self.assertIn("Project Overview", res["extractedText"])
        self.assertIn("Vision | Active", res["extractedText"])

    def test_xlsx_and_pptx_extraction(self) -> None:
        # XLSX
        xbuf = io.BytesIO()
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Metrics"
        ws.append(["Quarter", "Revenue"])
        ws.append(["Q1", 12500])
        wb.save(xbuf)

        xres = process_document_upload(
            "metrics.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            xbuf.getvalue(),
        )
        self.assertIn("[Sheet: Metrics]", xres["extractedText"])
        self.assertIn("12500", xres["extractedText"])

        # PPTX
        pbuf = io.BytesIO()
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = "Architecture Slide"
        slide.placeholders[1].text = "WebSocket PCM16 streaming"
        prs.save(pbuf)

        pres = process_document_upload(
            "deck.pptx",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            pbuf.getvalue(),
        )
        self.assertIn("[Slide 1]", pres["extractedText"])
        self.assertIn("Architecture Slide", pres["extractedText"])

    def test_security_rejects_spoofed_signatures_and_binary_code(self) -> None:
        with self.assertRaises(FileValidationError):
            process_document_upload("fake.pdf", "application/pdf", b"NOT A REAL PDF")

        with self.assertRaises(FileValidationError):
            process_document_upload("evil.py", "text/x-python", b"print('hi')\x00\x01\x02")

        with self.assertRaises(FileValidationError):
            process_document_upload("script.exe", "application/octet-stream", b"MZ...")

        with self.assertRaises(FileValidationError):
            process_image_upload("fake.png", "image/png", b"not-a-png-header")

    def test_image_validation_and_oversized_resize(self) -> None:
        buf = io.BytesIO()
        img = Image.new("RGB", (3000, 2200), color=(40, 120, 220))
        img.save(buf, format="PNG")

        res = process_image_upload("diagram.png", "image/png", buf.getvalue())
        self.assertEqual(res["kind"], "image")
        self.assertLessEqual(max(res["width"], res["height"]), 2048)
        self.assertTrue(res["thumbnailDataUrl"].startswith("data:image/webp;base64,"))
        self.assertTrue(len(res["dataBase64"]) > 50)

    def test_document_context_block_formatting(self) -> None:
        doc = process_document_upload("sample.py", "text/x-python", b"def add(a, b):\n    return a + b\n")
        block = build_document_context_block([doc])
        self.assertIn("UPLOADED DOCUMENT 1: sample.py", block)
        self.assertIn("def add(a, b):", block)


if __name__ == "__main__":
    unittest.main()
