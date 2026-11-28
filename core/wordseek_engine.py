# --------------------------------------------------------------------------------
#  Elara © 2026
#  core/wordseek_engine.py — 🎯 WordSeek Game Engine
#  Big dictionary (370k+ words) with auto-download + cache
# --------------------------------------------------------------------------------

from __future__ import annotations

import asyncio
import os
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from database.mongo import db


# ── Constants ──
MAX_ATTEMPTS = 30
WORD_LENGTHS = (4, 5, 6, 7, 8, 9, 10)
BASE_SCORE = {4: 20, 5: 25, 6: 30, 7: 35, 8: 40, 9: 45, 10: 50}
ATTEMPT_BONUS_DIVISOR = 2
HINT_PENALTY = 5

TILE_GREEN = "🟩"
TILE_YELLOW = "🟨"
TILE_RED = "🟥"

# Per-game locks
_GAME_LOCKS: dict = {}


def _game_lock(chat_id: int) -> asyncio.Lock:
    lock = _GAME_LOCKS.get(int(chat_id))
    if lock is None:
        lock = asyncio.Lock()
        _GAME_LOCKS[int(chat_id)] = lock
    return lock


def _now():
    return datetime.now(timezone.utc)


# ══════════════════════════════════════════════════════════════════════════════
#  BIG DICTIONARY SYSTEM
# ══════════════════════════════════════════════════════════════════════════════

DATA_DIR = Path("data")
WORDS_FILE = DATA_DIR / "wordseek_words.txt"
WORDS_URL = "https://raw.githubusercontent.com/dwyl/english-words/master/words_alpha.txt"

_VALID_WORDS: dict[int, set] = {n: set() for n in WORD_LENGTHS}
_ANSWER_POOL: dict[int, list] = {n: [] for n in WORD_LENGTHS}
_DICT_LOADED = False
_DICT_LOADING_LOCK = asyncio.Lock()


