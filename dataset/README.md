# Gemini AI Assistant 2.0 — Dataset & Evaluation Suite

This directory provides a structured prompt-evaluation dataset and ready-to-use multimodal sample files for testing and demonstrating **Gemini AI Assistant 2.0**.

## Contents

- `prompt_eval_dataset.json` & `prompt_eval_dataset.csv`: 16 labeled user queries spanning `code_generation`, `debugging`, `explanation`, `educational`, `summarization`, `general_knowledge`, and `conversational` intents across text, voice, document, and vision modes.
- `evaluate_dataset.py`: Benchmark script that runs `backend/prompt_engine.py` against `prompt_eval_dataset.json` and reports intent and language detection accuracy.
- `sample_documents/`: Real sample files covering supported upload formats:
  - `sample_report.pdf` — 2-page PDF technical overview
  - `sample_spec.docx` — Word specification with headings and comparison table
  - `sample_metrics.xlsx` — Excel workbook with `Model_Benchmarks` and `Voice_Latency` sheets
  - `sample_architecture.pptx` — 3-slide PowerPoint presentation
  - `sample_buggy_code.py` — Python code sample with a deliberate bug for debugging demos
  - `sample_queries.csv` — Tabular prompt dataset sample
  - `sample_diagram.png` — System architecture & latency chart image for Gemini Vision demos

## Run Dataset Evaluation

```powershell
.\.venv\Scripts\python.exe dataset\evaluate_dataset.py
```
