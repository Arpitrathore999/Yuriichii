# --------------------------------------------------------------------------------
#  Elara © 2026
#  core/wordgrid_engine.py — 🧩 WordGrid Engine (Exact Match: 8x8 Normal, 10x10 Hard)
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
HINT_COST = 500
JOIN_SECONDS = 120
INACTIVITY_HINT_SECONDS = 600
INACTIVITY_END_SECONDS = 1800
WORDS_PER_ROUND = 10

POINTS_NORMAL = {"first": 3, "middle": 2, "last": 4}
POINTS_HARD   = {"first": 4, "middle": 3, "last": 6}

# Normal mode: 8x8 (Mixed 3-7 letters)
NORMAL_WORDS_POOL = [
    "WAN", "DIE", "VAST", "GRIP", "CAVE", "MAYOR", "PRICES", "FITNESS", "CALLING", "PRIVATE", 
    "BAT", "TIN", "WIN", "TREE", "TIGER", "DRAGON", "THINGS", "SUMMER", "PLAYING", "TEACHER",
    "CAT", "DOG", "SUN", "MOON", "STAR", "CLOUD", "PLANET", "GALAXY", "UNIVERSE", "HORIZON",
    "BOX", "CAR", "BUS", "TRAIN", "PLANE", "ROCKET", "SPACESHIP", "ASTRONAUT", "GRAVITY", "ORBIT",
]

# Hard mode: 10x10 (Mixed 4-8 letters, harder words)
HARD_WORDS_POOL = [
    "STUN", "THUS", "FROM", "GRIP", "ADAPT", "HACKS", "BRICK", "FROST", "THING", "THONG", 
    "SCHOOL", "SPRING", "CRYSTAL", "HARDCORE", "ABYSSAL", "QUIXOTIC", "LABYRINTH", 
    "WIZARD", "KNIGHT", "DRAGON", "CASTLE", "FOREST", "PLANET", "ROCKET", "VOLCANO",
    "PUZZLE", "MYSTIC", "SHADOW", "SPIRIT", "GHOST", "ZOMBIE", "VAMPIRE", "WEREWOLF",
    "PHANTOM", "GALAXY", "NEBULA", "COMET", "ASTEROID", "METEOR", "ECLIPSE", "HORIZON"
]

# Colors for highlighting words (screenshot style)
LINE_COLORS = [
    (180, 100, 100), (100, 180, 100), (100, 100, 180), 
    (180, 180, 100), (100, 180, 180), (180, 100, 180),
    (150, 120, 80), (120, 150, 80), (80, 150, 120), (120, 80, 150)
]

DIRECTIONS = [(0, 1), (1, 0), (1, 1), (1, -1), (0, -1), (-1, 0), (-1, -1), (-1, 1)]

def _pick_words(hard: bool) -> list[str]:
    pool = [w.upper() for w in (HARD_WORDS_POOL if hard else NORMAL_WORDS_POOL)]
    lens_needed = [4, 4, 4, 4, 4, 5, 5, 5, 6, 8] if hard else [3, 3, 4, 4, 4, 5, 5, 6, 6, 7]
    selected = []
    
    for l in lens_needed:
        matches = [w for w in pool if len(w) == l and w not in selected]
        if matches:
            selected.append(random.choice(matches))
        else:
            fallback = [w for w in pool if len(w) == l and w not in selected]
            if fallback:
                selected.append(random.choice(fallback))
            else:
                # Any word if exact length not found
                selected.append(random.choice([w for w in pool if w not in selected]))
                
    # Pad if less than 10
    while len(selected) < 10:
        selected.append(random.choice(pool))
    return selected[:10]

def _make_grid(words: list[str], hard: bool) -> list[list[str]]:
    rows = 10 if hard else 8
    cols = 10 if hard else 8
    grid = [["" for _ in range(cols)] for _ in range(rows)]
    placements = []
    
    for word in words:
        placed = False
        for _ in range(1000):
            direction = random.choice(DIRECTIONS)
            dr, dc = direction
            row, col = random.randint(0, rows - 1), random.randint(0, cols - 1)
            end_r, end_c = row + dr * (len(word) - 1), col + dc * (len(word) - 1)
            
            if not (0 <= end_r < rows and 0 <= end_c < cols):
                continue
                
            ok = True
            cells = []
            for i, ch in enumerate(word):
                r, c = row + dr * i, col + dc * i
                if grid[r][c] != "" and grid[r][c] != ch:
                    ok = False
                    break
                cells.append((r, c))
                
            if not ok: continue
            
            for i, ch in enumerate(word):
                r, c = row + dr * i, col + dc * i
                grid[r][c] = ch
                
            placements.append({"word": word.upper(), "cells": cells})
            placed = True
            break
            
    # Fill empty
    for r in range(rows):
        for c in range(cols):
            if grid[r][c] == "":
                grid[r][c] = random.choice("abcdefghijklmnopqrstuvwxyz")
                
    return grid, placements

def _render_grid_image(grid: list[list[str]], solved_placements: list[dict], hard: bool) -> bytes:
    cell_size = 50 if hard else 60 # Smaller cells for 10x10
    padding = 15
    rows = len(grid)
    cols = len(grid[0])
    
    w = cols * cell_size + padding * 2
    h = rows * cell_size + padding * 2
    
    img = Image.new("RGB", (w, h), (12, 12, 12)) # Dark background
    draw = ImageDraw.Draw(img)
    
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 28 if hard else 32)
    except:
        font = ImageFont.load_default()

    # Draw highlights (lines under/over letters)
    for i, p in enumerate(solved_placements):
        cells = p["cells"]
        if not cells: continue
        
        color = LINE_COLORS[i % len(LINE_COLORS)]
        
        r0, c0 = cells[0]
        r1, c1 = cells[-1]
        
        x0 = padding + c0 * cell_size + cell_size/2
        y0 = padding + r0 * cell_size + cell_size/2
        x1 = padding + c1 * cell_size + cell_size/2
        y1 = padding + r1 * cell_size + cell_size/2
        
        # Draw thick line
        draw.line([(x0, y0), (x1, y1)], fill=color, width=int(cell_size*0.8))

    # Draw grid cells
    for r in range(rows):
        for c in range(cols):
            x0 = padding + c * cell_size
            y0 = padding + r * cell_size
            x1 = x0 + cell_size
            y1 = y0 + cell_size
            
            # Cell border
            draw.rectangle([x0, y0, x1, y1], outline=(50, 50, 50), width=2)
            
            # Letter
            ch = grid[r][c].upper()
            bbox = draw.textbbox((0, 0), ch, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            
            tx = x0 + (cell_size - tw) / 2
            ty = y0 + (cell_size - th) / 2 - 4
            draw.text((tx, ty), ch, fill=(255, 255, 255), font=font)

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
