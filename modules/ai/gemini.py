"""Thin async Gemini REST client (aiohttp): chat, vision, audio transcription, text-to-speech, image generation."""
import asyncio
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


async def _post_once(model: str, body: dict) -> dict:
    global _session
    if not config.GEMINI_API_KEY:
        raise GeminiError("GEMINI_API_KEY is not configured")
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120))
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


_RETRY_CODES = ("HTTP 429", "HTTP 500", "HTTP 502", "HTTP 503", "HTTP 504")


async def _post(model: str, body: dict) -> dict:
    """POST with retries on busy/overloaded errors; the main chat model also falls back to another model."""
    models = [model]
    fb = getattr(config, "GEMINI_FALLBACK_MODEL", "")
    if model == config.GEMINI_MODEL and fb and fb != model:
        models.append(fb)
    last: Exception | None = None
    for m in models:
        for attempt in range(3):
            try:
                return await _post_once(m, body)
            except GeminiError as e:
                last = e
                if not str(e).startswith(_RETRY_CODES):
                    raise                      # 400/403/404 etc. will not fix themselves
                print(f"[GEMINI {m}] {e} (attempt {attempt + 1}/3)", flush=True)
                await asyncio.sleep(1.5 * (attempt + 1))
    raise last  # type: ignore[misc]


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


def _history_contents(history: list[dict]) -> list[dict]:
    """Mongo history -> Gemini contents (must start with a user turn)."""
    contents = [
        {"role": "model" if h["role"] == "assistant" else "user", "parts": [{"text": h["content"]}]}
        for h in history
    ]
    while contents and contents[0]["role"] == "model":
        contents.pop(0)
    return contents


async def generate_text(system: str, history: list[dict], prompt: str, max_tokens: int = 2048) -> str:
    contents = _history_contents(history)
    contents.append({"role": "user", "parts": [{"text": prompt}]})
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": contents,
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.8},
    }
    return _text(await _post(config.GEMINI_MODEL, body))


async def generate_with_image(system: str, history: list[dict], prompt: str,
                              image: bytes, mime: str = "image/jpeg") -> str:
    contents = _history_contents(history)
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


def _audio_mime(mime: str | None) -> str:
    m = (mime or "").lower().split(";")[0].strip()
    if m in ("", "application/ogg", "audio/opus", "audio/x-opus+ogg", "audio/x-ogg"):
        return "audio/ogg"
    if m in ("audio/mp3", "audio/x-mpeg", "audio/mpeg3"):
        return "audio/mpeg"
    if m in ("audio/x-wav", "audio/wave"):
        return "audio/wav"
    return m


async def transcribe(audio: bytes, mime: str = "audio/ogg") -> str:
    body = {
        "contents": [{
            "role": "user",
            "parts": [
                {"inlineData": {"mimeType": _audio_mime(mime), "data": _b64(audio)}},
                {"text": (
                    "Transcribe this audio exactly as spoken. Write Hindi/Urdu words in Roman letters "
                    "(Hinglish), keep English as is. Output ONLY the transcript. "
                    "If there is no intelligible speech output exactly: NO_SPEECH"
                )},
            ],
        }],
        "generationConfig": {"maxOutputTokens": 4096, "temperature": 0},
    }
    last: Exception | None = None
    for attempt in range(2):
        try:
            return _text(await _post(config.GEMINI_MODEL, body))
        except GeminiError as e:
            if "empty text response" in str(e):
                return "NO_SPEECH"
            last = e
        except Exception as e:   # network hiccup etc.
            last = e
        if attempt == 0:
            await asyncio.sleep(1.0)
    raise last  # type: ignore[misc]


async def tts(text: str) -> tuple[bytes, int]:
    """Return (raw 16-bit mono PCM, sample_rate)."""
    body = {
        "contents": [{"parts": [{"text": text}]}],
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


async def generate_image(prompt: str) -> bytes:
    """Text -> image bytes using Gemini native image generation (tries the main model, then the fallback)."""
    models = [config.GEMINI_IMAGE_MODEL]
    fb = getattr(config, "GEMINI_IMAGE_FALLBACK_MODEL", "")
    if fb and fb not in models:
        models.append(fb)
    errors = []
    for model in models:
        body = {
            "contents": [{"role": "user", "parts": [{"text": f"Generate an image: {prompt}"}]}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
        }
        try:
            data = await _post(model, body)
            for part in _parts(data):
                blob = part.get("inlineData") or part.get("inline_data")
                if blob and blob.get("data") and (blob.get("mimeType") or blob.get("mime_type") or "").startswith("image/"):
                    return base64.b64decode(blob["data"])
            note = "".join(p.get("text", "") for p in _parts(data))[:150]
            raise GeminiError(f"no image in response ({note})")
        except Exception as e:
            errors.append(f"{model}: {e}")
            print(f"[GEMINI image {model}] {type(e).__name__}: {e}", flush=True)
    raise GeminiError("; ".join(errors))
