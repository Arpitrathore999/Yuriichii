# Elara Bot

Modular Telegram AI companion.

## Features
- AI companion chat
- `/ai <message>`
- DM natural chat
- Group trigger: `Elara hello`
- Bot mention trigger
- Reply-to-Elara trigger
- MongoDB conversation history
- Groq AI
- 📸 Photo understanding (DM, group caption `Elara ...`, or reply to a photo with `Elara ye kya hai?`) — Gemini vision
- 🎙 Voice notes: send a voice note → Elara hears it and replies in voice (Gemini STT + TTS)
- `/voice <text>` (or reply to a message with `/voice`) — text to voice note
- 🎨 `/image <prompt>` — free image generation (Cloudflare Workers AI, Pollinations fallback)
- 🧠 Short memory: last 20 messages per user, auto-deleted after 2 hours (Mongo TTL)
- Group trigger: write `elara` anywhere in the message
- Social commands:
  hug, kiss, bite, slap, kick, cuddle, pat, highfive,
  flirt, love, crush, couple, propose, marriage, divorce

## Setup
1. Copy `.env.example` to `.env`
2. Fill Telegram API credentials, bot token, MongoDB URI and Groq key.
3. Install dependencies:
   `pip install -r requirements.txt`
   Voice replies also need **ffmpeg** installed on the server (`apt install ffmpeg`).
4. Run:
   `python main.py`


## AI media env vars
```
GEMINI_API_KEY=            # Google AI Studio key (free) — vision, voice in/out
GEMINI_MODEL=gemini-3.8-flash
GEMINI_TTS_MODEL=gemini-3.8-flash-tts
GEMINI_VOICE=Kore
CF_ACCOUNT_ID=             # optional: Cloudflare Workers AI for /image
CF_API_TOKEN=
CF_IMAGE_MODEL=@cf/black-forest-labs/flux-1-schnell
```
Without the Cloudflare keys, `/image` falls back to Pollinations (no key needed).
