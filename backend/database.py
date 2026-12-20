"""SQLite persistence layer for conversations, messages, and application settings."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Dict, Iterator, List, Optional
import uuid

from config import DEFAULT_SYSTEM_INSTRUCTION, DEPRECATED_LIVE_MODELS, DEPRECATED_MODELS, SettingsConfig


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_connection(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection with foreign keys enabled and guaranteed cleanup."""
    target = Path(db_path or SettingsConfig.DATABASE_PATH)
    os.makedirs(target.parent, exist_ok=True)
    with closing(sqlite3.connect(str(target))) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn


def init_db(db_path: Optional[Path] = None) -> None:
    """Create conversations, messages, and settings tables if they do not exist."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
                content TEXT NOT NULL,
                attachments_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_messages_conversation_created
                ON messages(conversation_id, created_at);

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(messages)").fetchall()}
        if "attachments_json" not in cols:
            conn.execute("ALTER TABLE messages ADD COLUMN attachments_json TEXT")
        conn.commit()


def generate_conversation_title(first_message: str) -> str:
    """Derive a concise, readable conversation title from the first user prompt."""
    cleaned = " ".join((first_message or "").strip().split())
    if not cleaned:
        return "New Chat"
    if len(cleaned) <= 48:
        return cleaned
    truncated = cleaned[:48].rsplit(" ", 1)[0].strip()
    return f"{truncated or cleaned[:48]}..."


def create_conversation(
    title: str = "New Chat", db_path: Optional[Path] = None
) -> Dict[str, Any]:
    """Create a new conversation row and return it."""
    init_db(db_path)
    conv_id = str(uuid.uuid4())
    now = _utc_now()
    clean_title = (title or "New Chat").strip()[:120] or "New Chat"
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (conv_id, clean_title, now, now),
        )
        conn.commit()
    return {
        "id": conv_id,
        "title": clean_title,
        "created_at": now,
        "updated_at": now,
        "message_count": 0,
    }


def list_conversations(
    search_query: str = "", db_path: Optional[Path] = None
) -> List[Dict[str, Any]]:
    """List conversations ordered by most recently updated, with optional keyword filter."""
    init_db(db_path)
    query = (search_query or "").strip()
    with get_connection(db_path) as conn:
        if query:
            pattern = f"%{query}%"
            rows = conn.execute(
                """
                SELECT DISTINCT c.id, c.title, c.created_at, c.updated_at,
                       (SELECT COUNT(*) FROM messages m2 WHERE m2.conversation_id = c.id) AS message_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                WHERE c.title LIKE ? OR m.content LIKE ?
                ORDER BY c.updated_at DESC
                """,
                (pattern, pattern),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT c.id, c.title, c.created_at, c.updated_at,
                       (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
                FROM conversations c
                ORDER BY c.updated_at DESC
                """
            ).fetchall()
    return [dict(r) for r in rows]


def get_conversation(
    conversation_id: str, db_path: Optional[Path] = None
) -> Optional[Dict[str, Any]]:
    """Fetch a conversation and all of its ordered messages."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        conv = conn.execute(
            "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if not conv:
            return None
        msgs = conn.execute(
            """
            SELECT id, conversation_id, role, content, attachments_json, created_at
            FROM messages
            WHERE conversation_id = ?
            ORDER BY created_at ASC, rowid ASC
            """,
            (conversation_id,),
        ).fetchall()
    result = dict(conv)
    parsed_msgs: List[Dict[str, Any]] = []
    for m in msgs:
        item = dict(m)
        raw_att = item.pop("attachments_json", None)
        try:
            item["attachments"] = json.loads(raw_att) if raw_att else []
        except json.JSONDecodeError:
            item["attachments"] = []
        parsed_msgs.append(item)
    result["messages"] = parsed_msgs
    return result


def rename_conversation(
    conversation_id: str, title: str, db_path: Optional[Path] = None
) -> Optional[Dict[str, Any]]:
    """Rename an existing conversation."""
    init_db(db_path)
    clean_title = (title or "").strip()[:120]
    if not clean_title:
        return None
    now = _utc_now()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
            (clean_title, now, conversation_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
    return dict(row) if row else None


def delete_conversation(conversation_id: str, db_path: Optional[Path] = None) -> bool:
    """Delete a conversation and cascade-delete all of its messages."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        conn.commit()
        return cur.rowcount > 0