# Curated answer pool — common, playable words (used as answers / fallback)
_CURATED_ANSWERS = {
    4: [
        "able", "acid", "aged", "also", "area", "army", "away", "baby", "back", "ball",
        "band", "bank", "base", "bath", "bear", "beat", "been", "beer", "bell", "belt",
        "best", "bike", "bird", "blow", "blue", "boat", "body", "bomb", "bond", "bone",
        "book", "boom", "born", "boss", "both", "bowl", "bulk", "burn", "bush", "busy",
        "cake", "call", "calm", "came", "camp", "card", "care", "case", "cash", "cast",
        "cell", "chat", "chip", "city", "club", "coal", "coat", "code", "cold", "come",
        "cook", "cool", "cope", "copy", "core", "cost", "crew", "crop", "dark", "data",
        "date", "dawn", "days", "dead", "deal", "dean", "dear", "debt", "deep", "deny",
        "desk", "dial", "died", "diet", "disc", "disk", "does", "done", "door", "dose",
        "down", "draw", "drew", "drop", "drug", "dual", "duke", "dust", "duty", "each",
        "earn", "ease", "east", "easy", "edge", "else", "even", "ever", "evil", "exit",
        "face", "fact", "fail", "fair", "fall", "farm", "fast", "fate", "fear", "feed",
        "feel", "feet", "fell", "felt", "file", "fill", "film", "find", "fine", "fire",
        "firm", "fish", "five", "flat", "flow", "food", "foot", "ford", "form", "fort",
        "four", "free", "from", "fuel", "full", "fund", "gain", "game", "gate", "gave",
        "gear", "gene", "gift", "girl", "give", "glad", "goal", "goes", "gold", "golf",
        "gone", "good", "gray", "grew", "grey", "grow", "gulf", "hair", "half", "hall",
        "hand", "hang", "hard", "harm", "hate", "have", "head", "hear", "heat", "held",
        "hell", "help", "here", "hero", "high", "hill", "hire", "hold", "hole", "holy",
        "home", "hope", "host", "hour", "huge", "hung", "hunt", "hurt", "idea", "inch",
        "into", "iron", "item", "jack", "jane", "jean", "john", "join", "jump", "june",
        "jury", "just", "keen", "keep", "kent", "kept", "kick", "kill", "kind", "king",
        "knee", "knew", "know", "lack", "lady", "laid", "lake", "land", "lane", "last",
        "late", "lead", "left", "less", "life", "lift", "like", "line", "link", "list",
        "live", "load", "loan", "lock", "long", "look", "lord", "lose", "loss", "lost",
        "love", "luck", "made", "mail", "main", "make", "male", "many", "mark", "mass",
        "matt", "meal", "mean", "meat", "meet", "menu", "mere", "mike", "mile", "milk",
        "mill", "mind", "mine", "miss", "mode", "mood", "moon", "more", "most", "move",
        "much", "must", "name", "navy", "near", "neck", "need", "news", "next", "nice",
        "nick", "nine", "none", "nose", "note", "okay", "once", "only", "onto", "open",
        "oral", "over", "pace", "pack", "page", "paid", "pain", "pair", "palm", "park",
        "part", "pass", "past", "path", "peak", "pick", "pink", "pipe", "plan", "play",
        "plot", "plug", "plus", "poem", "poet", "pole", "poll", "pool", "poor", "port",
        "post", "pull", "pure", "push", "race", "rail", "rain", "rank", "rare", "rate",
        "read", "real", "rear", "rely", "rent", "rest", "rice", "rich", "ride", "ring",
        "rise", "risk", "road", "rock", "role", "roll", "roof", "room", "root", "rose",
        "rule", "rush", "safe", "said", "sale", "salt", "same", "sand", "save", "seat",
        "seed", "seek", "seem", "seen", "self", "sell", "send", "sent", "sept", "ship",
        "shop", "shot", "show", "shut", "sick", "side", "sign", "silk", "sing", "sink",
        "site", "size", "skin", "slip", "slow", "snow", "soft", "soil", "sold", "sole",
        "some", "song", "soon", "sort", "soul", "spot", "star", "stay", "step", "stop",
        "such", "suit", "sure", "take", "tale", "talk", "tall", "tank", "tape", "task",
        "team", "tear", "tell", "tend", "term", "test", "text", "than", "that", "them",
        "then", "they", "thin", "this", "thus", "till", "time", "tiny", "told", "toll",
        "tone", "took", "tool", "tour", "town", "tree", "trip", "true", "turn", "twin",
        "type", "unit", "upon", "used", "user", "vary", "vast", "very", "vice", "view",
        "vote", "wage", "wait", "wake", "walk", "wall", "want", "ward", "warm", "warn",
        "wash", "wave", "ways", "weak", "wear", "week", "well", "went", "were", "west",
        "what", "when", "whom", "wide", "wife", "wild", "will", "wind", "wine", "wing",
        "wire", "wise", "wish", "with", "wood", "word", "wore", "work", "yard", "yeah",
        "year", "your", "zero", "zone",
    ],
    5: [
        "about", "above", "abuse", "actor", "acute", "admit", "adopt", "adult", "after",
        "again", "agent", "agree", "ahead", "alarm", "album", "alert", "alike", "alive",
        "allow", "alone", "along", "alter", "among", "anger", "angle", "angry", "apart",
        "apple", "apply", "arena", "argue", "arise", "array", "aside", "asset", "audio",
        "audit", "avoid", "award", "aware", "badly", "baker", "bases", "basic", "basis",
        "beach", "began", "begin", "begun", "being", "below", "bench", "birth", "black",
        "blame", "blind", "block", "blood", "board", "boost", "booth", "bound", "brain",
        "brand", "bread", "break", "breed", "brief", "bring", "broad", "broke", "brown",
        "build", "built", "buyer", "catch", "cause", "chain", "chair", "chaos", "charm",
        "chart", "chase", "cheap", "check", "chest", "chief", "child", "china", "chose",
        "civil", "claim", "class", "clean", "clear", "click", "climb", "clock", "close",
        "cloud", "coach", "coast", "could", "count", "court", "cover", "craft", "crash",
        "cream", "crime", "cross", "crowd", "crown", "curve", "cycle", "daily", "dance",
        "dated", "dealt", "death", "debut", "delay", "depth", "doing", "doubt", "dozen",
        "draft", "drama", "drawn", "dream", "dress", "drill", "drink", "drive", "drove",
        "dying", "eager", "early", "earth", "eight", "elite", "empty", "enemy", "enjoy",
        "enter", "entry", "equal", "error", "event", "every", "exact", "exist", "extra",
        "faith", "false", "fault", "fiber", "field", "fifth", "fifty", "fight", "final",
        "first", "fixed", "flash", "fleet", "floor", "fluid", "focus", "force", "forth",
        "forty", "forum", "found", "frame", "frank", "fraud", "fresh", "front", "fruit",
        "fully", "funny", "giant", "given", "glass", "globe", "going", "grace", "grade",
        "grand", "grant", "grass", "great", "green", "gross", "group", "grown", "guard",
        "guess", "guest", "guide", "happy", "heart", "heavy", "hence", "horse", "hotel",
        "house", "human", "ideal", "image", "index", "inner", "input", "issue", "japan",
        "joint", "judge", "known", "label", "large", "laser", "later", "laugh", "layer",
        "learn", "lease", "least", "leave", "legal", "level", "light", "limit", "links",
        "lives", "local", "logic", "loose", "lower", "lucky", "lunch", "lying", "magic",
        "major", "maker", "march", "match", "maybe", "mayor", "meant", "media", "metal",
        "might", "minor", "minus", "mixed", "model", "money", "month", "moral", "motor",
        "mount", "mouse", "mouth", "movie", "music", "needs", "never", "newly", "night",
        "noise", "north", "noted", "novel", "nurse", "occur", "ocean", "offer", "often",
        "order", "other", "ought", "outer", "owner", "paint", "panel", "paper", "party",
        "peace", "phase", "phone", "photo", "piece", "pilot", "pitch", "place", "plain",
        "plane", "plant", "plate", "point", "pound", "power", "press", "price", "pride",
        "prime", "print", "prior", "prize", "proof", "proud", "prove", "queen", "quick",
        "quiet", "quite", "radio", "raise", "range", "rapid", "ratio", "reach", "ready",
        "refer", "right", "rival", "river", "robin", "rough", "round", "route", "royal",
        "rural", "scale", "scene", "scope", "score", "sense", "serve", "seven", "shall",
        "shape", "share", "sharp", "sheet", "shelf", "shell", "shift", "shine", "shirt",
        "shock", "shoot", "short", "shown", "sight", "since", "sixth", "sixty", "sized",
        "skill", "sleep", "slide", "small", "smart", "smile", "smith", "smoke", "solid",
        "solve", "sorry", "sound", "south", "space", "spare", "speak", "speed", "spend",
        "spent", "split", "spoke", "sport", "staff", "stage", "stake", "stand", "start",
        "state", "steam", "steel", "stick", "still", "stock", "stone", "stood", "store",
        "storm", "story", "strip", "stuck", "study", "stuff", "style", "sugar", "suite",
        "super", "sweet", "table", "taken", "taste", "taxes", "teach", "teeth", "thank",
        "theft", "their", "theme", "there", "these", "thick", "thing", "think", "third",
        "those", "three", "threw", "throw", "tight", "times", "tired", "title", "today",
        "topic", "total", "touch", "tough", "tower", "track", "trade", "train", "treat",
        "trend", "trial", "tried", "tries", "truck", "truly", "trust", "truth", "twice",
        "under", "undue", "union", "unity", "until", "upper", "upset", "urban", "usage",
        "usual", "valid", "value", "video", "virus", "visit", "vital", "voice", "waste",
        "watch", "water", "wheel", "where", "which", "while", "white", "whole", "whose",
        "woman", "women", "world", "worry", "worse", "worst", "worth", "would", "wound",
        "write", "wrong", "wrote", "young", "youth",
    ],
    6: [
        "abroad", "accept", "access", "accuse", "across", "action", "active", "actual",
        "advice", "advise", "affair", "affect", "afford", "afraid", "agency", "agenda",
        "almost", "always", "amount", "animal", "annual", "answer", "anyone", "anyway",
        "appeal", "appear", "around", "arrive", "artist", "aspect", "assess", "assist",
        "assume", "assure", "attach", "attack", "attend", "author", "autumn", "avenue",
        "backed", "barely", "battle", "beauty", "became", "become", "before", "behalf",
        "behind", "belief", "belong", "beside", "better", "beyond", "bishop", "bitter",
        "blamed", "border", "boring", "borrow", "bottom", "bought", "branch", "brands",
        "breach", "breath", "bridge", "bright", "brings", "broken", "broker", "budget",
        "bureau", "butter", "button", "buying", "camera", "campus", "canada", "cancel",
        "cancer", "candle", "carbon", "career", "caring", "castle", "casual", "caught",
        "cellar", "center", "centre", "chance", "change", "charge", "choice", "choose",
        "chosen", "church", "circle", "client", "closed", "closer", "coffee", "column",
        "combat", "coming", "common", "comply", "copper", "corner", "costly", "cotton",
        "county", "couple", "course", "covers", "create", "credit", "crisis", "critic",
        "custom", "damage", "danger", "dealer", "debate", "decade", "decent", "decide",
        "deeply", "defeat", "defend", "define", "degree", "demand", "depend", "deploy",
        "deputy", "derive", "desire", "detail", "detect", "device", "differ", "dinner",
        "direct", "doctor", "dollar", "domain", "double", "driven", "driver", "during",
        "easily", "eating", "editor", "effect", "effort", "eighth", "either", "emerge",
        "empire", "employ", "enable", "ending", "energy", "engage", "engine", "enough",
        "ensure", "entire", "entity", "equity", "escape", "estate", "ethnic", "exceed",
        "except", "excess", "expand", "expect", "expert", "export", "extend", "extent",
        "fabric", "factor", "fairly", "fallen", "family", "famous", "father", "fellow",
        "female", "figure", "filter", "finish", "fiscal", "flower", "flying", "follow",
        "forced", "forest", "forget", "formal", "format", "former", "foster", "fought",
        "fourth", "french", "friend", "future", "garden", "gather", "gender", "gentle",
        "german", "giving", "global", "glitch", "golden", "ground", "growth", "guilty",
        "handed", "handle", "happen", "hardly", "headed", "health", "hearing", "heavily",
        "height", "hidden", "holder", "honest", "impact", "import", "impose", "income",
        "indeed", "injury", "inside", "intact", "intend", "intent", "invest", "island",
        "itself", "jersey", "killed", "labour", "latest", "latter", "launch", "lawyer",
        "leader", "league", "leaves", "legacy", "length", "lesson", "letter", "likely",
        "linked", "liquid", "listen", "little", "living", "losing", "mainly", "making",
        "manage", "manner", "manual", "margin", "marine", "marked", "market", "master",
        "matter", "mature", "medium", "member", "memory", "mental", "merely", "merger",
        "method", "middle", "mighty", "mining", "minute", "mirror", "mobile", "modern",
        "modest", "module", "moment", "morning", "mother", "motion", "murder", "museum",
        "mutual", "myself", "narrow", "nation", "native", "nature", "nearby", "nearly",
        "nights", "nobody", "normal", "notice", "notion", "number", "object", "obtain",
        "office", "offset", "online", "option", "orange", "orders", "origin", "others",
        "output", "packed", "parent", "partly", "patent", "people", "period", "permit",
        "person", "phrase", "picked", "planet", "player", "please", "plenty", "pocket",
        "poetry", "police", "policy", "poorly", "postal", "potato", "powder", "praise",
        "prayer", "prefer", "pretty", "prince", "prison", "profit", "proper", "proven",
        "public", "pursue", "puzzle", "racial", "random", "rarely", "rather", "rating",
        "reader", "really", "reason", "recall", "recent", "record", "reduce", "reform",
        "regard", "regime", "region", "regret", "reject", "relate", "relief", "remain",
        "remote", "remove", "repair", "repeat", "report", "rescue", "resign", "resist",
        "resort", "result", "resume", "retail", "retain", "retire", "return", "reveal",
        "review", "reward", "rhythm", "riding", "rights", "robust", "rocket", "ruling",
        "safety", "salary", "sample", "saving", "saying", "scheme", "school", "screen",
        "script", "search", "season", "second", "secret", "sector", "secure", "select",
        "seller", "senior", "senses", "series", "server", "settle", "severe", "sexual",
        "should", "signal", "silent", "silver", "simple", "simply", "singer", "single",
        "sister", "slight", "smooth", "social", "solely", "sought", "source", "soviet",
        "speech", "spirit", "spread", "spring", "square", "stable", "status", "steady",
        "stereo", "stolen", "strain", "stream", "street", "stress", "strict", "strike",
        "string", "strong", "struck", "studio", "submit", "sudden", "suffer", "summer",
        "supply", "surely", "survey", "switch", "symbol", "system", "tablet", "tackle",
        "target", "taught", "temple", "tender", "tennis", "theory", "thirty", "though",
        "thread", "threat", "throat", "thrown", "ticket", "timber", "tissue", "tongue",
        "toward", "travel", "treaty", "trying", "twelve", "twenty", "unable", "unfair",
        "unique", "united", "unlike", "update", "useful", "valley", "vanish", "vendor",
        "versus", "victim", "viewer", "virtue", "vision", "volume", "walker", "warmth",
        "wealth", "weapon", "weekly", "weight", "whilst", "window", "winner", "winter",
        "wisdom", "within", "wonder", "wooden", "worker", "worthy", "writer", "yellow",
    ],
    7: [
        "ability", "absence", "academy", "account", "achieve", "address", "advance",
        "airport", "already", "ancient", "another", "anxiety", "applied", "arrange",
        "article", "attempt", "balance", "banking", "barrier", "battery", "because",
        "believe", "benefit", "between", "brother", "brought", "capital", "careful",
        "central", "century", "certain", "chamber", "channel", "chapter", "charity",
        "chinese", "chronic", "circuit", "classes", "classic", "climate", "closing",
        "collect", "college", "combine", "command", "comment", "company", "compare",
        "compete", "complex", "concept", "concern", "concert", "conduct", "confirm",
        "connect", "consent", "contact", "contain", "content", "contest", "context",
        "control", "convert", "correct", "council", "counsel", "counter", "country",
        "crucial", "crystal", "culture", "current", "cutting", "dealing", "decided",
        "decline", "default", "defence", "deficit", "deliver", "density", "deposit",
        "desktop", "despite", "destroy", "develop", "device", "devoted", "diamond",
        "digital", "display", "dispute", "distant", "diverse", "divided", "drawing",
        "eastern", "economy", "edition", "educate", "elderly", "elected", "element",
        "engaged", "enhance", "essence", "evening", "evident", "examine", "example",
        "excited", "exclude", "execute", "exhibit", "expense", "explain", "explore",
        "express", "extend", "extract", "extreme", "factory", "failing", "failure",
        "fashion", "feature", "federal", "feeling", "finally", "finance", "finding",
        "fishing", "fitness", "foreign", "forever", "formula", "fortune", "forward",
        "founder", "freedom", "further", "gallery", "general", "genetic", "genuine",
        "greater", "grocery", "growing", "habitat", "handful", "handler", "happily",
        "hardware", "harmful", "healthy", "hearing", "heavily", "helpful", "herself",
        "highway", "himself", "history", "holding", "holiday", "horizon", "hosting",
        "housing", "however", "hundred", "husband", "illegal", "illness", "imagine",
        "imaging", "implied", "improve", "include", "initial", "inquiry", "insight",
        "install", "instant", "instead", "interim", "involve", "jointly", "journal",
        "journey", "justice", "justify", "keeping", "killing", "kitchen", "knowing",
        "landing", "largely", "lasting", "leading", "learned", "leisure", "liberal",
        "liberty", "library", "license", "limited", "listing", "literal", "logical",
        "loyalty", "machine", "manager", "mandate", "mansion", "married", "massive",
        "maximum", "meaning", "measure", "medical", "meeting", "mention", "message",
        "million", "mineral", "minimum", "missing", "mission", "mistake", "mixture",
        "monitor", "monthly", "morning", "musical", "mystery", "natural", "neither",
        "nervous", "network", "neutral", "notable", "nothing", "nowhere", "nuclear",
        "observe", "obvious", "offense", "officer", "ongoing", "opening", "operate",
        "opinion", "organic", "outcome", "outdoor", "outlook", "outside", "overall",
        "pacific", "package", "parking", "partial", "partner", "passage", "passing",
        "passion", "patient", "pattern", "penalty", "pending", "pension", "percent",
        "perfect", "perform", "perhaps", "phoenix", "picture", "pioneer", "plastic",
        "pointed", "popular", "portion", "poverty", "precise", "predict", "premier",
        "premise", "premium", "prepare", "present", "prevent", "primary", "printer",
        "privacy", "private", "problem", "proceed", "process", "produce", "product",
        "profile", "program", "project", "promise", "promote", "propose", "protect",
        "protein", "protest", "provide", "publish", "purpose", "qualify", "quarter",
        "radical", "railway", "readily", "reading", "realise", "reality", "realize",
        "receive", "recover", "reflect", "regular", "related", "release", "remains",
        "removal", "replace", "request", "require", "reserve", "resolve", "respect",
        "respond", "restore", "retired", "revenue", "reverse", "rollout", "routine",
        "running", "satisfy", "savings", "scanner", "science", "section", "segment",
        "serious", "service", "session", "setting", "shelter", "sheriff", "shipping",
        "shortly", "silence", "similar", "sitting", "skilled", "slavery", "society",
        "soldier", "somehow", "speaker", "special", "sponsor", "squeeze", "stadium",
        "standby", "started", "station", "storage", "stories", "strange", "stretch",
        "student", "subject", "succeed", "success", "suggest", "summary", "support",
        "suppose", "supreme", "surface", "surgery", "survive", "suspect", "sustain",
        "teacher", "tension", "theater", "therapy", "thereby", "thought", "through",
        "tonight", "totally", "touched", "towards", "traffic", "trouble", "tuesday",
        "typical", "uniform", "unknown", "unusual", "upgrade", "utility", "variant",
        "variety", "various", "vehicle", "venture", "version", "veteran", "victory",
        "village", "violent", "visible", "visitor", "voltage", "waiting", "walking",
        "wanting", "warning", "warrant", "washing", "weather", "website", "wedding",
        "weekend", "welcome", "welfare", "western", "whereas", "whether", "willing",
        "winning", "without", "witness", "working", "writing", "written",
    ],
    8: [
        "absolute", "abstract", "academic", "accepted", "accident", "accuracy",
        "achieved", "acquired", "activity", "actually", "addition", "adequate",
        "adjusted", "admitted", "advances", "advisory", "affected", "aircraft",
        "alliance", "allowing", "although", "analysis", "announce", "annually",
        "anything", "anywhere", "apparent", "appeared", "appointed", "approach",
        "approval", "argument", "artistic", "assembly", "assuming", "athletic",
        "atlantic", "attached", "attacked", "attitude", "attorney", "audience",
        "autonomy", "avoiding", "bacteria", "balanced", "bankrupt", "baseball",
        "bathroom", "becoming", "beginning", "behavior", "believed", "belonged",
        "birthday", "bleeding", "blessing", "boundary", "breaking", "breeding",
        "briefing", "brilliant", "broadcast", "browser", "building", "bulletin",
        "business", "calendar", "campaign", "candidate", "capacity", "captured",
        "cardinal", "carrying", "casualty", "catholic", "cautious", "cellular",
        "cemetery", "chairman", "champion", "changing", "chapter", "character",
        "charging", "chemical", "children", "choosing", "circular", "citizen",
        "civilian", "clinical", "clothing", "coaching", "cognitive", "collapse",
        "colleague", "colonial", "combined", "comfortable", "command", "comment",
        "commerce", "commercial", "committed", "committee", "common", "community",
        "comparing", "competing", "complain", "complete", "composed", "compound",
        "comprise", "computing", "concepts", "concerns", "conclude", "concrete",
        "condition", "conducted", "confident", "confirm", "conflict", "confused",
        "congress", "consider", "constant", "contains", "contents", "continue",
        "contract", "contrary", "contrast", "control", "convention", "conversion",
        "convince", "cooking", "corporate", "correct", "council", "counsel",
        "counting", "country", "county", "courage", "coverage", "creation",
        "creative", "creature", "criminal", "criteria", "critical", "crossing",
        "cultural", "currency", "customer", "daughter", "daylight", "dealer",
        "decision", "declared", "decline", "decrease", "dedicated", "defendant",
        "defender", "definite", "delicate", "delivery", "democracy", "describe",
        "designed", "desktop", "despite", "destroyed", "detailed", "detected",
        "determine", "develop", "device", "devoted", "dialogue", "diameter",
        "difficult", "digital", "directed", "directly", "director", "disaster",
        "disclose", "discover", "discuss", "disease", "disorder", "dispatch",
        "display", "dispute", "distance", "distinct", "distract", "district",
        "divided", "document", "domestic", "dominant", "donation", "doubtful",
        "dramatic", "dressing", "drinking", "driving", "duration", "dynamic",
        "earnings", "eastern", "economic", "educated", "effective", "efficient",
        "eighteen", "election", "electric", "elegant", "element", "elevated",
        "eligible", "emerging", "emphasis", "employee", "employer", "enabling",
        "encounter", "encourage", "enormous", "entrance", "envelope", "episode",
        "equality", "equation", "equipped", "escalate", "escaping", "estimate",
        "evaluate", "evening", "eventual", "everyone", "evidence", "exchange",
        "exciting", "excluded", "exercise", "explicit", "explorer", "exposure",
        "extended", "external", "facility", "familiar", "fantasy", "favorable",
        "featuring", "federal", "festival", "fighter", "fighting", "filename",
        "finalize", "financial", "finding", "firewall", "flexible", "floating",
        "focused", "football", "forecast", "foremost", "forever", "formal",
        "formation", "formerly", "formula", "fortune", "forward", "foundation",
        "fraction", "frequent", "friendly", "frontier", "function", "funding",
        "gambling", "garden", "gateway", "gathering", "generate", "generous",
        "genetic", "gentleman", "genuine", "gigabyte", "glasses", "gorgeous",
        "governor", "gradually", "graduate", "graphic", "greatest", "grocery",
        "guarantee", "guardian", "guidance", "handling", "happening", "happiness",
        "hardware", "harmony", "headline", "hearing", "heavily", "height",
        "helmet", "heritage", "hesitate", "historic", "homeland", "honestly",
        "hospital", "humanity", "hundred", "hydrogen", "identify", "identity",
        "ideology", "imperial", "implement", "import", "important", "imposing",
        "impossible", "incident", "include", "incoming", "increase", "indicate",
        "industry", "infant", "inflation", "influence", "informal", "initial",
        "initiate", "injection", "innocent", "innovation", "inquiry", "insight",
        "inspect", "install", "instance", "instant", "institute", "insurance",
        "integral", "integrate", "intended", "interact", "interest", "interior",
        "internal", "internet", "interpret", "interval", "intimate", "introduce",
        "invented", "investor", "invisible", "involved", "isolated", "judgment",
        "judicial", "junction", "keyboard", "landlord", "landscape", "language",
        "laughing", "learning", "lecture", "legalize", "leverage", "liberal",
        "liberty", "library", "license", "lifetime", "lighting", "likewise",
        "limiting", "literacy", "literary", "location", "magazine", "magnetic",
        "maintain", "majority", "mandatory", "managing", "manifest", "mapping",
        "margin", "marginal", "marine", "marriage", "material", "maturity",
        "maximum", "meaning", "measure", "mechanic", "medicine", "medieval",
        "memorial", "memory", "merchant", "messenger", "metadata", "metallic",
        "method", "microphone", "military", "mineral", "minimal", "minimum",
        "minister", "ministry", "minority", "miracle", "missile", "mission",
        "mobility", "modeling", "moderate", "modified", "monetary", "monitor",
        "monopoly", "morality", "mortgage", "mother", "mountain", "movement",
        "multiple", "municipal", "muscle", "musician", "mystery", "narrative",
        "national", "native", "natural", "navigate", "negative", "negotiate",
        "neighbor", "neither", "network", "neutral", "nineteen", "nobody",
        "nominee", "normally", "northern", "notable", "nothing", "notion",
        "novelist", "nowadays", "nuclear", "numerous", "objective", "obligation",
        "observer", "obstacle", "obvious", "occasion", "occupation", "offender",
        "offering", "official", "offshore", "operating", "operation", "opinion",
        "opponent", "opposite", "optimism", "optional", "ordinary", "organize",
        "origin", "original", "otherwise", "outcome", "outdoor", "outline",
        "outlook", "output", "overcome", "overlook", "overseas", "overview",
        "painting", "parallel", "parent", "parking", "parliament", "particular",
        "passage", "passenger", "passion", "password", "patent", "patient",
        "pattern", "pavement", "peaceful", "penalty", "pending", "pension",
        "percent", "perfect", "perform", "periodic", "permanent", "permission",
        "persuade", "petition", "petroleum", "pharmacy", "physical", "pipeline",
        "platform", "pleasure", "pocket", "pointing", "popular", "population",
        "portion", "portrait", "position", "positive", "possess", "possible",
        "powerful", "practical", "practice", "precious", "precise", "predict",
        "prefer", "pregnancy", "premise", "premium", "presence", "president",
        "pressure", "prevent", "previous", "primary", "princess", "principal",
        "principle", "priority", "prisoner", "privacy", "private", "privilege",
        "probably", "procedure", "proceed", "process", "produce", "product",
        "professor", "profile", "program", "progress", "project", "prominent",
        "promise", "promote", "properly", "property", "proposal", "propose",
        "prospect", "protect", "protein", "protest", "protocol", "provided",
        "provider", "province", "publication", "publicity", "purchase", "purpose",
        "qualified", "quantity", "quarter", "question", "quickly", "quietly",
        "quotation", "rational", "reaction", "reading", "realistic", "reality",
        "receive", "recently", "recession", "recognize", "recommend", "recovery",
        "recruit", "reduction", "reference", "reflected", "reform", "regional",
        "register", "regret", "regular", "regulate", "rejected", "relative",
        "release", "relevant", "reliable", "religion", "remember", "reminder",
        "removal", "removing", "repeated", "replace", "reported", "reporter",
        "represent", "request", "require", "research", "reserve", "resident",
        "resign", "resist", "resolve", "resource", "respect", "respond",
        "response", "restore", "restrict", "result", "retail", "retain",
        "retired", "revenue", "reverse", "review", "revision", "revolution",
        "reward", "routine", "running", "russian", "sacred", "satisfaction",
        "satisfy", "scenario", "schedule", "scheme", "scholar", "science",
        "scientific", "scratch", "screening", "scripture", "sculpture", "search",
        "season", "second", "secret", "secretary", "section", "sector", "secure",
        "security", "segment", "selection", "seminar", "senator", "sensitive",
        "sentence", "separate", "sequence", "sergeant", "serial", "series",
        "serious", "service", "session", "setting", "settle", "settlement",
        "seventh", "several", "severe", "shortage", "shortly", "shoulder",
        "showing", "shutdown", "sibling", "silence", "silver", "similar",
        "simplify", "singing", "single", "sister", "situation", "sleeping",
        "slightly", "smallest", "smooth", "soccer", "social", "society",
        "software", "soldier", "solution", "somebody", "someone", "something",
        "sometimes", "somewhat", "sounding", "source", "southern", "speaker",
        "special", "specific", "spectrum", "speech", "spending", "spiritual",
        "spokesman", "sponsor", "sporting", "spotlight", "spreading", "squad",
        "stability", "stadium", "standard", "standing", "statement", "station",
        "status", "statute", "staying", "steady", "stereo", "stomach",
        "storage", "storm", "straight", "strange", "strategy", "strength",
        "stress", "stretch", "strike", "string", "strongly", "structure",
        "struggle", "student", "studio", "subject", "submission", "subscribe",
        "subsidy", "substance", "substitute", "suburban", "success", "sudden",
        "suffering", "sufficient", "suggest", "suicide", "summer", "superior",
        "supplement", "supplier", "supply", "support", "supporter", "suppose",
        "supposed", "supreme", "surface", "surgeon", "surgery", "surplus",
        "surprise", "surround", "survey", "survival", "survivor", "suspect",
        "suspend", "sustain", "sweetheart", "swimming", "symbolic", "sympathy",
        "symphony", "syndrome", "synthesis", "systematic", "tactic", "talented",
        "teaching", "teaspoon", "technical", "technique", "technology",
        "teenager", "telephone", "telescope", "television", "temperature",
        "template", "temporary", "tendency", "tennis", "tension", "terminal",
        "terrible", "terrific", "territory", "terrorism", "terrorist",
        "testify", "testimony", "textbook", "theater", "themselves", "theology",
        "theoretical", "therapy", "thereby", "thinking", "thirteen", "thirty",
        "thousand", "threaten", "through", "throwing", "thunder", "tobacco",
        "together", "tomorrow", "tonight", "totally", "touched", "toward",
        "tracking", "tradition", "traffic", "tragedy", "trailing", "training",
        "transaction", "transfer", "transform", "transit", "translate",
        "transport", "treasure", "treating", "treatment", "tribunal",
        "trigger", "triumph", "tropical", "trouble", "turning", "twelve",
        "twenty", "typical", "ultimate", "umbrella", "unable", "uncertain",
        "uncle", "undergo", "underlying", "understand", "unfair", "unhappy",
        "uniform", "unions", "unique", "united", "universe", "university",
        "unknown", "unless", "unlike", "unlikely", "unusual", "upcoming",
        "update", "upgrade", "upper", "urgent", "useful", "useless", "usual",
        "utility", "utilize", "vacation", "vaccine", "valid", "valley",
        "valuable", "vampire", "variable", "variance", "variant", "variation",
        "variety", "various", "vegetable", "vehicle", "velocity", "venture",
        "version", "vertical", "veteran", "viable", "vibrant", "victim",
        "victory", "village", "vintage", "violation", "violence", "violent",
        "virtual", "virtue", "visible", "vision", "visitor", "visual", "vital",
        "vocabulary", "voltage", "volume", "voluntary", "volunteer",
        "vulnerable", "walking", "warning", "warrior", "watching", "weakness",
        "wealth", "weapon", "wearing", "weather", "website", "wedding",
        "weekend", "weekly", "welcome", "welfare", "western", "whereas",
        "wherever", "whether", "whisper", "willing", "window", "winning",
        "winter", "wisdom", "within", "without", "witness", "wonderful",
        "wooden", "worker", "working", "workshop", "worldwide", "worry",
        "worship", "worthy", "wounded", "writing", "written", "youngster",
    ],
    9: [
        "abilities", "absolutely", "academic", "academy", "accepted", "accepting",
        "accidents", "according", "accounted", "accounting", "accurately",
        "achieved", "achieving", "acknowledge", "acquiring", "acquisition",
        "activities", "adaptation", "addiction", "addressed", "addressing",
        "adjustment", "administration", "administrative", "adolescent",
        "advancing", "adventure", "advertise", "advertising", "advocacy",
        "afternoon", "aggressive", "agreement", "agriculture", "algorithm",
        "alignment", "allegiance", "alliance", "allowance", "alongside",
        "aluminum", "amazing", "ambassador", "ambiguous", "amendment",
        "amenities", "analyzing", "ancestors", "anniversary", "announced",
        "announcement", "annually", "anonymous", "answering", "anticipate",
        "anxiety", "apartment", "apologize", "apparatus", "appearing",
        "appetite", "applauded", "appliance", "applicable", "applicant",
        "application", "appointed", "appointment", "appreciate", "approached",
        "appropriate", "approval", "approximately", "architecture", "arguably",
        "arguments", "arranging", "arrested", "articulate", "artificial",
        "artistic", "ascending", "aspiration", "assault", "assembled",
        "asserted", "assessing", "assessment", "assigned", "assignment",
        "assistant", "associate", "association", "assumed", "assuming",
        "assurance", "assuring", "astronaut", "astronomy", "athletic",
        "atmosphere", "attachment", "attempted", "attendance", "attention",
        "attractive", "attribute", "audience", "authentic", "authority",
        "authorize", "automatic", "automobile", "autonomy", "availability",
        "awareness", "background", "balance", "bankruptcy", "basketball",
        "beautiful", "beginning", "benchmark", "beneficial", "beneficiary",
        "benefits", "beverage", "boundaries", "breakdown", "breakfast",
        "breathing", "brilliant", "broadband", "broadcast", "brothers",
        "budgetary", "building", "bulletin", "bureaucracy", "business",
        "cabinet", "calculate", "calculation", "calendar", "campaign",
        "candidate", "capability", "capacities", "capturing", "carefully",
        "carpenter", "carrying", "cartridge", "celebrate", "celebrity",
        "certainly", "challenge", "challenging", "champion", "chancellor",
        "changing", "channels", "character", "characteristic", "charitable",
        "charming", "chemistry", "chocolate", "christian", "chronicle",
        "cigarette", "circulate", "circumstance", "citizens", "civilian",
        "classical", "classification", "classified", "classroom", "cleaning",
        "clearance", "clearing", "clientele", "clinical", "clothing",
        "coaching", "coalition", "cognitive", "coherent", "collaborate",
        "collapse", "colleague", "collecting", "collection", "collective",
        "collector", "colleges", "colonial", "colorful", "comfort",
        "comfortable", "commander", "commenced", "commemorate", "commentary",
        "commerce", "commercial", "commission", "commissioner", "commitment",
        "committed", "committee", "commodity", "communication", "communities",
        "community", "compacted", "companies", "companion", "comparable",
        "comparison", "compatible", "compelling", "compensate",
        "compensation", "competing", "competition", "competitive",
        "competitor", "complaint", "complement", "complete", "completion",
        "complexity", "compliance", "complicate", "comply", "component",
        "composed", "composer", "composite", "composition", "compound",
        "comprehensive", "compressed", "compromise", "computers", "computing",
        "concealed", "conceived", "concentrate", "concept", "conceptual",
        "concerned", "concerning", "concerts", "concession", "concluded",
        "conclusion", "concrete", "condition", "conducting", "conference",
        "confidence", "confident", "configuration", "confined", "confirmed",
        "conflict", "conform", "confront", "confused", "confusion",
        "congress", "connected", "connection", "conscience", "conscious",
        "consecutive", "consensus", "consent", "consequence", "conservation",
        "conservative", "consider", "considerable", "consideration",
        "considers", "consistent", "consistently", "consolidate",
        "conspiracy", "constant", "constantly", "constitute",
        "constitutional", "construction", "constructive", "consultant",
        "consultation", "consumer", "consumption", "contact", "contagious",
        "contained", "container", "contemplate", "contemporary", "contempt",
        "contend", "content", "contention", "contest", "context", "continent",
        "continually", "continue", "continuity", "continuous", "contract",
        "contractor", "contracts", "contradict", "contrary", "contrast",
        "contribute", "contribution", "contributor", "control",
        "controlled", "controller", "controversial", "controversy",
        "convenient", "convention", "conventional", "conversation",
        "conversion", "convicted", "conviction", "convince", "convincing",
        "cooking", "cooperate", "cooperation", "cooperative", "coordinate",
        "coordination", "coordinator", "copyright", "corporate",
        "corporation", "correction", "correctly", "correlate",
        "correlation", "corridor", "corruption", "counseling", "counselor",
        "counterpart", "countries", "countryside", "county", "courage",
        "coverage", "creation", "creative", "creativity", "creature",
        "credibility", "credible", "criminal", "criteria", "criterion",
        "critical", "criticism", "criticize", "critique", "crossing",
        "crucial", "crystal", "cultural", "cultures", "curiosity",
        "currency", "current", "currently", "curriculum", "customer",
        "customize", "cyberspace", "cylinder", "dangerous", "darkness",
        "database", "daughter", "daylight", "deadline", "dealers",
        "debating", "decade", "deceased", "december", "deciding",
        "decision", "decisive", "declaration", "declared", "decline",
        "decorative", "decrease", "dedicated", "dedication", "defeated",
        "defective", "defendant", "defender", "defensive", "deficient",
        "deficit", "definite", "definitely", "definition", "delegation",
        "delicate", "delicious", "delighted", "delivery", "democracy",
        "democrat", "democratic", "demolition", "demonstrate", "denial",
        "density", "departure", "dependence", "dependent", "depending",
        "depicted", "deployment", "deposits", "depressed", "depression",
        "deputy", "derived", "descending", "description", "descriptor",
        "deserves", "designated", "designed", "designer", "desirable",
        "desire", "desperate", "despite", "destination", "destiny",
        "destroyed", "destruction", "detailed", "detected", "detective",
        "detention", "deteriorate", "determination", "determine",
        "determined", "developer", "developing", "development", "deviation",
        "devoted", "diagnosis", "diagnostic", "dialogue", "diameter",
        "dictated", "dictionary", "difference", "different", "difficult",
        "difficulty", "digital", "dignity", "dimension", "diminish",
        "diplomatic", "directing", "direction", "directive", "directly",
        "director", "directory", "disability", "disabled", "disadvantage",
        "disagreement", "disappear", "disappointed", "disaster",
        "discharge", "discipline", "disclaimer", "disclosed", "disclosure",
        "discount", "discourage", "discover", "discovery", "discrimination",
        "discuss", "discussion", "disease", "disguise", "disgust",
        "disorder", "dispatch", "disparity", "display", "disposal",
        "dispose", "dispute", "disruption", "dissolve", "distance",
        "distant", "distinct", "distinction", "distinctive", "distinguish",
        "distort", "distract", "distress", "distribute", "distribution",
        "distributor", "district", "disturb", "diverse", "diversity",
        "divided", "dividend", "division", "divorce", "doctorate",
        "document", "documentary", "documentation", "domain", "domestic",
        "dominance", "dominant", "dominate", "donation", "donors",
        "doorway", "dramatic", "dramatically", "dressing", "drinking",
        "driving", "duration", "dynamic", "earnings", "earthquake",
        "eastern", "ecological", "economic", "economy", "editing",
        "edition", "editorial", "educate", "educated", "education",
        "educational", "effective", "effectively", "efficiency",
        "efficient", "elaborate", "electric", "electrical", "electricity",
        "electronic", "elegant", "element", "elementary", "elevated",
        "elevation", "eligible", "emergence", "emergency", "emerging",
        "emission", "emotional", "emphasis", "emphasize", "empirical",
        "employee", "employer", "employment", "enabling", "encounter",
        "encourage", "encouraging", "endeavor", "endless", "endorsement",
        "endurance", "enforcement", "engagement", "engaging", "engineer",
        "engineering", "enhance", "enormous", "enterprise", "entertain",
        "enthusiasm", "enthusiastic", "entirely", "entitled", "entrance",
        "entrepreneur", "envelope", "episode", "equality", "equation",
        "equipment", "equipped", "equivalent", "escaping", "especially",
        "essential", "established", "establishment", "estimate", "ethical",
        "evaluate", "evaluation", "everybody", "everyday", "everyone",
        "everything", "everywhere", "evidence", "evident", "evolution",
        "exactly", "examination", "examine", "exceeded", "excellent",
        "exception", "exceptional", "excerpt", "excessive", "exchange",
        "excited", "exciting", "exclude", "exclusive", "executed",
        "execution", "executive", "exercise", "exhaust", "exhibit",
        "exhibition", "existence", "existing", "expansion", "expected",
        "expedition", "expenditure", "expense", "expensive", "experience",
        "experiment", "expertise", "explain", "explanation", "explicit",
        "explode", "exploit", "exploration", "explore", "explosion",
        "explosive", "export", "exposure", "express", "expression",
        "extended", "extension", "extensive", "extent", "external",
        "extraordinary", "extreme", "extremely", "fabric", "fabulous",
        "facilitate", "facility", "faction", "factory", "faculty",
        "failing", "failure", "familiar", "fantastic", "fantasy",
        "fascinating", "fashion", "fastest", "fatal", "favorable",
        "favorite", "feature", "featured", "february", "federal",
        "feedback", "feeling", "fellow", "festival", "fighter",
        "fighting", "figures", "filename", "filtering", "finalize",
        "finally", "financial", "finding", "firewall", "firmware",
        "fiscal", "fishing", "fitness", "flexible", "floating",
        "focusing", "football", "forecast", "foremost", "forever",
        "formalize", "formation", "formerly", "formula", "fortune",
        "forward", "foundation", "founder", "fraction", "fracture",
        "fragile", "framework", "franchise", "frankly", "freedom",
        "freelance", "frequency", "frequent", "frequently", "friendly",
        "friendship", "frontier", "fruit", "frustration", "fulfill",
        "function", "functional", "funding", "fundamental", "funeral",
        "furniture", "gadget", "galaxy", "gallery", "gambling",
        "garden", "gardening", "gathering", "gender", "general",
        "generally", "generate", "generation", "generator", "generous",
        "genetic", "gentleman", "genuine", "geography", "geometry",
        "gesture", "gigabyte", "glorious", "governance", "governing",
        "government", "governor", "gradually", "graduate", "graduation",
        "grammar", "graphic", "graphics", "grateful", "gratitude",
        "gravity", "greatest", "greatly", "grocery", "growing",
        "guarantee", "guardian", "guidance", "guideline", "guilty",
        "habitat", "happening", "happiness", "harbor", "harmony",
        "harvest", "headline", "headquarters", "healing", "healthy",
        "hearing", "heavily", "height", "helicopter", "heritage",
        "herself", "hesitate", "hidden", "highlight", "highway",
        "historic", "historical", "history", "holding", "holiday",
        "homeland", "homeless", "homework", "honestly", "hospital",
        "household", "housing", "however", "humanity", "humble",
        "hundred", "hydrogen", "identical", "identification", "identify",
        "identity", "ideology", "ignorance", "illegal", "illustrate",
        "illustration", "imagination", "imagine", "immediate",
        "immediately", "immigrant", "immigration", "immune", "impact",
        "implementation", "implemented", "implication", "implied",
        "importance", "important", "imported", "impose", "impossible",
        "impressed", "impression", "impressive", "improve", "improvement",
        "incentive", "incidence", "incident", "include", "including",
        "income", "incorporate", "increased", "increasing", "incredible",
        "independence", "independent", "index", "indicate", "indication",
        "indicator", "indigenous", "individual", "industrial", "industry",
        "inevitable", "infant", "infection", "inflation", "influence",
        "informal", "information", "infrastructure", "ingredient",
        "inherent", "inheritance", "initial", "initially", "initiate",
        "initiative", "injection", "injured", "innocent", "innovation",
        "innovative", "inquiry", "insects", "insert", "insight",
        "inspect", "inspection", "inspector", "inspiration", "inspire",
        "install", "installation", "instance", "instant", "instantly",
        "institute", "institution", "instruction", "instructor",
        "instrument", "insurance", "intact", "integral", "integrate",
        "integration", "integrity", "intellectual", "intelligence",
        "intelligent", "intend", "intense", "intensity", "intensive",
        "intention", "interact", "interaction", "interactive", "interest",
        "interested", "interesting", "interface", "interior", "internal",
        "international", "internet", "interpret", "interpretation",
        "interrupt", "interval", "intervention", "interview", "intimate",
        "introduce", "introduction", "invasion", "inventory",
        "investigation", "investigator", "investment", "investor",
        "invisible", "invitation", "involve", "involved", "involvement",
        "isolated", "isolation", "issuing", "journalism", "journalist",
        "journey", "joyful", "judgment", "judicial", "junction",
        "jurisdiction", "justify", "keyboard", "kidney", "kindness",
        "knowing", "knowledge", "landing", "landlord", "landmark",
        "landscape", "language", "laptop", "largely", "lasting",
        "laughter", "launching", "leadership", "leading", "learning",
        "lecture", "legacy", "legendary", "legislation", "legislative",
        "legitimate", "leisure", "liberal", "liberation", "liberty",
        "library", "license", "lifestyle", "lifetime", "lighting",
        "lightweight", "likelihood", "likewise", "limitation", "limited",
        "linear", "listening", "literacy", "literally", "literary",
        "literature", "location", "logical", "longtime", "loyalty",
        "machine", "magazine", "magnetic", "magnitude", "maintain",
        "maintenance", "majority", "manageable", "management", "manager",
        "mandate", "mandatory", "manifest", "manipulate", "manner",
        "manual", "manufacture", "manufacturer", "manufacturing",
        "mapping", "marginal", "marine", "marriage", "married",
        "marshall", "massive", "master", "material", "mathematical",
        "mathematics", "maturity", "maximum", "meaningful", "meanwhile",
        "measured", "measurement", "mechanical", "mechanism", "medal",
        "medical", "medicine", "medieval", "meditation", "membership",
        "memorable", "memorial", "memory", "mental", "mention",
        "mentor", "merchant", "mercy", "merely", "merger", "message",
        "messenger", "metadata", "metallic", "method", "methodology",
        "metric", "microphone", "microscope", "midnight", "migration",
        "military", "mineral", "minimal", "minimize", "minimum",
        "minister", "ministry", "minority", "miracle", "mirror",
        "misleading", "missile", "mission", "mistake", "mixture",
        "mobility", "modeling", "moderate", "modernize", "modified",
        "modify", "moisture", "molecule", "momentum", "monetary",
        "monitor", "monopoly", "monument", "morality", "morning",
        "mortgage", "mosaic", "mother", "motion", "motivate",
        "motivation", "mountain", "movement", "multimedia", "multiple",
        "municipal", "muscle", "museum", "musical", "musician",
        "mysterious", "mystery", "narrative", "national", "native",
        "natural", "naturally", "navigate", "navigation", "necessary",
        "negative", "negotiate", "negotiation", "neighbor",
        "neighborhood", "nervous", "network", "neutral", "newsletter",
        "newspaper", "nightmare", "nineteen", "nobody", "nomination",
        "nominee", "nonprofit", "nonsense", "normal", "normally",
        "northern", "notable", "nothing", "notification", "notion",
        "novelist", "nowadays", "nuclear", "numerous", "nursing",
        "nutrient", "obedience", "objective", "obligation",
        "observation", "observe", "observer", "obstacle", "obtain",
        "obvious", "occasion", "occasional", "occupy", "occurrence",
        "offender", "offense", "offensive", "offering", "officer",
        "official", "offspring", "operating", "operation", "operational",
        "operator", "opinion", "opponent", "opportunity", "oppose",
        "opposite", "opposition", "optimism", "optimistic", "optional",
        "ordinary", "organic", "organization", "organizational",
        "organize", "orientation", "original", "originally",
        "originate", "otherwise", "outcome", "outdoor", "outline",
        "outlook", "output", "outstanding", "overall", "overcome",
        "overhead", "overlook", "overseas", "oversight", "overturn",
        "overview", "ownership", "oxygen", "package", "packing",
        "painting", "parallel", "parent", "parking", "parliament",
        "partial", "participant", "participate", "participation",
        "particle", "particular", "particularly", "passage",
        "passenger", "passing", "passion", "passive", "password",
        "patent", "patient", "pattern", "pavement", "payable",
        "peaceful", "penalty", "pension", "perceived", "percentage",
        "perception", "perfect", "perfectly", "perform", "performance",
        "periodic", "permanent", "permission", "permit", "persistent",
        "personality", "personnel", "perspective", "persuade",
        "petition", "petroleum", "pharmacy", "phenomenon", "philosophy",
        "photograph", "photographer", "phrase", "physical", "physician",
        "physics", "pipeline", "platform", "pleased", "pleasure",
        "pocket", "pointing", "popular", "population", "portion",
        "portrait", "position", "positive", "possess", "possession",
        "possibility", "possible", "possibly", "postal", "posture",
        "potato", "potential", "potentially", "poverty", "powerful",
        "practical", "practice", "practitioner", "praise", "precious",
        "precise", "precision", "predict", "predictable", "prediction",
        "preference", "pregnancy", "pregnant", "preliminary", "premier",
        "premise", "premium", "preparation", "prepare", "prescription",
        "presence", "present", "presentation", "preserve", "presidency",
        "president", "presidential", "pressure", "prevent",
        "prevention", "previous", "previously", "priest", "primary",
        "princess", "principal", "principle", "priority", "prisoner",
        "privacy", "private", "privilege", "probably", "procedure",
        "proceed", "proceeding", "process", "processing", "processor",
        "proclaim", "produce", "producer", "product", "production",
        "productive", "productivity", "profession", "professional",
        "professor", "profile", "profit", "profitable", "program",
        "programming", "progress", "progressive", "prohibit", "project",
        "projection", "prominent", "promise", "promising", "promote",
        "promotion", "promptly", "properly", "property", "proportion",
        "proposal", "propose", "proposed", "prosecution", "prospect",
        "prospective", "protect", "protection", "protective", "protein",
        "protest", "protocol", "proudly", "provide", "provider",
        "province", "provincial", "provision", "psychological",
        "psychology", "publication", "publicity", "publish",
        "publisher", "purchase", "pursuant", "pursue", "pursuit",
        "qualified", "qualify", "quality", "quantity", "quarter",
        "quarterly", "question", "questionnaire", "quickly", "quietly",
        "quotation", "radiation", "radical", "railroad", "railway",
        "random", "rational", "reaction", "reality", "realize",
        "reasonable", "reasoning", "reassure", "rebel", "receive",
        "receiver", "recession", "recognition", "recognize", "recommend",
        "recommendation", "reconcile", "reconstruction", "recovery",
        "recruit", "recruitment", "reduce", "reduction", "refer",
        "reference", "reflect", "reflection", "reform", "refugee",
        "refusal", "regarding", "regardless", "regime", "regional",
        "register", "registration", "regret", "regular", "regulate",
        "regulation", "regulatory", "rehabilitation", "reinforce",
        "reject", "relate", "relation", "relationship", "relative",
        "relax", "release", "relevant", "reliability", "reliable",
        "relief", "religion", "religious", "rely", "remain",
        "remaining", "remark", "remarkable", "remedy", "remember",
        "remind", "reminder", "remote", "removal", "remove",
        "render", "repair", "repeat", "replace", "replacement",
        "report", "reporter", "reporting", "represent", "representation",
        "representative", "reproduce", "republic", "reputation",
        "request", "require", "requirement", "rescue", "research",
        "researcher", "resemble", "reservation", "reserve", "residence",
        "resident", "residential", "resign", "resist", "resistance",
        "resolution", "resolve", "resort", "resource", "respect",
        "respond", "respondent", "response", "responsibility",
        "responsible", "responsive", "restaurant", "restore",
        "restrict", "restriction", "result", "resume", "retail",
        "retailer", "retain", "retire", "retirement", "retreat",
        "return", "revenue", "reverse", "review", "revision",
        "revival", "revolution", "revolutionary", "reward", "rhetoric",
        "rhythm", "ridiculous", "romance", "romantic", "rotation",
        "routine", "running", "sacred", "sacrifice", "safety",
        "salary", "sanction", "satellite", "satisfaction", "satisfy",
        "saturation", "savings", "scandal", "scattered", "scenario",
        "schedule", "scheme", "scholar", "scholarship", "science",
        "scientific", "scientist", "scratch", "screening", "scripture",
        "sculpture", "search", "seasonal", "second", "secondary",
        "secretary", "section", "sector", "secure", "security",
        "segment", "selection", "selective", "seminar", "senator",
        "sensitive", "sensitivity", "sentence", "separate",
        "separation", "sequence", "sergeant", "serial", "series",
        "serious", "seriously", "service", "session", "setting",
        "settle", "settlement", "seventh", "several", "severe",
        "severely", "sharing", "shelter", "shipping", "shortage",
        "shortly", "shoulder", "showing", "shutdown", "sibling",
        "silence", "silent", "silver", "similar", "similarly",
        "simple", "simplify", "simply", "simultaneously", "singing",
        "sister", "situation", "sleeping", "slightly", "smallest",
        "smooth", "soccer", "social", "society", "software", "solar",
        "soldier", "solution", "somebody", "someone", "something",
        "sometimes", "somewhat", "sophisticated", "sought", "sounding",
        "source", "southern", "speaker", "special", "specialist",
        "specialize", "species", "specific", "specifically",
        "specification", "spectrum", "speech", "spending", "spherical",
        "spiritual", "spokesman", "sponsor", "sporting", "spotlight",
        "spreading", "squad", "stability", "stabilize", "stable",
        "stadium", "standard", "standing", "statement", "station",
        "statistical", "statistics", "status", "statute", "staying",
        "steady", "stereo", "stomach", "storage", "storm",
        "straight", "strain", "strange", "strategy", "stream",
        "street", "strength", "strengthen", "stress", "stretch",
        "strict", "strike", "string", "strongly", "structural",
        "structure", "struggle", "student", "studio", "subject",
        "submission", "submit", "subscribe", "subscriber",
        "subscription", "subsequent", "subsidy", "substance",
        "substantial", "substitute", "suburban", "succeed", "success",
        "successful", "successfully", "sudden", "suddenly", "suffering",
        "sufficient", "suggest", "suggestion", "suicide", "summer",
        "superior", "supervision", "supervisor", "supplement",
        "supplier", "supply", "support", "supporter", "suppose",
        "supposed", "supreme", "surface", "surgeon", "surgery",
        "surplus", "surprise", "surprised", "surprising", "surround",
        "survey", "survival", "survivor", "suspect", "suspend",
        "sustain", "sustainable", "swimming", "symbol", "symbolic",
        "sympathy", "symphony", "syndrome", "synthesis", "systematic",
        "tactic", "talented", "teaching", "teaspoon", "technical",
        "technique", "technology", "teenager", "telephone",
        "telescope", "television", "temperature", "template",
        "temporary", "tendency", "tennis", "tension", "terminal",
        "terrible", "terrific", "territory", "terrorism", "terrorist",
        "testify", "testimony", "textbook", "theater", "themselves",
        "theology", "theoretical", "therapy", "thereby", "thinking",
        "thirteen", "thirty", "thousand", "threaten", "through",
        "throwing", "thunder", "tobacco", "together", "tomorrow",
        "tonight", "totally", "touched", "toward", "tracking",
        "tradition", "traditional", "traffic", "tragedy", "trailing",
        "training", "transaction", "transfer", "transform",
        "transformation", "transit", "transition", "translate",
        "translation", "transport", "transportation", "treasure",
        "treating", "treatment", "tribunal", "trigger", "triumph",
        "tropical", "trouble", "turning", "twelve", "twenty",
        "typical", "ultimate", "umbrella", "unable", "uncertain",
        "uncle", "undergo", "underlying", "understand",
        "understanding", "unfair", "unhappy", "uniform", "unions",
        "unique", "united", "universe", "university", "unknown",
        "unless", "unlike", "unlikely", "unusual", "upcoming",
        "update", "upgrade", "upper", "urgent", "useful", "useless",
        "usual", "utility", "utilize", "vacation", "vaccine",
        "valid", "valley", "valuable", "vampire", "variable",
        "variance", "variant", "variation", "variety", "various",
        "vegetable", "vehicle", "velocity", "venture", "version",
        "vertical", "veteran", "viable", "vibrant", "victim",
        "victory", "village", "vintage", "violation", "violence",
        "violent", "virtual", "virtue", "visible", "vision",
        "visitor", "visual", "vital", "vocabulary", "voltage",
        "volume", "voluntary", "volunteer", "vulnerable", "walking",
        "warning", "warrior", "watching", "weakness", "wealth",
        "weapon", "wearing", "weather", "website", "wedding",
        "weekend", "weekly", "welcome", "welfare", "western",
        "whereas", "wherever", "whether", "whisper", "willing",
        "window", "winning", "winter", "wisdom", "within",
        "without", "witness", "wonderful", "wooden", "worker",
        "working", "workshop", "worldwide", "worry", "worship",
        "worthy", "wounded", "writing", "written", "youngster",
    ],
    10: [
        "absolutely", "acceptance", "accessible", "accidentally",
        "accommodate", "accommodation", "accompanied", "accompany",
        "accomplish", "accomplishment", "accordance", "accordingly",
        "accountability", "accountable", "accounting", "accumulate",
        "accumulation", "accurately", "accusation", "achievement",
        "acknowledge", "acknowledgment", "acquisition", "adaptation",
        "additional", "addressing", "adequately", "adjustment",
        "administration", "administrative", "administrator",
        "admiration", "adolescent", "advancement", "advertising",
        "advocacy", "afternoon", "aggressive", "aggression",
        "agreement", "agricultural", "agriculture", "algorithm",
        "alignment", "allegiance", "alliance", "allocation",
        "allowance", "alongside", "alteration", "alternate",
        "alternative", "aluminum", "amazing", "ambassador",
        "ambiguous", "amendment", "amenities", "analyzing",
        "ancestors", "anniversary", "announcement", "annually",
        "anonymous", "answering", "anticipate", "anxiety",
        "apartment", "apologize", "apparatus", "appearing",
        "appetite", "applauded", "appliance", "applicable",
        "applicant", "application", "appointed", "appointment",
        "appreciate", "appreciation", "approached", "appropriate",
        "appropriation", "approval", "approximately", "architecture",
        "arguably", "arguments", "arranging", "arrested",
        "articulate", "artificial", "artistic", "ascending",
        "aspiration", "assault", "assembled", "asserted",
        "assessing", "assessment", "assigned", "assignment",
        "assistant", "associate", "association", "assumed",
        "assuming", "assurance", "assuring", "astronaut",
        "astronomy", "athletic", "atmosphere", "attachment",
        "attempted", "attendance", "attention", "attractive",
        "attribute", "audience", "authentic", "authority",
        "authorize", "automatic", "automobile", "autonomy",
        "availability", "awareness", "background", "balance",
        "bankruptcy", "basketball", "beautiful", "beginning",
        "benchmark", "beneficial", "beneficiary", "benefits",
        "beverage", "boundaries", "breakdown", "breakfast",
        "breathing", "brilliant", "broadband", "broadcast",
        "brothers", "budgetary", "building", "bulletin",
        "bureaucracy", "business", "cabinet", "calculate",
        "calculation", "calendar", "campaign", "candidate",
        "capability", "capacities", "capturing", "carefully",
        "carpenter", "carrying", "cartridge", "celebrate",
        "celebrity", "certainly", "challenge", "challenging",
        "champion", "chancellor", "changing", "channels",
        "character", "characteristic", "charitable", "charming",
        "chemistry", "chocolate", "christian", "chronicle",
        "cigarette", "circulate", "circumstance", "citizens",
        "civilian", "classical", "classification", "classified",
        "classroom", "cleaning", "clearance", "clearing",
        "clientele", "clinical", "clothing", "coaching",
        "coalition", "cognitive", "coherent", "collaborate",
        "collapse", "colleague", "collecting", "collection",
        "collective", "collector", "colleges", "colonial",
        "colorful", "comfortable", "commander", "commenced",
        "commemorate", "commentary", "commerce", "commercial",
        "commission", "commissioner", "commitment", "committed",
        "committee", "commodity", "communication", "communities",
        "community", "compacted", "companies", "companion",
        "comparable", "comparison", "compatible", "compelling",
        "compensate", "compensation", "competing", "competition",
        "competitive", "competitor", "complaint", "complement",
        "complete", "completion", "complexity", "compliance",
        "complicate", "comply", "component", "composed",
        "composer", "composite", "composition", "compound",
        "comprehensive", "compressed", "compromise", "computers",
        "computing", "concealed", "conceived", "concentrate",
        "concept", "conceptual", "concerned", "concerning",
        "concerts", "concession", "concluded", "conclusion",
        "concrete", "condition", "conducting", "conference",
        "confidence", "confident", "configuration", "confined",
        "confirmed", "conflict", "conform", "confront",
        "confused", "confusion", "congress", "connected",
        "connection", "conscience", "conscious", "consecutive",
        "consensus", "consent", "consequence", "conservation",
        "conservative", "consider", "considerable", "consideration",
        "considers", "consistent", "consistently", "consolidate",
        "conspiracy", "constant", "constantly", "constitute",
        "constitutional", "construction", "constructive",
        "consultant", "consultation", "consumer", "consumption",
        "contact", "contagious", "contained", "container",
        "contemplate", "contemporary", "contempt", "contend",
        "content", "contention", "contest", "context",
        "continent", "continually", "continue", "continuity",
        "continuous", "contract", "contractor", "contracts",
        "contradict", "contrary", "contrast", "contribute",
        "contribution", "contributor", "control", "controlled",
        "controller", "controversial", "controversy", "convenient",
        "convention", "conventional", "conversation", "conversion",
        "convicted", "conviction", "convince", "convincing",
        "cooking", "cooperate", "cooperation", "cooperative",
        "coordinate", "coordination", "coordinator", "copyright",
        "corporate", "corporation", "correction", "correctly",
        "correlate", "correlation", "corridor", "corruption",
        "counseling", "counselor", "counterpart", "countries",
        "countryside", "county", "courage", "coverage",
        "creation", "creative", "creativity", "creature",
        "credibility", "credible", "criminal", "criteria",
        "criterion", "critical", "criticism", "criticize",
        "critique", "crossing", "crucial", "crystal",
        "cultural", "cultures", "curiosity", "currency",
        "current", "currently", "curriculum", "customer",
        "customize", "cyberspace", "cylinder", "dangerous",
        "darkness", "database", "daughter", "daylight",
        "deadline", "dealers", "debating", "decade",
        "deceased", "december", "deciding", "decision",
        "decisive", "declaration", "declared", "decline",
        "decorative", "decrease", "dedicated", "dedication",
        "defeated", "defective", "defendant", "defender",
        "defensive", "deficient", "deficit", "definite",
        "definitely", "definition", "delegation", "delicate",
        "delicious", "delighted", "delivery", "democracy",
        "democrat", "democratic", "demolition", "demonstrate",
        "denial", "density", "departure", "dependence",
        "dependent", "depending", "depicted", "deployment",
        "deposits", "depressed", "depression", "deputy",
        "derived", "descending", "description", "descriptor",
        "deserves", "designated", "designed", "designer",
        "desirable", "desire", "desperate", "despite",
        "destination", "destiny", "destroyed", "destruction",
        "detailed", "detected", "detective", "detention",
        "deteriorate", "determination", "determine", "determined",
        "developer", "developing", "development", "deviation",
        "devoted", "diagnosis", "diagnostic", "dialogue",
        "diameter", "dictated", "dictionary", "difference",
        "different", "difficult", "difficulty", "digital",
        "dignity", "dimension", "diminish", "diplomatic",
        "directing", "direction", "directive", "directly",
        "director", "directory", "disability", "disabled",
        "disadvantage", "disagreement", "disappear", "disappointed",
        "disaster", "discharge", "discipline", "disclaimer",
        "disclosed", "disclosure", "discount", "discourage",
        "discover", "discovery", "discrimination", "discuss",
        "discussion", "disease", "disguise", "disgust",
        "disorder", "dispatch", "disparity", "display",
        "disposal", "dispose", "dispute", "disruption",
        "dissolve", "distance", "distant", "distinct",
        "distinction", "distinctive", "distinguish", "distort",
        "distract", "distress", "distribute", "distribution",
        "distributor", "district", "disturb", "diverse",
        "diversity", "divided", "dividend", "division",
        "divorce", "doctorate", "document", "documentary",
        "documentation", "domain", "domestic", "dominance",
        "dominant", "dominate", "donation", "donors",
        "doorway", "dramatic", "dramatically", "dressing",
        "drinking", "driving", "duration", "dynamic",
        "eager", "earnings", "earthquake", "eastern",
        "ecological", "economic", "economy", "editing",
        "edition", "editorial", "educate", "educated",
        "education", "educational", "effective", "effectively",
        "efficiency", "efficient", "elaborate", "electric",
        "electrical", "electricity", "electronic", "elegant",
        "element", "elementary", "elevated", "elevation",
        "eligible", "emergence", "emergency", "emerging",
        "emission", "emotional", "emphasis", "emphasize",
        "empirical", "employee", "employer", "employment",
        "enabling", "encounter", "encourage", "encouraging",
        "endeavor", "endless", "endorsement", "endurance",
        "enforcement", "engagement", "engaging", "engineer",
        "engineering", "enhance", "enormous", "enterprise",
        "entertain", "enthusiasm", "enthusiastic", "entirely",
        "entitled", "entrance", "entrepreneur", "envelope",
        "episode", "equality", "equation", "equipment",
        "equipped", "equivalent", "escaping", "especially",
        "essential", "established", "establishment", "estimate",
        "ethical", "evaluate", "evaluation", "everybody",
        "everyday", "everyone", "everything", "everywhere",
        "evidence", "evident", "evolution", "exactly",
        "examination", "examine", "exceeded", "excellent",
        "exception", "exceptional", "excerpt", "excessive",
        "exchange", "excited", "exciting", "exclude",
        "exclusive", "executed", "execution", "executive",
        "exercise", "exhaust", "exhibit", "exhibition",
        "existence", "existing", "expansion", "expected",
        "expedition", "expenditure", "expense", "expensive",
        "experience", "experiment", "expertise", "explain",
        "explanation", "explicit", "explode", "exploit",
        "exploration", "explore", "explosion", "explosive",
        "export", "exposure", "express", "expression",
        "extended", "extension", "extensive", "extent",
        "external", "extraordinary", "extreme", "extremely",
        "fabric", "fabulous", "facilitate", "facility",
        "faction", "factory", "faculty", "failing",
        "failure", "familiar", "fantastic", "fantasy",
        "fascinating", "fashion", "fastest", "fatal",
        "favorable", "favorite", "feature", "featured",
        "february", "federal", "feedback", "feeling",
        "fellow", "festival", "fighter", "fighting",
        "figures", "filename", "filtering", "finalize",
        "finally", "financial", "finding", "firewall",
        "firmware", "fiscal", "fishing", "fitness",
        "flexible", "floating", "focusing", "football",
        "forecast", "foremost", "forever", "formalize",
        "formation", "formerly", "formula", "fortune",
        "forward", "foundation", "founder", "fraction",
        "fracture", "fragile", "framework", "franchise",
        "frankly", "freedom", "freelance", "frequency",
        "frequent", "frequently", "friendly", "friendship",
        "frontier", "fruit", "frustration", "fulfill",
        "function", "functional", "funding", "fundamental",
        "funeral", "furniture", "gadget", "galaxy",
        "gallery", "gambling", "garden", "gardening",
        "gathering", "gender", "general", "generally",
        "generate", "generation", "generator", "generous",
        "genetic", "gentleman", "genuine", "geography",
        "geometry", "gesture", "gigabyte", "glorious",
        "governance", "governing", "government", "governor",
        "gradually", "graduate", "graduation", "grammar",
        "graphic", "graphics", "grateful", "gratitude",
        "gravity", "greatest", "greatly", "grocery",
        "growing", "guarantee", "guardian", "guidance",
        "guideline", "guilty", "habitat", "happening",
        "happiness", "harbor", "harmony", "harvest",
        "headline", "headquarters", "healing", "healthy",
        "hearing", "heavily", "height", "helicopter",
        "heritage", "herself", "hesitate", "hidden",
        "highlight", "highway", "historic", "historical",
        "history", "holding", "holiday", "homeland",
        "homeless", "homework", "honestly", "hospital",
        "household", "housing", "however", "humanity",
        "humble", "hundred", "hydrogen", "identical",
        "identification", "identify", "identity", "ideology",
        "ignorance", "illegal", "illustrate", "illustration",
        "imagination", "imagine", "immediate", "immediately",
        "immigrant", "immigration", "immune", "impact",
        "implementation", "implemented", "implication", "implied",
        "importance", "important", "imported", "impose",
        "impossible", "impressed", "impression", "impressive",
        "improve", "improvement", "incentive", "incidence",
        "incident", "include", "including", "income",
        "incorporate", "increased", "increasing", "incredible",
        "independence", "independent", "index", "indicate",
        "indication", "indicator", "indigenous", "individual",
        "industrial", "industry", "inevitable", "infant",
        "infection", "inflation", "influence", "informal",
        "information", "infrastructure", "ingredient", "inherent",
        "inheritance", "initial", "initially", "initiate",
        "initiative", "injection", "injured", "innocent",
        "innovation", "innovative", "inquiry", "insects",
        "insert", "insight", "inspect", "inspection",
        "inspector", "inspiration", "inspire", "install",
        "installation", "instance", "instant", "instantly",
        "institute", "institution", "instruction", "instructor",
        "instrument", "insurance", "intact", "integral",
        "integrate", "integration", "integrity", "intellectual",
        "intelligence", "intelligent", "intend", "intense",
        "intensity", "intensive", "intention", "interact",
        "interaction", "interactive", "interest", "interested",
        "interesting", "interface", "interior", "internal",
        "international", "internet", "interpret", "interpretation",
        "interrupt", "interval", "intervention", "interview",
        "intimate", "introduce", "introduction", "invasion",
        "inventory", "investigation", "investigator", "investment",
        "investor", "invisible", "invitation", "involve",
        "involved", "involvement", "isolated", "isolation",
        "issuing", "journalism", "journalist", "journey",
        "joyful", "judgment", "judicial", "junction",
        "jurisdiction", "justify", "keyboard", "kidney",
        "kindness", "knowing", "knowledge", "landing",
        "landlord", "landmark", "landscape", "language",
        "laptop", "largely", "lasting", "laughter",
        "launching", "leadership", "leading", "learning",
        "lecture", "legacy", "legendary", "legislation",
        "legislative", "legitimate", "leisure", "liberal",
        "liberation", "liberty", "library", "license",
        "lifestyle", "lifetime", "lighting", "lightweight",
        "likelihood", "likewise", "limitation", "limited",
        "linear", "listening", "literacy", "literally",
        "literary", "literature", "location", "logical",
        "longtime", "loyalty", "machine", "magazine",
        "magnetic", "magnitude", "maintain", "maintenance",
        "majority", "manageable", "management", "manager",
        "mandate", "mandatory", "manifest", "manipulate",
        "manner", "manual", "manufacture", "manufacturer",
        "manufacturing", "mapping", "marginal", "marine",
        "marriage", "married", "marshall", "massive",
        "master", "material", "mathematical", "mathematics",
        "maturity", "maximum", "meaningful", "meanwhile",
        "measured", "measurement", "mechanical", "mechanism",
        "medal", "medical", "medicine", "medieval",
        "meditation", "membership", "memorable", "memorial",
        "memory", "mental", "mention", "mentor",
        "merchant", "mercy", "merely", "merger",
        "message", "messenger", "metadata", "metallic",
        "method", "methodology", "metric", "microphone",
        "microscope", "midnight", "migration", "military",
        "mineral", "minimal", "minimize", "minimum",
        "minister", "ministry", "minority", "miracle",
        "mirror", "misleading", "missile", "mission",
        "mistake", "mixture", "mobility", "modeling",
        "moderate", "modernize", "modified", "modify",
        "moisture", "molecule", "momentum", "monetary",
        "monitor", "monopoly", "monument", "morality",
        "morning", "mortgage", "mosaic", "mother",
        "motion", "motivate", "motivation", "mountain",
        "movement", "multimedia", "multiple", "municipal",
        "muscle", "museum", "musical", "musician",
        "mysterious", "mystery", "narrative", "national",
        "native", "natural", "naturally", "navigate",
        "navigation", "necessary", "negative", "negotiate",
        "negotiation", "neighbor", "neighborhood", "nervous",
        "network", "neutral", "newsletter", "newspaper",
        "nightmare", "nineteen", "nobody", "nomination",
        "nominee", "nonprofit", "nonsense", "normal",
        "normally", "northern", "notable", "nothing",
        "notification", "notion", "novelist", "nowadays",
        "nuclear", "numerous", "nursing", "nutrient",
        "obedience", "objective", "obligation", "observation",
        "observe", "observer", "obstacle", "obtain",
        "obvious", "occasion", "occasional", "occupy",
        "occurrence", "offender", "offense", "offensive",
        "offering", "officer", "official", "offspring",
        "operating", "operation", "operational", "operator",
        "opinion", "opponent", "opportunity", "oppose",
        "opposite", "opposition", "optimism", "optimistic",
        "optional", "ordinary", "organic", "organization",
        "organizational", "organize", "orientation", "original",
        "originally", "originate", "otherwise", "outcome",
        "outdoor", "outline", "outlook", "output",
        "outstanding", "overall", "overcome", "overhead",
        "overlook", "overseas", "oversight", "overturn",
        "overview", "ownership", "oxygen", "package",
        "packing", "painting", "parallel", "parent",
        "parking", "parliament", "partial", "participant",
        "participate", "participation", "particle", "particular",
        "particularly", "passage", "passenger", "passing",
        "passion", "passive", "password", "patent",
        "patient", "pattern", "pavement", "payable",
        "peaceful", "penalty", "pension", "perceived",
        "percentage", "perception", "perfect", "perfectly",
        "perform", "performance", "periodic", "permanent",
        "permission", "permit", "persistent", "personality",
        "personnel", "perspective", "persuade", "petition",
        "petroleum", "pharmacy", "phenomenon", "philosophy",
        "photograph", "photographer", "phrase", "physical",
        "physician", "physics", "pipeline", "platform",
        "pleased", "pleasure", "pocket", "pointing",
        "popular", "population", "portion", "portrait",
        "position", "positive", "possess", "possession",
        "possibility", "possible", "possibly", "postal",
        "posture", "potato", "potential", "potentially",
        "poverty", "powerful", "practical", "practice",
        "practitioner", "praise", "precious", "precise",
        "precision", "predict", "predictable", "prediction",
        "preference", "pregnancy", "pregnant", "preliminary",
        "premier", "premise", "premium", "preparation",
        "prepare", "prescription", "presence", "present",
        "presentation", "preserve", "presidency", "president",
        "presidential", "pressure", "prevent", "prevention",
        "previous", "previously", "priest", "primary",
        "princess", "principal", "principle", "priority",
        "prisoner", "privacy", "private", "privilege",
        "probably", "procedure", "proceed", "proceeding",
        "process", "processing", "processor", "proclaim",
        "produce", "producer", "product", "production",
        "productive", "productivity", "profession", "professional",
        "professor", "profile", "profit", "profitable",
        "program", "programming", "progress", "progressive",
        "prohibit", "project", "projection", "prominent",
        "promise", "promising", "promote", "promotion",
        "promptly", "properly", "property", "proportion",
        "proposal", "propose", "proposed", "prosecution",
        "prospect", "prospective", "protect", "protection",
        "protective", "protein", "protest", "protocol",
        "proudly", "provide", "provider", "province",
        "provincial", "provision", "psychological", "psychology",
        "publication", "publicity", "publish", "publisher",
        "purchase", "pursuant", "pursue", "pursuit",
        "qualified", "qualify", "quality", "quantity",
        "quarter", "quarterly", "question", "questionnaire",
        "quickly", "quietly", "quotation", "radiation",
        "radical", "railroad", "railway", "random",
        "rational", "reaction", "reality", "realize",
        "reasonable", "reasoning", "reassure", "rebel",
        "receive", "receiver", "recession", "recognition",
        "recognize", "recommend", "recommendation", "reconcile",
        "reconstruction", "recovery", "recruit", "recruitment",
        "reduce", "reduction", "refer", "reference",
        "reflect", "reflection", "reform", "refugee",
        "refusal", "regarding", "regardless", "regime",
        "regional", "register", "registration", "regret",
        "regular", "regulate", "regulation", "regulatory",
        "rehabilitation", "reinforce", "reject", "relate",
        "relation", "relationship", "relative", "relax",
        "release", "relevant", "reliability", "reliable",
        "relief", "religion", "religious", "rely",
        "remain", "remaining", "remark", "remarkable",
        "remedy", "remember", "remind", "reminder",
        "remote", "removal", "remove", "render",
        "repair", "repeat", "replace", "replacement",
        "report", "reporter", "reporting", "represent",
        "representation", "representative", "reproduce", "republic",
        "reputation", "request", "require", "requirement",
        "rescue", "research", "researcher", "resemble",
        "reservation", "reserve", "residence", "resident",
        "residential", "resign", "resist", "resistance",
        "resolution", "resolve", "resort", "resource",
        "respect", "respond", "respondent", "response",
        "responsibility", "responsible", "responsive", "restaurant",
        "restore", "restrict", "restriction", "result",
        "resume", "retail", "retailer", "retain",
        "retire", "retirement", "retreat", "return",
        "revenue", "reverse", "review", "revision",
        "revival", "revolution", "revolutionary", "reward",
        "rhetoric", "rhythm", "ridiculous", "romance",
        "romantic", "rotation", "routine", "running",
        "sacred", "sacrifice", "safety", "salary",
        "sanction", "satellite", "satisfaction", "satisfy",
        "saturation", "savings", "scandal", "scattered",
        "scenario", "schedule", "scheme", "scholar",
        "scholarship", "science", "scientific", "scientist",
        "scratch", "screening", "scripture", "sculpture",
        "search", "seasonal", "second", "secondary",
        "secretary", "section", "sector", "secure",
        "security", "segment", "selection", "selective",
        "seminar", "senator", "sensitive", "sensitivity",
        "sentence", "separate", "separation", "sequence",
        "sergeant", "serial", "series", "serious",
        "seriously", "service", "session", "setting",
        "settle", "settlement", "seventh", "several",
        "severe", "severely", "sharing", "shelter",
        "shipping", "shortage", "shortly", "shoulder",
        "showing", "shutdown", "sibling", "silence",
        "silent", "silver", "similar", "similarly",
        "simple", "simplify", "simply", "simultaneously",
        "singing", "sister", "situation", "sleeping",
        "slightly", "smallest", "smooth", "soccer",
        "social", "society", "software", "solar",
        "soldier", "solution", "somebody", "someone",
        "something", "sometimes", "somewhat", "sophisticated",
        "sought", "sounding", "source", "southern",
        "speaker", "special", "specialist", "specialize",
        "species", "specific", "specifically", "specification",
        "spectrum", "speech", "spending", "spherical",
        "spiritual", "spokesman", "sponsor", "sporting",
        "spotlight", "spreading", "squad", "stability",
        "stabilize", "stable", "stadium", "standard",
        "standing", "statement", "station", "statistical",
        "statistics", "status", "statute", "staying",
        "steady", "stereo", "stomach", "storage",
        "storm", "straight", "strain", "strange",
        "strategy", "stream", "street", "strength",
        "strengthen", "stress", "stretch", "strict",
        "strike", "string", "strongly", "structural",
        "structure", "struggle", "student", "studio",
        "subject", "submission", "submit", "subscribe",
        "subscriber", "subscription", "subsequent", "subsidy",
        "substance", "substantial", "substitute", "suburban",
        "succeed", "success", "successful", "successfully",
        "sudden", "suddenly", "suffering", "sufficient",
        "suggest", "suggestion", "suicide", "summer",
        "superior", "supervision", "supervisor", "supplement",
        "supplier", "supply", "support", "supporter",
        "suppose", "supposed", "supreme", "surface",
        "surgeon", "surgery", "surplus", "surprise",
        "surprised", "surprising", "surround", "survey",
        "survival", "survivor", "suspect", "suspend",
        "sustain", "sustainable", "swimming", "symbol",
        "symbolic", "sympathy", "symphony", "syndrome",
        "synthesis", "systematic", "tactic", "talented",
        "teaching", "teaspoon", "technical", "technique",
        "technology", "teenager", "telephone", "telescope",
        "television", "temperature", "template", "temporary",
        "tendency", "tennis", "tension", "terminal",
        "terrible", "terrific", "territory", "terrorism",
        "terrorist", "testify", "testimony", "textbook",
        "theater", "themselves", "theology", "theoretical",
        "therapy", "thereby", "thinking", "thirteen",
        "thirty", "thousand", "threaten", "through",
        "throwing", "thunder", "tobacco", "together",
        "tomorrow", "tonight", "totally", "touched",
        "toward", "tracking", "tradition", "traditional",
        "traffic", "tragedy", "trailing", "training",
        "transaction", "transfer", "transform", "transformation",
        "transit", "transition", "translate", "translation",
        "transport", "transportation", "treasure", "treating",
        "treatment", "tribunal", "trigger", "triumph",
        "tropical", "trouble", "turning", "twelve",
        "twenty", "typical", "ultimate", "umbrella",
        "unable", "uncertain", "uncle", "undergo",
        "underlying", "understand", "understanding", "unfair",
        "unhappy", "uniform", "unions", "unique",
        "united", "universe", "university", "unknown",
        "unless", "unlike", "unlikely", "unusual",
        "upcoming", "update", "upgrade", "upper",
        "urgent", "useful", "useless", "usual",
        "utility", "utilize", "vacation", "vaccine",
        "valid", "valley", "valuable", "vampire",
        "variable", "variance", "variant", "variation",
        "variety", "various", "vegetable", "vehicle",
        "velocity", "venture", "version", "vertical",
        "veteran", "viable", "vibrant", "victim",
        "victory", "village", "vintage", "violation",
        "violence", "violent", "virtual", "virtue",
        "visible", "vision", "visitor", "visual",
        "vital", "vocabulary", "voltage", "volume",
        "voluntary", "volunteer", "vulnerable", "walking",
        "warning", "warrior", "watching", "weakness",
        "wealth", "weapon", "wearing", "weather",
        "website", "wedding", "weekend", "weekly",
        "welcome", "welfare", "western", "whereas",
        "wherever", "whether", "whisper", "willing",
        "window", "winning", "winter", "wisdom",
        "within", "without", "witness", "wonderful",
        "wooden", "worker", "working", "workshop",
        "worldwide", "worry", "worship", "worthy",
        "wounded", "writing", "written", "youngster",
    ],
}


