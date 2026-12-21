import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "")
MONGO_URI = os.getenv("MONGO_URI", "")
# ── AI (Gemini only): chat, vision, voice in/out, image generation ──
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")          # chat + image + audio understanding
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.6-flash")   # used when the main model is overloaded (503/429)
GEMINI_TTS_MODEL = os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts")
GEMINI_VOICE = os.getenv("GEMINI_VOICE", "Kore")
GEMINI_IMAGE_MODEL = os.getenv("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image")            # image generation
GEMINI_IMAGE_FALLBACK_MODEL = os.getenv("GEMINI_IMAGE_FALLBACK_MODEL", "gemini-2.5-flash-image")
OWNER_ID = int(os.getenv("OWNER_ID", "8791251843"))

BOT_NAME = os.getenv("BOT_NAME", "Elara")
BOT_USERNAME = os.getenv("BOT_USERNAME", "ItzElaraBot")

START_IMAGE_URL = os.getenv("START_IMAGE_URL", "https://i.ibb.co/20dQ409c/file-00000000163c81fdb7f51ea457ba874a.png")
SUPPORT_URL = os.getenv("SUPPORT_URL", "https://t.me/+mA58H71DNg0zNzhh")
UPDATES_URL = os.getenv("UPDATES_URL", "https://t.me/YuniteCrew")
OWNER_URL = os.getenv("OWNER_URL", "https://t.me/ItzElaraBot")
PING_IMAGE_URL = os.getenv("PING_IMAGE_URL", "https://i.ibb.co/mFRwHqq5/file-00000000c3a881f594d564c2e944c2f1.png")
# Mafia game GIFs
MAFIA_NIGHT_GIF = os.getenv("MAFIA_NIGHT_GIF", "")
MAFIA_DAY_GIF   = os.getenv("MAFIA_DAY_GIF", "")
MAFIA_WIN_GIF   = os.getenv("MAFIA_WIN_GIF", "")

ECONOMY_TZ = os.getenv("ECONOMY_TZ", "Asia/Kolkata")
