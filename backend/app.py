"""Flask Backend REST API & WebSocket Live Bridge for Gemini AI Assistant 2.0."""

import json
import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from flask import Flask, Response, jsonify, request, stream_with_context
from flask_cors import CORS
from flask_sock import Sock

from config import SettingsConfig
from database import (
    add_message,
    create_conversation,
    delete_conversation,
    get_conversation,
    get_conversation_documents,
    get_recent_messages,
    get_settings,
    init_db,
    list_conversations,
    rename_conversation,
    update_settings,
)
from file_service import (
    AUDIO_EXTENSIONS,
    DOCUMENT_EXTENSIONS,
    IMAGE_EXTENSIONS,
    FileValidationError,
    build_document_context_block,
    process_audio_upload,
    process_document_upload,
    process_image_upload,
)
from gemini_client import (
    GeminiServiceError,
    generate_reply,
    list_models,
    stream_reply,
    test_connection,
)
from live_data_service import (
    build_live_data_context,
    extract_song_query,
    search_playable_song,
)
from prompt_engine import build_prompt_package
from voice_service import create_voice_session, run_live_websocket_bridge

logging.basicConfig(
    level=getattr(logging, SettingsConfig.LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("gemini_assistant")


def _prepare_history(
    conv_id: str, message_text: str, skip_user_save: bool, db_path: Path
) -> list[Dict[str, Any]]:
    history = get_recent_messages(conv_id, limit=18, db_path=db_path)
    if skip_user_save and history:
        if history[-1].get("role") == "assistant":
            history = history[:-1]
        if (
            history
            and history[-1].get("role") == "user"
            and history[-1].get("content", "").strip() == message_text
        ):
            history = history[:-1]
    return history


def _validate_message_text(raw: Any, has_attachments: bool = False) -> str:
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        raise ValueError("Message must be a text string.")
    text = raw.strip()
    if not text and not has_attachments:
        raise ValueError("Message cannot be empty.")
    if len(text) > 32000:
        raise ValueError("Message exceeds maximum length of 32,000 characters.")
    return text


STOP_DOC_PATTERN = re.compile(
    r"\b(stop|finish|close|exit|end|clear|forget|ignore)\b.*\b(file|doc|document|pdf|upload)\b",
    re.IGNORECASE,
)
DOC_CUE_PATTERN = re.compile(
    r"\b(document|documents|doc|docs|file|files|pdf|docx|xlsx|pptx|csv|txt|upload|uploaded|"
    r"attached|attachment|report|notes|slide|slides|sheet|sheets|page|pages|line|lines|"
    r"section|summarize|summary|topics|bugs|errors|issues|quote|extract|above|it|this|that)\b",
    re.IGNORECASE,
)


def _should_include_prior_docs(
    message_text: str,
    prior_docs: List[Dict[str, Any]],
    use_doc_context: bool,
    has_song_or_live: bool,
) -> bool:
    """Decide whether previously uploaded documents apply to this follow-up message."""
    if not use_doc_context or not prior_docs:
        return False
    text = (message_text or "").strip()
    if not text or STOP_DOC_PATTERN.search(text):
        return False
    lower = text.lower()
    if has_song_or_live:
        return any(
            Path(str(d.get("name", ""))).stem.lower() in lower
            for d in prior_docs
            if d.get("name")
        ) or bool(re.search(r"\b(file|document|doc|pdf|upload|report)\b", lower))

    for d in prior_docs:
        name = str(d.get("name", "")).lower()
        stem = Path(name).stem.lower()
        if (name and name in lower) or (len(stem) >= 3 and stem in lower):
            return True

    if DOC_CUE_PATTERN.search(lower):
        return True

    # Also match domain identifiers/terms (>= 4 chars) that actually appear in the document
    words = [w for w in re.findall(r"[a-z0-9_]{4,}", lower) if w not in {"what", "when", "where", "which", "that", "this", "with", "from", "have", "play", "song", "tell", "make", "give", "show", "about", "write", "explain"}]
    if words:
        for d in prior_docs:
            extracted_lower = str(d.get("extractedText", "")).lower()
            if any(w in extracted_lower for w in words):
                return True

    return False


def _split_and_store_attachments(
    raw_attachments: Any,
    conv_id: str,
    db_path: Path,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Separate incoming attachments into documents, images, and SQLite-safe persistence payloads."""
    if not isinstance(raw_attachments, list):
        raw_attachments = []

    new_docs: List[Dict[str, Any]] = []
    images: List[Dict[str, Any]] = []
    persisted: List[Dict[str, Any]] = []

    for item in raw_attachments:
        if not isinstance(item, dict):
            continue
        item_conv_id = str(item.get("conversationId") or "").strip()
        if item_conv_id and item_conv_id != conv_id:
            raise FileValidationError(
                f"Attachment '{item.get('name', 'file')}' belongs to a different conversation and cannot be used here."
            )
        kind = item.get("kind")
        if kind == "document" and item.get("extractedText"):
            doc_obj = {
                "kind": "document",
                "name": item.get("name", "document"),
                "extension": item.get("extension", ""),
                "mimeType": item.get("mimeType", "text/plain"),
                "sizeBytes": int(item.get("sizeBytes", 0)),
                "metadata": item.get("metadata") or {},
                "extractedText": item.get("extractedText", ""),
            }
            new_docs.append(doc_obj)
            persisted.append(doc_obj)
        elif kind == "image" and item.get("dataBase64"):
            images.append(
                {
                    "kind": "image",
                    "name": item.get("name", "image"),
                    "mimeType": item.get("mimeType", "image/png"),
                    "dataBase64": item.get("dataBase64", ""),
                }
            )
            persisted.append(
                {
                    "kind": "image",
                    "name": item.get("name", "image"),
                    "extension": item.get("extension", ".png"),
                    "mimeType": item.get("mimeType", "image/png"),
                    "sizeBytes": int(item.get("sizeBytes", 0)),
                    "width": item.get("width"),
                    "height": item.get("height"),
                    "thumbnailDataUrl": item.get("thumbnailDataUrl", ""),
                }
            )
        elif kind == "audio" and item.get("previewUrl"):
            persisted.append(
                {
                    "kind": "audio",
                    "name": item.get("name", "audio"),
                    "extension": item.get("extension", ".mp3"),
                    "mimeType": item.get("mimeType", "audio/mpeg"),
                    "sizeBytes": int(item.get("sizeBytes", 0)),
                    "title": item.get("title") or item.get("name", "Uploaded Audio"),
                    "artist": item.get("artist") or "Uploaded Audio File",
                    "previewUrl": item.get("previewUrl", ""),
                }
            )

    # Merge previously uploaded documents from the same conversation so follow-ups stay grounded
    prior_docs = get_conversation_documents(conv_id, db_path=db_path)
    merged_by_name: Dict[str, Dict[str, Any]] = {d["name"]: d for d in prior_docs}
    for d in new_docs:
        merged_by_name[d["name"]] = d

    return list(merged_by_name.values()), images, persisted


def create_app(db_path: Optional[Path] = None) -> Flask:
    """Create and configure the Flask backend application."""
    app = Flask(__name__)
    target_db = Path(db_path or SettingsConfig.DATABASE_PATH)
    app.config["DB_PATH"] = target_db
    app.config["MAX_CONTENT_LENGTH"] = SettingsConfig.MAX_CONTENT_LENGTH_BYTES

    CORS(app, resources={r"/api/*": {"origins": "*"}})
    sock = Sock(app)
    init_db(target_db)

    @app.errorhandler(413)
    def handle_payload_too_large(_err: Any) -> tuple[Response, int]:
        return jsonify({"error": "Upload payload exceeds maximum allowed size (25 MB)."}), 413

    @app.get("/api/health")
    def api_health() -> Response:
        SettingsConfig.reload_env()
        return jsonify(
            {
                "status": "ok",
                "service": "Gemini AI Assistant 2.0 Backend",
                "apiKeyConfigured": SettingsConfig.is_api_key_configured(),
                "maskedKey": SettingsConfig.masked_api_key(),
                "defaultModel": SettingsConfig.GEMINI_MODEL,
            }
        )

    @app.get("/api/models")
    def api_models() -> Response:
        return jsonify(list_models())

    @app.post("/api/upload")
    def api_upload() -> Any:
        files = request.files.getlist("files") or request.files.getlist("file")
        if not files:
            return jsonify({"error": "No files were uploaded."}), 400

        upload_conv_id = (request.form.get("conversationId") or "").strip()
        if upload_conv_id:
            conv = get_conversation(upload_conv_id, db_path=app.config["DB_PATH"])
            if not conv:
                return jsonify({"error": "Target conversation not found."}), 404

        processed: List[Dict[str, Any]] = []
        try:
            for storage in files:
                filename = storage.filename or "upload"
                ext = Path(filename).suffix.lower()
                raw = storage.read()
                mime = storage.mimetype or ""
                if ext in IMAGE_EXTENSIONS or mime.startswith("image/"):
                    item = process_image_upload(filename, mime, raw)
                elif ext in AUDIO_EXTENSIONS or mime.startswith("audio/"):
                    item = process_audio_upload(filename, mime, raw)
                elif ext in DOCUMENT_EXTENSIONS:
                    item = process_document_upload(filename, mime, raw)
                else:
                    raise FileValidationError(
                        f"Unsupported file type '{ext or mime}'. Upload PDF, DOCX, XLSX, PPTX, TXT, MD, CSV, code, images (JPG/PNG/WEBP), or audio (MP3/WAV/OGG/M4A)."
                    )
                if upload_conv_id:
                    item["conversationId"] = upload_conv_id
                processed.append(item)
        except FileValidationError as err:
            return jsonify({"error": str(err)}), 400

        return jsonify({"attachments": processed})

    @app.get("/api/song")
    def api_song_search() -> Any:
        q = (request.args.get("q") or "").strip()
        if not q:
            return jsonify({"error": "Song query 'q' is required."}), 400
        song = search_playable_song(q)
        return jsonify({"song": song})

    @app.get("/api/conversations")
    def api_list_conversations() -> Response:
        q = (request.args.get("q") or "").strip()
        convs = list_conversations(search_query=q, db_path=app.config["DB_PATH"])
        return jsonify({"conversations": convs})

    @app.post("/api/conversations")
    def api_create_conversation() -> tuple[Response, int]:
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        title = str(data.get("title") or "New Chat").strip() or "New Chat"
        conv = create_conversation(title=title, db_path=app.config["DB_PATH"])
        return jsonify({"conversation": conv}), 201

    @app.get("/api/conversations/<conversation_id>")
    def api_get_conversation(conversation_id: str) -> Any:
        conv = get_conversation(conversation_id, db_path=app.config["DB_PATH"])
        if not conv:
            return jsonify({"error": "Conversation not found."}), 404
        return jsonify({"conversation": conv})

    @app.patch("/api/conversations/<conversation_id>")
    def api_rename_conversation(conversation_id: str) -> Any:
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        title = str(data.get("title") or "").strip()
        if not title:
            return jsonify({"error": "A non-empty title is required."}), 400
        updated = rename_conversation(conversation_id, title, db_path=app.config["DB_PATH"])
        if not updated:
            return jsonify({"error": "Conversation not found."}), 404
        return jsonify({"conversation": updated})

    @app.delete("/api/conversations/<conversation_id>")
    def api_delete_conversation(conversation_id: str) -> Any:
        deleted = delete_conversation(conversation_id, db_path=app.config["DB_PATH"])
        if not deleted:
            return jsonify({"error": "Conversation not found."}), 404
        return jsonify({"deleted": True, "id": conversation_id})

    @app.get("/api/settings")
    def api_get_settings() -> Response:
        SettingsConfig.reload_env()
        settings = get_settings(db_path=app.config["DB_PATH"])
        return jsonify(
            {
                "settings": settings,
                "apiStatus": {
                    "configured": SettingsConfig.is_api_key_configured(),
                    "maskedKey": SettingsConfig.masked_api_key(),
                },
            }
        )

    @app.post("/api/settings")
    def api_update_settings() -> Any:
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            return jsonify({"error": "Invalid settings payload."}), 400
        updated = update_settings(data, db_path=app.config["DB_PATH"])
        return jsonify(
            {
                "settings": updated,
                "apiStatus": {
                    "configured": SettingsConfig.is_api_key_configured(),
                    "maskedKey": SettingsConfig.masked_api_key(),
                },
            }
        )

    @app.post("/api/settings/test")
    def api_test_connection() -> Any:
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        saved = get_settings(db_path=app.config["DB_PATH"])
        model = str(data.get("model") or saved.get("model") or SettingsConfig.GEMINI_MODEL).strip()
        try:
            result = test_connection(model=model)
            return jsonify(result)
        except GeminiServiceError as err:
            return jsonify({"connected": False, "error": err.message, "code": err.error_code}), err.status_code

    def _prepare_chat_turn(
        conv_id: str,
        message_text: str,
        raw_attachments: list[Any],
        saved_settings: Dict[str, Any],
        voice_mode: bool,
        live_web: bool,
        skip_user_save: bool,
        db: Path,
        use_doc_context: bool = True,
    ) -> Dict[str, Any]:
        """Prepare documents, live data context, optional song media, and structured prompt."""
        docs, images, persisted_atts = _split_and_store_attachments(raw_attachments, conv_id, db)
        has_new_docs = any(isinstance(a, dict) and a.get("kind") == "document" for a in raw_attachments)
        live_data = build_live_data_context(message_text, force_live=live_web)
        song_query = extract_song_query(message_text)
        song_info = search_playable_song(song_query) if song_query else None
        if not has_new_docs and not _should_include_prior_docs(
            message_text, docs, use_doc_context=use_doc_context, has_song_or_live=bool(song_info or live_data["usedLiveData"])
        ):
            docs = []
        doc_context = build_document_context_block(docs, is_new_upload=has_new_docs)
        assistant_attachments: List[Dict[str, Any]] = []
        live_context = live_data["contextBlock"]
        if song_info:
            assistant_attachments.append({"kind": "song", **song_info})
            song_note = (
                f"\n[IN-APP MUSIC PLAYER READY]\n"
                f"Track: {song_info.get('title')} by {song_info.get('artist')}\n"
                f"Playable Audio Preview: {'Available in UI player' if song_info.get('previewUrl') else 'Not available (YouTube link provided)'}\n"
                "Instruction: Tell the user briefly that the built-in player card is ready below; do not say you cannot play music."
            )
            live_context = (live_context + song_note).strip()

        history = _prepare_history(conv_id, message_text, skip_user_save, db)
        prompt_pkg = build_prompt_package(
            user_query=message_text,
            history_messages=history,
            custom_system_instruction=saved_settings.get("systemInstruction"),
            voice_mode=voice_mode,
            document_context=doc_context,
            live_context=live_context,
            images=images,
        )
        return {
            "persistedAtts": persisted_atts,
            "liveData": live_data,
            "songInfo": song_info,
            "assistantAtts": assistant_attachments,
            "promptPkg": prompt_pkg,
        }

    @app.post("/api/chat")
    def api_chat() -> Any:
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        raw_attachments = data.get("attachments") or []
        try:
            message_text = _validate_message_text(data.get("message"), has_attachments=bool(raw_attachments))
        except ValueError as err:
            return jsonify({"error": str(err)}), 400

        db = app.config["DB_PATH"]
        saved_settings = get_settings(db_path=db)
        model = str(data.get("model") or saved_settings.get("model") or SettingsConfig.GEMINI_MODEL).strip()
        voice_mode = bool(data.get("voiceMode", False))
        live_web = bool(data.get("liveWeb", False))
        use_doc_context = bool(data.get("useDocumentContext", True))
        skip_user_save = bool(data.get("skipUserSave", False))
        conv_id = (data.get("conversationId") or "").strip()

        if conv_id:
            conv = get_conversation(conv_id, db_path=db)
            if not conv:
                return jsonify({"error": "Conversation not found."}), 404
        else:
            conv = create_conversation(db_path=db)
            conv_id = conv["id"]

        try:
            turn = _prepare_chat_turn(
                conv_id,
                message_text,
                raw_attachments,
                saved_settings,
                voice_mode,
                live_web,
                skip_user_save,
                db,
                use_doc_context=use_doc_context,
            )
        except FileValidationError as err:
            return jsonify({"error": str(err)}), 400
        prompt_pkg = turn["promptPkg"]
        song_info = turn["songInfo"]

        try:
            result = generate_reply(
                contents=prompt_pkg["contents"],
                model=model,
                system_instruction=prompt_pkg["systemInstruction"],
            )
        except GeminiServiceError as err:
            if song_info:
                result = {
                    "text": f"Here is **{song_info.get('title')}** by **{song_info.get('artist')}** ready in the built-in player below.",
                    "model": model,
                    "usage": {},
                }
            else:
                return (
                    jsonify({"error": err.message, "code": err.error_code, "conversationId": conv_id}),
                    err.status_code,
                )

        display_text = message_text or prompt_pkg["originalQuery"]
        user_msg = (
            None
            if skip_user_save
            else add_message(conv_id, "user", display_text, attachments=turn["persistedAtts"], db_path=db)
        )
        assistant_msg = add_message(
            conv_id,
            "assistant",
            result["text"],
            attachments=turn["assistantAtts"],
            db_path=db,
        )
        updated_conv = get_conversation(conv_id, db_path=db)

        return jsonify(
            {
                "conversation": updated_conv,
                "userMessage": user_msg,
                "assistantMessage": assistant_msg,
                "model": result["model"],
                "usage": result["usage"],
                "liveSources": turn["liveData"]["sources"],
                "media": turn["assistantAtts"],
                "promptAnalysis": {
                    "intent": prompt_pkg["intent"],
                    "categories": prompt_pkg["categories"],
                    "detectedLanguages": prompt_pkg["detectedLanguages"],
                    "wasEnhanced": prompt_pkg["wasEnhanced"],
                },
            }
        )

    @app.post("/api/chat/stream")
    def api_chat_stream() -> Any:
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        raw_attachments = data.get("attachments") or []
        try:
            message_text = _validate_message_text(data.get("message"), has_attachments=bool(raw_attachments))
        except ValueError as err:
            return jsonify({"error": str(err)}), 400

        db = app.config["DB_PATH"]
        saved_settings = get_settings(db_path=db)
        model = str(data.get("model") or saved_settings.get("model") or SettingsConfig.GEMINI_MODEL).strip()
        voice_mode = bool(data.get("voiceMode", False))
        live_web = bool(data.get("liveWeb", False))
        use_doc_context = bool(data.get("useDocumentContext", True))
        skip_user_save = bool(data.get("skipUserSave", False))
        conv_id = (data.get("conversationId") or "").strip()

        if conv_id:
            conv = get_conversation(conv_id, db_path=db)
            if not conv:
                return jsonify({"error": "Conversation not found."}), 404
        else:
            conv = create_conversation(db_path=db)
            conv_id = conv["id"]

        try:
            turn = _prepare_chat_turn(
                conv_id,
                message_text,
                raw_attachments,
                saved_settings,
                voice_mode,
                live_web,
                skip_user_save,
                db,
                use_doc_context=use_doc_context,
            )
        except FileValidationError as err:
            return jsonify({"error": str(err)}), 400
        prompt_pkg = turn["promptPkg"]
        song_info = turn["songInfo"]

        display_text = message_text or prompt_pkg["originalQuery"]
        user_msg = (
            None
            if skip_user_save
            else add_message(conv_id, "user", display_text, attachments=turn["persistedAtts"], db_path=db)
        )

        def sse_event(event: str, payload: Dict[str, Any]) -> str:
            return f"event: {event}\ndata: {json.dumps(payload)}\n\n"

        @stream_with_context
        def event_stream():
            yield sse_event(
                "meta",
                {
                    "conversationId": conv_id,
                    "userMessage": user_msg,
                    "model": model,
                    "liveSources": turn["liveData"]["sources"],
                    "media": turn["assistantAtts"],
                    "promptAnalysis": {
                        "intent": prompt_pkg["intent"],
                        "categories": prompt_pkg["categories"],
                        "detectedLanguages": prompt_pkg["detectedLanguages"],
                        "wasEnhanced": prompt_pkg["wasEnhanced"],
                    },
                },
            )
            full_chunks: list[str] = []
            try:
                for chunk in stream_reply(
                    contents=prompt_pkg["contents"],
                    model=model,
                    system_instruction=prompt_pkg["systemInstruction"],
                ):
                    full_chunks.append(chunk)
                    yield sse_event("chunk", {"text": chunk})

                full_text = "".join(full_chunks).strip()
                assistant_msg = add_message(
                    conv_id,
                    "assistant",
                    full_text,
                    attachments=turn["assistantAtts"],
                    db_path=db,
                )
                updated_conv = get_conversation(conv_id, db_path=db)
                yield sse_event(
                    "done",
                    {
                        "assistantMessage": assistant_msg,
                        "conversation": updated_conv,
                    },
                )
            except GeminiServiceError as err:
                if song_info:
                    fallback_text = (
                        f"Now playing **{song_info.get('title')}** by **{song_info.get('artist')}** in the built-in player below."
                    )
                    yield sse_event("chunk", {"text": fallback_text})
                    assistant_msg = add_message(
                        conv_id,
                        "assistant",
                        fallback_text,
                        attachments=turn["assistantAtts"],
                        db_path=db,
                    )
                    updated_conv = get_conversation(conv_id, db_path=db)
                    yield sse_event(
                        "done",
                        {
                            "assistantMessage": assistant_msg,
                            "conversation": updated_conv,
                        },
                    )
                else:
                    yield sse_event(
                        "error",
                        {
                            "error": err.message,
                            "code": err.error_code,
                            "statusCode": err.status_code,
                            "conversationId": conv_id,
                        },
                    )
            except GeneratorExit:
                partial = "".join(full_chunks).strip()
                if partial:
                    add_message(conv_id, "assistant", partial, db_path=db)

        return Response(
            event_stream(),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/voice/session")
    def api_voice_session() -> Response:
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        saved_settings = get_settings(db_path=app.config["DB_PATH"])
        live_model = str(data.get("liveModel") or saved_settings.get("liveModel") or SettingsConfig.GEMINI_LIVE_MODEL).strip()
        voice_name = str(data.get("voiceName") or "Puck").strip()
        session_info = create_voice_session(
            live_model=live_model,
            system_instruction=saved_settings.get("systemInstruction"),
            voice_name=voice_name,
        )
        return jsonify(session_info)

    @sock.route("/ws/live")
    def ws_live(ws: Any) -> None:
        model = (request.args.get("model") or "").strip() or None
        voice_name = (request.args.get("voice") or "Puck").strip()
        conv_id = (request.args.get("conversationId") or "").strip() or None
        run_live_websocket_bridge(
            ws=ws,
            model=model,
            voice_name=voice_name,
            conversation_id=conv_id,
            db_path=app.config["DB_PATH"],
        )

    return app


app = create_app()

if __name__ == "__main__":
    app.run(
        host=SettingsConfig.FLASK_HOST,
        port=SettingsConfig.FLASK_PORT,
        debug=False,
    )