async def ensure_dictionary_loaded():
    """Load dictionary from disk or download once.

    Priority:
        1. data/wordseek_words.txt (cached from previous download)
        2. Download from GitHub (dwyl/english-words — 370k words)
        3. Fall back to bundled curated list
    """
    global _DICT_LOADED

    if _DICT_LOADED:
        return

    async with _DICT_LOADING_LOCK:
        if _DICT_LOADED:
            return

        DATA_DIR.mkdir(exist_ok=True)

        # 1️⃣ Try existing cache file
        if WORDS_FILE.exists() and WORDS_FILE.stat().st_size > 100_000:
            _load_from_file(WORDS_FILE)
            print(f"[WordSeek] loaded dict from cache: "
                  + ", ".join(f"{n}={len(_VALID_WORDS[n])}" for n in WORD_LENGTHS),
                  flush=True)
            _DICT_LOADED = True
            return

        # 2️⃣ Try download
        try:
            import aiohttp
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=60)
            ) as session:
                async with session.get(WORDS_URL) as resp:
                    if resp.status == 200:
                        text = await resp.text()
                        WORDS_FILE.write_text(text, encoding="utf-8")
                        _load_from_file(WORDS_FILE)
                        print(f"[WordSeek] downloaded dict: "
                              + ", ".join(f"{n}={len(_VALID_WORDS[n])}" for n in WORD_LENGTHS),
                              flush=True)
                        _DICT_LOADED = True
                        return
                    else:
                        print(f"[WordSeek] download HTTP {resp.status}", flush=True)
        except Exception as e:
            print(f"[WordSeek] download failed: {type(e).__name__}: {e}", flush=True)

        # 3️⃣ Fallback to bundled list
        _load_bundled()
        print(f"[WordSeek] using bundled dict: "
              + ", ".join(f"{n}={len(_VALID_WORDS[n])}" for n in WORD_LENGTHS),
              flush=True)
        _DICT_LOADED = True


