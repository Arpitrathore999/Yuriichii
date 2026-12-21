"""Text → Telegram-ready voice note (Gemini TTS + ffmpeg → OGG/Opus, WAV fallback)."""
import asyncio
import io
import re
import wave

from . import gemini

_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0000FE0F\U0000200D\U00002B00-\U00002BFF]+",
    flags=re.UNICODE,
)
MAX_TTS_CHARS = 700


def clean_for_tts(text: str) -> str:
    text = _EMOJI.sub(" ", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[*_`~#>]+", "", text)
    text = " ".join(text.split())
    if len(text) > MAX_TTS_CHARS:
        cut = text[:MAX_TTS_CHARS]
        end = max(cut.rfind("."), cut.rfind("?"), cut.rfind("!"))
        text = cut[: end + 1] if end > 200 else cut
    return text


async def _pcm_to_ogg(pcm: bytes, rate: int) -> bytes | None:
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-loglevel", "error",
            "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
            "-c:a", "libopus", "-b:a", "32k", "-f", "ogg", "pipe:1",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        return None
    out, err = await proc.communicate(pcm)
    if proc.returncode != 0 or not out:
        print(f"[VOICE ffmpeg] {err.decode(errors='ignore')[:200]}", flush=True)
        return None
    return out


def _pcm_to_wav(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


async def text_to_voice(text: str) -> tuple[io.BytesIO, str]:
    """Return (file, kind). kind is 'voice' (ogg/opus) or 'audio' (wav fallback when ffmpeg is missing)."""
    clean = clean_for_tts(text)
    if not clean:
        raise ValueError("nothing to speak")
    pcm, rate = await gemini.tts(clean)
    ogg = await _pcm_to_ogg(pcm, rate)
    if ogg:
        bio = io.BytesIO(ogg)
        bio.name = "elara.ogg"
        return bio, "voice"
    bio = io.BytesIO(_pcm_to_wav(pcm, rate))
    bio.name = "elara.wav"
    return bio, "audio"
