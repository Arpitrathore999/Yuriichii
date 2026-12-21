"""Text → Telegram-ready voice note (Gemini TTS + ffmpeg → OGG/Opus, WAV fallback)."""
import asyncio
import io
import re
import shutil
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


def _ffmpeg_candidates() -> list[str]:
    """System ffmpeg first, then the one bundled with the imageio-ffmpeg pip package."""
    found = []
    sys_ff = shutil.which("ffmpeg")
    if sys_ff:
        found.append(sys_ff)
    try:
        import imageio_ffmpeg
        bundled = imageio_ffmpeg.get_ffmpeg_exe()
        if bundled and bundled not in found:
            found.append(bundled)
    except Exception:
        pass
    return found


async def _pcm_to_ogg(pcm: bytes, rate: int) -> bytes | None:
    candidates = _ffmpeg_candidates()
    if not candidates:
        print("[VOICE] ffmpeg not found (pip install imageio-ffmpeg or apt install ffmpeg)", flush=True)
        return None
    for exe in candidates:
        try:
            proc = await asyncio.create_subprocess_exec(
                exe, "-loglevel", "error",
                "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
                # cut leading silence so the voice note starts right away
                "-af", "silenceremove=start_periods=1:start_threshold=-50dB",
                "-c:a", "libopus", "-b:a", "32k", "-application", "voip",
                "-f", "ogg", "pipe:1",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except (FileNotFoundError, PermissionError):
            continue
        out, err = await proc.communicate(pcm)
        if proc.returncode == 0 and out:
            return out
        print(f"[VOICE ffmpeg {exe}] {err.decode(errors='ignore')[:200]}", flush=True)
    return None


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