def _load_from_file(path: Path):
    """Parse big wordlist file and split by length."""
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        w = line.strip().lower()
        if not w or not w.isalpha():
            continue
        n = len(w)
        if n in WORD_LENGTHS:
            _VALID_WORDS[n].add(w)

    # Build answer pool: curated words filtered by dict
    for n in WORD_LENGTHS:
        pool = [w for w in _CURATED_ANSWERS[n] if w in _VALID_WORDS[n]]
        if not pool:
            pool = sorted(_VALID_WORDS[n])[:500]
        _ANSWER_POOL[n] = pool


def _load_bundled():
    """Use only the curated words as both validation & answer pool."""
    for n in WORD_LENGTHS:
        _VALID_WORDS[n] = set(_CURATED_ANSWERS[n])
        _ANSWER_POOL[n] = list(_CURATED_ANSWERS[n])


# ── Public helpers ──
def get_random_word(length: int) -> Optional[str]:
    pool = _ANSWER_POOL.get(int(length))
    if not pool:
        return None
    return random.choice(pool)


def is_valid_word(word: str, length: int) -> bool:
    ws = _VALID_WORDS.get(int(length))
    if not ws:
        return False
    return word.lower() in ws


def dict_stats() -> dict:
    return {
        n: {"valid": len(_VALID_WORDS[n]), "answers": len(_ANSWER_POOL[n])}
        for n in WORD_LENGTHS
    }


