"""Secure file validation, document text extraction, and image processing for Gemini 2.0."""

import base64
import csv
import io
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Tuple

import docx
import openpyxl
from PIL import Image, ImageOps, UnidentifiedImageError
from pptx import Presentation
from pypdf import PdfReader

MAX_DOCUMENT_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_IMAGE_BYTES = 10 * 1024 * 1024     # 10 MB
MAX_EXTRACTED_CHARS = 85000
MAX_IMAGE_DIMENSION = 2048
THUMBNAIL_DIMENSION = 320

DOCUMENT_EXTENSIONS: Dict[str, set[str]] = {
    ".pdf": {"application/pdf"},
    ".docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/octet-stream",
    },
    ".txt": {"text/plain", "application/octet-stream"},
    ".md": {"text/markdown", "text/plain", "application/octet-stream"},
    ".csv": {"text/csv", "application/vnd.ms-excel", "text/plain", "application/octet-stream"},
    ".py": {"text/x-python", "text/plain", "application/x-python-code", "application/octet-stream"},
    ".java": {"text/x-java-source", "text/plain", "application/octet-stream"},
    ".js": {"application/javascript", "text/javascript", "text/plain", "application/octet-stream"},
    ".ts": {"application/typescript", "text/typescript", "text/plain", "application/octet-stream"},
    ".html": {"text/html", "text/plain"},
    ".css": {"text/css", "text/plain"},
    ".json": {"application/json", "text/plain"},
    ".xml": {"application/xml", "text/xml", "text/plain"},
    ".sql": {"application/sql", "text/x-sql", "text/plain", "application/octet-stream"},
    ".xlsx": {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/octet-stream",
    },
    ".pptx": {
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/octet-stream",
    },
}

IMAGE_EXTENSIONS: Dict[str, set[str]] = {
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".png": {"image/png"},
    ".webp": {"image/webp"},
}

AUDIO_EXTENSIONS: Dict[str, str] = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
}


class FileValidationError(ValueError):
    """Raised when an uploaded document or image fails security or format checks."""


def _safe_filename(raw_name: str) -> str:
    name = os.path.basename((raw_name or "upload").strip())
    return "".join(ch for ch in name if ch.isalnum() or ch in (" ", ".", "_", "-", "(", ")")).strip() or "upload"


def _validate_text_bytes(raw: bytes) -> str:
    if b"\x00" in raw[:8192]:
        raise FileValidationError("Binary/executable content is not allowed in text or source files.")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _extract_pdf(raw: bytes) -> Tuple[str, Dict[str, Any]]:
    if not raw.startswith(b"%PDF-"):
        raise FileValidationError("Invalid PDF signature. File is not a genuine PDF.")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir) / "doc.pdf"
        tmp_path.write_bytes(raw)
        reader = PdfReader(str(tmp_path))
        pages: List[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            pages.append(f"[Page {idx}]\n{text or '(No extractable text on this page)'}")
        combined = "\n\n".join(pages)
        return combined, {"pages": len(reader.pages)}


def _extract_docx(raw: bytes) -> Tuple[str, Dict[str, Any]]:
    if not raw.startswith(b"PK\x03\x04"):
        raise FileValidationError("Invalid DOCX signature. File is not a valid Word document.")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir) / "doc.docx"
        tmp_path.write_bytes(raw)
        doc = docx.Document(str(tmp_path))
        sections: List[str] = []
        for para in doc.paragraphs:
            txt = para.text.strip()
            if not txt:
                continue
            style_name = getattr(para.style, "name", "") or ""
            if "heading" in style_name.lower():
                sections.append(f"[Section: {txt}]")
            else:
                sections.append(txt)

        for t_idx, table in enumerate(doc.tables, start=1):
            rows_txt: List[str] = []
            for row in table.rows:
                cells = [" ".join(c.text.split()) for c in row.cells]
                rows_txt.append(" | ".join(cells))
            if rows_txt:
                sections.append(f"[Table {t_idx}]\n" + "\n".join(rows_txt))

        return "\n\n".join(sections) or "(Empty DOCX document)", {
            "paragraphs": len(doc.paragraphs),
            "tables": len(doc.tables),
        }


def _extract_xlsx(raw: bytes) -> Tuple[str, Dict[str, Any]]:
    if not raw.startswith(b"PK\x03\x04"):
        raise FileValidationError("Invalid XLSX signature. File is not a valid Excel spreadsheet.")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir) / "sheet.xlsx"
        tmp_path.write_bytes(raw)
        wb = openpyxl.load_workbook(str(tmp_path), read_only=True, data_only=True)
        try:
            sheets_out: List[str] = []
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                rows_out: List[str] = []
                for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                    if r_idx > 250:
                        rows_out.append("... (rows truncated after 250 rows)")
                        break
                    vals = ["" if v is None else str(v) for v in row]
                    if any(vals):
                        rows_out.append(f"Row {r_idx}: " + " | ".join(vals))
                sheets_out.append(f"[Sheet: {sheet_name}]\n" + ("\n".join(rows_out) or "(Empty sheet)"))
            return "\n\n".join(sheets_out), {"sheets": len(wb.sheetnames)}
        finally:
            wb.close()


