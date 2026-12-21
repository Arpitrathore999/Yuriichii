"""Send an AI answer as a text message, or as a voice note when asked."""
from pyrogram.enums import ChatAction

from modules.ai import gemini
from modules.ai.voice import text_to_voice


async def send_ai_reply(message, text: str, force_voice: bool = False):
    if force_voice and gemini.available():
        try:
            await message.reply_chat_action(ChatAction.RECORD_AUDIO)
            bio, kind = await text_to_voice(text)
            if kind == "voice":
                return await message.reply_voice(bio)
            return await message.reply_audio(bio, title="Elara", performer="Elara")
        except Exception as e:
            print(f"[AI VOICE ERROR] {type(e).__name__}: {e}", flush=True)
    return await message.reply(text)