def add_message(
    conversation_id: str,
    role: str,
    content: str,
    attachments: Optional[List[Dict[str, Any]]] = None,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Persist a chat message and update its parent conversation timestamp/title."""
    init_db(db_path)
    if role not in ("user", "assistant", "system"):
        raise ValueError(f"Invalid message role: {role}")
    msg_id = str(uuid.uuid4())
    now = _utc_now()
    safe_attachments = attachments or []
    att_json = json.dumps(safe_attachments) if safe_attachments else None
    with get_connection(db_path) as conn:
        conv = conn.execute(
            "SELECT id, title FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if not conv:
            raise ValueError(f"Conversation not found: {conversation_id}")

        conn.execute(
            """
            INSERT INTO messages (id, conversation_id, role, content, attachments_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (msg_id, conversation_id, role, content, att_json, now),
        )

        new_title = conv["title"]
        if role == "user" and conv["title"] == "New Chat":
            title_seed = content.strip()
            if not title_seed and safe_attachments:
                title_seed = f"About {safe_attachments[0].get('name', 'Uploaded File')}"
            new_title = generate_conversation_title(title_seed)

        conn.execute(
            "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
            (new_title, now, conversation_id),
        )
        conn.commit()

    return {
        "id": msg_id,
        "conversation_id": conversation_id,
        "role": role,
        "content": content,
        "attachments": safe_attachments,
        "created_at": now,
        "conversation_title": new_title,
    }


def get_conversation_documents(
    conversation_id: str, db_path: Optional[Path] = None
) -> List[Dict[str, Any]]:
    """Collect document attachments stored across a conversation for follow-up grounding."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT attachments_json
            FROM messages
            WHERE conversation_id = ? AND attachments_json IS NOT NULL
            ORDER BY created_at ASC, rowid ASC
            """,
            (conversation_id,),
        ).fetchall()
    docs_by_name: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        try:
            items = json.loads(row["attachments_json"])
        except (TypeError, json.JSONDecodeError):
            continue
        for item in items:
            if item.get("kind") == "document" and item.get("extractedText"):
                docs_by_name[item.get("name", str(len(docs_by_name)))] = item
    return list(docs_by_name.values())


def get_recent_messages(
    conversation_id: str, limit: int = 20, db_path: Optional[Path] = None
) -> List[Dict[str, Any]]:
    """Return the most recent N messages for multi-turn conversation context."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, conversation_id, role, content, created_at
            FROM messages
            WHERE conversation_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
            """,
            (conversation_id, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def default_user_settings() -> Dict[str, Any]:
    """Return default configurable user preferences."""
    return {
        "model": SettingsConfig.GEMINI_MODEL,
        "liveModel": SettingsConfig.GEMINI_LIVE_MODEL,
        "systemInstruction": DEFAULT_SYSTEM_INSTRUCTION,
        "voiceEnabled": True,
        "autoPlayResponses": False,
        "voiceName": "",
        "speechRate": 1.0,
        "speechPitch": 1.0,
        "speechVolume": 1.0,
        "voiceLanguage": "en-US",
        "theme": "dark",
        "sidebarCollapsed": False,
    }


def get_settings(db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load persisted settings merged over defaults (never includes secrets)."""
    init_db(db_path)
    settings = default_user_settings()
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    for row in rows:
        key = row["key"]
        if key in settings:
            try:
                settings[key] = json.loads(row["value"])
            except json.JSONDecodeError:
                settings[key] = row["value"]
    if settings.get("model") in DEPRECATED_MODELS:
        settings["model"] = SettingsConfig.GEMINI_MODEL
    if settings.get("liveModel") in DEPRECATED_LIVE_MODELS:
        settings["liveModel"] = SettingsConfig.GEMINI_LIVE_MODEL
    return settings


def update_settings(patch: Dict[str, Any], db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Validate and persist allowed user settings into SQLite."""
    init_db(db_path)
    allowed_keys = set(default_user_settings().keys())
    now = _utc_now()
    with get_connection(db_path) as conn:
        for key, value in (patch or {}).items():
            if key not in allowed_keys:
                continue
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, json.dumps(value), now),
            )
        conn.commit()
    return get_settings(db_path)