# ══════════════════════════════════════════════════════════════════════════════
#  TILE CALCULATION (Wordle algorithm — duplicate-safe)
# ══════════════════════════════════════════════════════════════════════════════
def calculate_tiles(secret: str, guess: str) -> list[str]:
    secret = secret.lower()
    guess = guess.lower()
    n = len(secret)
    if len(guess) != n:
        return [TILE_RED] * len(guess)

    result = [TILE_RED] * n
    secret_used = [False] * n

    # Pass 1 — green
    for i in range(n):
        if guess[i] == secret[i]:
            result[i] = TILE_GREEN
            secret_used[i] = True

    # Pass 2 — yellow
    for i in range(n):
        if result[i] == TILE_GREEN:
            continue
        for j in range(n):
            if secret_used[j]:
                continue
            if guess[i] == secret[j]:
                result[i] = TILE_YELLOW
                secret_used[j] = True
                break

    return result


# ══════════════════════════════════════════════════════════════════════════════
#  GAME CLASS
# ══════════════════════════════════════════════════════════════════════════════
class WordSeekGame:
    def __init__(self, chat_id: int, length: int, starter_id: int, starter_name: str):
        self.chat_id = int(chat_id)
        self.length = int(length)
        self.starter_id = int(starter_id)
        self.starter_name = starter_name
        self.secret = get_random_word(self.length) or ""
        self.max_attempts = MAX_ATTEMPTS
        self.attempts = 0
        self.guesses: list[dict] = []
        self.status = "active"
        self.winner_id: Optional[int] = None
        self.winner_name: Optional[str] = None
        self.created_at = _now()
        self.ended_at: Optional[datetime] = None
        self.hints_used = 0
        self.hint_letters: list[str] = []

    def is_active(self) -> bool:
        return self.status == "active"

    def add_guess(self, user_id, user_name, word, tiles):
        self.guesses.append({
            "user_id": int(user_id), "user_name": user_name,
            "word": word, "tiles": tiles,
        })
        self.attempts += 1

    def check_win(self, word: str) -> bool:
        return word.lower() == self.secret.lower()

    def finish_win(self, user_id, user_name):
        self.status = "won"
        self.winner_id = int(user_id)
        self.winner_name = user_name
        self.ended_at = _now()

    def finish_lost(self):
        self.status = "lost"
        self.ended_at = _now()

    def finish_cancelled(self):
        self.status = "cancelled"
        self.ended_at = _now()

    def remaining_attempts(self) -> int:
        return max(0, self.max_attempts - self.attempts)

    def calculate_score(self) -> int:
        base = BASE_SCORE.get(self.length, 20)
        bonus = self.remaining_attempts() // ATTEMPT_BONUS_DIVISOR
        return base + bonus


