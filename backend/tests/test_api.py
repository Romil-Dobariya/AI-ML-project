"""REST API integration tests for Gemini AI Assistant Flask backend."""

import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from config import SettingsConfig
from gemini_client import GeminiServiceError


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "api_test.db"
        self.app = create_app(db_path=self.db_path)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_health_models_and_settings_never_expose_secret(self) -> None:
        res_health = self.client.get("/api/health")
        self.assertEqual(res_health.status_code, 200)
        self.assertEqual(res_health.get_json()["status"], "ok")

        res_models = self.client.get("/api/models")
        self.assertEqual(res_models.status_code, 200)
        data = res_models.get_json()
        self.assertTrue(any(m["id"] == "gemini-3.5-flash-lite" for m in data["textModels"]))

        res_settings = self.client.get("/api/settings")
        self.assertEqual(res_settings.status_code, 200)
        body_text = res_settings.get_data(as_text=True)
        if SettingsConfig.is_api_key_configured():
            self.assertNotIn(SettingsConfig.GEMINI_API_KEY, body_text)

    def test_missing_key_returns_honest_503_never_fake_ai(self) -> None:
        with patch.object(SettingsConfig, "GEMINI_API_KEY", ""), patch.object(
            SettingsConfig, "reload_env", return_value=None
        ):
            res = self.client.post("/api/chat", json={"message": "What is Python?"})
            self.assertEqual(res.status_code, 503)
            self.assertEqual(res.get_json()["code"], "missing_api_key")

    def test_chat_and_stream_and_conversation_crud(self) -> None:
        with patch(
            "app.generate_reply",
            return_value={"text": "Here is a Python example:\n```python\nprint('hi')\n```", "model": "gemini-3.5-flash-lite", "usage": {}},
        ):
            res_chat = self.client.post("/api/chat", json={"message": "Write a Python hello world"})
            self.assertEqual(res_chat.status_code, 200)
            payload = res_chat.get_json()
            conv_id = payload["conversation"]["id"]
            self.assertEqual(payload["promptAnalysis"]["intent"], "code_generation")
            self.assertEqual(len(payload["conversation"]["messages"]), 2)

        with patch("app.stream_reply", return_value=iter(["Streamed ", "Gemini ", "answer."])):
            res_stream = self.client.post(
                "/api/chat/stream",
                json={"conversationId": conv_id, "message": "Continue"},
            )
            self.assertEqual(res_stream.status_code, 200)
            stream_body = res_stream.get_data(as_text=True)
            self.assertIn("event: chunk", stream_body)
            self.assertIn("event: done", stream_body)

        res_conv = self.client.get(f"/api/conversations/{conv_id}")
        self.assertEqual(res_conv.status_code, 200)
        self.assertEqual(len(res_conv.get_json()["conversation"]["messages"]), 4)

        res_rename = self.client.patch(f"/api/conversations/{conv_id}", json={"title": "Python Hello"})
        self.assertEqual(res_rename.status_code, 200)
        self.assertEqual(res_rename.get_json()["conversation"]["title"], "Python Hello")

        res_del = self.client.delete(f"/api/conversations/{conv_id}")
        self.assertEqual(res_del.status_code, 200)
        self.assertTrue(res_del.get_json()["deleted"])

    def test_chat_validation_and_rate_limit_mapping(self) -> None:
        res_empty = self.client.post("/api/chat", json={"message": "   "})
        self.assertEqual(res_empty.status_code, 400)

        with patch("app.generate_reply", side_effect=GeminiServiceError("Rate limited", 429, "rate_limited")):
            res_429 = self.client.post("/api/chat", json={"message": "Explain HTTP"})
            self.assertEqual(res_429.status_code, 429)
            self.assertEqual(res_429.get_json()["code"], "rate_limited")

    def test_voice_session_reports_honest_status_without_key(self) -> None:
        with patch.object(SettingsConfig, "GEMINI_API_KEY", ""), patch.object(
            SettingsConfig, "reload_env", return_value=None
        ):
            res = self.client.post("/api/voice/session", json={})
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertFalse(data["liveSupported"])
            self.assertEqual(data["activeLevel"], "unavailable")

    def test_multimodal_upload_and_document_followup_grounding(self) -> None:
        img_buf = io.BytesIO()
        Image.new("RGB", (64, 64), color=(255, 0, 0)).save(img_buf, format="PNG")
        img_buf.seek(0)

        res_up = self.client.post(
            "/api/upload",
            data={
                "files": [
                    (io.BytesIO(b"API_TIMEOUT=45\nMAX_RETRIES=3\n"), "notes.txt"),
                    (img_buf, "red.png"),
                ]
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(res_up.status_code, 200)
        atts = res_up.get_json()["attachments"]
        self.assertEqual(len(atts), 2)
        self.assertEqual(atts[0]["kind"], "document")
        self.assertEqual(atts[1]["kind"], "image")

        captured_contents = {}

        def fake_reply(contents, model=None, system_instruction=None):
            captured_contents["last"] = contents
            return {"text": "Found API_TIMEOUT=45 and red image.", "model": model, "usage": {}}

        with patch("app.generate_reply", side_effect=fake_reply):
            res1 = self.client.post(
                "/api/chat",
                json={"message": "What is API_TIMEOUT?", "attachments": atts},
            )
            self.assertEqual(res1.status_code, 200)
            conv_id = res1.get_json()["conversation"]["id"]
            # Confirm image inline_data was forwarded directly to Gemini Vision
            user_parts = captured_contents["last"][-1]["parts"]
            self.assertTrue(any("inline_data" in p for p in user_parts))

            # Follow-up question without re-uploading still retains document context
            res2 = self.client.post(
                "/api/chat",
                json={"conversationId": conv_id, "message": "What is MAX_RETRIES?"},
            )
            self.assertEqual(res2.status_code, 200)
            followup_text = captured_contents["last"][-1]["parts"][0]["text"]
            self.assertIn("MAX_RETRIES=3", followup_text)

    def test_audio_upload_and_song_playback_attachment(self) -> None:
        fake_mp3 = b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\x00" * 64
        res_up = self.client.post(
            "/api/upload",
            data={"files": [(io.BytesIO(fake_mp3), "demo_track.mp3")]},
            content_type="multipart/form-data",
        )
        self.assertEqual(res_up.status_code, 200)
        atts = res_up.get_json()["attachments"]
        self.assertEqual(len(atts), 1)
        self.assertEqual(atts[0]["kind"], "audio")
        self.assertTrue(atts[0]["previewUrl"].startswith("data:audio/"))

        mock_song = {
            "found": True,
            "query": "Believer",
            "title": "Believer",
            "artist": "Imagine Dragons",
            "album": "Evolve",
            "previewUrl": "https://example.com/believer.m4a",
            "artworkUrl": "https://example.com/art.jpg",
            "youtubeUrl": "https://www.youtube.com/results?search_query=Believer",
        }
        with patch("app.search_playable_song", return_value=mock_song), patch(
            "app.generate_reply",
            return_value={"text": "Playing Believer below.", "model": "gemini-3.5-flash-lite", "usage": {}},
        ):
            res_chat = self.client.post("/api/chat", json={"message": "play song Believer"})
            self.assertEqual(res_chat.status_code, 200)
            payload = res_chat.get_json()
            self.assertEqual(len(payload["media"]), 1)
            self.assertEqual(payload["media"][0]["kind"], "song")
            self.assertEqual(payload["media"][0]["title"], "Believer")
            self.assertEqual(payload["assistantMessage"]["attachments"][0]["previewUrl"], "https://example.com/believer.m4a")

            res_song = self.client.get("/api/song?q=Believer")
            self.assertEqual(res_song.status_code, 200)
            self.assertEqual(res_song.get_json()["song"]["artist"], "Imagine Dragons")

    def test_live_data_context_injection(self) -> None:
        captured = {}

        def fake_reply(contents, model=None, system_instruction=None):
            captured["text"] = contents[-1]["parts"][0]["text"]
            return {"text": "UTC time checked.", "model": model, "usage": {}}

        fake_news = [{"title": "Global Tech Update", "url": "https://news.example.com/tech", "published": "Today"}]
        with patch("live_data_service.fetch_google_news_rss", return_value=fake_news), patch(
            "live_data_service.fetch_duckduckgo_instant", return_value=""
        ), patch("app.generate_reply", side_effect=fake_reply):
            res = self.client.post(
                "/api/chat",
                json={"message": "What is the exact UTC time and top breaking news right now?"},
            )
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertTrue(len(data["liveSources"]) >= 1)
            self.assertIn("Exact Current UTC Date & Time:", captured["text"])
            self.assertIn("Global Tech Update", captured["text"])

    def test_document_isolated_per_conversation(self) -> None:
        conv_a = self.client.post("/api/conversations", json={"title": "Conv A"}).get_json()["conversation"]["id"]
        conv_b = self.client.post("/api/conversations", json={"title": "Conv B"}).get_json()["conversation"]["id"]

        res_up = self.client.post(
            "/api/upload",
            data={
                "conversationId": conv_a,
                "files": [(io.BytesIO(b"SECRET_ALPHA=999\n"), "alpha.txt")],
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(res_up.status_code, 200)
        atts_a = res_up.get_json()["attachments"]
        self.assertEqual(atts_a[0]["conversationId"], conv_a)

        captured = {}

        def fake_reply(contents, model=None, system_instruction=None):
            captured["last"] = contents[-1]["parts"][0]["text"]
            return {"text": "Checked.", "model": model, "usage": {}}

        with patch("app.generate_reply", side_effect=fake_reply):
            # Conv A can use its uploaded document
            ok_res = self.client.post(
                "/api/chat",
                json={"conversationId": conv_a, "message": "Read alpha", "attachments": atts_a},
            )
            self.assertEqual(ok_res.status_code, 200)
            self.assertIn("SECRET_ALPHA=999", captured["last"])

            # Conv B must reject Conv A's staged attachment
            cross_res = self.client.post(
                "/api/chat",
                json={"conversationId": conv_b, "message": "Read alpha", "attachments": atts_a},
            )
            self.assertEqual(cross_res.status_code, 400)
            self.assertIn("belongs to a different conversation", cross_res.get_json()["error"])

            # Normal query in Conv B must NOT inherit Conv A's document context
            clean_res = self.client.post(
                "/api/chat",
                json={"conversationId": conv_b, "message": "Hello"},
            )
            self.assertEqual(clean_res.status_code, 200)
            self.assertNotIn("SECRET_ALPHA=999", captured["last"])

            # Asking to play a song in Conv A after finishing with the file must not force the doc or reject
            mock_song = {
                "found": True,
                "query": "Believer Imagine Dragons",
                "title": "Believer",
                "artist": "Imagine Dragons",
                "previewUrl": "https://example.com/believer.m4a",
                "artworkUrl": "",
                "youtubeUrl": "https://www.youtube.com/results?search_query=Believer",
            }
            with patch("app.search_playable_song", return_value=mock_song):
                song_res = self.client.post(
                    "/api/chat",
                    json={"conversationId": conv_a, "message": "play a song"},
                )
                self.assertEqual(song_res.status_code, 200)
                self.assertNotIn("SECRET_ALPHA=999", captured["last"])
                self.assertEqual(song_res.get_json()["media"][0]["kind"], "song")

            # Unrelated question without doc cues does NOT inject prior doc
            unrelated_res = self.client.post(
                "/api/chat",
                json={"conversationId": conv_a, "message": "Explain photosynthesis simply"},
            )
            self.assertEqual(unrelated_res.status_code, 200)
            self.assertNotIn("SECRET_ALPHA=999", captured["last"])

            # Explicit useDocumentContext=False stops document even when asking about file
            stopped_res = self.client.post(
                "/api/chat",
                json={"conversationId": conv_a, "message": "Summarize the uploaded file", "useDocumentContext": False},
            )
            self.assertEqual(stopped_res.status_code, 200)
            self.assertNotIn("SECRET_ALPHA=999", captured["last"])


if __name__ == "__main__":
    unittest.main()
