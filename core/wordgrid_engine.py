# --------------------------------------------------------------------------------
#  Elara © 2026
#  core/wordgrid_engine.py — 🧩 WordGrid Engine (UI Match)
# --------------------------------------------------------------------------------

from __future__ import annotations
import asyncio
import io
import random
from datetime import datetime, timezone
from typing import Optional

from PIL import Image, ImageDraw, ImageFont
from database.mongo import db

ELARA_BOT_ID = 8899359004
TAX_PERCENT = 0.10
HINT_COST = 500
JOIN_SECONDS = 120
INACTIVITY_HINT_SECONDS = 600
INACTIVITY_END_SECONDS = 1800
WORDS_PER_ROUND = 10

POINTS_NORMAL = {"first": 3, "middle": 2, "last": 4}
POINTS_HARD   = {"first": 4, "middle": 3, "last": 6}

GRID_ROWS = 10
GRID_COLS = 10
DIRECTIONS = [(0, 1), (1, 0), (1, 1), (1, -1), (0, -1), (-1, 0), (-1, -1), (-1, 1)]

WORDS_FREE = [
    "wan", "die", "vast", "grip", "cave", "mayor", "prices", "fitness", "calling", "private",
    "apple", "tiger", "money", "house", "water", "happy", "world", "music", "dream", "light"
]

WORDS_HARD = [
    "stun", "thus", "from", "grip", "adapt", "hack", "brick", "frost", "thing", "thong",
    "school", "spring", "crystal", "hardcore", "abyssal", "quixotic", "labyrinth"
]

def _make_grid(words: list[str], hard: bool = False) -> list[list[str]]:
    grid = [["" for _ in range(GRID_COLS)] for _ in range(GRID_ROWS)]
    placements = []
    for word in words:
        placed = False
        for _ in range(500):
            direction = random.choice(DIRECTIONS)
            dr, dc = direction
            row, col = random.randint(0, GRID_ROWS - 1), random.randint(0, GRID_COLS - 1)
            end_r, end_c = row + dr * (len(word) - 1), col + dc * (len(word) - 1)
            if not (0 <= end_r < GRID_ROWS and 0 <= end_c < GRID_COLS):
                continue
            ok = True
            cells = []
            for i, ch in enumerate(word):
                r, c = row + dr * i, col + dc * i
                if grid[r][c] != "" and grid[r][c] != ch:
                    ok = False; break
                cells.append((r, c))
            if not ok: continue
            for i, ch in enumerate(word):
                r, c = row + dr * i, col + dc * i
                grid[r][c] = ch
            placements.append({"word": word, "cells": cells})
            placed = True
            break
    for r in range(GRID_ROWS):
        for c in range(GRID_COLS):
            if grid[r][c] == "":
                grid[r][c] = random.choice("abcdefghijklmnopqrstuvwxyz")
    return grid, placements

def _render_grid_image(grid: list[list[str]], solved_placements: list[dict], hard: bool) -> bytes:
    cell = 60
    pad = 20
    w = pad * 2 + cell * GRID_COLS
    h = pad * 2 + cell * GRID_ROWS

    img = Image.new("RGB", (w, h), (15, 20, 30))
    draw = ImageDraw.Draw(img)

    try:
        cell_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 28)
    except:
        cell_font = ImageFont.load_default()

    # Draw solved words highlights
    for p in solved_placements:
        cells = p["cells"]
        r0, c0 = cells[0]
        r1, c1 = cells[-1]
        x0, y0 = pad + c0 * cell + cell/2, pad + r0 * cell + cell/2
        x1, y1 = pad + c1 * cell + cell/2, pad + r1 * cell + cell/2
        draw.line([(x0, y0), (x1, y1)], fill=(255, 100, 100, 128), width=30)

    # Draw cells
    for r in range(GRID_ROWS):
        for c in range(GRID_COLS):
            x0, y0 = pad + c * cell, pad + r * cell
            draw.rectangle([x0, y0, x0 + cell, y0 + cell], outline=(50, 60, 80), width=2)
            ch = grid[r][c].upper()
            bbox = draw.textbbox((0, 0), ch, font=cell_font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            draw.text((x0 + (cell - tw)/2, y0 + (cell - th)/2 - 4), ch, fill=(255, 255, 255), font=cell_font)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()

class WordGridGame:
    def __init__(self, chat_id: int, mode: str, hard: bool, wager: int = 0, starter_id: int = 0, starter_name: str = ""):
        self.chat_id = int(chat_id)
        self.mode = mode
        self.hard = hard
        self.wager = int(wager)
        self.starter_id = int(starter_id)
        self.starter_name = starter_name
        self.state = "lobby" if mode == "wager" else "playing"
        self.words: list[str] = []
        self.solved_indices: set[int] = set()
        self.scores: dict[int, int] = {}
        self.names: dict[int, str] = {}
        self.mentions: dict[int, str] = {}
        self.participants: set[int] = set()
        self.entry_fee = wager
        self.grid: list[list[str]] = []
        self.placements: list[dict] = []
        self.message_id: Optional[int] = None
        self.timer_task: Optional[asyncio.Task] = None
        self.last_activity = datetime.now(timezone.utc)
        self.hint_given_auto = False

    def solve_word(self, idx: int, user_id: int, user_name: str, mention: str) -> bool:
        if idx in self.solved_indices: return False
        if user_id not in self.scores:
            self.scores[user_id] = 0
            self.names[user_id] = user_name
            self.mentions[user_id] = mention
        points = self._points_for(idx)
        self.solved_indices.add(idx)
        self.scores[user_id] += points
        self.last_activity = datetime.now(timezone.utc)
        self.hint_given_auto = False
        return True

    def _points_for(self, idx: int) -> int:
        table = POINTS_HARD if self.hard else POINTS_NORMAL
        if idx == 0: return table["first"]
        if len(self.solved_indices) == WORDS_PER_ROUND - 1: return table["last"]
        return table["middle"]

    def all_solved(self) -> bool: return len(self.solved_indices) >= WORDS_PER_ROUND
    def is_playing(self) -> bool: return self.state == "playing"

ACTIVE_GAMES: dict[int, WordGridGame] = {}
def get_game(chat_id: int) -> Optional[WordGridGame]: return ACTIVE_GAMES.get(int(chat_id))
def create_game(chat_id: int, **kwargs) -> WordGridGame:
    g = WordGridGame(chat_id, **kwargs)
    ACTIVE_GAMES[int(chat_id)] = g
    return g
def remove_game(chat_id: int): ACTIVE_GAMES.pop(int(chat_id), None)

def check_guess(game: WordGridGame, guess: str) -> Optional[int]:
    guess = guess.lower().strip()
    for i, w in enumerate(game.words):
        if i not in game.solved_indices and w.lower() == guess: return i
    return None

# Database wrappers (stats, persist, etc.) remain same as before
