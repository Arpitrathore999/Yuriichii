# Elara © 2026 — WordGrid engine
from __future__ import annotations

import io
import os
import random
from datetime import datetime, timezone
from typing import Optional

from PIL import Image, ImageDraw, ImageFont
from database.mongo import db, users

ELARA_BOT_ID = 8899359004
HINT_COST = 500
POINTS_NORMAL = {"first": 3, "middle": 2, "last": 4}
POINTS_HARD = {"first": 4, "middle": 3, "last": 6}

NORMAL_WORDS_POOL = """
CAT DOG SUN RUN FLY BOX CAR BUS TIN WIN BAT CUP PEN MAP JAR
BIRD FISH TREE MOON STAR FIRE WIND RAIN SNOW GOLD TIME BOOK DOOR GAME JUMP LOVE PLAY WALK
APPLE TIGER MONEY HOUSE WATER HAPPY WORLD MUSIC DREAM LIGHT STONE RIVER CLOUD TRAIN PLANT CHAIR TABLE
DRAGON THINGS SUMMER WINTER FLOWER ROCKET PLANET GALAXY SCHOOL FRIEND FAMILY MONKEY GUITAR CASTLE FOREST
PLAYING TEACHER CALLING PRIVATE FITNESS MACHINE PICTURE JOURNEY BALLOON CHICKEN DIAMOND FREEDOM HISTORY KITCHEN
ELEPHANT MOUNTAIN SANDWICH TREASURE UMBRELLA BIRTHDAY COMPUTER VACATION SURPRISE TOGETHER TOMORROW QUESTION
""".split()

HARD_WORDS_POOL = """
STUN THUS FROM GRIP HACK MYTH RIFT VEIL ZONE ECHO
ABYSS QUIRK HYPER TOXIC VIVID OZONE KARMA LYRIC NYMPH PRISM QUERY RHYME SUEDE TWIXT
CRYSTAL PHANTOM PUZZLE MYSTIC SHADOW SPIRIT ZOMBIE VAMPIRE WIZARD KNIGHT CIPHER GALAXY NEBULA OXYGEN ZIGZAG
HARDCORE ABYSSAL QUIXOTIC ECLIPSE ELIXIR FOSSIL GLACIER HYBRID JIGSAW KINETIC OBELISK QUANTUM RHOMBUS SPHINX
ASTRONAUT METEORITE PARALLAX SYMBIOSIS TELESCOPE VORTEXES WEREWOLF CHRONICLE DYNAMICS EUPHORIA FRACTURE GRAVITY HOLOGRAM
ADVENTURE BEAUTIFUL CROCODILE CHOCOLATE BUTTERFLY DANGEROUS EVANESCENT FASCINATING HYPOTHESIS ILLUMINATE JUGGERNAUT LABORATORY
""".split()

DIRECTIONS = [(0,1),(1,0),(1,1),(1,-1),(0,-1),(-1,0),(-1,-1),(-1,1)]
LINE_COLORS = [(220,50,50),(50,130,220),(50,200,50),(230,150,50),(150,50,220),
               (50,200,200),(220,50,180),(180,180,50),(100,150,250),(100,250,150)]

def _now():
    return datetime.now(timezone.utc)

def _pick_words(hard: bool) -> list[str]:
    pool = list(dict.fromkeys(w for w in (HARD_WORDS_POOL if hard else NORMAL_WORDS_POOL)
                              if (4 <= len(w) <= 9 if hard else 3 <= len(w) <= 8)))
    random.shuffle(pool)
    # Keep the board solvable and exactly ten words.
    return pool[:10]

def _make_grid(words: list[str], hard: bool):
    rows = cols = 10 if hard else 9
    for _attempt in range(30):
        grid = [["" for _ in range(cols)] for _ in range(rows)]
        placements = []
        ordered = sorted(words, key=len, reverse=True)
        ok_all = True
        for word in ordered:
            candidates = []
            for dr, dc in DIRECTIONS:
                for r in range(rows):
                    for c in range(cols):
                        er, ec = r + dr*(len(word)-1), c + dc*(len(word)-1)
                        if not (0 <= er < rows and 0 <= ec < cols):
                            continue
                        cells = [(r+dr*i, c+dc*i) for i in range(len(word))]
                        if all(grid[rr][cc] in ("", ch) for (rr,cc),ch in zip(cells,word)):
                            candidates.append(cells)
            if not candidates:
                ok_all = False
                break
            cells = random.choice(candidates)
            for (rr,cc), ch in zip(cells,word):
                grid[rr][cc] = ch
            placements.append({"word": word, "cells": cells})
        if ok_all:
            random.shuffle(placements)
            for r in range(rows):
                for c in range(cols):
                    if not grid[r][c]:
                        grid[r][c] = random.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
            return grid, placements
    raise RuntimeError("Could not create a complete WordGrid board")

