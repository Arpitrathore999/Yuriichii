import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "")
MONGO_URI = os.getenv("MONGO_URI", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
OWNER_ID = int(os.getenv("OWNER_ID", "8791251843"))

# ✅ NEW
BOT_NAME = os.getenv("BOT_NAME", "Elara")
BOT_USERNAME = os.getenv("BOT_USERNAME", "ItzElaraBot")

START_IMAGE_URL = os.getenv("START_IMAGE_URL", "https://i.ibb.co/20dQ409c/file-00000000163c81fdb7f51ea457ba874a.png")
SUPPORT_URL = os.getenv("SUPPORT_URL", "https://t.me/+mA58H71DNg0zNzhh")
UPDATES_URL = os.getenv("UPDATES_URL", "https://t.me/YuniteCrew")
OWNER_URL = os.getenv("OWNER_URL", "https://t.me/ItzElaraBot")
PING_IMAGE_URL = os.getenv("PING_IMAGE_URL", "https://i.ibb.co/mFRwHqq5/file-00000000c3a881f594d564c2e944c2f1.png")
# Mafia game GIFs
MAFIA_NIGHT_GIF = "https://media.giphy.com/media/.../night.gif"
MAFIA_DAY_GIF   = "https://media.giphy.com/media/.../day.gif"
MAFIA_WIN_GIF   = "https://media.giphy.com/media/.../win.gif"

ECONOMY_TZ = os.getenv("ECONOMY_TZ", "Asia/Kolkata")
