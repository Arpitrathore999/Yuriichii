# --------------------------------------------------------------------------------
#  Elara © 2026
#  core/wordgrid_engine.py — 🧩 WordGrid Game Engine
#  Free + Hard modes, Wager modes, MongoDB persistence, Pillow grid images
# --------------------------------------------------------------------------------

from __future__ import annotations

import asyncio
import io
import random
from datetime import datetime, timezone
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

from database.mongo import db


# ── Constants ─────────────────────────────────────────────────────────────────
ELARA_BOT_ID = 8899359004
TAX_PERCENT = 0.10
HINT_COST = 500

JOIN_SECONDS = 120
INACTIVITY_HINT_SECONDS = 600   # 10 min
INACTIVITY_END_SECONDS = 1800   # 30 min

WORDS_PER_ROUND = 10

POINTS_NORMAL = {"first": 3, "middle": 2, "last": 4}
POINTS_HARD   = {"first": 4, "middle": 3, "last": 6}

# Grid layout — 10x10 letter grid
GRID_ROWS = 10
GRID_COLS = 10
DIRECTIONS = [(0, 1), (1, 0), (1, 1), (1, -1),
              (0, -1), (-1, 0), (-1, -1), (-1, 1)]

# ── Word banks (free = common, hard = tricky) ─────────────────────────────────
WORDS_FREE = [
    ("apple", 5), ("tiger", 5), ("money", 5), ("house", 5), ("water", 5),
    ("happy", 5), ("world", 5), ("music", 5), ("dream", 5), ("light", 5),
    ("stone", 5), ("river", 5), ("cloud", 5), ("train", 5), ("plant", 5),
    ("chair", 5), ("table", 5), ("green", 5), ("black", 5), ("white", 5),
    ("smile", 5), ("heart", 5), ("power", 5), ("sound", 5), ("sweet", 5),
    ("earth", 5), ("ocean", 5), ("space", 5), ("night", 5), ("sound", 5),
    ("candy", 5), ("beach", 5), ("fruit", 5), ("grape", 5), ("lemon", 5),
    ("mango", 5), ("melon", 5), ("peach", 5), ("berry", 5), ("olive", 5),
    ("bread", 5), ("butter", 5), ("cheese", 5), ("cookie", 5), ("pizza", 5),
    ("tiger", 5), ("zebra", 5), ("panda", 5), ("eagle", 5), ("shark", 5),
    ("whale", 5), ("horse", 5), ("sheep", 5), ("goose", 5), ("mouse", 5),
    ("snake", 5), ("frog", 5), ("duck", 5), ("bear", 5), ("wolf", 5),
    ("lion", 5), ("deer", 5), ("crab", 5), ("lamb", 5), ("crow", 5),
    ("king", 5), ("queen", 5), ("magic", 5), ("brave", 5), ("happy", 5),
    ("sunny", 5), ("windy", 5), ("rainy", 5), ("snowy", 5), ("cloudy", 5),
    ("storm", 5), ("frost", 5), ("flame", 5), ("blaze", 5), ("shiny", 5),
    ("stone", 5), ("brick", 5), ("steel", 5), ("glass", 5), ("paper", 5),
    ("pencil", 5), ("eraser", 5), ("ruler", 5), ("paint", 5), ("brush", 5),
    ("color", 5), ("shape", 5), ("round", 5), ("square", 5), ("circle", 5),
    ("strawberry", 5), ("chocolate", 5), ("banana", 5), ("orange", 5),
    ("purple", 5), ("yellow", 5), ("silver", 5), ("golden", 5), ("bronze", 5),
    ("diamond", 5), ("ruby", 5), ("pearl", 5), ("jewel", 5), ("crown", 5),
    ("castle", 5), ("palace", 5), ("tower", 5), ("bridge", 5), ("gate", 5),
    ("garden", 5), ("forest", 5), ("meadow", 5), ("valley", 5), ("mountain", 5),
    ("island", 5), ("desert", 5), ("canyon", 5), ("lake", 5), ("pond", 5),
    ("stream", 5), ("river", 5), ("ocean", 5), ("sea", 5), ("wave", 5),
]