# ── Registry ──
ACTIVE_GAMES: dict[int, WordSeekGame] = {}


def get_game(chat_id: int) -> Optional[WordSeekGame]:
    return ACTIVE_GAMES.get(int(chat_id))


def create_game(chat_id, length, starter_id, starter_name) -> WordSeekGame:
    game = WordSeekGame(chat_id, length, starter_id, starter_name)
    ACTIVE_GAMES[int(chat_id)] = game
    return game


def remove_game(chat_id):
    ACTIVE_GAMES.pop(int(chat_id), None)


# ══════════════════════════════════════════════════════════════════════════════
#  DATABASE
# ══════════════════════════════════════════════════════════════════════════════
def _stats_col():
    return db["wordseek_stats"] if db is not None else None


def _games_col():
    return db["wordseek_games"] if db is not None else None


async def ensure_stats(user_id, username, first_name):
    col = _stats_col()
    if col is None:
        return
    await col.update_one(
        {"_id": int(user_id)},
        {
            "$set": {
                "username": username or "",
                "first_name": first_name or "",
                "updated_at": _now(),
            },
            "$setOnInsert": {
                "_id": int(user_id),
                "games_played": 0, "games_won": 0, "games_lost": 0,
                "total_guesses": 0, "points": 0,
                "win_streak": 0, "best_streak": 0,
                "avg_guesses_per_win": 0.0, "wins_guesses_sum": 0,
                "last_game": None, "created_at": _now(),
            },
        },
        upsert=True,
    )