# ── Grid image renderer ───────────────────────────────────────────────────────
# Look: white board, thin light-grey grid, Montserrat letters, soft pink
# rounded "pill" over every solved word (same style as WordGridRobot).
_FONT_CANDIDATES = [
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "assets", "fonts", "Montserrat-Regular.ttf"),
    "/usr/share/fonts/truetype/montserrat/Montserrat-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]
_FONT_CACHE: dict[int, ImageFont.FreeTypeFont] = {}

BG_COLOR = (255, 255, 255)
LINE_COLOR = (205, 205, 205)
TEXT_COLOR = (38, 38, 38)
HILITE_COLOR = (255, 148, 148)
HILITE_ALPHA = 150          # 0-255, pink pill strength
_SS = 3                     # supersampling factor (smooth pill edges)


RENDERER_VERSION = "white-pink-v2"


def _load_font(size: int):
    font = _FONT_CACHE.get(size)
    if font is not None:
        return font
    for path in _FONT_CANDIDATES:
        try:
            font = ImageFont.truetype(path, size)
            break
        except Exception:
            font = None
    if font is None:
        try:
            font = ImageFont.load_default(size)
        except Exception:
            font = ImageFont.load_default()
    _FONT_CACHE[size] = font
    if len(_FONT_CACHE) == 1:
        print(f"[WORDGRID] renderer={RENDERER_VERSION} font={getattr(font, 'path', 'default')}", flush=True)
    return font


