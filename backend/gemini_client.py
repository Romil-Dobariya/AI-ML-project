"""Google Gemini API client wrapper using the official google-genai SDK."""

import base64
import logging
from typing import Any, Dict, Generator, List, Optional

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from config import SUPPORTED_LIVE_MODELS, SUPPORTED_TEXT_MODELS, SettingsConfig

logger = logging.getLogger(__name__)


class GeminiServiceError(Exception):
    """Structured, sanitized exception for Gemini API failures."""

    def __init__(self, message: str, status_code: int = 502, error_code: str = "gemini_error"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code


def _build_client(timeout_seconds: Optional[int] = None, api_version: Optional[str] = None) -> genai.Client:
    """Instantiate an official google.genai.Client with configured API key and timeout."""
    SettingsConfig.reload_env()
    if not SettingsConfig.is_api_key_configured():
        raise GeminiServiceError(
            "GEMINI_API_KEY is not configured. Add your key in the root .env file and restart or test connection.",
            status_code=503,
            error_code="missing_api_key",
        )

    timeout_ms = int((timeout_seconds or SettingsConfig.REQUEST_TIMEOUT_SECONDS) * 1000)
    http_opts: Dict[str, Any] = {"timeout": timeout_ms}
    if api_version:
        http_opts["api_version"] = api_version

    return genai.Client(
        api_key=SettingsConfig.GEMINI_API_KEY,
        http_options=types.HttpOptions(**http_opts),
    )


def _to_sdk_contents(contents: List[Dict[str, Any]]) -> List[types.Content]:
    """Convert internal text and multimodal image dicts to google.genai.types.Content objects."""
    sdk_contents: List[types.Content] = []
    for item in contents:
        role = "model" if item.get("role") == "model" else "user"
        parts_raw = item.get("parts") or []
        parts: List[types.Part] = []
        for p in parts_raw:
            if p.get("inline_data"):
                inline = p["inline_data"]
                b64 = inline.get("data_base64") or ""
                mime = inline.get("mime_type") or "image/png"
                if b64:
                    parts.append(types.Part.from_bytes(data=base64.b64decode(b64), mime_type=mime))
            elif str(p.get("text", "")).strip():
                parts.append(types.Part.from_text(text=str(p.get("text", ""))))
        if parts:
            sdk_contents.append(types.Content(role=role, parts=parts))
    return sdk_contents


def _map_sdk_error(exc: Exception) -> GeminiServiceError:
    """Translate google-genai exceptions into safe, user-friendly messages without leaking secrets."""
    if isinstance(exc, GeminiServiceError):
        return exc

    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None) or 502
        msg_lower = str(exc).lower()
        if code in (401, 403) or "api key" in msg_lower or "permission" in msg_lower:
            return GeminiServiceError(
                "Gemini API authentication failed. Please verify your GEMINI_API_KEY in .env.",
                status_code=401,
                error_code="invalid_api_key",
            )
        if code == 429 or "quota" in msg_lower or "rate" in msg_lower or "resource_exhausted" in msg_lower:
            return GeminiServiceError(
                "Gemini API rate limit or quota reached. Please wait a moment and retry.",
                status_code=429,
                error_code="rate_limited",
            )
        if code == 404 or "not found" in msg_lower or "unsupported" in msg_lower:
            return GeminiServiceError(
                "Selected Gemini model is unavailable for this API key or endpoint. Try switching models in Settings.",
                status_code=400,
                error_code="model_unavailable",
            )
        if code == 400:
            return GeminiServiceError(
                "Gemini rejected the request parameters. Please check your prompt or model settings.",
                status_code=400,
                error_code="bad_request",
            )
        return GeminiServiceError(
            f"Gemini API service error (HTTP {code}). Please retry shortly.",
            status_code=502,
            error_code="upstream_api_error",
        )

    err_str = str(exc).lower()
    if "timeout" in err_str or "timed out" in err_str:
        return GeminiServiceError(
            "Gemini request timed out. Please retry or choose a faster model such as gemini-2.5-flash.",
            status_code=504,
            error_code="timeout",
        )

    return GeminiServiceError(
        "Unable to reach Gemini API right now. Check your internet connection and API configuration.",
        status_code=502,
        error_code="connection_error",
    )


