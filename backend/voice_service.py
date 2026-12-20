"""Real-time Gemini Live WebSocket audio bridge and voice capability service."""

import asyncio
import base64
import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from google import genai
from google.genai import types

from config import DEFAULT_SYSTEM_INSTRUCTION, DEPRECATED_LIVE_MODELS, SUPPORTED_LIVE_MODELS, SettingsConfig
from database import add_message, create_conversation, get_conversation, get_settings

logger = logging.getLogger(__name__)

GEMINI_LIVE_VOICES = ["Puck", "Charon", "Kore", "Fenrir", "Aoede"]


def create_voice_session(
    live_model: Optional[str] = None,
    system_instruction: Optional[str] = None,
    voice_name: str = "Puck",
) -> Dict[str, Any]:
    """Return voice session capabilities and backend-mediated WebSocket bridge info."""
    SettingsConfig.reload_env()
    target_live_model = (live_model or SettingsConfig.GEMINI_LIVE_MODEL).strip()
    if target_live_model not in {m["id"] for m in SUPPORTED_LIVE_MODELS}:
        target_live_model = SettingsConfig.GEMINI_LIVE_MODEL

    base_capabilities = {
        "level1": {
            "name": "Browser Web Speech + Gemini Text/Streaming",
            "supported": True,
            "speechToText": "Browser SpeechRecognition API",
            "textToSpeech": "Browser SpeechSynthesis API",
        },
        "level2": {
            "name": "Gemini Live API (Backend WebSocket Audio Bridge)",
            "model": target_live_model,
            "availableLiveModels": [m["id"] for m in SUPPORTED_LIVE_MODELS],
            "availableVoices": GEMINI_LIVE_VOICES,
        },
    }

    if not SettingsConfig.is_api_key_configured():
        return {
            **base_capabilities,
            "activeLevel": "unavailable",
            "liveSupported": False,
            "reason": (
                "GEMINI_API_KEY is not configured in .env. Add a valid key to use "
                "Gemini Live real-time audio or voice responses."
            ),
        }

    return {
        **base_capabilities,
        "activeLevel": "level2_gemini_live_bridge",
        "liveSupported": True,
        "wsPath": "/ws/live",
        "model": target_live_model,
        "voiceName": voice_name if voice_name in GEMINI_LIVE_VOICES else "Puck",
        "systemInstructionSet": bool((system_instruction or "").strip()),
        "audioSpec": {
            "inputSampleRateHz": 16000,
            "outputSampleRateHz": 24000,
            "encoding": "pcm16_le",
        },
    }


def _safe_ws_send_json(ws: Any, payload: Dict[str, Any]) -> None:
    try:
        ws.send(json.dumps(payload))
    except Exception:
        pass


