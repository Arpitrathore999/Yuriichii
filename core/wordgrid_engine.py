# Elara © 2026 — WordGrid engine
from __future__ import annotations

import io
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

def _render_grid_image(grid, solved_placements, hard: bool) -> bytes:
    cell = 62 if hard else 68
    pad = 18
    rows, cols = len(grid), len(grid[0])
    img = Image.new("RGB", (cols*cell+pad*2, rows*cell+pad*2), (14,17,25))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 30)
    except Exception:
        font = ImageFont.load_default()
    for i, placement in enumerate(solved_placements):
        points = [(pad+c*cell+cell/2, pad+r*cell+cell/2) for r,c in placement["cells"]]
        if len(points) > 1:
            draw.line(points, fill=LINE_COLORS[i % len(LINE_COLORS)], width=int(cell*.72))
    for r in range(rows):
        for c in range(cols):
            x, y = pad+c*cell, pad+r*cell
            draw.rectangle((x,y,x+cell,y+cell), outline=(115,125,145), width=2)
            ch = str(grid[r][c]).upper()
            b = draw.textbbox((0,0), ch, font=font)
            draw.text((x+(cell-(b[2]-b[0]))/2, y+(cell-(b[3]-b[1]))/2-4),
                      ch, font=font, fill=(250,250,255))
    out = io.BytesIO()
    img.save(out, "PNG")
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