def _extract_pptx(raw: bytes) -> Tuple[str, Dict[str, Any]]:
    if not raw.startswith(b"PK\x03\x04"):
        raise FileValidationError("Invalid PPTX signature. File is not a valid PowerPoint file.")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir) / "deck.pptx"
        tmp_path.write_bytes(raw)
        prs = Presentation(str(tmp_path))
        slides_out: List[str] = []
        for s_idx, slide in enumerate(prs.slides, start=1):
            parts: List[str] = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    txt = "\n".join(p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip())
                    if txt:
                        parts.append(txt)
                if shape.has_table:
                    for row in shape.table.rows:
                        parts.append(" | ".join(" ".join(c.text.split()) for c in row.cells))
            slides_out.append(f"[Slide {s_idx}]\n" + ("\n".join(parts) or "(No text on slide)"))
        return "\n\n".join(slides_out), {"slides": len(prs.slides)}


def _extract_csv(raw: bytes) -> Tuple[str, Dict[str, Any]]:
    text = _validate_text_bytes(raw)
    reader = csv.reader(io.StringIO(text))
    rows: List[str] = []
    for idx, row in enumerate(reader, start=1):
        if idx > 300:
            rows.append("... (CSV truncated after 300 rows)")
            break
        rows.append(f"Row {idx}: " + " | ".join(row))
    return "\n".join(rows) or "(Empty CSV)", {"rows": len(rows)}


def process_document_upload(filename: str, mime_type: str, raw: bytes) -> Dict[str, Any]:
    """Validate and extract structured text from a supported document or source file."""
    clean_name = _safe_filename(filename)
    ext = Path(clean_name).suffix.lower()
    if ext not in DOCUMENT_EXTENSIONS:
        raise FileValidationError(f"Unsupported document extension '{ext}'.")

    clean_mime = (mime_type or "application/octet-stream").split(";")[0].strip().lower()
    allowed_mimes = DOCUMENT_EXTENSIONS[ext]
    if clean_mime and clean_mime not in allowed_mimes and not clean_mime.startswith("text/"):
        raise FileValidationError(f"Invalid MIME type '{clean_mime}' for '{ext}' file.")

    if not raw:
        raise FileValidationError(f"File '{clean_name}' is empty.")
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise FileValidationError(f"File '{clean_name}' exceeds the 15 MB document limit.")

    if ext == ".pdf":
        extracted, meta = _extract_pdf(raw)
    elif ext == ".docx":
        extracted, meta = _extract_docx(raw)
    elif ext == ".xlsx":
        extracted, meta = _extract_xlsx(raw)
    elif ext == ".pptx":
        extracted, meta = _extract_pptx(raw)
    elif ext == ".csv":
        extracted, meta = _extract_csv(raw)
    else:
        extracted = _validate_text_bytes(raw)
        line_count = len(extracted.splitlines())
        meta = {"lines": line_count}

    truncated = False
    if len(extracted) > MAX_EXTRACTED_CHARS:
        extracted = extracted[:MAX_EXTRACTED_CHARS] + "\n\n[Document truncated due to context length limit]"
        truncated = True

    return {
        "kind": "document",
        "name": clean_name,
        "extension": ext,
        "mimeType": clean_mime,
        "sizeBytes": len(raw),
        "metadata": meta,
        "truncated": truncated,
        "extractedText": extracted,
    }


def _check_image_magic(raw: bytes, ext: str) -> None:
    if ext in (".jpg", ".jpeg") and not raw.startswith(b"\xff\xd8\xff"):
        raise FileValidationError("Invalid JPEG file signature.")
    if ext == ".png" and not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise FileValidationError("Invalid PNG file signature.")
    if ext == ".webp" and not (raw.startswith(b"RIFF") and raw[8:12] == b"WEBP"):
        raise FileValidationError("Invalid WEBP file signature.")