WORDS_HARD = [
    ("abyssal", 5), ("zephyr", 5), ("quixotic", 5), ("labyrinth", 5),
    ("obfuscate", 5), ("serendipity", 5), ("ephemeral", 5), ("meticulous", 5),
    ("quandary", 5), ("voracious", 5), ("intricate", 5), ("ambiguous", 5),
    ("cacophony", 5), ("paradox", 5), ("zenith", 5), ("nadir", 5),
    ("esoteric", 5), ("cryptic", 5), ("enigma", 5), ("soliloquy", 5),
    ("eloquent", 5), ("resilient", 5), ("tenacious", 5), ("pragmatic", 5),
    ("altruistic", 5), ("benevolent", 5), ("malevolent", 5), ("sycophant", 5),
    ("obstinate", 5), ("fastidious", 5), ("gregarious", 5), ("reclusive", 5),
    ("innocuous", 5), ("pernicious", 5), ("ubiquitous", 5), ("superfluous", 5),
    ("conundrum", 5), ("dilemma", 5), ("paradigm", 5), ("synthesis", 5),
]

# ── Grid builder ──────────────────────────────────────────────────────────────
def _make_grid(words: list[str], hard: bool = False) -> list[list[str]]:
    """Place words in 10x10 grid. Returns grid + placements metadata."""
    grid = [["" for _ in range(GRID_COLS)] for _ in range(GRID_ROWS)]
    placements = []

    for word in words:
        placed = False
        attempts = 0
        max_attempts = 500 if hard else 300
        while not placed and attempts < max_attempts:
            attempts += 1
            direction = random.choice(DIRECTIONS)
            dr, dc = direction
            row = random.randint(0, GRID_ROWS - 1)
            col = random.randint(0, GRID_COLS - 1)
            end_r = row + dr * (len(word) - 1)
            end_c = col + dc * (len(word) - 1)
            if not (0 <= end_r < GRID_ROWS and 0 <= end_c < GRID_COLS):
                continue
            # Check placement
            ok = True
            cells = []
            for i, ch in enumerate(word):
                r, c = row + dr * i, col + dc * i
                if grid[r][c] != "" and grid[r][c] != ch:
                    ok = False
                    break
                cells.append((r, c))
            if not ok:
                continue
            # Place
            for i, ch in enumerate(word):
                r, c = row + dr * i, col + dc * i
                grid[r][c] = ch
            placements.append({"word": word, "row": row, "col": col,
                               "dr": dr, "dc": dc, "cells": cells})
            placed = True

        if not placed:
            # Fallback: place horizontally starting at random empty row
            for r in range(GRID_ROWS):
                if all(grid[r][c] == "" for c in range(len(word))):
                    for c, ch in enumerate(word):
                        grid[r][c] = ch
                    placements.append({"word": word, "row": r, "col": 0,
                                       "dr": 0, "dc": 1,
                                       "cells": [(r, c) for c in range(len(word))]})
                    break

    # Fill empty cells with random letters
    for r in range(GRID_ROWS):
        for c in range(GRID_COLS):
            if grid[r][c] == "":
                grid[r][c] = random.choice("abcdefghijklmnopqrstuvwxyz")

    return grid, placements