def generate_reply(
    contents: List[Dict[str, Any]],
    model: Optional[str] = None,
    system_instruction: Optional[str] = None,
    timeout_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    """Send a multi-turn prompt to Gemini and return the generated text response."""
    target_model = (model or SettingsConfig.GEMINI_MODEL).strip()
    try:
        client = _build_client(timeout_seconds=timeout_seconds)
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.7,
        )
        response = client.models.generate_content(
            model=target_model,
            contents=_to_sdk_contents(contents),
            config=config,
        )
        text = (response.text or "").strip()
        if not text:
            raise GeminiServiceError(
                "Gemini returned an empty response. Try rephrasing your question.",
                status_code=502,
                error_code="empty_response",
            )

        usage_meta = getattr(response, "usage_metadata", None)
        usage = {
            "promptTokens": getattr(usage_meta, "prompt_token_count", None),
            "outputTokens": getattr(usage_meta, "candidates_token_count", None),
            "totalTokens": getattr(usage_meta, "total_token_count", None),
        }
        return {"text": text, "model": target_model, "usage": usage}
    except Exception as exc:
        logger.warning("Gemini generate_reply failed: %s", type(exc).__name__)
        raise _map_sdk_error(exc) from exc


def stream_reply(
    contents: List[Dict[str, Any]],
    model: Optional[str] = None,
    system_instruction: Optional[str] = None,
    timeout_seconds: Optional[int] = None,
) -> Generator[str, None, None]:
    """Stream text chunks from Gemini using client.models.generate_content_stream."""
    target_model = (model or SettingsConfig.GEMINI_MODEL).strip()
    try:
        client = _build_client(timeout_seconds=timeout_seconds)
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.7,
        )
        stream = client.models.generate_content_stream(
            model=target_model,
            contents=_to_sdk_contents(contents),
            config=config,
        )
        emitted = False
        for chunk in stream:
            piece = getattr(chunk, "text", None)
            if piece:
                emitted = True
                yield piece
        if not emitted:
            raise GeminiServiceError(
                "Gemini stream ended without generating content.",
                status_code=502,
                error_code="empty_response",
            )
    except Exception as exc:
        logger.warning("Gemini stream_reply failed: %s", type(exc).__name__)
        raise _map_sdk_error(exc) from exc


def test_connection(model: Optional[str] = None) -> Dict[str, Any]:
    """Perform a lightweight live test call against the configured Gemini API."""
    target_model = (model or SettingsConfig.GEMINI_MODEL).strip()
    result = generate_reply(
        contents=[{"role": "user", "parts": [{"text": "Reply with exactly: OK"}]}],
        model=target_model,
        system_instruction="Respond concisely.",
        timeout_seconds=15,
    )
    return {
        "connected": True,
        "model": result["model"],
        "reply": result["text"],
        "maskedKey": SettingsConfig.masked_api_key(),
    }


def list_models() -> Dict[str, Any]:
    """Return supported text/live models and optional live catalog metadata if key is present."""
    configured = SettingsConfig.is_api_key_configured()
    discovered_ids: List[str] = []
    if configured:
        try:
            client = _build_client(timeout_seconds=10)
            for m in client.models.list():
                name = getattr(m, "name", "")
                if name.startswith("models/gemini"):
                    discovered_ids.append(name.replace("models/", "", 1))
        except Exception:
            discovered_ids = []

    return {
        "apiKeyConfigured": configured,
        "maskedKey": SettingsConfig.masked_api_key(),
        "defaultModel": SettingsConfig.GEMINI_MODEL,
        "defaultLiveModel": SettingsConfig.GEMINI_LIVE_MODEL,
        "textModels": SUPPORTED_TEXT_MODELS,
        "liveModels": SUPPORTED_LIVE_MODELS,
        "discoveredModelIds": discovered_ids[:25],
    }
