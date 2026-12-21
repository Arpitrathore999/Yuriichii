"""Thin async Gemini REST client (aiohttp): vision, audio transcription, text-to-speech."""
import base64
import re

import aiohttp

import config

_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
_session: aiohttp.ClientSession | None = None


class GeminiError(Exception):
    pass


def available() -> bool:
    return bool(config.GEMINI_API_KEY)


async def _post(model: str, body: dict) -> dict:
    global _session
    if not config.GEMINI_API_KEY:
        raise GeminiError("GEMINI_API_KEY is not configured")
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=90))
    async with _session.post(
        f"{_BASE}/{model}:generateContent",
        json=body,
        headers={"x-goog-api-key": config.GEMINI_API_KEY},
    ) as r:
        data = await r.json(content_type=None)
        if r.status != 200:
            msg = data.get("error", {}).get("message") if isinstance(data, dict) else str(data)
            raise GeminiError(f"HTTP {r.status}: {msg}")
        return data


def _parts(data: dict) -> list:
    try:
        return data["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        reason = (data.get("promptFeedback") or {}).get("blockReason") if isinstance(data, dict) else None
        raise GeminiError(f"empty response (blockReason={reason})")


def _text(data: dict) -> str:
    out = "".join(p.get("text", "") for p in _parts(data) if not p.get("thought")).strip()
    if not out:
        raise GeminiError("empty text response")
    return out


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


async def generate_with_image(system: str, history: list[dict], prompt: str,
                              image: bytes, mime: str = "image/jpeg") -> str:
    contents = [
        {"role": "model" if h["role"] == "assistant" else "user", "parts": [{"text": h["content"]}]}
        for h in history
    ]
    contents.append({
        "role": "user",
        "parts": [{"inlineData": {"mimeType": mime, "data": _b64(image)}}, {"text": prompt}],
    })
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": contents,
        "generationConfig": {"maxOutputTokens": 4096, "temperature": 0.8},
    }
    return _text(await _post(config.GEMINI_MODEL, body))


async def transcribe(audio: bytes, mime: str = "audio/ogg") -> str:
    body = {
        "contents": [{
            "role": "user",
            "parts": [
                {"inlineData": {"mimeType": mime, "data": _b64(audio)}},
                {"text": (
                    "Transcribe this audio exactly as spoken. Write Hindi/Urdu words in Roman letters "
                    "(Hinglish), keep English as is. Output ONLY the transcript. "
                    "If there is no intelligible speech output exactly: NO_SPEECH"
                )},
            ],
        }],
        "generationConfig": {"maxOutputTokens": 4096, "temperature": 0},
    }
    return _text(await _post(config.GEMINI_MODEL, body))


async def tts(text: str) -> tuple[bytes, int]:
    """Return (raw 16-bit mono PCM, sample_rate)."""
    body = {
        "contents": [{"parts": [{"text": f"Say in a warm, playful, natural tone: {text}"}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": config.GEMINI_VOICE}}},
        },
    }
    data = await _post(config.GEMINI_TTS_MODEL, body)
    for p in _parts(data):
        blob = p.get("inlineData") or p.get("inline_data")
        if blob and blob.get("data"):
            mime = blob.get("mimeType") or blob.get("mime_type") or ""
            m = re.search(r"rate=(\d+)", mime)
            return base64.b64decode(blob["data"]), int(m.group(1)) if m else 24000
    raise GeminiError("no audio in TTS response")