def run_live_websocket_bridge(
    ws: Any,
    model: Optional[str] = None,
    voice_name: str = "Puck",
    conversation_id: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> None:
    """Bridge browser WebSocket PCM16 audio frames to Gemini Live API bidirectionally."""
    SettingsConfig.reload_env()
    if not SettingsConfig.is_api_key_configured():
        _safe_ws_send_json(
            ws,
            {
                "type": "error",
                "code": "missing_api_key",
                "error": "GEMINI_API_KEY is not configured in .env.",
            },
        )
        return

    saved = get_settings(db_path=db_path)
    target_model = (model or saved.get("liveModel") or SettingsConfig.GEMINI_LIVE_MODEL).strip()
    if target_model in DEPRECATED_LIVE_MODELS:
        target_model = SettingsConfig.GEMINI_LIVE_MODEL
    chosen_voice = voice_name if voice_name in GEMINI_LIVE_VOICES else "Puck"
    sys_inst = (saved.get("systemInstruction") or "").strip() or DEFAULT_SYSTEM_INSTRUCTION
    voice_sys_inst = (
        f"{sys_inst}\n\n"
        "You are in a live, real-time two-way voice conversation. Keep responses natural, warm, "
        "clear, and conversational. Stop immediately if the user interrupts."
    )

    conv_id = (conversation_id or "").strip() or None
    if conv_id and not get_conversation(conv_id, db_path=db_path):
        conv_id = None

    async def _bridge_loop() -> None:
        nonlocal conv_id
        client = genai.Client(
            api_key=SettingsConfig.GEMINI_API_KEY,
            http_options=types.HttpOptions(api_version="v1beta"),
        )
        live_cfg = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=chosen_voice)
                )
            ),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            system_instruction=voice_sys_inst,
        )

        stop_event = asyncio.Event()
        user_transcript_parts: list[str] = []
        assistant_transcript_parts: list[str] = []

        async with client.aio.live.connect(model=target_model, config=live_cfg) as session:
            _safe_ws_send_json(
                ws,
                {
                    "type": "ready",
                    "mode": "gemini_live",
                    "model": target_model,
                    "voiceName": chosen_voice,
                    "conversationId": conv_id,
                    "inputSampleRateHz": 16000,
                    "outputSampleRateHz": 24000,
                },
            )

            async def browser_to_gemini() -> None:
                while not stop_event.is_set():
                    try:
                        incoming = await asyncio.to_thread(ws.receive, 0.25)
                    except Exception:
                        stop_event.set()
                        break

                    if incoming is None:
                        # Timeout from simple-websocket or closed socket
                        if getattr(ws, "connected", True) is False:
                            stop_event.set()
                            break
                        continue

                    if isinstance(incoming, (bytes, bytearray)):
                        if len(incoming) > 0:
                            await session.send_realtime_input(
                                audio=types.Blob(data=bytes(incoming), mime_type="audio/pcm;rate=16000")
                            )
                    elif isinstance(incoming, str):
                        try:
                            msg = json.loads(incoming)
                        except json.JSONDecodeError:
                            continue
                        mtype = msg.get("type")
                        if mtype == "audio" and msg.get("data"):
                            pcm = base64.b64decode(msg["data"])
                            await session.send_realtime_input(
                                audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
                            )
                        elif mtype == "text" and (msg.get("text") or "").strip():
                            txt = msg["text"].strip()
                            user_transcript_parts.append(txt)
                            await session.send_client_content(
                                turns=types.Content(role="user", parts=[types.Part.from_text(text=txt)]),
                                turn_complete=True,
                            )
                        elif mtype == "audio_stream_end":
                            await session.send_realtime_input(audio_stream_end=True)
                        elif mtype == "end":
                            stop_event.set()
                            break

            async def gemini_to_browser() -> None:
                nonlocal conv_id
                while not stop_event.is_set():
                    async for resp in session.receive():
                        if stop_event.is_set():
                            break
                        sc = getattr(resp, "server_content", None)
                        if not sc:
                            continue

                        if getattr(sc, "interrupted", False):
                            assistant_transcript_parts.clear()
                            _safe_ws_send_json(ws, {"type": "interrupted"})

                        in_tr = getattr(sc, "input_transcription", None)
                        if in_tr and getattr(in_tr, "text", None):
                            user_transcript_parts.append(in_tr.text)
                            _safe_ws_send_json(ws, {"type": "input_transcript", "text": in_tr.text})

                        out_tr = getattr(sc, "output_transcription", None)
                        if out_tr and getattr(out_tr, "text", None):
                            assistant_transcript_parts.append(out_tr.text)
                            _safe_ws_send_json(ws, {"type": "output_transcript", "text": out_tr.text})

                        model_turn = getattr(sc, "model_turn", None)
                        if model_turn and getattr(model_turn, "parts", None):
                            for part in model_turn.parts:
                                inline = getattr(part, "inline_data", None)
                                if inline and getattr(inline, "data", None):
                                    # Send raw 24kHz PCM16 binary audio frame directly
                                    try:
                                        ws.send(bytes(inline.data))
                                    except Exception:
                                        stop_event.set()
                                        break
                                txt_part = getattr(part, "text", None)
                                if txt_part and not out_tr and not getattr(part, "thought", False):
                                    assistant_transcript_parts.append(txt_part)
                                    _safe_ws_send_json(ws, {"type": "output_transcript", "text": txt_part})

                        if getattr(sc, "turn_complete", False):
                            u_text = "".join(user_transcript_parts).strip()
                            a_text = "".join(assistant_transcript_parts).strip()
                            user_transcript_parts.clear()
                            assistant_transcript_parts.clear()

                            if u_text or a_text:
                                if not conv_id:
                                    conv = create_conversation("Voice Conversation", db_path=db_path)
                                    conv_id = conv["id"]
                                if u_text:
                                    add_message(conv_id, "user", u_text, db_path=db_path)
                                if a_text:
                                    add_message(conv_id, "assistant", a_text, db_path=db_path)

                            _safe_ws_send_json(
                                ws,
                                {
                                    "type": "turn_complete",
                                    "conversationId": conv_id,
                                    "userText": u_text,
                                    "assistantText": a_text,
                                },
                            )

                    if not stop_event.is_set():
                        await asyncio.sleep(0.05)

            t1 = asyncio.create_task(browser_to_gemini())
            t2 = asyncio.create_task(gemini_to_browser())
            done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
            stop_event.set()
            for task in pending:
                task.cancel()
            for task in done:
                exc = task.exception()
                if exc:
                    raise exc

    try:
        asyncio.run(_bridge_loop())
    except Exception as exc:
        logger.warning("Gemini Live WebSocket session ended: %s", type(exc).__name__)
        _safe_ws_send_json(
            ws,
            {
                "type": "error",
                "code": "gemini_live_error",
                "error": f"Gemini Live session error ({type(exc).__name__}): {str(exc)[:180]}",
            },
        )
