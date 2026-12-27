# --------------------------------------------------------------------------------
#  Elara © 2026
#  handlers/ai.py — AI Chat Handlers (with anti-spam + cached get_me)
# --------------------------------------------------------------------------------

import re
import time
from collections import defaultdict

from pyrogram import filters
from pyrogram.enums import ChatAction

from core.bot import app
from database.users import ensure_user
from modules.ai.companion import chat, speak, transcribe

PREFIXES = ["/", "!", "."]

SOCIAL_COMMANDS = [
    "hug", "kiss", "bite", "slap", "punch", "cuddle", "pat", "highfive",
    "flirt", "love", "crush", "couple", "propose", "marriage", "divorce"
]

ALL_COMMANDS = SOCIAL_COMMANDS + [
    # Handlers
    "start", "ai", "voice", "ping", "speedtest", "spt",
    "broadcast", "gcast", "adminpanel", "adminuser",
    "cancelbroadcast", "adminhelp", "stats",
    "addgif", "addcaption", "socialgifs", "socialcaptions",
    "clearsocialgifs", "clearsocialcaptions", "banbot", "botunban",
    # Bans
    "ban", "unban", "kick", "mute", "tmute", "unmute",
    "sban", "tban", "dban", "smute", "dmute", "skick", "dkick",
    # Warnings
    "warn", "dwarn", "swarn", "warns", "warnings",
    "rmwarn", "resetwarn", "resetallwarns",
    "warnmode", "warnlimit", "warntime",
    # Filters (renamed stop)
    "filter", "filters", "stopfilter", "stopf", "stopall",
    # Greetings
    "welcome", "goodbye", "setwelcome", "setgoodbye",
    "resetwelcome", "resetgoodbye", "cleanwelcome",
    # Locks
    "lock", "unlock", "locks", "lockwarns", "locktypes", "approve", "unapprove", "approved",
    # Pins
    "pin", "unpin", "pinned", "unpinall",
    # Purge
    "purge", "spurge", "purgefrom", "purgeto",
    "del", "d", "delete",
    # Reports
    "report", "reports", "admin", "uno", "unotest", "player",
    # WordGrid / Chess
    "new", "new_hard", "grid", "gridhard", "hint", "gridtop", "gridleaders",
    "gridstats", "gridhelp", "chess",
    # Control
    "promote", "demote", "adminlist", "add", "remove",
    # Tagall
    "all", "call", "tagall", "cancel", "stop",

    # Economy
    "bal", "balance", "daily", "kill", "rob", "give",
    "wallet", "protect", "check", "toprich", "topkillers",
    "setemoji", "revive", "open", "close",
    # ── Shop & Inventory System ──
    "shop", "store", "items", "buy", "gift", "inv", "inventory", 
    "sell", "additem", "removeitem", "update", "updateitem",

    # Economy admin/shop management
    "shopadd", "shopedit", "shopmedia", "shopremove",
    "shopstock", "shoptoggle", "shopgift", "addcoins", "removecoins",
    # cardGame
    "bet", "flip", "card", "leaders",
    # hackGame
    "hack", "register", "end", "guess",
    # TTT
    "ttt", "leaderboard", "carrom", "play", "nightmode",
    # Quote
    "q", "qhelp", "quotehelp", "addsticker",
    # ID
    "premium", "pay", "epay", "paysupport", "detail", "toprich", "topkillers", "toprank", "topkill", "toprob", "toprobbers", "topgroup", "id", "title", "titlehelp", "whisper", 
    # Add to ALL_COMMANDS list:
    # WordSeek
    "new4", "new5", "new6", "new7", "new8", "new9", "new10", "wordhelp", "wordseekhelp",
    "wordtop", "wordleaderboard", "wordstats", "mystats",
    "wordcancel", "wordhint", "Autoapprove",
    # WordChain
    "startchain", "joinchain", "leavechain", "fleechain",
    "extendchain", "forcestartchain", "forcejoinchain",
    "forceleavechain", "forceskipchain", "killchain",
    "chaininfo", "chainstats", "chaintop", "chainleaderboard",
    "chainhelp", "wordchainhelp", "playingchains", "games", "leavegc", "bangc",
    #Rpsgame
    "rps", "joinrps", "rpsinfo", "rpscancel", "rpsstats", "rpstop", "rpshelp",
    # mafiaGame
    "mafia", "mafiahelp", "mhelp", "joinmafia", "mafiainfo",
    "mafiacancel", "mafiastats", "mafiatop", "mafialeaderboard",
    # pixelBattle
    "pixel", "pixelhelp", "phelp", "joinpixel", "pixelinfo",
    "pixelcancel", "pixelstats", "pixeltop", "pixelleaderboard",
    # shadowSyndicate
    "syndicate", "joinsyndicate", "leavesyndicate", "syndicateinfo",
    "syndicatestats", "syndicatetop", "shadowhelp", "syndicatehelp",
    "uno",
       # ── WordGrid ──
    "new", "new_hard", "grid", "gridhard",
    "hint", "gridtop", "gridstats", "gridhelp", "joingrid", "gridend", "gridcancel", "newhard",
    # ── Friends System ──
    "addf", "tag", "t", "ctag", "delf", 
    "allf", "friend", "friends", "topf", "ludo",
]



