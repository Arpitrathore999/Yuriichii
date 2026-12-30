import asyncio
import io
import os
import re
import tempfile
import unicodedata
from collections import defaultdict

import edge_tts
import imageio_ffmpeg
from groq import AsyncGroq

import config
from database.ai_history import get_history, save_exchange
from modules.ai.prompts import SYSTEM_PROMPT

_client = AsyncGroq(api_key=config.GROQ_API_KEY) if config.GROQ_API_KEY else None

STT_MODEL = getattr(config, "GROQ_STT_MODEL", "whisper-large-v3-turbo")
HINDI_VOICE = getattr(config, "TTS_HINDI_VOICE", "hi-IN-SwaraNeural")
ENGLISH_VOICE = getattr(config, "TTS_ENGLISH_VOICE", "en-IN-NeerjaNeural")

# One lock per chat, so two quick messages don't miss each other's context
_LOCKS = defaultdict(asyncio.Lock)


async def _complete(messages, max_tokens=300, temperature=0.7) -> str:
    model = config.GROQ_MODEL
    extra = {}
    # Reasoning models spend tokens on thinking; without this the reply can come back empty
    if "gpt-oss" in model:
        extra = {"reasoning_effort": "low", "include_reasoning": False}
        max_tokens += 700
    elif "qwen" in model:
        extra = {"reasoning_effort": "none"}
    result = await _client.chat.completions.create(
        model=model,
        messages=messages,
        max_completion_tokens=max_tokens,
        temperature=temperature,
        extra_body=extra or None,
    )
    return (result.choices[0].message.content or "").strip()


async def chat(user_id: int, text: str, chat_id: int = None,
               name: str = None, quoted: str = None) -> str:
    if not _client:
        return "⚠️ GROQ_API_KEY is not configured."

    key = chat_id or user_id
    is_group = key != user_id
    content = f"{name}: {text}" if is_group and name else text
    if quoted:
        content = f'(replying to: "{quoted[:300]}")\n{content}'

    async with _LOCKS[key]:
        try:
            history = await get_history(key)
            messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history,
                        {"role": "user", "content": content}]
            answer = await _complete(messages)
            if not answer:
                return "Sorry, I lost my words for a second. Say that again?"
            await save_exchange(key, content, answer)
            return answer
        except Exception as e:
            print(f"[AI ERROR] {type(e).__name__}: {e}", flush=True)
            return "⚠️ AI is temporarily unavailable. Please try again in a moment."


async def transcribe(audio: bytes, filename: str) -> str:
    """Speech to text with Groq Whisper. Returns "" on failure."""
    if not _client:
        return ""
    try:
        result = await _client.audio.transcriptions.create(
            file=(filename, audio),
            model=STT_MODEL,
            prompt="A casual chat with Elara in English.",
            temperature=0,
        )
        return (result.text or "").strip()
    except Exception as e:
        print(f"[AI STT] {type(e).__name__}: {e}", flush=True)
        return ""


async def _speakable(text: str) -> str:
    """Remove emojis/links and write Hindi words in Devanagari so TTS says them properly."""
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[^\w\s.,!?'’…-]", "", text).strip()
    if not text or not _client:
        return text
    try:
        out = await _complete([
            {"role": "system", "content":
                "Prepare text for a text-to-speech engine. Write Hindi/Hinglish words in "
                "Devanagari, keep English sentences unchanged. Do not translate, answer or "
                "add anything. Output only the text."},
            {"role": "user", "content": text},
        ], temperature=0)
        return out or text
    except Exception as e:
        print(f"[AI TTS text] {type(e).__name__}: {e}", flush=True)
        return text


LAST_VOICE_ERROR = ""  # shown to the owner by /voice


async def _edge_mp3(text, voice, path):
    await asyncio.wait_for(edge_tts.Communicate(text, voice).save(path), 30)


async def _gtts_mp3(text, voice, path):  # backup when the Edge service refuses us
    from gtts import gTTS
    lang = "hi" if voice == HINDI_VOICE else "en"
    await asyncio.wait_for(asyncio.to_thread(gTTS(text=text, lang=lang).save, path), 30)


async def speak(text: str):
    """Text to a voice note. Tries two services; returns BytesIO or None."""
    global LAST_VOICE_ERROR
    errors = []
    spoken = re.sub(r"https?://\S+", "", text or "")
    # drop emoji and other symbols, keep letters of every language with their marks
    spoken = "".join(c for c in spoken if unicodedata.category(c)[0] != "S").strip()
    if not spoken:
        LAST_VOICE_ERROR = "there is no readable text"
        return None
    spoken = unicodedata.normalize("NFKC", spoken)  # fancy fonts -> normal letters
    voice = HINDI_VOICE if re.search(r"[\u0900-\u097F]", spoken) else ENGLISH_VOICE
    with tempfile.TemporaryDirectory() as tmp:
        mp3, ogg = os.path.join(tmp, "v.mp3"), os.path.join(tmp, "v.ogg")
        for name, make in (("edge-tts", _edge_mp3), ("gTTS", _gtts_mp3)):
            try:
                await make(spoken, voice, mp3)
                if os.path.getsize(mp3) > 0:
                    break
            except Exception as e:
                errors.append(f"{name}: {type(e).__name__}: {e}"[:200])
        else:
            LAST_VOICE_ERROR = " | ".join(errors) or "empty audio"
            print(f"[AI TTS] {LAST_VOICE_ERROR}", flush=True)
            return None
        out, filename = mp3, "voice.mp3"  # Telegram accepts MP3 voice notes too
        try:
            proc = await asyncio.create_subprocess_exec(
                imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", mp3,
                "-c:a", "libopus", "-b:a", "48k", "-ac", "1", ogg)
            if await asyncio.wait_for(proc.wait(), 60) == 0:
                out, filename = ogg, "voice.ogg"
        except Exception as e:
            print(f"[AI TTS ffmpeg] {type(e).__name__}: {e}", flush=True)
        with open(out, "rb") as f:
            buf = io.BytesIO(f.read())
    buf.name = filename
    return buf