def _render_grid_image(grid, solved_placements, hard: bool) -> bytes:
    rows, cols = len(grid), len(grid[0])
    cell = 52 if hard else 58
    pad = 18
    W, H = cols * cell + pad * 2, rows * cell + pad * 2
    S = _SS

    # 1) white board + thin grid lines (supersampled, downscaled later)
    img = Image.new("RGB", (W * S, H * S), BG_COLOR)
    draw = ImageDraw.Draw(img)
    x0, y0 = pad * S, pad * S
    x1, y1 = (pad + cols * cell) * S, (pad + rows * cell) * S
    lw = max(1, S)  # ~1px after downscale
    for c in range(cols + 1):
        x = (pad + c * cell) * S
        draw.line([(x, y0), (x, y1)], fill=LINE_COLOR, width=lw)
    for r in range(rows + 1):
        y = (pad + r * cell) * S
        draw.line([(x0, y), (x1, y)], fill=LINE_COLOR, width=lw)

    # 2) pink rounded pills for solved words (one merged mask → uniform colour)
    if solved_placements:
        mask = Image.new("L", img.size, 0)
        md = ImageDraw.Draw(mask)
        radius = cell * 0.40 * S
        for placement in solved_placements:
            pts = [((pad + c * cell + cell / 2) * S, (pad + r * cell + cell / 2) * S)
                   for r, c in placement["cells"]]
            if not pts:
                continue
            (ax, ay), (bx, by) = pts[0], pts[-1]
            if len(pts) > 1:
                md.line([(ax, ay), (bx, by)], fill=HILITE_ALPHA, width=int(radius * 2))
            for (px, py) in (pts[0], pts[-1]):
                md.ellipse((px - radius, py - radius, px + radius, py + radius),
                           fill=HILITE_ALPHA)
        pink = Image.new("RGB", img.size, HILITE_COLOR)
        img = Image.composite(pink, img, mask.point(lambda v: v))
        # composite() treats mask as 0-255 blend → v/255 strength, as wanted
        draw = ImageDraw.Draw(img)

    # 3) letters, centred in each cell
    font = _load_font(int(cell * 0.46 * S))
    cap = font.getbbox("H")
    cap_h = cap[3] - cap[1]
    for r in range(rows):
        for c in range(cols):
            ch = str(grid[r][c]).upper()
            bb = font.getbbox(ch)
            cx = (pad + c * cell + cell / 2) * S
            cy = (pad + r * cell + cell / 2) * S
            tx = cx - (bb[0] + bb[2]) / 2
            ty = cy - cap_h / 2 - cap[1]
            draw.text((tx, ty), ch, font=font, fill=TEXT_COLOR)

    img = img.resize((W, H), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()

class WordGridGame:
    def __init__(self, chat_id: int, mode="free", hard=False, wager=0,
                 starter_id=0, starter_name="", **kwargs):
        self.chat_id = int(chat_id)
        self.mode = mode
        self.hard = bool(hard)
        self.wager = int(wager or 0)
        self.starter_id = int(starter_id or 0)
        self.starter_name = starter_name or ""
        self.state = kwargs.get("state", "playing" if mode == "free" else "lobby")
        self.words = list(kwargs.get("words", []))
        self.solved_indices = set(kwargs.get("solved_indices", []))
        self.solved_by = {int(k):int(v) for k,v in kwargs.get("solved_by", {}).items()}
        self.scores = {int(k):int(v) for k,v in kwargs.get("scores", {}).items()}
        self.names = {int(k):v for k,v in kwargs.get("names", {}).items()}
        self.mentions = {int(k):v for k,v in kwargs.get("mentions", {}).items()}
        self.participants = set(int(x) for x in kwargs.get("participants", []))
        self.confirmed = set(int(x) for x in kwargs.get("confirmed", []))
        self.grid = kwargs.get("grid", [])
        self.placements = kwargs.get("placements", [])
        self.message_id = kwargs.get("message_id")
        self.lobby_message_id = kwargs.get("lobby_message_id")
        self.last_activity = kwargs.get("last_activity") or _now()
        self.started_at = kwargs.get("started_at") or _now()
        self.hint_used = set(str(x) for x in kwargs.get("hint_used", []))
        self.auto_hint_sent = bool(kwargs.get("auto_hint_sent", False))
        self.payout_done = bool(kwargs.get("payout_done", False))
        self.created_at = kwargs.get("created_at") or _now()

    def _points_for(self, idx):
        table = POINTS_HARD if self.hard else POINTS_NORMAL
        if len(self.solved_indices) == 0:
            return table["first"]
        if len(self.solved_indices) == len(self.words)-1:
            return table["last"]
        return table["middle"]

    def solve_word(self, idx, user_id, user_name, mention):
        if idx in self.solved_indices:
            return 0
        points = self._points_for(idx)
        uid = int(user_id)
        self.solved_indices.add(idx)
        self.solved_by[idx] = uid
        self.scores[uid] = self.scores.get(uid, 0) + points
        self.names[uid] = user_name
        self.mentions[uid] = mention
        self.last_activity = _now()
        return points

    def all_solved(self):
        return len(self.solved_indices) == len(self.words)

    def is_playing(self):
        return self.state == "playing"

    def to_doc(self):
        return {
            "_id": self.chat_id, "chat_id": self.chat_id, "mode": self.mode,
            "hard": self.hard, "wager": self.wager, "starter_id": self.starter_id,
            "starter_name": self.starter_name, "state": self.state, "words": self.words,
            "solved_indices": list(self.solved_indices),
            "solved_by": {str(k):v for k,v in self.solved_by.items()},
            "scores": {str(k):v for k,v in self.scores.items()},
            "names": {str(k):v for k,v in self.names.items()},
            "mentions": {str(k):v for k,v in self.mentions.items()},
            "participants": list(self.participants), "confirmed": list(self.confirmed),
            "grid": self.grid, "placements": self.placements,
            "message_id": self.message_id, "lobby_message_id": self.lobby_message_id,
            "last_activity": self.last_activity, "started_at": self.started_at,
            "hint_used": list(self.hint_used), "auto_hint_sent": self.auto_hint_sent,
            "payout_done": self.payout_done, "created_at": self.created_at,
        }

ACTIVE_GAMES: dict[int, WordGridGame] = {}

def get_game(chat_id):
    return ACTIVE_GAMES.get(int(chat_id))

def create_game(chat_id, **kwargs):
    game = WordGridGame(chat_id, **kwargs)
    ACTIVE_GAMES[int(chat_id)] = game
    return game

def remove_game(chat_id):
    ACTIVE_GAMES.pop(int(chat_id), None)

async def save_game(game):
    if db is not None:
        await db["wordgrid_games"].replace_one({"_id": game.chat_id}, game.to_doc(), upsert=True)

async def load_games():
    if db is None:
        return
    async for doc in db["wordgrid_games"].find({"state": {"$in":["lobby","playing"]}}):
        doc.pop("_id", None)
        try:
            game = WordGridGame(doc.pop("chat_id"), **doc)
            ACTIVE_GAMES[game.chat_id] = game
        except Exception as exc:
            print(f"[WORDGRID] restore failed: {exc}")

async def delete_saved_game(chat_id):
    if db is not None:
        await db["wordgrid_games"].delete_one({"_id": int(chat_id)})

def check_guess(game, guess):
    guess = guess.strip().upper()
    for i, word in enumerate(game.words):
        if word == guess:
            return i
    return None