# ══════════════════════════════════════════════════════════════════════════════
#  🛡️ ANTI-SPAM STATE
# ══════════════════════════════════════════════════════════════════════════════

# Cache get_me() result → avoid FloodWait
_ME_CACHE: dict = {"me": None}

# Recent message timestamps per user: {user_id: [ts, ts, ts]}
_RECENT_MSGS: dict[int, list] = defaultdict(list)

# Blocked users: {user_id: unblock_timestamp}
_BLOCKED_USERS: dict[int, float] = {}

# Users already warned about their current block: {user_id: True}
# → so we notify ONCE, then silently ignore
_BLOCK_NOTIFIED: set = set()

# Config
SPAM_WINDOW_SECONDS = 5
SPAM_MSG_LIMIT = 3
BLOCK_DURATION_SECONDS = 30 * 60  # 30 minutes


async def _get_me():
    """Get bot's own user info (cached)."""
    if _ME_CACHE["me"] is None:
        try:
            _ME_CACHE["me"] = await app.get_me()
        except Exception as e:
            print(f"[AI get_me] {type(e).__name__}: {e}", flush=True)
            return None
    return _ME_CACHE["me"]


def _format_remaining(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} sᴇᴄᴏɴᴅs"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} ᴍɪɴᴜᴛᴇs"
    hours = minutes // 60
    return f"{hours} ʜᴏᴜʀs"


def _check_spam(user_id: int) -> tuple[bool, str, int]:
    """Return (allowed, reason, remaining_seconds).

    Rules:
    - If 3 messages within 5 seconds → block for 30 minutes.
    - Once blocked, only the FIRST blocked attempt gets a message.
    - All subsequent attempts are silently ignored (reason="blocked_silent").
    """
    now = time.time()

    # ── Currently blocked? ──
    blocked_until = _BLOCKED_USERS.get(user_id, 0)
    if blocked_until > now:
        remaining = int(blocked_until - now)
        if user_id in _BLOCK_NOTIFIED:
            return False, "blocked_silent", remaining
        # First time seeing them while blocked → notify
        _BLOCK_NOTIFIED.add(user_id)
        return False, "blocked_notify", remaining

    # ── Block expired → clean up ──
    if blocked_until and blocked_until <= now:
        _BLOCKED_USERS.pop(user_id, None)
        _BLOCK_NOTIFIED.discard(user_id)
        _RECENT_MSGS[user_id] = []

    # ── Track messages within window ──
    recent = [t for t in _RECENT_MSGS.get(user_id, []) if now - t < SPAM_WINDOW_SECONDS]
    recent.append(now)
    _RECENT_MSGS[user_id] = recent

    # ── Spam detected: 3 msgs in 5 sec ──
    if len(recent) >= SPAM_MSG_LIMIT:
        _BLOCKED_USERS[user_id] = now + BLOCK_DURATION_SECONDS
        _BLOCK_NOTIFIED.add(user_id)  # Mark as notified (this reply is the notification)
        _RECENT_MSGS[user_id] = []
        return False, "blocked_notify", BLOCK_DURATION_SECONDS

    return True, "ok", 0


