"""Generate multimodal dataset assets & evaluate prompt_engine.py on prompt_eval_dataset.json."""

import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import docx
import openpyxl
from PIL import Image, ImageDraw
from pptx import Presentation

DATASET_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = DATASET_DIR.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
SAMPLES_DIR = DATASET_DIR / "sample_documents"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from prompt_engine import build_prompt_package  # noqa: E402


def export_csv_from_json() -> None:
    rows = json.loads((DATASET_DIR / "prompt_eval_dataset.json").read_text(encoding="utf-8"))
    csv_path = DATASET_DIR / "prompt_eval_dataset.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "query", "expected_intent", "expected_languages", "expected_enhanced", "mode", "notes"],
        )
        writer.writeheader()
        for r in rows:
            writer.writerow({**r, "expected_languages": ";".join(r["expected_languages"])})

    # Also copy a clean subset to sample_documents/sample_queries.csv
    sample_csv = SAMPLES_DIR / "sample_queries.csv"
    sample_csv.write_text(csv_path.read_text(encoding="utf-8"), encoding="utf-8")


def generate_sample_documents() -> None:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Word Document (.docx)
    doc = docx.Document()
    doc.add_heading("Gemini AI Assistant 2.0 — Architecture Specification", level=1)
    doc.add_paragraph(
        "This specification summarizes the multimodal document pipeline, Gemini Vision image understanding, "
        "and bidirectional Gemini Live WebSocket audio streaming."
    )
    doc.add_heading("Component Latency Targets", level=2)
    table = doc.add_table(rows=4, cols=3)
    headers = ["Component", "Protocol", "Target"]
    rows_data = [
        ["Text Streaming", "HTTP SSE", "< 450 ms TTFT"],
        ["Image Vision", "Multimodal Bytes", "< 1.5 s"],
        ["Gemini Live Voice", "WebSocket PCM16", "< 350 ms audio turn"],
    ]
    for c_idx, h in enumerate(headers):
        table.cell(0, c_idx).text = h
    for r_idx, row_vals in enumerate(rows_data, start=1):
        for c_idx, val in enumerate(row_vals):
            table.cell(r_idx, c_idx).text = val
    doc.save(str(SAMPLES_DIR / "sample_spec.docx"))

    # 2. Excel Workbook (.xlsx)
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Model_Benchmarks"
    ws1.append(["Model", "Avg_TTFT_ms", "Streaming", "Multimodal"])
    ws1.append(["gemini-3.5-flash-lite", 310, "Yes", "Yes"])
    ws1.append(["gemini-3.5-flash", 480, "Yes", "Yes"])
    ws1.append(["gemini-3.8-flash", 520, "Yes", "Yes"])

    ws2 = wb.create_sheet("Voice_Latency")
    ws2.append(["Voice_Level", "Transport", "Sample_Rate_Hz", "Barge_In"])
    ws2.append(["Level 2 Gemini Live", "WebSocket PCM16", "16000 in / 24000 out", "Immediate"])
    ws2.append(["Level 1 Browser Fallback", "SpeechRecognition + SSE", "Browser native", "Button / Stop"])
    wb.save(str(SAMPLES_DIR / "sample_metrics.xlsx"))

    # 3. PowerPoint Deck (.pptx)
    prs = Presentation()
    slides_content = [
        ("Gemini AI Assistant 2.0", "Multimodal Chat, Vision & Real-Time Voice Architecture"),
        ("Document & Vision Pipeline", "PDF, DOCX, XLSX, PPTX, Code + Pillow-verified JPG/PNG/WEBP"),
        ("Gemini Live Two-Way Audio", "16kHz AudioWorklet Capture -> WebSocket Bridge -> 24kHz PCM16 Queue"),
    ]
    for title, body in slides_content:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
    prs.save(str(SAMPLES_DIR / "sample_architecture.pptx"))

    # 4. PNG Architecture Diagram for Vision Demos
    img = Image.new("RGB", (960, 520), color=(11, 15, 23))
    draw = ImageDraw.Draw(img)
    boxes = [
        (50, 180, 260, 320, (59, 130, 246), "Browser UI\nAudioWorklet + SSE"),
        (360, 180, 600, 320, (139, 92, 246), "Flask Backend :8010\nPrompt + File + WS"),
        (690, 180, 910, 320, (16, 185, 129), "Google Gemini\nText / Vision / Live"),
    ]
    draw.text((40, 36), "Gemini AI Assistant 2.0 — System Flow Diagram", fill=(241, 245, 249))
    for x1, y1, x2, y2, color, label in boxes:
        draw.rounded_rectangle([x1, y1, x2, y2], radius=16, outline=color, width=3, fill=(22, 28, 44))
        draw.text((x1 + 20, y1 + 50), label, fill=(241, 245, 249))
    draw.line([(260, 250), (360, 250)], fill=(91, 140, 255), width=4)
    draw.line([(600, 250), (690, 250)], fill=(16, 185, 129), width=4)
    img.save(str(SAMPLES_DIR / "sample_diagram.png"), format="PNG")

    # 5. Multi-page PDF via Edge Headless Print-to-PDF
    edge_exe = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    if Path(edge_exe).exists():
        html = """<!doctype html><html><body style="font-family:Segoe UI,sans-serif;padding:40px;line-height:1.6;">
        <h1>Gemini AI Assistant 2.0 — Quarterly Technical Report</h1>
        <p><strong>Project Codename:</strong> Aurora-Gemini-2.0</p>
        <p>This PDF document demonstrates multi-page text extraction with exact page citations.</p>
        <h2>Section 1: Document &amp; Vision Understanding</h2>
        <ul>
          <li>Supports PDF, DOCX, XLSX, PPTX, CSV, TXT, Markdown, and 9 programming languages.</li>
          <li>Supports JPG, PNG, and WEBP image analysis using Google GenAI multimodal bytes.</li>
        </ul>
        <div style="page-break-before:always;"></div>
        <h2>Section 2: Real-Time Two-Way Voice Performance</h2>
        <p>Gemini Live bidirectional audio streams 16 kHz PCM16 input and 24 kHz PCM16 output over WebSockets.</p>
        <p><strong>Target Turn Latency:</strong> 320 ms average with immediate barge-in interruption.</p>
        </body></html>"""
        with tempfile.TemporaryDirectory() as tmpdir:
            html_path = Path(tmpdir) / "report.html"
            html_path.write_text(html, encoding="utf-8")
            pdf_out = SAMPLES_DIR / "sample_report.pdf"
            subprocess.run(
                [
                    edge_exe,
                    "--headless",
                    "--disable-gpu",
                    f"--print-to-pdf={pdf_out}",
                    "--no-pdf-header-footer",
                    html_path.as_uri(),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


def evaluate_prompt_dataset() -> None:
    rows = json.loads((DATASET_DIR / "prompt_eval_dataset.json").read_text(encoding="utf-8"))
    intent_hits = 0
    lang_hits = 0
    enhance_hits = 0

    for item in rows:
        pkg = build_prompt_package(
            item["query"],
            voice_mode=(item["mode"] == "voice"),
        )
        if pkg["intent"] == item["expected_intent"]:
            intent_hits += 1
        else:
            print(f"[MISMATCH] {item['id']}: got intent={pkg['intent']}, expected={item['expected_intent']}")

        if set(item["expected_languages"]).issubset(set(pkg["detectedLanguages"])):
            lang_hits += 1
        if pkg["wasEnhanced"] == item["expected_enhanced"]:
            enhance_hits += 1

    total = len(rows)
    print(f"Dataset Evaluated: {total} queries")
    print(f"Intent Accuracy:      {intent_hits}/{total} ({round(intent_hits / total * 100, 1)}%)")
    print(f"Language Accuracy:    {lang_hits}/{total} ({round(lang_hits / total * 100, 1)}%)")
    print(f"Enhancement Accuracy: {enhance_hits}/{total} ({round(enhance_hits / total * 100, 1)}%)")


if __name__ == "__main__":
    export_csv_from_json()
    generate_sample_documents()
    evaluate_prompt_dataset()
