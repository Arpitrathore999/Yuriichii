# --------------------------------------------------------------------------------
#  Elara © 2026
#  core/wordgrid_engine.py — 🧩 WordGrid Engine (Big Word Pool & 3-9 Letters)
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

POINTS_NORMAL = {"first": 3, "middle": 2, "last": 4}
POINTS_HARD   = {"first": 4, "middle": 3, "last": 6}

# Colorful lines for highlights
LINE_COLORS = [
    (220, 50, 50), (50, 130, 220), (50, 200, 50), (230, 150, 50), 
    (150, 50, 220), (50, 200, 200), (220, 50, 180), (180, 180, 50),
    (100, 150, 250), (100, 250, 150), (250, 150, 100), (150, 250, 150)
]

DIRECTIONS = [(0, 1), (1, 0), (1, 1), (1, -1), (0, -1), (-1, 0), (-1, -1), (-1, 1)]

# ── HUGE NORMAL WORD POOL (3 to 8 letters) ──
NORMAL_WORDS_POOL = [
    # 3 Letters
    "CAT", "DOG", "SUN", "RUN", "FLY", "BOX", "CAR", "BUS", "TIN", "WIN", "BAT", "CUP", "PEN", "MAP", "JAR",
    # 4 Letters
    "BIRD", "FISH", "TREE", "MOON", "STAR", "FIRE", "WIND", "RAIN", "SNOW", "GOLD", "TIME", "BOOK", "DOOR", "GAME", "JUMP", "LOVE", "PLAY", "WALK",
    # 5 Letters
    "APPLE", "TIGER", "MONEY", "HOUSE", "WATER", "HAPPY", "WORLD", "MUSIC", "DREAM", "LIGHT", "STONE", "RIVER", "CLOUD", "TRAIN", "PLANT", "CHAIR", "TABLE",
    # 6 Letters
    "DRAGON", "THINGS", "SUMMER", "WINTER", "FLOWER", "ROCKET", "PLANET", "GALAXY", "SCHOOL", "FRIEND", "FAMILY", "MONKEY", "GUITAR", "CASTLE", "FOREST",
    # 7 Letters
    "PLAYING", "TEACHER", "CALLING", "PRIVATE", "FITNESS", "MACHINE", "PICTURE", "JOURNEY", "BALLOON", "CHICKEN", "DIAMOND", "FREEDOM", "HISTORY", "KITCHEN",
    # 8 Letters
    "ELEPHANT", "MOUNTAIN", "SANDWICH", "TREASURE", "UMBRELLA", "BIRTHDAY", "COMPUTER", "VACATION", "SURPRISE", "TOGETHER", "TOMORROW", "QUESTION", "BEAUTIFUL"
]

# ── HUGE HARD WORD POOL (4 to 9 letters) ──
HARD_WORDS_POOL = [
    # 4 Letters
    "STUN", "THUS", "FROM", "GRIP", "ADAPT", "HACK", "BRICK", "FROST", "THING", "THONG", "MYTH", "RIFT", "VEIL", "ZONE", "ECHO",
    # 5 Letters
    "ABYSS", "QUIRK", "ZEPHYR", "HYPER", "TOXIC", "VIVID", "OZONE", "KARMA", "LYRIC", "NYMPH", "PRISM", "QUERY", "RHYME", "SUEDE", "TWIXT",
    # 6 Letters
    "CRYSTAL", "PHANTOM", "PUZZLE", "MYSTIC", "SHADOW", "SPIRIT", "ZOMBIE", "VAMPIRE", "WIZARD", "KNIGHT", "CIPHER", "GALAXY", "NEBULA", "OXYGEN", "ZIGZAG",
    # 7 Letters
    "HARDCORE", "ABYSSAL", "QUIXOTIC", "LABYRINTH", "ECLIPSE", "ELIXIR", "FOSSIL", "GLACIER", "HYBRID", "JIGSAW", "KINETIC", "OBELISK", "QUANTUM", "RHOMBUS", "SPHINX",
    # 8 Letters
    "ASTRONAUT", "METEORITE", "PARALLAX", "SYMBIOSIS", "TELESCOPE", "VORTEXES", "WEREWOLF", "CHRONICLE", "DYNAMICS", "EUPHORIA", "FRACTURE", "GRAVITY", "HOLOGRAM",
    # 9 Letters
    "ADVENTURE", "BEAUTIFUL", "CROCODILE", "CHOCOLATE", "BUTTERFLY", "CATASTROPHE", "DANGEROUS", "EVANESCENT", "FASCINATING", "HYPOTHESIS", "ILLUMINATE", "JUGGERNAUT", "LABORATORY"
]