async def _handle_block(message, reason: str, remaining: int):
    """Reply only if this is the first block notification. Otherwise silent."""
    if reason == "blocked_silent":
        return
    if reason == "blocked_notify":
        try:
            await message.reply(
                f"🚫 <b>sᴘᴀᴍ ᴅᴇᴛᴇᴄᴛᴇᴅ — ʙʟᴏᴄᴋᴇᴅ!</b>\n\n"
                f"<i>ʏᴏᴜ ᴀʀᴇ ʙʟᴏᴄᴋᴇᴅ ꜰᴏʀ</i> "
                f"<code>{_format_remaining(remaining)}</code>",
                parse_mode="HTML",
            )
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════════════════
#  HANDLERS
# ══════════════════════════════════════════════════════════════════════════════

# Words that mean "answer me in voice"
VOICE_REQUEST = re.compile(
    r"\b(voice\s*(me|mein|mai|msg|message|note)|(audio|awaaz)\s*(me|mein|mai)|"
    r"bol\s*(kar|ke)|reply in voice|send (a )?voice)\b", re.I)

MAX_AUDIO_SECONDS = 300
MAX_AUDIO_BYTES = 20 * 1024 * 1024


async def _respond(message, prompt: str, voice: bool = False):
    """Get Elara's answer and send it as voice or text."""
    replied = message.reply_to_message
    quoted = (replied.text or replied.caption) if replied else None
    voice = voice or bool(VOICE_REQUEST.search(prompt))

    await message.reply_chat_action(
        ChatAction.RECORD_AUDIO if voice else ChatAction.TYPING)
    answer = await chat(
        message.from_user.id, prompt,
        chat_id=message.chat.id,
        name=message.from_user.first_name,
        quoted=quoted,
    )
    if voice and not answer.startswith("⚠️"):
        audio = await speak(answer)
        if audio:
            try:
                await message.reply_voice(audio)
                # voice can't carry a tappable link, so send it as text too
                links = re.findall(r"https?://\S+", answer)
                if links:
                    await message.reply("\n".join(links))
                return
            except Exception as e:
                print(f"[AI send voice] {type(e).__name__}: {e}", flush=True)
    await message.reply(answer)


async def _hear(source) -> str:
    """Download a voice/audio message and turn it into text."""
    media = source.voice or source.audio
    if (media.duration or 0) > MAX_AUDIO_SECONDS or (media.file_size or 0) > MAX_AUDIO_BYTES:
        return ""
    try:
        data = await source.download(in_memory=True)
    except Exception as e:
        print(f"[AI download] {type(e).__name__}: {e}", flush=True)
        return ""
    name = "voice.ogg" if source.voice else (media.file_name or "audio.mp3")
    return await transcribe(data.getvalue(), name)


@app.on_message((filters.private | filters.group) & (filters.voice | filters.audio))
async def voice_chat(_, message):
    if not message.from_user:
        return

    # In groups: only when replying to Elara, or the caption calls her
    if message.chat.id != message.from_user.id:
        me = await _get_me()
        if me is None:
            return
        r = message.reply_to_message
        replied = r and r.from_user and r.from_user.id == me.id
        if not (replied or re.search(r"\belara\b", message.caption or "", re.I)):
            return

    allowed, reason, remaining = _check_spam(message.from_user.id)
    if not allowed:
        await _handle_block(message, reason, remaining)
        return

    await ensure_user(message.from_user)
    try:
        await message.reply_chat_action(ChatAction.TYPING)
        heard = await _hear(message)
        if not heard:
            await message.reply("I couldn't catch that. Send a shorter or clearer voice note?")
            return
        if message.caption:
            heard = f"{message.caption}\n{heard}"
        await _respond(message, heard, voice=True)
    except Exception as e:
        print(f"[AI voice] {type(e).__name__}: {e}", flush=True)