def process_image_upload(filename: str, mime_type: str, raw: bytes) -> Dict[str, Any]:
    """Validate image bytes, normalize orientation, resize safely, and produce vision + thumbnail payloads."""
    clean_name = _safe_filename(filename)
    ext = Path(clean_name).suffix.lower()
    if ext not in IMAGE_EXTENSIONS:
        raise FileValidationError(f"Unsupported image format '{ext}'. Allowed: JPG, JPEG, PNG, WEBP.")

    clean_mime = (mime_type or "").split(";")[0].strip().lower()
    if clean_mime and clean_mime not in IMAGE_EXTENSIONS[ext]:
        raise FileValidationError(f"Invalid MIME type '{clean_mime}' for image '{ext}'.")

    if not raw:
        raise FileValidationError(f"Image '{clean_name}' is empty.")
    if len(raw) > MAX_IMAGE_BYTES:
        raise FileValidationError(f"Image '{clean_name}' exceeds the 10 MB size limit.")

    _check_image_magic(raw, ext)

    try:
        with Image.open(io.BytesIO(raw)) as verify_img:
            verify_img.verify()

        with Image.open(io.BytesIO(raw)) as img:
            fmt = (img.format or "").upper()
            if fmt not in ("JPEG", "PNG", "WEBP"):
                raise FileValidationError(f"Decoded image format '{fmt}' is not supported.")
            img = ImageOps.exif_transpose(img)

            if max(img.size) > MAX_IMAGE_DIMENSION:
                img.thumbnail((MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION), Image.Resampling.LANCZOS)

            width, height = img.size
            out_buf = io.BytesIO()
            if fmt == "JPEG":
                if img.mode in ("RGBA", "LA", "P"):
                    img = img.convert("RGB")
                img.save(out_buf, format="JPEG", quality=90, optimize=True)
                out_mime = "image/jpeg"
            elif fmt == "WEBP":
                img.save(out_buf, format="WEBP", quality=90)
                out_mime = "image/webp"
            else:
                img.save(out_buf, format="PNG", optimize=True)
                out_mime = "image/png"
            processed_bytes = out_buf.getvalue()

            thumb_img = img.copy()
            thumb_img.thumbnail((THUMBNAIL_DIMENSION, THUMBNAIL_DIMENSION), Image.Resampling.LANCZOS)
            thumb_buf = io.BytesIO()
            if thumb_img.mode in ("RGBA", "LA", "P") and out_mime == "image/jpeg":
                thumb_img = thumb_img.convert("RGB")
            thumb_img.save(thumb_buf, format="WEBP" if out_mime != "image/jpeg" else "JPEG", quality=78)
            thumb_mime = "image/webp" if out_mime != "image/jpeg" else "image/jpeg"
            thumb_b64 = base64.b64encode(thumb_buf.getvalue()).decode("ascii")
    except FileValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise FileValidationError(f"Image '{clean_name}' is corrupted or unreadable: {exc}") from exc

    return {
        "kind": "image",
        "name": clean_name,
        "extension": ext,
        "mimeType": out_mime,
        "sizeBytes": len(raw),
        "processedSizeBytes": len(processed_bytes),
        "width": width,
        "height": height,
        "dataBase64": base64.b64encode(processed_bytes).decode("ascii"),
        "thumbnailDataUrl": f"data:{thumb_mime};base64,{thumb_b64}",
    }


def process_audio_upload(filename: str, mime_type: str, raw: bytes) -> Dict[str, Any]:
    """Validate an uploaded audio/song file for safe in-browser playback."""
    clean_name = _safe_filename(filename)
    ext = Path(clean_name).suffix.lower()
    if ext not in AUDIO_EXTENSIONS:
        raise FileValidationError(f"Unsupported audio format '{ext}'. Allowed: MP3, WAV, OGG, M4A.")
    if not raw:
        raise FileValidationError(f"Audio file '{clean_name}' is empty.")
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise FileValidationError(f"Audio file '{clean_name}' exceeds the 15 MB limit.")

    out_mime = AUDIO_EXTENSIONS[ext]
    b64 = base64.b64encode(raw).decode("ascii")
    return {
        "kind": "audio",
        "name": clean_name,
        "extension": ext,
        "mimeType": out_mime,
        "sizeBytes": len(raw),
        "title": Path(clean_name).stem,
        "artist": "Uploaded Audio",
        "previewUrl": f"data:{out_mime};base64,{b64}",
    }


def build_document_context_block(
    documents: List[Dict[str, Any]], is_new_upload: bool = True
) -> str:
    """Format uploaded documents into a structured grounding context block for Gemini."""
    if not documents:
        return ""
    blocks: List[str] = []
    for idx, doc in enumerate(documents, start=1):
        meta = doc.get("metadata") or {}
        meta_str = ", ".join(f"{k}={v}" for k, v in meta.items()) if meta else ""
        header = f"=== UPLOADED DOCUMENT {idx}: {doc.get('name', 'file')} ({doc.get('extension', '')}"
        if meta_str:
            header += f", {meta_str}"
        header += ") ==="
        blocks.append(f"{header}\n{doc.get('extractedText', '')}")

    if is_new_upload:
        instructions = (
            "Document Grounding Instructions: Answer using the uploaded document(s) when the user asks about them. "
            "Include page, slide, sheet, or section references when available. If requested information is not present "
            "in the uploaded document(s), clearly state that it is not found in the uploaded file(s)."
        )
    else:
        instructions = (
            "Optional Earlier Document Reference: These document(s) were uploaded earlier in this conversation. "
            "ONLY use them if the user's current question asks about them or references the uploaded file(s). "
            "If the user has finished asking about the file and is asking an unrelated question, live query, "
            "general question, or song request, COMPLETELY IGNORE these earlier files and answer normally—never "
            "say 'not found in the uploaded file'."
        )

    return "Attached Reference Document(s):\n" + "\n\n".join(blocks) + f"\n\n{instructions}"