async def record_win(user_id, username, first_name, points, guesses_used):
    col = _stats_col()
    if col is None:
        return
    await ensure_stats(user_id, username, first_name)
    doc = await col.find_one({"_id": int(user_id)}) or {}
    new_streak = int(doc.get("win_streak", 0)) + 1
    best_streak = max(new_streak, int(doc.get("best_streak", 0)))
    new_wins = int(doc.get("games_won", 0)) + 1
    sum_guesses = int(doc.get("wins_guesses_sum", 0)) + int(guesses_used)
    avg = sum_guesses / new_wins if new_wins > 0 else 0.0
    await col.update_one(
        {"_id": int(user_id)},
        {
            "$inc": {
                "games_played": 1, "games_won": 1,
                "total_guesses": int(guesses_used), "points": int(points),
            },
            "$set": {
                "win_streak": new_streak, "best_streak": best_streak,
                "wins_guesses_sum": sum_guesses, "avg_guesses_per_win": avg,
                "last_game": _now(), "updated_at": _now(),
                "username": username or "", "first_name": first_name or "",
            },
        },
    )


async def record_loss(user_id, username, first_name, guesses_used=0):
    col = _stats_col()
    if col is None:
        return
    await ensure_stats(user_id, username, first_name)
    await col.update_one(
        {"_id": int(user_id)},
        {
            "$inc": {"games_played": 1, "games_lost": 1, "total_guesses": int(guesses_used)},
            "$set": {"win_streak": 0, "last_game": _now(), "updated_at": _now()},
        },
    )