def _pick_words(hard: bool) -> list[str]:
    pool = [w.upper() for w in (HARD_WORDS_POOL if hard else NORMAL_WORDS_POOL)]
    
    # Normal: 3 to 8, Hard: 4 to 9
    if hard:
        lens_needed = [4, 4, 5, 5, 5, 6, 6, 6, 7, 7, 8, 8, 9, 9]
    else:
        lens_needed = [3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8]
        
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
                selected.append(random.choice([w for w in pool if w not in selected]))
            
    random.shuffle(selected)
    return selected[:14] # 14 words per round for more challenge

def _make_grid(words: list[str], hard: bool) -> tuple[list[list[str]], list[dict]]:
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
                    ok = False; break
                cells.append((r, c))
                
            if not ok: continue
            
            for i, ch in enumerate(word):
                r, c = row + dr * i, col + dc * i
                grid[r][c] = ch
                
            placements.append({"word": word.upper(), "cells": cells})
            placed = True
            break
            
    for r in range(rows):
        for c in range(cols):
            if grid[r][c] == "":
                grid[r][c] = random.choice("abcdefghijklmnopqrstuvwxyz")
                
    return grid, placements

def _render_grid_image(grid: list[list[str]], solved_placements: list[dict], hard: bool) -> bytes:
    cell_size = 65 if hard else 75
    padding = 20
    rows = len(grid)
    cols = len(grid[0])
    
    w = cols * cell_size + padding * 2
    h = rows * cell_size + padding * 2
    
    img = Image.new("RGB", (w, h), (10, 10, 10))
    draw = ImageDraw.Draw(img)
    
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 38)
    except:
        font = ImageFont.load_default()

    # Draw Colorful Highlights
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
        
        draw.line([(x0, y0), (x1, y1)], fill=color, width=int(cell_size*0.75), joint="curve")

    # Draw Grid & Letters
    for r in range(rows):
        for c in range(cols):
            x0 = padding + c * cell_size
            y0 = padding + r * cell_size
            x1 = x0 + cell_size
            y1 = y0 + cell_size
            
            draw.rectangle([x0, y0, x1, y1], outline=(200, 200, 200), width=2)
            
            ch = grid[r][c].upper()
            bbox = draw.textbbox((0, 0), ch, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            
            tx = x0 + (cell_size - tw) / 2
            ty = y0 + (cell_size - th) / 2 - 8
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
        self.state = "playing" if mode == "free" else "lobby"
        self.words: list[str] = []
        self.solved_indices: set[int] = set()
        self.solved_by: dict[int, int] = {} # To track who guessed the word
        self.scores: dict[int, int] = {}
        self.names: dict[int, str] = {}
        self.mentions: dict[int, str] = {}
        self.participants: set[int] = set()
        self.grid: list[list[str]] = []
        self.placements: list[dict] = []
        self.message_id: Optional[int] = None
        self.last_activity = datetime.now(timezone.utc)

    def solve_word(self, idx: int, user_id: int, user_name: str, mention: str) -> bool:
        if idx in self.solved_indices: return False
        if user_id not in self.scores:
            self.scores[user_id] = 0
            self.names[user_id] = user_name
            self.mentions[user_id] = mention
        points = self._points_for(idx)
        self.solved_indices.add(idx)
        self.solved_by[idx] = user_id
        self.scores[user_id] += points
        self.last_activity = datetime.now(timezone.utc)
        return True

    def _points_for(self, idx: int) -> int:
        table = POINTS_HARD if self.hard else POINTS_NORMAL
        if idx == 0: return table["first"]
        if len(self.solved_indices) == len(self.words) - 1: return table["last"]
        return table["middle"]

    def all_solved(self) -> bool: return len(self.solved_indices) >= len(self.words)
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
        if w.lower() == guess: return i
    return None
