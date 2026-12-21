from groq import AsyncGroq
import config
from database.ai_history import get_history, save_exchange
from modules.ai import gemini
from modules.ai.prompts import SYSTEM_PROMPT

_client = AsyncGroq(api_key=config.GROQ_API_KEY) if config.GROQ_API_KEY else None

_IMAGE_RULE = (
    "\n\n✦ IMAGES\n\n"
    "· They sent you a photo. Stay Elara — casual, in their language, with emotion.\n"
    "· If they ask what is in it, or ask a question about it, answer properly but still short "
    "(2–4 lines max). Otherwise just react naturally to it.\n"
)


def _system_for(name: str | None) -> str:
    """Persona + the person's Telegram name (nothing else is stored)."""
    if not name:
        return SYSTEM_PROMPT
    return (
        SYSTEM_PROMPT
        + f"\n\n✦ THE PERSON YOU'RE TALKING TO\n\n· Their Telegram name is {name}. "
          "Use it naturally now and then. If they tell you a different name or nickname, use that."
    )


async def chat(user_id: int, text: str, name: str | None = None) -> str:
    if not _client:
        return "⚠️ GROQ_API_KEY is not configured."

    history = await get_history(user_id)   # last 20 messages, max 2h old
    messages = [
        {"role": "system", "content": _system_for(name)},
        *history,
        {"role": "user", "content": text},
    ]

    try:
        result = await _client.chat.completions.create(
            model=config.GROQ_MODEL,
            messages=messages,
            max_tokens=220,
            temperature=0.8,
        )
        answer = (result.choices[0].message.content or "").strip()
        if not answer:
            return "I'm here 😭 What happened?"
        await save_exchange(user_id, text, answer)
        return answer
    except Exception as e:
        print(f"[AI ERROR] {type(e).__name__}: {e}", flush=True)
        return "⚠️ AI is temporarily unavailable. Please try again in a moment."


async def chat_image(user_id: int, caption: str, image: bytes, mime: str = "image/jpeg",
                     name: str | None = None) -> str:
    """Reply to a photo (Gemini vision) in Elara's voice, using the same short history."""
    if not gemini.available():
        return "⚠️ GEMINI_API_KEY is not configured."

    history = await get_history(user_id)
    prompt = caption.strip() or "(They sent this photo with no caption. React to it naturally.)"
    try:
        answer = await gemini.generate_with_image(_system_for(name) + _IMAGE_RULE, history, prompt, image, mime)
    except Exception as e:
        print(f"[AI IMAGE ERROR] {type(e).__name__}: {e}", flush=True)
        return "⚠️ I couldn't look at that photo right now, please try again in a bit."
    await save_exchange(user_id, f"[sent a photo] {caption.strip()}".strip(), answer)
    return answer