async def get_stats(user_id):
    col = _stats_col()
    if col is None:
        return None
    return await col.find_one({"_id": int(user_id)})


async def top_players(limit=10):
    col = _stats_col()
    if col is None:
        return []
    return await col.find().sort([
        ("points", -1), ("games_won", -1), ("avg_guesses_per_win", 1),
    ]).limit(limit).to_list(length=limit)


async def persist_game(game: WordSeekGame):
    col = _games_col()
    if col is None:
        return
    await col.update_one(
        {"_id": int(game.chat_id)},
        {
            "$set": {
                "chat_id": int(game.chat_id), "length": int(game.length),
                "starter_id": int(game.starter_id), "starter_name": game.starter_name,
                "secret": game.secret, "max_attempts": int(game.max_attempts),
                "attempts": int(game.attempts), "guesses": game.guesses,
                "status": game.status, "winner_id": game.winner_id,
                "winner_name": game.winner_name, "hints_used": int(game.hints_used),
                "hint_letters": game.hint_letters,
                "created_at": game.created_at, "updated_at": _now(),
            }
        },
        upsert=True,
    )


async def remove_persisted_game(chat_id):
    col = _games_col()
    if col is None:
        return
    await col.delete_one({"_id": int(chat_id)})


async def recover_active_games():
    col = _games_col()
    if col is None:
        return 0
    count = 0
    try:
        async for doc in col.find({"status": "active"}):
            try:
                game = WordSeekGame(
                    chat_id=doc["chat_id"], length=doc["length"],
                    starter_id=doc["starter_id"],
                    starter_name=doc.get("starter_name", ""),
                )
                game.secret = doc.get("secret", game.secret)
                game.max_attempts = int(doc.get("max_attempts", MAX_ATTEMPTS))
                game.attempts = int(doc.get("attempts", 0))
                game.guesses = doc.get("guesses", [])
                game.hint_letters = doc.get("hint_letters", [])
                game.hints_used = int(doc.get("hints_used", 0))
                ACTIVE_GAMES[int(doc["chat_id"])] = game
                count += 1
            except Exception as e:
                print(f"[WordSeek recovery] {type(e).__name__}: {e}", flush=True)
    except Exception as e:
        print(f"[WordSeek recovery outer] {type(e).__name__}: {e}", flush=True)
    return count