# ── Pillow grid image ─────────────────────────────────────────────────────────
def _render_grid_image(grid: list[list[str]], hard: bool = False) -> bytes:
    cell = 60
    pad = 20
    w = pad * 2 + cell * GRID_COLS
    h = pad * 2 + cell * GRID_ROWS + 60

    img = Image.new("RGB", (w, h), (18, 18, 30))
    draw = ImageDraw.Draw(img)

    try:
        title_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 28)
        cell_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 30)
    except Exception:
        title_font = ImageFont.load_default()
        cell_font = ImageFont.load_default()

    title = "🧩 WORDGRID — HARD" if hard else "🧩 WORDGRID"
    draw.text((pad, 10), title, fill=(255, 215, 0), font=title_font)

    colors = [(30, 30, 50), (40, 40, 65), (35, 35, 55)]
    for r in range(GRID_ROWS):
        for c in range(GRID_COLS):
            x0 = pad + c * cell
            y0 = pad + 60 + r * cell
            x1 = x0 + cell
            y1 = y0 + cell
            fill = colors[(r + c) % len(colors)]
            draw.rectangle([x0, y0, x1, y1], fill=fill, outline=(80, 80, 110), width=2)
            ch = grid[r][c].upper()
            bbox = draw.textbbox((0, 0), ch, font=cell_font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            draw.text((x0 + (cell - tw) / 2, y0 + (cell - th) / 2 - 4),
                      ch, fill=(240, 240, 255), font=cell_font)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ── MongoDB collections ───────────────────────────────────────────────────────
def _games_col():
    return db["wordgrid_games"] if db is not None else None


def _stats_col():
    return db["wordgrid_stats"] if db is not None else None


def _hints_col():
    return db["wordgrid_hints"] if db is not None else None


# ── Word selection ────────────────────────────────────────────────────────────
def _pick_words(hard: bool) -> list[str]:
    pool = WORDS_HARD if hard else WORDS_FREE
    words = [w for w, _ in pool]
    if len(words) < WORDS_PER_ROUND:
        words += ["apple", "tiger", "money", "house", "water"]
    return random.sample(words, WORDS_PER_ROUND)


# ── Game class ────────────────────────────────────────────────────────────────
class WordGridGame:
    def __init__(self, chat_id: int, mode: str, hard: bool,
                 wager: int = 0, starter_id: int = 0, starter_name: str = ""):
        self.chat_id = int(chat_id)
        self.mode = mode          # "free" | "wager"
        self.hard = hard
        self.wager = int(wager)
        self.starter_id = int(starter_id)
        self.starter_name = starter_name

        self.state = "lobby" if mode == "wager" else "playing"
        self.words: list[str] = []
        self.solved: set[int] = set()          # indices of solved words
        self.scores: dict[int, int] = {}       # user_id -> points
        self.names: dict[int, str] = {}
        self.mentions: dict[int, str] = {}
        self.participants: set[int] = set()    # wager mode
        self.entry_fee = wager

        self.grid: list[list[str]] = []
        self.placements: list[dict] = []
        self.message_id: Optional[int] = None
        self.grid_message_id: Optional[int] = None

        self.lobby_task: Optional[asyncio.Task] = None
        self.timer_task: Optional[asyncio.Task] = None
        self.last_activity = datetime.now(timezone.utc)
        self.created_at = datetime.now(timezone.utc)

        self.hint_given_auto = False
        self.refresh_count = 0

    def solve_word(self, idx: int, user_id: int, user_name: str, mention: str) -> bool:
        if idx in self.solved:
            return False
        if user_id not in self.scores:
            self.scores[user_id] = 0
            self.names[user_id] = user_name
            self.mentions[user_id] = mention

        points = self._points_for(idx)
        self.solved.add(idx)
        self.scores[user_id] = self.scores.get(user_id, 0) + points
        self.last_activity = datetime.now(timezone.utc)
        self.hint_given_auto = False
        return True

    def _points_for(self, idx: int) -> int:
        table = POINTS_HARD if self.hard else POINTS_NORMAL
        if idx == 0:
            return table["first"]
        if len(self.solved) == WORDS_PER_ROUND - 1:
            return table["last"]
        return table["middle"]

    def all_solved(self) -> bool:
        return len(self.solved) >= WORDS_PER_ROUND

    def is_playing(self) -> bool:
        return self.state == "playing"

    def get_mask(self, idx: int) -> str:
        w = self.words[idx].upper()
        if len(w) <= 2:
            return w
        return w[0] + " " + " ".join("_" for _ in range(len(w) - 2)) + " " + w[-1]


# ── Registry ──────────────────────────────────────────────────────────────────
ACTIVE_GAMES: dict[int, WordGridGame] = {}


def get_game(chat_id: int) -> Optional[WordGridGame]:
    return ACTIVE_GAMES.get(int(chat_id))


def create_game(chat_id: int, **kwargs) -> WordGridGame:
    g = WordGridGame(chat_id, **kwargs)
    ACTIVE_GAMES[int(chat_id)] = g
    return g


def remove_game(chat_id: int):
    ACTIVE_GAMES.pop(int(chat_id), None)


# ── Word validation ───────────────────────────────────────────────────────────
def check_guess(game: WordGridGame, guess: str) -> Optional[int]:
    guess = guess.lower().strip()
    for i, w in enumerate(game.words):
        if i in game.solved:
            continue
        if w.lower() == guess:
            return i
    return None


# ── Stats ─────────────────────────────────────────────────────────────────────
async def ensure_stats(user_id: int, name: str):
    col = _stats_col()
    if col is None:
        return
    await col.update_one(
        {"_id": int(user_id)},
        {
            "$set": {"name": name, "updated_at": datetime.now(timezone.utc)},
            "$setOnInsert": {
                "_id": int(user_id),
                "games_played": 0, "wins": 0, "losses": 0,
                "total_points": 0, "created_at": datetime.now(timezone.utc),
            },
        },
        upsert=True,
    )


async def record_win(user_id: int, name: str, points: int):
    col = _stats_col()
    if col is None:
        return
    await ensure_stats(user_id, name)
    await col.update_one(
        {"_id": int(user_id)},
        {"$inc": {"games_played": 1, "wins": 1, "total_points": int(points)},
         "$set": {"updated_at": datetime.now(timezone.utc)}},
    )


async def record_loss(user_id: int, name: str, points: int = 0):
    col = _stats_col()
    if col is None:
        return
    await ensure_stats(user_id, name)
    await col.update_one(
        {"_id": int(user_id)},
        {"$inc": {"games_played": 1, "losses": 1, "total_points": int(points)},
         "$set": {"updated_at": datetime.now(timezone.utc)}},
    )


async def top_global(limit: int = 10):
    col = _stats_col()
    if col is None:
        return []
    return await col.find().sort([
        ("total_points", -1), ("wins", -1)
    ]).limit(limit).to_list(length=limit)


async def top_group(chat_id: int, limit: int = 10):
    # Per-group stats not persisted separately — use same collection
    return await top_global(limit)


async def get_stats(user_id: int):
    col = _stats_col()
    if col is None:
        return None
    return await col.find_one({"_id": int(user_id)})


# ── Hint tracking ─────────────────────────────────────────────────────────────
async def get_hint_status(user_id: int) -> dict:
    col = _hints_col()
    if col is None:
        return {"free_used": False, "date": None}
    today = datetime.now(timezone.utc).date().isoformat()
    doc = await col.find_one({"_id": int(user_id)})
    if not doc or doc.get("date") != today:
        return {"free_used": False, "date": today}
    return {"free_used": doc.get("free_used", False), "date": today}


async def mark_hint_used(user_id: int):
    col = _hints_col()
    if col is None:
        return
    today = datetime.now(timezone.utc).date().isoformat()
    await col.update_one(
        {"_id": int(user_id)},
        {"$set": {"date": today, "free_used": True}},
        upsert=True,
    )


# ── Persistence ───────────────────────────────────────────────────────────────
async def persist_game(game: WordGridGame):
    col = _games_col()
    if col is None:
        return
    await col.update_one(
        {"_id": int(game.chat_id)},
        {"$set": {
            "chat_id": int(game.chat_id),
            "mode": game.mode,
            "hard": bool(game.hard),
            "wager": int(game.wager),
            "state": game.state,
            "words": game.words,
            "solved": list(game.solved),
            "scores": {str(k): v for k, v in game.scores.items()},
            "names": {str(k): v for k, v in game.names.items()},
            "mentions": {str(k): v for k, v in game.mentions.items()},
            "participants": list(game.participants),
            "entry_fee": int(game.entry_fee),
            "grid": game.grid,
            "placements": game.placements,
            "last_activity": game.last_activity,
            "hint_given_auto": game.hint_given_auto,
            "updated_at": datetime.now(timezone.utc),
        }},
        upsert=True,
    )


async def remove_persisted(chat_id: int):
    col = _games_col()
    if col is None:
        return
    await col.delete_one({"_id": int(chat_id)})


async def recover_games() -> int:
    col = _games_col()
    if col is None:
        return 0
    count = 0
    async for doc in col.find({"state": {"$in": ["lobby", "playing"]}}):
        try:
            g = WordGridGame(
                chat_id=doc["chat_id"],
                mode=doc.get("mode", "free"),
                hard=doc.get("hard", False),
                wager=doc.get("wager", 0),
                starter_id=doc.get("starter_id", 0),
                starter_name=doc.get("starter_name", ""),
            )
            g.state = doc.get("state", "playing")
            g.words = doc.get("words", [])
            g.solved = set(doc.get("solved", []))
            g.scores = {int(k): v for k, v in doc.get("scores", {}).items()}
            g.names = {int(k): v for k, v in doc.get("names", {}).items()}
            g.mentions = {int(k): v for k, v in doc.get("mentions", {}).items()}
            g.participants = set(doc.get("participants", []))
            g.grid = doc.get("grid", [])
            g.placements = doc.get("placements", [])
            g.last_activity = doc.get("last_activity", datetime.now(timezone.utc))
            ACTIVE_GAMES[int(doc["chat_id"])] = g
            count += 1
        except Exception as e:
            print(f"[WordGrid recovery] {type(e).__name__}: {e}", flush=True)
    return count