@app.on_message(filters.command("voice", prefixes=PREFIXES))
async def voice_command(_, message):
    if not message.from_user:
        return

    allowed, reason, remaining = _check_spam(message.from_user.id)
    if not allowed:
        await _handle_block(message, reason, remaining)
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return await message.reply("🎙 Use /voice <message> to get a voice reply.")
    await ensure_user(message.from_user)
    try:
        await _respond(message, parts[1], voice=True)
    except Exception as e:
        print(f"[AI voice cmd] {type(e).__name__}: {e}", flush=True)


@app.on_message(
    filters.private
    & filters.text
    & ~filters.command(ALL_COMMANDS, prefixes=PREFIXES)
)
async def private_chat(_, message):
    if not message.from_user or not message.text:
        return

    allowed, reason, remaining = _check_spam(message.from_user.id)
    if not allowed:
        await _handle_block(message, reason, remaining)
        return

    await ensure_user(message.from_user)
    try:
        await _respond(message, message.text)
    except Exception as e:
        print(f"[AI private] {type(e).__name__}: {e}", flush=True)


@app.on_message(filters.command("ai", prefixes=PREFIXES))
async def ai_command(_, message):
    if not message.from_user:
        return

    allowed, reason, remaining = _check_spam(message.from_user.id)
    if not allowed:
        await _handle_block(message, reason, remaining)
        return

    await ensure_user(message.from_user)
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return await message.reply("🤖 Use /ai <message> to chat with Elara.")
    try:
        await _respond(message, parts[1])
    except Exception as e:
        print(f"[AI cmd] {type(e).__name__}: {e}", flush=True)


@app.on_message(
    filters.group
    & filters.text
    & ~filters.command(ALL_COMMANDS, prefixes=PREFIXES)
)
async def group_chat(_, message):
    if not message.from_user or not message.text:
        return

    # Safety — skip slash-prefixed
    try:
        if message.text and message.text[0] in PREFIXES:
            return
    except Exception:
        return

    # ✅ Cached get_me() — no more FloodWait
    me = await _get_me()
    if me is None:
        return

    raw = message.text.strip()
    triggered = re.match(r"^elara\b", raw, re.I)
    mentioned = me.username and re.search(
        rf"@{re.escape(me.username)}(?:\s|$|[.,!?])", raw, re.I
    )
    replied = (
        message.reply_to_message
        and message.reply_to_message.from_user
        and message.reply_to_message.from_user.id == me.id
    )

    if not (triggered or mentioned or replied):
        return

    # 🛡️ Spam check — sirf trigger hone pe
    allowed, reason, remaining = _check_spam(message.from_user.id)
    if not allowed:
        await _handle_block(message, reason, remaining)
        return

    if replied:
        prompt = raw
    elif triggered:
        prompt = re.sub(r"^elara\b[\s,:!?.-]*", "", raw, count=1, flags=re.I).strip()
    else:
        prompt = re.sub(
            rf"@{re.escape(me.username)}(?:\s+|$)", "", raw, count=1, flags=re.I
        ).strip()

    if not prompt:
        prompt = "Elara"

    await ensure_user(message.from_user)
    try:
        r = message.reply_to_message
        if r and (r.voice or r.audio) and not replied:
            heard = await _hear(r)
            if heard:
                prompt = f'{prompt}\n(voice note being replied to: "{heard}")'
        await _respond(message, prompt)
    except Exception as e:
        print(f"[AI group] {type(e).__name__}: {e}", flush=True)
