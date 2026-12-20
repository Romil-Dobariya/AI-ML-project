"""Unit tests for SQLite database persistence (conversations, messages, settings)."""

from pathlib import Path
import sys
import tempfile
import unittest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import (
    add_message,
    create_conversation,
    delete_conversation,
    get_conversation,
    get_recent_messages,
    get_settings,
    init_db,
    list_conversations,
    rename_conversation,
    update_settings,
)


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_assistant.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_conversation_lifecycle_and_auto_title(self) -> None:
        conv = create_conversation(db_path=self.db_path)
        self.assertEqual(conv["title"], "New Chat")

        msg1 = add_message(conv["id"], "user", "Explain Python decorators with examples", db_path=self.db_path)
        self.assertEqual(msg1["conversation_title"], "Explain Python decorators with examples")

        add_message(conv["id"], "assistant", "Decorators wrap functions cleanly.", db_path=self.db_path)
        loaded = get_conversation(conv["id"], db_path=self.db_path)
        self.assertIsNotNone(loaded)
        assert loaded is not None
        self.assertEqual(len(loaded["messages"]), 2)
        self.assertEqual(loaded["messages"][0]["role"], "user")
        self.assertEqual(loaded["messages"][1]["role"], "assistant")

    def test_search_rename_and_cascade_delete(self) -> None:
        c1 = create_conversation("Python Async Guide", db_path=self.db_path)
        c2 = create_conversation("SQL Indexing Notes", db_path=self.db_path)
        add_message(c1["id"], "user", "How does asyncio event loop work?", db_path=self.db_path)
        add_message(c2["id"], "user", "Explain B-Tree indexes.", db_path=self.db_path)

        hits = list_conversations(search_query="asyncio", db_path=self.db_path)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], c1["id"])

        renamed = rename_conversation(c1["id"], "AsyncIO Deep Dive", db_path=self.db_path)
        self.assertIsNotNone(renamed)
        assert renamed is not None
        self.assertEqual(renamed["title"], "AsyncIO Deep Dive")

        self.assertTrue(delete_conversation(c1["id"], db_path=self.db_path))
        self.assertIsNone(get_conversation(c1["id"], db_path=self.db_path))
        self.assertEqual(get_recent_messages(c1["id"], db_path=self.db_path), [])

    def test_settings_persistence_ignores_unknown_keys(self) -> None:
        updated = update_settings(
            {"model": "gemini-3.5-flash", "theme": "light", "GEMINI_API_KEY": "should-not-store"},
            db_path=self.db_path,
        )
        self.assertEqual(updated["model"], "gemini-3.5-flash")
        self.assertEqual(updated["theme"], "light")
        self.assertNotIn("GEMINI_API_KEY", updated)
        reloaded = get_settings(db_path=self.db_path)
        self.assertEqual(reloaded["model"], "gemini-3.5-flash")


if __name__ == "__main__":
    unittest.main()
