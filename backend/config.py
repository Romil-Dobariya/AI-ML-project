"""Configuration management for Gemini AI Assistant."""

import os
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"

# Load .env from project root without overriding explicit runtime environment variables
load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=False)

DEFAULT_SYSTEM_INSTRUCTION = (
    "You are a highly intelligent, friendly, accurate, and helpful AI assistant. "
    "Answer questions clearly and correctly. Explain difficult topics in simple language when appropriate. "
    "Provide complete programming examples when requested. Use structured formatting, headings, "
    "bullet points, and code blocks where useful. Do not invent facts. If you are uncertain, explain "
    "the uncertainty. Maintain relevant conversation context."
)

DEPRECATED_MODELS = {"gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash", "gemini-2.5-flash-lite"}
DEPRECATED_LIVE_MODELS = {"gemini-live-2.5-flash-preview", "gemini-2.0-flash-live-001", "gemini-2.0-flash-exp"}

SUPPORTED_TEXT_MODELS: List[Dict[str, object]] = [
    {
        "id": "gemini-3.5-flash-lite",
        "name": "Gemini 3.5 Flash-Lite",
        "description": "Fast, reliable default model recommended for new Gemini API keys.",
        "supportsStreaming": True,
        "supportsLive": False,
        "recommended": True,
    },
    {
        "id": "gemini-3.5-flash",
        "name": "Gemini 3.5 Flash",
        "description": "Balanced multimodal model for reasoning, explanations, and code.",
        "supportsStreaming": True,
        "supportsLive": False,
        "recommended": False,
    },
    {
        "id": "gemini-3.8-flash",
        "name": "Gemini 3.8 Flash",
        "description": "High-capability Gemini 3.8 Flash model for complex coding and chat.",
        "supportsStreaming": True,
        "supportsLive": False,
        "recommended": False,
    },
    {
        "id": "gemini-4-hydrogen",
        "name": "Gemini 4 Hydrogen",
        "description": "Frontier reasoning model (subject to peak demand limits).",
        "supportsStreaming": True,
        "supportsLive": False,
        "recommended": False,
    },
]

SUPPORTED_LIVE_MODELS: List[Dict[str, object]] = [
    {
        "id": "gemini-2.5-flash-native-audio-preview-12-2025",
        "name": "Gemini 2.5 Flash Native Audio (Live)",
        "description": "Real-time bidirectional native audio model via Gemini Live API.",
        "supportsLive": True,
    },
]


class SettingsConfig:
    """Centralized application settings loaded from environment variables."""

    GEMINI_API_KEY: str = (os.getenv("GEMINI_API_KEY") or "").strip()
    GEMINI_MODEL: str = (os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
    GEMINI_LIVE_MODEL: str = (
        os.getenv("GEMINI_LIVE_MODEL") or "gemini-2.5-flash-native-audio-preview-12-2025"
    ).strip()
    FLASK_HOST: str = (os.getenv("FLASK_HOST") or "127.0.0.1").strip()
    FLASK_PORT: int = int(os.getenv("FLASK_PORT") or "8010")
    FRONTEND_PORT: int = int(os.getenv("FRONTEND_PORT") or "5500")
    REQUEST_TIMEOUT_SECONDS: int = int(os.getenv("REQUEST_TIMEOUT_SECONDS") or "45")
    MAX_CONTENT_LENGTH_BYTES: int = int(os.getenv("MAX_CONTENT_LENGTH_BYTES") or str(25 * 1024 * 1024))
    LOG_LEVEL: str = (os.getenv("LOG_LEVEL") or "INFO").upper()
    DATABASE_PATH: Path = Path(
        os.getenv("DATABASE_PATH") or str(BACKEND_DIR / "data" / "assistant.db")
    )

    @classmethod
    def reload_env(cls) -> None:
        load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=True)
        cls.GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or "").strip()
        raw_model = (os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
        cls.GEMINI_MODEL = "gemini-3.5-flash-lite" if raw_model in DEPRECATED_MODELS else raw_model
        raw_live = (os.getenv("GEMINI_LIVE_MODEL") or "gemini-2.5-flash-native-audio-preview-12-2025").strip()
        cls.GEMINI_LIVE_MODEL = (
            "gemini-2.5-flash-native-audio-preview-12-2025" if raw_live in DEPRECATED_LIVE_MODELS else raw_live
        )

    @classmethod
    def is_api_key_configured(cls) -> bool:
        key = cls.GEMINI_API_KEY
        return bool(key) and key != "your_gemini_api_key_here"

    @classmethod
    def masked_api_key(cls) -> str:
        key = cls.GEMINI_API_KEY
        if not cls.is_api_key_configured():
            return "Not configured"
        if len(key) <= 8:
            return "****"
        return f"{key[:4]}...{key[-4:]}"
