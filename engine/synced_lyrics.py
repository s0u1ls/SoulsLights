import os
import sys
import threading
import time
import json
import math
import random
import ssl
import traceback
import urllib.request
import urllib.parse
import re
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps, ImageEnhance, ImageChops

# SSL context for frozen EXE / app bundle (certifi CA bundle)
try:
    import certifi
    _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    try:
        _SSL_CTX = ssl.create_default_context()
    except Exception:
        _SSL_CTX = None

from core.platform_utils import (
    IS_MAC, IS_WIN, get_app_data_dir, get_monitors, get_cursor_pos,
    get_lyric_font_paths, get_fallback_font_entries,
    load_truetype_safe, load_scalable_default_font,
    needs_complex_shaping, font_is_bold, shape_measure_text, shape_render_mask
)
from engine.bloom_style import BloomScene
from engine.book_style import BookScene

if IS_WIN:
    import ctypes
    from ctypes import wintypes
    from core.win32_utils import (
        user32, kernel32, LayeredSurface, SystemAudioMeter,
        is_foreground_fullscreen, sync_desktop_overlay_z,
        enable_high_res_timer, disable_high_res_timer,
        WNDCLASSEXW, WNDPROC, RECT,
        WS_POPUP, WS_VISIBLE, WS_EX_LAYERED, WS_EX_TRANSPARENT,
        WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_NOACTIVATE,
        GWL_EXSTYLE, SW_HIDE, SW_SHOWNOACTIVATE,
        SWP_NOMOVE, SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED,
        HWND_TOPMOST, HWND_BOTTOM, WM_CLOSE, WM_ERASEBKGND, WM_LBUTTONDOWN, WM_NCLBUTTONDOWN, HTCAPTION
    )
else:
    from core.mac_utils import (
        MacLayeredSurface as LayeredSurface,
        MacOverlayWindow,
        SystemAudioMeter,
        enable_high_res_timer,
        disable_high_res_timer,
    )

_CLASS_NAME = "SoulsLightsLyricsOverlay"
_NO_MEDIA_TITLES = {"No Active Music", "No Media Playing", "Unknown Track", ""}
_GENERIC_ARTISTS = {"", "unknown artist", "youtube", "chrome", "edge", "firefox", "system media", "vlc"}
_NON_MUSIC_PREFIXES = ("prime video:", "netflix:", "hotstar:", "disney+:", "twitch:")
_SOCIAL_FEED_TITLES = {
    "instagram", "tiktok", "facebook", "reddit", "twitter", "x",
    "threads", "snapchat", "youtube", "twitch", "netflix", "prime video", "spotify",
}
_JUNK_TITLE_RE = re.compile(
    r"(?:\s*[\(\[](?:official\s*(?:music\s*)?video|official\s*(?:lyric\s*)?(?:audio|video)|"
    r"lyric(?:s)?(?:\s*video)?|full\s*(?:video\s*)?song|video\s*song|audio(?:\s*only)?|visualizer|mv|hd|4k|explicit|"
    r"from\s+[\"'\u201c\u2018]?[^\"\'\)\]]+[\"'\u201d\u2019]?|original\s+motion\s+picture\s+soundtrack|"
    r"male\s*version|female\s*version|duet\s*version|unplugged|reprise|lofi|slowed\s*(?:\+|&|and)?\s*reverb|"
    r"malayalam|hindi|tamil|telugu|kannada|"
    r"live(?:\s+at\s+[^\)\]]+)?|remaster(?:ed)?(?:\s*\d+)?|\d{4}\s+remaster)[\)\]]|"
    r"\s*[-–—]\s*(?:from\s+[\"'\u201c\u2018]?[^\"'\u201d\u2019|]+[\"'\u201d\u2019]?|male\s*version|female\s*version|duet\s*version|unplugged|reprise|lofi)|\s*\|.*$)",
    re.IGNORECASE,
)
_FEAT_RE = re.compile(r"\s*[\(\[](?:feat\.?|ft\.?|featuring)\s+[^\)\]]+[\)\]]", re.IGNORECASE)

_class_registered = False

# Curated Word Visuals mapping (reproducing Verci's expressive word icon index across English, Hindi & Malayalam)
WORD_VISUALS = {
    # Love, romance, emotion & relationships
    "love": "❤️", "loved": "❤️", "loving": "❤️", "lover": "❤️", "beloved": "❤️", "romance": "💕", "romantic": "💕",
    "crush": "💘", "cupid": "💘", "valentine": "💝", "affection": "💖", "adore": "😍", "adoring": "😍",
    "heart": "💓", "hearts": "💓", "heartbeat": "💗", "pulse": "💓", "chest": "💓", "soul": "✨", "souls": "✨",
    "broken": "💔", "heartbreak": "💔", "heartbroken": "💔", "shatter": "💔", "shattered": "💔", "ache": "🩹",
    "kiss": "💋", "kissing": "💋", "kisses": "💋", "lips": "💋", "lip": "💋", "hug": "🫂", "embrace": "🫂",
    "baby": "👶", "babe": "💖", "darling": "💖", "sweetheart": "💖", "honey": "🍯", "sugar": "🍬",
    "girl": "👩", "girls": "👩", "woman": "👩", "women": "👩", "lady": "👩",
    "boy": "🧑", "boys": "🧑", "man": "🧑", "men": "🧑", "guy": "🧑",
    "friend": "🫂", "friends": "🫂", "bestie": "🫂", "homie": "🫂", "crew": "👥", "squad": "👥",
    "family": "🏡", "mama": "🫶", "mom": "🫶", "mother": "🫶", "papa": "🫶", "dad": "🫶", "father": "🫶",
    "brother": "🤜", "sister": "🫶", "wife": "💍", "husband": "💍", "bride": "👰", "marry": "💍", "wedding": "💒",
    "miss": "💭", "missing": "💭", "lonely": "🥀", "alone": "🥀", "solitude": "🥀", "empty": "🕳️",
    "happy": "😊", "joy": "😊", "glad": "😊", "bliss": "😌", "smile": "😊", "smiling": "😊", "grin": "😁",
    "laugh": "😄", "laughing": "😄", "giggle": "😄", "lol": "😂", "tease": "😏", "wink": "😉",
    "sad": "😔", "sorrow": "😔", "grief": "😢", "cry": "💧", "crying": "💧", "sob": "😭", "weeping": "😭",
    "tear": "💧", "tears": "💧", "angry": "😠", "mad": "😡", "rage": "🔥", "fury": "💥", "hate": "🖤",
    "fear": "😨", "scared": "😨", "afraid": "😰", "panic": "😱", "nervous": "😬", "shy": "🫣",
    "brave": "🦁", "strong": "💪", "power": "⚡", "powerful": "⚡", "weak": "🩹", "tired": "😴",
    "trust": "🤝", "promise": "🤞", "swear": "🤞", "believe": "✨", "faith": "🙏", "hope": "🌟", "wish": "🌠",
    "sorry": "🙏", "forgive": "🕊️", "please": "🙏", "thank": "🙏", "thanks": "🙏", "bless": "✨", "blessed": "🙏",
    "jealous": "😒", "envy": "🐍", "crazy": "🤪", "insane": "🌀", "wild": "🐆", "numb": "🧊", "chill": "🧊",

    # Fire, light, sky, space & nature
    "fire": "🔥", "burn": "🔥", "burning": "🔥", "flame": "🔥", "flames": "🔥", "blaze": "🔥", "lit": "🔥",
    "hot": "🔥", "heat": "🔥", "warm": "☀️", "warmth": "☀️", "spark": "✨", "sparks": "✨", "smoke": "💨",
    "ash": "🌫️", "ashes": "🌫️", "dust": "🌫️", "explode": "💥", "explosion": "💥", "boom": "💥", "blast": "💥",
    "star": "⭐", "stars": "✨", "starboy": "⭐", "starlight": "🌟", "shine": "✨", "shining": "✨", "sparkle": "✨",
    "glitter": "✨", "glow": "✨", "glowing": "✨", "bright": "🌟", "radiant": "🌟", "neon": "🔆", "laser": "🔆",
    "light": "💡", "lights": "💡", "lamp": "💡", "bulb": "💡", "candle": "🕯️", "lantern": "🏮", "torch": "🔦",
    "magic": "✨", "magical": "✨", "spell": "🪄", "wand": "🪄", "illusion": "🌀", "miracle": "🌟",
    "moon": "🌙", "moonlight": "🌙", "lunar": "🌙", "crescent": "🌙", "night": "🌙", "nights": "🌙",
    "midnight": "🌙", "tonight": "🌙", "evening": "🌆", "dusk": "🌆", "twilight": "🌇",
    "sun": "☀️", "sunlight": "☀️", "sunshine": "☀️", "sunny": "☀️", "morning": "🌅", "dawn": "🌅",
    "sunrise": "🌅", "sunset": "🌇", "day": "☀️", "daylight": "☀️", "noon": "☀️", "afternoon": "🌤️",
    "dark": "🌑", "darkness": "🌑", "blackout": "🌑", "shadow": "🌑", "shadows": "🌑", "shade": "🌑", "eclipse": "🌑",
    "flash": "📸", "flashing": "📸", "camera": "📷", "photo": "📷", "picture": "🖼️", "shoot": "📸", "shootin": "📸", "shooting": "📸",
    "rain": "🌧️", "raining": "🌧️", "raindrop": "💧", "drizzle": "🌦️", "storm": "⛈️", "hurricane": "🌀",
    "tornado": "🌪️", "thunder": "⚡", "lightning": "⚡", "electric": "⚡", "electricity": "⚡", "shock": "⚡",
    "energy": "⚡", "volt": "⚡", "charge": "🔋", "battery": "🔋",
    "water": "💧", "drop": "💧", "splash": "💦", "wet": "💦", "flood": "🌊", "stream": "💧", "fountain": "⛲",
    "ocean": "🌊", "sea": "🌊", "wave": "🌊", "waves": "🌊", "surf": "🏄", "tide": "🌊", "river": "🌊", "lake": "🏞️",
    "sky": "☁️", "skies": "☁️", "cloud": "☁️", "clouds": "☁️", "fog": "🌫️", "mist": "🌫️", "rainbow": "🌈",
    "heaven": "☁️", "paradise": "🌴", "hell": "🔥", "fly": "🕊️", "flying": "🕊️", "flight": "✈️",
    "float": "🎈", "floating": "🎈", "balloon": "🎈", "wing": "🪶", "wings": "🪶", "feather": "🪶",
    "angel": "👼", "angels": "👼", "halo": "😇", "devil": "😈", "demon": "😈", "demons": "😈", "evil": "😈",
    "ghost": "👻", "ghosts": "👻", "spirit": "👻", "monster": "👾", "alien": "👽", "skull": "💀",
    "dream": "💭", "dreams": "💭", "dreaming": "💭", "nightmare": "😱", "sleep": "😴", "sleeping": "😴", "asleep": "😴",
    "wake": "👀", "woke": "👀", "awake": "👀", "eyes": "👁️", "eye": "👁️", "look": "👀", "looking": "👀",
    "see": "👀", "seeing": "👀", "watch": "👀", "watching": "👀", "stare": "👀", "blind": "🕶️", "shades": "🕶️", "sunglasses": "🕶️",
    "cold": "❄️", "freeze": "🥶", "freezing": "🥶", "frozen": "🧊", "ice": "🧊", "icy": "🧊", "chill": "❄️",
    "snow": "❄️", "snowing": "❄️", "snowman": "☃️", "frost": "❄️", "winter": "❄️", "summer": "🌴", "spring": "🌷", "autumn": "🍂", "fall": "🍂",
    "rose": "🌹", "roses": "🌹", "flower": "🌸", "flowers": "🌸", "blossom": "🌸", "petal": "🌸", "bloom": "🌺",
    "tulip": "🌷", "sunflower": "🌻", "bouquet": "💐", "lotus": "🪷", "cactus": "🌵", "palm": "🌴",
    "wood": "🌳", "woods": "🌲", "tree": "🌳", "trees": "🌳", "forest": "🌲", "jungle": "🌴", "leaf": "🍃", "leaves": "🍃",
    "plant": "🪴", "seed": "🌱", "grow": "🌱", "earth": "🌍", "world": "🌍", "globe": "🌍", "planet": "🪐",
    "space": "🪐", "galaxy": "🌌", "universe": "🌌", "cosmos": "🌌", "comet": "☄️", "meteor": "☄️", "rocket": "🚀",
    "wind": "💨", "breeze": "🍃", "air": "💨", "breathe": "🌬️", "breath": "🌬️", "exhale": "💨", "sigh": "😮‍💨",
    "mountain": "⛰️", "mountains": "🏔️", "hill": "⛰️", "volcano": "🌋", "island": "🏝️", "beach": "🏖️", "sand": "🏜️", "desert": "🏜️",

    # Music, performance, body, actions & expressions
    "music": "🎵", "song": "🎵", "songs": "🎶", "melody": "🎶", "rhythm": "🥁", "beat": "🥁", "bass": "🔊",
    "tempo": "⏱️", "sing": "🎤", "singing": "🎤", "sang": "🎤", "singer": "🎤", "mic": "🎤", "microphone": "🎙️",
    "voice": "🎙️", "sound": "🔊", "volume": "🔊", "loud": "📢", "noise": "📢", "quiet": "🤫", "silence": "🤫", "whisper": "🗣️",
    "scream": "🗣️", "shout": "📢", "echo": "〰️", "radio": "📻", "headphones": "🎧", "speaker": "🔊",
    "guitar": "🎸", "piano": "🎹", "keys": "🎹", "violin": "🎻", "trumpet": "🎺", "sax": "🎷", "drum": "🥁", "drums": "🥁",
    "dance": "💃", "dancing": "💃", "dancer": "💃", "ballet": "🩰", "disco": "🪩", "groove": "🕺", "party": "🎉",
    "celebrate": "🎉", "confetti": "🎊", "cheers": "🥂", "toast": "🥂", "club": "🪩", "stage": "🎭", "spotlight": "🔦",
    "movie": "🎬", "film": "🎞️", "cinema": "🍿", "popcorn": "🍿", "video": "📹", "record": "💿", "vinyl": "💿", "album": "💿",
    "hand": "✋", "hands": "🤲", "clap": "👏", "wave": "👋", "punch": "👊", "fist": "✊", "hold": "🤝", "holding": "🤝",
    "touch": "✨", "touching": "✨", "fingers": "🫰", "snap": "🫰", "point": "👉",
    "mind": "🧠", "brain": "🧠", "head": "🧠", "think": "💭", "thought": "💭", "thoughts": "💭", "idea": "💡",
    "memory": "🎞️", "memories": "🎞️", "remember": "🎞️", "forget": "😶‍🌫️", "focus": "🎯", "target": "🎯",
    "mouth": "👄", "tongue": "👅", "tooth": "🦷", "ear": "👂", "hear": "👂", "listen": "🎧", "nose": "👃",
    "run": "🏃", "running": "🏃", "sprint": "🏃", "walk": "🚶", "walking": "🚶", "step": "👣", "steps": "👣",
    "footprint": "👣", "jump": "🤸", "fall": "🍂", "falling": "🍂", "slip": "🍌", "climb": "🧗", "swim": "🏊",
    "kick": "🦵", "spin": "🌀", "turn": "🔄", "stop": "🛑", "pause": "⏸️", "play": "▶️", "rewind": "⏪", "fast": "⚡", "slow": "🐢",
    "high": "🚀",

    # Style, objects, city, travel, wealth, weapons & games
    "city": "🏙️", "town": "🏘️", "downtown": "🌆", "skyline": "🏙️", "building": "🏢", "tower": "🗼", "castle": "🏰", "palace": "🏰",
    "street": "🛣️", "streets": "🛣️", "road": "🛣️", "roads": "🛣️", "avenue": "🛣️", "highway": "🛣️", "alley": "🧱",
    "bridge": "🌉", "traffic": "🚦", "redlight": "🚦", "map": "🗺️", "compass": "🧭", "north": "🧭", "south": "🧭",
    "drive": "🚗", "driving": "🚗", "car": "🚗", "cars": "🚗", "whip": "🏎️", "race": "🏎️", "racing": "🏎️", "speed": "🏎️",
    "wagon": "🚙", "truck": "🚚", "bus": "🚌", "taxi": "🚕", "cab": "🚕", "police": "🚓", "siren": "🚨",
    "train": "🚆", "subway": "🚇", "bike": "🏍️", "motorcycle": "🏍️", "bicycle": "🚲", "plane": "✈️", "airplane": "✈️", "jet": "✈️",
    "ship": "🚢", "boat": "⛵", "sail": "⛵", "anchor": "⚓", "travel": "🧳", "trip": "✈️", "vacation": "🏝️",
    "home": "🏠", "house": "🏠", "crib": "🏠", "apartment": "🏢", "roof": "🏠", "floor": "🪵", "floors": "🪵",
    "wall": "🧱", "walls": "🧱", "door": "🚪", "window": "🪟", "mirror": "🪞", "room": "🛋️", "couch": "🛋️", "sofa": "🛋️",
    "bed": "🛏️", "pillow": "🛏️", "kitchen": "🍳", "bath": "🛁", "shower": "🚿",
    "shoe": "👟", "shoes": "👠", "sneaker": "👟", "sneakers": "👟", "heels": "👠", "boot": "👢", "boots": "👢",
    "dress": "👗", "suit": "🤵", "shirt": "👕", "jacket": "🧥", "coat": "🧥", "hat": "🧢", "cap": "🧢", "bag": "👜",
    "glasses": "👓", "watch": "⌚", "clock": "🕰️", "time": "⏳", "hour": "⏳", "hours": "⏳", "minute": "⏱️", "second": "⏱️",
    "wait": "⏳", "waiting": "⏳", "forever": "♾️", "eternity": "♾️", "always": "♾️", "infinite": "♾️",
    "today": "📅", "tomorrow": "📆", "yesterday": "🕰️", "birthday": "🎂", "calendar": "📅",
    "king": "👑", "queen": "👑", "prince": "👑", "princess": "👸", "crown": "👑", "throne": "🪑", "royal": "👑",
    "legend": "🏆", "champion": "🏆", "winner": "🏆", "win": "🏆", "trophy": "🏆", "medal": "🥇", "first": "🥇",
    "diamond": "💎", "diamonds": "💎", "crystal": "🔮", "gem": "💎", "ring": "💍", "chain": "⛓️", "chains": "⛓️",
    "money": "💵", "cash": "💵", "dollar": "💵", "dollars": "💵", "bills": "💵", "bank": "🏦", "coin": "🪙", "coins": "🪙",
    "rich": "💎", "wealth": "💰", "treasure": "💰", "lavish": "💎", "luxury": "💎", "expensive": "💎", "baggage": "💰",
    "phone": "📱", "cell": "📱", "call": "📞", "calling": "📞", "ringing": "📞", "text": "💬", "message": "💬", "chat": "💬",
    "mail": "✉️", "letter": "✉️", "inbox": "📥", "screen": "🖥️", "laptop": "💻", "computer": "💻", "code": "💻",
    "book": "📖", "books": "📚", "page": "📄", "story": "📖", "poem": "📜", "write": "✍️", "writing": "✍️", "pen": "🖊️",
    "ink": "🖋️", "paint": "🎨", "art": "🎨", "draw": "✏️", "word": "💬", "words": "💬", "truth": "🔆",
    "lie": "🎭", "lies": "🎭", "fake": "🎭", "mask": "🎭", "secret": "🤫", "mystery": "🔍", "search": "🔍",
    "key": "🔑", "keys": "🔑", "lock": "🔒", "locked": "🔒", "unlock": "🔓", "free": "🕊️", "freedom": "🕊️", "cage": "⛓️",
    "fight": "⚔️", "fighting": "⚔️", "battle": "⚔️", "war": "⚔️", "sword": "⚔️", "knife": "🔪", "blade": "🗡️",
    "gun": "💥", "shot": "💥", "trigger": "💥", "bullet": "💥", "bomb": "💣", "danger": "⚠️", "warning": "⚠️",
    "bandit": "🏴‍☠️", "pirate": "🏴‍☠️", "thief": "🥷", "ninja": "🥷", "knight": "🛡️", "shield": "🛡️",
    "peace": "🕊️", "pray": "🙏", "praying": "🙏", "god": "✨", "karma": "♾️", "luck": "🍀", "lucky": "🍀", "dice": "🎲",
    "game": "🎮", "games": "🎮", "chess": "♟️", "card": "🃏", "cards": "🃏", "joker": "🃏", "magic8": "🎱",
    "blood": "🩸", "bleed": "🩸", "bleeding": "🩸", "pain": "🩹", "hurt": "🩹", "scar": "🩹", "heal": "🌿", "medicine": "💊", "pill": "💊",
    "coffee": "☕", "espresso": "☕", "tea": "🍵", "drink": "🥂", "drinks": "🍹", "wine": "🍷", "champagne": "🍾",
    "beer": "🍺", "cocktail": "🍸", "bottle": "🍾", "cup": "🥤", "milk": "🥛",
    "candy": "🍬", "sweet": "🍭", "chocolate": "🍫", "cake": "🍰", "cookie": "🍪", "cherry": "🍒", "strawberry": "🍓",
    "peach": "🍑", "apple": "🍎", "lemon": "🍋", "grape": "🍇", "bread": "🍞", "pizza": "🍕", "grocery": "🛒", "shop": "🛍️", "shopping": "🛍️",
    "gift": "🎁", "present": "🎁", "ribbon": "🎀", "new": "✨", "fresh": "✨", "clean": "🧼", "perfume": "🧴",

    # Colors & Animals
    "black": "🖤", "white": "🤍", "red": "❤️", "blue": "💙", "green": "💚", "yellow": "💛", "gold": "✨", "golden": "✨",
    "silver": "🪙", "purple": "💜", "violet": "💜", "pink": "🩷", "orange": "🧡", "brown": "🤎",
    "bird": "🐦", "birds": "🕊️", "dove": "🕊️", "eagle": "🦅", "owl": "🦉", "crow": "🐦", "swan": "🦢", "flamingo": "🦩",
    "butterfly": "🦋", "butterflies": "🦋", "bee": "🐝", "spider": "🕷️", "web": "🕸️",
    "lion": "🦁", "tiger": "🐯", "wolf": "🐺", "fox": "🦊", "dog": "🐶", "puppy": "🐶", "cat": "🐱", "kitten": "🐱",
    "snake": "🐍", "dragon": "🐉", "horse": "🐎", "unicorn": "🦄", "deer": "🦌", "bear": "🐻", "shark": "🦈", "whale": "🐋", "dolphin": "🐬",

    # Punchy numeric / greeting visuals without cluttering grammar words
    "nothing": "⭕", "zero": "0️⃣", "hundred": "💯", "million": "💰",
    "bye": "👋", "hello": "👋", "hey": "👋",

    # Hindi / Hinglish lyric visuals (Romanized + Devanagari)
    "pyar": "❤️", "pyaar": "❤️", "mohabbat": "❤️", "ishq": "❤️", "prem": "❤️", "chahat": "💘", "chaahat": "💘", "ashiqui": "❤️", "aashiqui": "❤️",
    "dil": "💓", "dharkan": "💓", "dhadkan": "💓", "dhadkane": "💓", "jaan": "💖", "jaanu": "💖", "sanam": "❤️", "mehboob": "❤️", "mehbooba": "❤️", "dilbar": "💖",
    "dildar": "💖", "dilruba": "💘", "humsafar": "🫂", "hamdard": "🫂", "saath": "🤝", "saathi": "🫂", "yaar": "🫂", "yaari": "🫂", "dost": "🫂", "dosti": "🫂",
    "zindagi": "✨", "jeevan": "✨", "duniya": "🌍", "jahan": "🌍", "jahaan": "🌍", "jannat": "✨", "swarg": "☁️", "rooh": "✨", "saans": "🌬️", "saanson": "🌬️",
    "chaand": "🌙", "chand": "🌙", "chandni": "🌙", "chaandni": "🌙", "chanda": "🌙", "raat": "🌙", "raatein": "🌙", "shab": "🌙", "subah": "🌅", "sawera": "🌅", "bhor": "🌅", "fajar": "🌅",
    "sham": "🌇", "shaam": "🌇", "saanjh": "🌇", "suraj": "☀️", "dhoop": "☀️", "chhaon": "☁️", "roshni": "💡", "ujala": "💡", "ujaala": "💡", "noor": "✨", "noorani": "✨",
    "andhera": "🌑", "sitara": "⭐", "sitare": "✨", "sitaron": "✨", "taare": "✨", "taara": "⭐", "jugnu": "✨", "deepak": "🪔", "diya": "🪔", "chiraag": "🪔", "chirag": "🪔", "shama": "🕯️", "parwana": "🦋",
    "barish": "🌧️", "baarish": "🌧️", "baarishein": "🌧️", "barsaat": "🌧️", "sawan": "🌧️", "saawan": "🌧️", "rimjhim": "🌧️", "boond": "💧", "boondein": "💧", "katra": "💧", "badal": "☁️", "baadal": "☁️", "ghata": "☁️",
    "aasmaan": "☁️", "aasman": "☁️", "falak": "🌌", "zameen": "🌍", "mitti": "🌿", "paani": "💧", "pani": "💧", "nadi": "🌊", "jheel": "🏞️",
    "samundar": "🌊", "lehar": "🌊", "kinaara": "🏖️", "kashti": "⛵", "aankhein": "👀", "aankh": "👁️", "aankhon": "👀", "naina": "👀", "naino": "👀", "nazar": "👀", "nazara": "🌅", "nazaare": "🌅",
    "nigaah": "👀", "nigahein": "👀", "palkein": "👁️", "palkon": "👁️", "kajal": "👁️", "surma": "👁️", "bindiya": "✨", "jhumka": "✨", "zulf": "🌬️", "zulfein": "🌬️", "chehra": "✨", "hoth": "💋", "lab": "💋", "labon": "💋",
    "khwab": "💭", "khwaab": "💭", "khwabon": "💭", "sapna": "💭", "sapne": "💭", "yaad": "🎞️", "yaadein": "🎞️", "khayal": "💭",
    "aansu": "💧", "ashq": "💧", "rona": "💧", "muskaan": "😊", "muskurana": "😊", "hasi": "😄", "khushi": "😊", "jashn": "🎉", "mubarak": "🎉", "mehfil": "🪩", "mahfil": "🪩",
    "gham": "😔", "dard": "🩹", "zakhm": "🩹", "marham": "🩹", "tanhai": "🥀", "judai": "💔", "hijr": "💔", "bewafa": "💔", "wafa": "🤞", "akela": "🥀", "akele": "🥀", "khamosh": "🤫", "khamoshi": "🤫",
    "aag": "🔥", "shola": "🔥", "dhuan": "💨", "hawa": "💨", "hawaa": "💨", "toofan": "⛈️", "bijli": "⚡", "barf": "❄️", "fiza": "🍃", "bahaar": "🌸", "bahara": "🌸", "gulshan": "🌺", "chaman": "🌺",
    "phool": "🌸", "gul": "🌹", "gulab": "🌹", "kali": "🌷", "bagh": "🌿", "khushboo": "🌸", "titali": "🦋", "titli": "🦋", "parinda": "🕊️", "bulbul": "🐦", "koyal": "🐦", "pankh": "🪶", "parwaaz": "🕊️", "udna": "🕊️", "patang": "🪁",
    "waqt": "⏳", "pal": "⏳", "lamha": "⏳", "lamhe": "⏳", "intezar": "⏳", "safar": "🛣️", "musafir": "🧳", "raahi": "🚶", "raasta": "🛣️", "gali": "🛣️", "galiyaan": "🛣️", "manzil": "🏔️", "karvaan": "🧳",
    "geet": "🎵", "nagma": "🎵", "tarana": "🎶", "sangeet": "🎶", "sargam": "🎶", "dhun": "🎶", "taal": "🥁", "awaaz": "🎙️", "shor": "📢", "nach": "💃", "naach": "💃", "payal": "🔔", "ghungroo": "🔔",
    "nasha": "🍾", "maikhana": "🍷", "sharab": "🍷", "jaam": "🥂", "saaki": "🍷", "zeher": "☣️", "rang": "🎨", "rangreza": "🎨", "gulabi": "🩷", "neela": "💙", "kaala": "🖤", "safed": "🤍", "laal": "❤️", "mehendi": "🌿",
    "sona": "✨", "chandi": "🪙", "heera": "💎", "moti": "💎", "taaj": "👑", "raja": "👑", "rani": "👑", "choodi": "💍", "kangna": "💍",
    "vaada": "🤞", "kasam": "🤞", "duaa": "🙏", "dua": "🙏", "ibadat": "🙏", "sajda": "🙏", "mannat": "🙏", "arzi": "🙏", "shukriya": "🙏", "alvida": "👋",
    "deewana": "💘", "deewani": "💘", "diwana": "💘", "mastani": "💃", "mastana": "🕺", "fitoor": "🌀", "junoon": "🔥", "sukoon": "😌", "sakoon": "😌", "suroor": "✨", "saroor": "✨", "ishqbaazi": "💘",
    "jadu": "🪄", "jaadu": "🪄", "miracle": "🌟", "tasveer": "🖼️", "aaina": "🪞", "darpan": "🪞", "sheesha": "🪞", "khat": "✉️", "pegham": "✉️", "alfaaz": "💬", "lafz": "💬", "shayari": "📜", "shayar": "📜", "khanjar": "🗡️", "teer": "💘", "nishaani": "🎗️", "qismat": "🍀", "naseeb": "🍀", "takdir": "🌠",
    "प्यार": "❤️", "मोहब्बत": "❤️", "इश्क": "❤️", "इश्क़": "❤️", "दिल": "💓", "धड़कन": "💓", "जान": "💖", "सनम": "❤️", "रूह": "✨", "सुकून": "😌", "जुनून": "🔥", "फ़ितूर": "🌀",
    "महबूब": "❤️", "हमसफ़र": "🫂", "दोस्त": "🫂", "यार": "🫂", "यारी": "🫂", "ज़िंदगी": "✨", "जिंदगी": "✨", "दुनिया": "🌍", "जन्नत": "✨", "साँस": "🌬️", "साँसें": "🌬️",
    "चाँद": "🌙", "चांद": "🌙", "चांदनी": "🌙", "रात": "🌙", "रातें": "🌙", "सुबह": "🌅", "सवेरा": "🌅", "शाम": "🌇", "जुगनू": "✨", "शमा": "🕯️", "परवाना": "🦋",
    "सूरज": "☀️", "धूप": "☀️", "रोशनी": "💡", "उजाला": "💡", "नूर": "✨", "अंधेरा": "🌑", "तारे": "✨", "तारा": "⭐", "सितारा": "⭐", "सितारे": "✨",
    "बारिश": "🌧️", "बरसात": "🌧️", "सावन": "🌧️", "रिमझिम": "🌧️", "बूँद": "💧", "बादल": "☁️", "आसमान": "☁️", "ज़मीन": "🌍", "पानी": "💧", "नदी": "🌊", "लहर": "🌊", "किनारा": "🏖️", "कश्ती": "⛵",
    "आँखें": "👀", "आंखें": "👀", "नैन": "👀", "नयना": "👀", "नज़र": "👀", "काजल": "👁️", "ज़ुल्फ़": "🌬️", "चेहरा": "✨", "होंठ": "💋", "ख्वाब": "💭", "सपना": "💭", "सपने": "💭", "याद": "🎞️", "यादें": "🎞️",
    "आँसू": "💧", "आंसू": "💧", "मुस्कान": "😊", "हँसी": "😄", "खुशी": "😊", "जश्न": "🎉", "महफ़िल": "🪩", "दर्द": "🩹", "ग़म": "😔", "तन्हाई": "🥀", "जुदाई": "💔", "बेवफ़ा": "💔",
    "आग": "🔥", "हवा": "💨", "तूफ़ान": "⛈️", "बिजली": "⚡", "बर्फ़": "❄️", "फूल": "🌸", "गुलाब": "🌹", "ख़ुशबू": "🌸", "तितली": "🦋", "पंछी": "🕊️", "पंख": "🪶",
    "वक़्त": "⏳", "वक्त": "⏳", "पल": "⏳", "लम्हा": "⏳", "इंतज़ार": "⏳", "सफर": "🛣️", "सफ़र": "🛣️", "मुसाफ़िर": "🧳", "रास्ता": "🛣️", "मंज़िल": "🏔️",
    "गीत": "🎵", "संगीत": "🎶", "सरगम": "🎶", "धुन": "🎶", "आवाज़": "🎙️", "ख़ामोशी": "🤫", "नशा": "🍾", "जाम": "🥂", "रंग": "🎨", "पायल": "🔔", "मेहंदी": "🌿",
    "सोना": "✨", "हीरा": "💎", "ताज": "👑", "राजा": "👑", "रानी": "👑", "वादा": "🤞", "दुआ": "🙏", "इबादत": "🙏", "सजदा": "🙏", "अलविदा": "👋", "दीवाना": "💘", "दीया": "🪔", "क़िस्मत": "🍀",

    # Malayalam / Manglish lyric visuals (Romanized + Malayalam Unicode)
    "sneham": "❤️", "sneeham": "❤️", "pranayam": "❤️", "pranayini": "❤️", "ishtam": "❤️", "premam": "❤️", "premathin": "❤️", "anuraagam": "💖", "moham": "💘",
    "hridayam": "💓", "hridayame": "💓", "nenjam": "💓", "nenjile": "💓", "nenjil": "💓", "karal": "💓", "khalb": "💓", "manam": "💓", "manassu": "💓", "ullam": "💓",
    "uyir": "✨", "uyire": "✨", "uyirin": "✨", "jeevan": "✨", "jeevitham": "✨", "aathmaavu": "✨", "aathma": "✨",
    "mazha": "🌧️", "peyyum": "🌧️", "thoovanam": "🌧️", "mazhakkaalam": "🌧️", "mazhanool": "🌧️", "mazhaththulli": "💧", "maari": "🌧️",
    "kaattu": "💨", "kattu": "💨", "poonkaattu": "🍃", "thennal": "🍃", "kulir": "❄️", "thanuppu": "❄️",
    "kadal": "🌊", "kadalolam": "🌊", "thira": "🌊", "thirayum": "🌊", "puzha": "🌊", "puzhayoram": "🌊", "nadi": "🌊", "theeram": "🏖️", "thoni": "⛵", "vallam": "⛵", "kappal": "🚢", "saagarame": "🌊",
    "nila": "🌙", "nilaavu": "🌙", "nilavu": "🌙", "nilave": "🌙", "nilavil": "🌙", "vennila": "🌙", "ambili": "🌙", "chandran": "🌙", "raathri": "🌙", "rathri": "🌙", "ravu": "🌙", "raavu": "🌙", "paathira": "🌙",
    "pakal": "☀️", "suryan": "☀️", "sooryan": "☀️", "veyil": "☀️", "ilaveyil": "☀️", "venal": "☀️", "prabhatham": "🌅", "pulari": "🌅", "pular": "🌅", "udayam": "🌅", "sandhya": "🌇", "sayam": "🌇",
    "velicham": "💡", "vilakku": "🪔", "prakasham": "✨", "oli": "✨", "irul": "🌑", "niram": "🎨", "varnam": "🎨", "chuvappu": "❤️", "neela": "💙",
    "nakshathram": "⭐", "nakshathrangal": "✨", "tharam": "⭐", "tharakam": "✨", "akasham": "☁️", "aakaasham": "☁️", "megham": "☁️", "meghangal": "☁️", "kaarmukil": "⛈️", "manju": "❄️",
    "minnal": "⚡", "idi": "⛈️", "minnaminni": "✨", "minnaminungu": "✨", "kanneer": "💧", "kanneeru": "💧", "kannuneer": "💧", "thulli": "💧",
    "kannu": "👀", "mizhi": "👀", "mizhikal": "👀", "mizhikalil": "👀", "mizhiyoram": "👀",
    "chiri": "😊", "chirikkum": "😊", "punchiri": "😊", "mukhams": "✨", "mukham": "✨", "sundari": "💖", "azhak": "✨", "azhaku": "✨",
    "swapnam": "💭", "kinaavu": "💭", "kinavu": "💭", "chinthakal": "💭", "ormakal": "🎞️", "ormmakal": "🎞️", "orma": "🎞️",
    "poovu": "🌸", "pookkal": "🌸", "poovukal": "🌸", "malar": "🌺", "malare": "🌺", "poomaram": "🌳", "poomala": "💐", "mullappoo": "🌸", "panineer": "🌹", "thaamarapoo": "🪷", "mandaram": "🌺", "pankajam": "🪷", "ithal": "🌸",
    "thee": "🔥", "theeyum": "🔥", "agni": "🔥", "eriyum": "🔥", "kaalam": "⏳", "kalam": "⏳", "samayam": "⏳", "neram": "⏳", "yathra": "🛣️", "vazhi": "🛣️", "vazhiyoram": "🛣️", "kaathirippu": "⏳", "viraham": "💔", "nombaram": "🩹",
    "paattu": "🎵", "pattu": "🎵", "gaanam": "🎵", "paadum": "🎤", "sangeetham": "🎶", "ragam": "🎶", "raagam": "🎶", "thalam": "🥁", "thaalam": "🥁", "chenda": "🥁", "melam": "🥁", "veena": "🎻", "tharattu": "🎶",
    "kuyil": "🐦", "kuyile": "🐦", "kili": "🐦", "kunjikili": "🐦", "pakshi": "🕊️", "thumbi": "🦋", "mayil": "🦚", "mayile": "🦚", "chiraku": "🪶",
    "thozhan": "🫂", "thozha": "🫂", "sakhi": "🫂", "koottu": "🫂", "koottukari": "🫂", "kanmani": "💖", "kanmaniye": "💖", "priyane": "💖", "madhuram": "🍯", "then": "🍯",
    "veedu": "🏠", "poomukham": "🏡", "kudil": "🏡", "vaathil": "🚪", "janala": "🪟", "kannadi": "🪞", "kannaadi": "🪞", "kottaram": "🏰", "ambalam": "🛕", "nilappanthal": "🎊",
    "mutthu": "💎", "muthu": "💎", "manimuthu": "💎", "rathnam": "💎", "swarnam": "✨", "velli": "🪙", "rajavu": "👑", "rani": "👑",
    "aaghosham": "🎉", "onam": "🌼", "vishu": "🌼", "pooram": "🎉", "kalyanam": "💒", "kudukku": "🔔", "maayavi": "🪄", "maya": "🌀", "athishayam": "🌟",
    "shanthi": "🕊️", "santhosham": "😊", "sukham": "😌", "prarthana": "🙏", "daivam": "✨", "deivam": "✨", "anugraham": "🙏", "swargam": "✨", "nandi": "🙏", "raktham": "🩸", "maranam": "🥀",
    "സ്നേഹം": "❤️", "പ്രണയം": "❤️", "പ്രണയിനി": "❤️", "ഇഷ്ടം": "❤️", "ഹൃദയം": "💓", "നെഞ്ച്": "💓", "മനസ്സ്": "💓", "കൽബ്": "💓", "ജീവൻ": "✨", "ജീവിതം": "✨", "ഉയിർ": "✨", "ഉയിരേ": "✨",
    "മഴ": "🌧️", "മഴത്തുള്ളി": "💧", "തൂവാനം": "🌧️", "നിലാവ്": "🌙", "നിലാ": "🌙", "നിലാവേ": "🌙", "വെണ്ണിലാ": "🌙", "അമ്പിളി": "🌙", "രാത്രി": "🌙", "രാവ്": "🌙", "ചന്ദ്രൻ": "🌙",
    "സൂര്യൻ": "☀️", "വെയിൽ": "☀️", "പകൽ": "☀️", "പുലരി": "🌅", "പുലർകാലം": "🌅", "ഉദയം": "🌅", "സന്ധ്യ": "🌇", "വെളിച്ചം": "💡", "വിളക്ക്": "🪔", "ഇരുൾ": "🌑",
    "നക്ഷത്രം": "⭐", "താരം": "⭐", "മിന്നാമിന്നി": "✨", "ആകാശം": "☁️", "മേഘം": "☁️", "മഞ്ഞ്": "❄️", "മഞ്ഞുതുള്ളി": "❄️", "കുളിർ": "❄️",
    "കാറ്റ്": "💨", "പൂങ്കാറ്റ്": "🍃", "തെന്നൽ": "🍃", "മിന്നൽ": "⚡", "ഇടി": "⛈️", "കടൽ": "🌊", "തിര": "🌊", "പുഴ": "🌊", "തീരം": "🏖️", "തോണി": "⛵",
    "മിഴി": "👀", "മിഴികൾ": "👀", "കണ്ണ്": "👀", "കണ്ണീർ": "💧", "കണ്ണുനീർ": "💧", "ചിരി": "😊", "പുഞ്ചിരി": "😊", "ചുണ്ട്": "💋", "മൊഴി": "💬",
    "സ്വപ്നം": "💭", "കിനാവ്": "💭", "ഓർമ്മ": "🎞️", "ഓർമ്മകൾ": "🎞️", "കഥ": "📖", "കവിത": "📜", "വിരഹം": "💔", "ദുഃഖം": "😔", "സന്തോഷം": "😊",
    "പൂവ്": "🌸", "പൂക്കൾ": "🌸", "പൂമാല": "💐", "മലർ": "🌺", "പൂമരം": "🌳", "പൂമുഖം": "🏡", "മധുരം": "🍯", "തേൻ": "🍯",
    "തീ": "🔥", "കാലം": "⏳", "സമയം": "⏳", "നേരം": "⏳", "ലോകം": "🌍", "യാത്ര": "🛣️", "വഴി": "🛣️", "സ്വർഗ്ഗം": "✨",
    "പാട്ട്": "🎵", "സംഗീതം": "🎶", "രാഗം": "🎶", "താളം": "🥁", "താരാട്ട്": "🎶", "കുയിൽ": "🐦", "കിളി": "🐦", "തുമ്പി": "🦋", "മയിൽ": "🦚", "ചിറക്": "🪶",
    "വീട്": "🏠", "വാതിൽ": "🚪", "ജനാല": "🪟", "കണ്ണാടി": "🪞", "സ്വർണ്ണം": "✨", "മുത്ത്": "💎", "രാജാവ്": "👑", "ശാന്തി": "🕊️", "പ്രാർത്ഥന": "🙏", "ആഘോഷം": "🎉",

    # Tamil / Tanglish lyric visuals (Romanized + Tamil Unicode)
    "kaadhal": "❤️", "kadhal": "❤️", "kaathal": "❤️", "kaadhalan": "💘", "kaadhali": "💘", "kaadhalil": "❤️", "aasai": "💘", "anbu": "💖", "anbe": "💖", "paasam": "🫂",
    "idhayam": "💓", "nenjam": "💓", "nenjil": "💓", "nenjukkul": "💓", "manasu": "💓", "uyire": "✨", "ennuyire": "✨", "aathma": "✨",
    "azhage": "✨", "azhagu": "✨", "azhagi": "💖", "penne": "👩", "kanna": "💖", "kannamma": "💖", "chellam": "💖", "ennavale": "💖", "vaseegara": "✨",
    "mazhai": "🌧️", "mazhaiyil": "🌧️", "saaral": "🌦️", "nilaa": "🌙", "nilave": "🌙", "pagal": "☀️", "sooriyan": "☀️",
    "kaalai": "🌅", "maalai": "🌇", "andhi": "🌇", "vidiyal": "🌅", "vaanam": "☁️", "vaanavil": "🌈", "megam": "☁️", "minnal": "⚡", "idi": "⛈️", "puyal": "⛈️",
    "kaatru": "💨", "kaatrodu": "💨", "poongaatru": "🍃", "thendral": "🍃", "suvaasam": "🌬️",
    "kadal": "🌊", "kadaloram": "🏖️", "alai": "🌊", "nadhi": "🌊", "aruvi": "🌊", "malligai": "🌸", "poo": "🌸", "roja": "🌹", "mullai": "🌸", "thaamarai": "🪷", "sembaruthi": "🌺",
    "neruppu": "🔥", "erimalai": "🌋", "kann": "👁️", "kan": "👁️", "kangal": "👀", "vizhi": "👀", "vizhigal": "👀", "sirippu": "😊", "punnagai": "😊", "mutham": "💋", "mounam": "🤫", "nisaptham": "🤫",
    "kanavu": "💭", "kanaa": "💭", "ninaivu": "🎞️", "ninaivugal": "🎞️", "ulagam": "🌍", "boomi": "🌍", "payanam": "🛣️", "kaathiruppen": "⏳", "thanimai": "🥀",
    "isai": "🎶", "paadal": "🎵", "osai": "🔊", "thangam": "✨", "vairam": "💎", "mutham": "💋", "raja": "👑", "natchathiram": "⭐", "vinmeen": "🌟",
    "nanba": "🫂", "nanban": "🫂", "machan": "🫂", "thozha": "🫂", "thozhi": "🫂", "vaazhkai": "✨", "aanandham": "😊", "magizhchi": "😊", "santhosam": "😊", "sogam": "😔", "vali": "🩹",
    "paravai": "🕊️", "siragu": "🪶", "vannam": "🎨", "vanna": "🎨", "kalyanam": "💒", "thaali": "💍", "pottu": "✨", "kovil": "🛕", "koil": "🛕", "vetri": "🏆", "athisayam": "🌟", "maayam": "🪄",
    "காதல்": "❤️", "காதலி": "💘", "ஆசை": "💘", "அன்பு": "💖", "அன்பே": "💖", "பாசம்": "🫂", "இதயம்": "💓", "நெஞ்சம்": "💓", "நெஞ்சில்": "💓", "மனசு": "💓", "உயிர்": "✨", "உயிரே": "✨",
    "அழகு": "✨", "அழகே": "✨", "கண்மணி": "💖", "பெண்ணே": "👩", "செல்லம்": "💖", "மழை": "🌧️", "தூவானம்": "🌧️", "சாரல்": "🌦️",
    "நிலா": "🌙", "நிலவு": "🌙", "வெண்ணிலா": "🌙", "சந்திரன்": "🌙", "சூரியன்": "☀️", "இரவு": "🌙", "பகல்": "☀️", "காலை": "🌅", "மாலை": "🌇", "விடியல்": "🌅",
    "வானம்": "☁️", "வானவில்": "🌈", "மேகம்": "☁️", "மின்னல்": "⚡", "இடி": "⛈️", "புயல்": "⛈️", "காற்று": "💨", "தென்றல்": "🍃", "பூங்காற்று": "🍃",
    "கடல்": "🌊", "அலை": "🌊", "நதி": "🌊", "அருவி": "🌊", "மலர்": "🌺", "பூ": "🌸", "பூக்கள்": "🌸", "ரோஜா": "🌹", "முல்லை": "🌸", "தாமரை": "🪷", "மல்லிகை": "🌸",
    "தீ": "🔥", "நெருப்பு": "🔥", "கண்": "👁️", "கண்கள்": "👀", "விழி": "👀", "விழிகள்": "👀", "கண்ணீர்": "💧",
    "சிரிப்பு": "😊", "புன்னகை": "😊", "முத்தம்": "💋", "மௌனம்": "🤫", "கனவு": "💭", "நினைவு": "🎞️", "நினைவுகள்": "🎞️", "உலகம்": "🌍", "பூமி": "🌍", "பயணம்": "🛣️", "வழி": "🛣️",
    "பாட்டு": "🎵", "பாடல்": "🎵", "இசை": "🎶", "தங்கம்": "✨", "வைரம்": "💎", "முத்து": "💎", "ராஜா": "👑", "ராணி": "👑", "வீடு": "🏠", "நட்சத்திரம்": "⭐", "விண்மீன்": "🌟",
    "நண்பா": "🫂", "நண்பன்": "🫂", "மச்சான்": "🫂", "தோழா": "🫂", "வாழ்க்கை": "✨", "சந்தோஷம்": "😊", "மகிழ்ச்சி": "😊", "சோகம்": "😔", "வலி": "🩹", "தனிமை": "🥀",
    "மயில்": "🦚", "குயில்": "🐦", "பறவை": "🕊️", "சிறகு": "🪶", "வண்ணம்": "🎨", "கல்யாணம்": "💒", "வெற்றி": "🏆", "விளக்கு": "🪔", "பனி": "❄️", "காலம்": "⏳",

    # Extra high-frequency English pop/R&B/rap/indie words for dense expressive Visual lyrics
    "feel": "💫", "feeling": "💫", "mood": "✨", "vibe": "✨", "vibes": "✨", "aura": "✨", "glowup": "✨",
    "stay": "🫂", "leave": "🚪", "leaving": "🚪", "fade": "🌫️", "fading": "🌫️", "lost": "🧭", "found": "🧭",
    "save": "🛟", "rescue": "🛟", "alive": "⚡", "dead": "💀", "die": "💀", "dying": "🥀", "born": "🌟",
    "young": "✨", "forever": "♾️", "truth": "🔆", "honest": "🔆", "secret": "🤫", "whisper": "🗣️",
    "close": "🫂", "apart": "💔", "distance": "🛣️", "far": "🌌", "deep": "🌊", "drown": "🌊", "drowning": "🌊",
    "sink": "⚓", "float": "🎈", "rise": "🚀", "soar": "🦅", "crash": "💥", "collide": "💥",
    "burnout": "🔥", "ember": "🔥", "ignite": "🔥", "freeze": "🧊", "shiver": "🥶", "chill": "❄️",
    "butterflies": "🦋", "wings": "🪶", "feather": "🪶", "halo": "😇", "sin": "😈", "sinner": "😈",
    "pray": "🙏", "grace": "🕊️", "destiny": "🌠", "fate": "🌠", "fortune": "🍀", "wish": "🌠",
    "midnight": "🌙", "starry": "🌌", "cosmic": "🌌", "orbit": "🪐", "gravity": "🪐", "horizon": "🌅",
    "thunderstorm": "⛈️", "lightning": "⚡", "spark": "✨", "neon": "🔆", "prism": "🌈", "aurora": "🌌",
    "velvet": "🍷", "silk": "🎀", "champagne": "🍾", "liquor": "🥃", "whiskey": "🥃", "smoke": "💨",
    "mirror": "🪞", "reflection": "🪞", "glass": "🥂", "crystal": "🔮", "blade": "🗡️", "arrow": "💘",
    "crown": "👑", "empire": "🏰", "kingdom": "👑", "throne": "👑", "hero": "🦸", "villain": "😈",
    "stranger": "👤", "ghosting": "👻", "haunt": "👻", "haunted": "👻", "nightlife": "🌃", "skyline": "🏙️",
    "freeway": "🛣️", "speeding": "🏎️", "drift": "🏎️", "cruising": "🚗", "cruisin": "🚗",
    "spotlight": "🔦", "encore": "👏", "stage": "🎭", "chorus": "🎶", "harmony": "🎶", "lyrics": "📜",
    "melodies": "🎶", "acoustic": "🎸", "synth": "🎹", "stereo": "🔊", "tempo": "⏱️", "echoes": "〰️",
    "photograph": "📷", "polaroid": "📸", "snapshot": "📸", "reel": "🎞️", "cinematic": "🎬",
    "summer": "🌴", "tropical": "🏝️", "island": "🏝️", "paradise": "🌴", "sunset": "🌇", "twilight": "🌆",
    "bloom": "🌺", "blossom": "🌸", "wildflower": "🌼", "daisy": "🌼", "lavender": "🪻", "cherry": "🍒",
    "honey": "🍯", "sweet": "🍭", "sugar": "🍬", "bitter": "🍋", "toxic": "☣️", "venom": "🐍",
    "scar": "🩹", "scars": "🩹", "wound": "🩹", "cure": "🌿", "remedy": "🌿", "relief": "😌",
    "laughing": "😄", "giggling": "😄", "smirk": "😏", "blush": "😊", "adore": "😍", "obsessed": "💘",
    "heartbeat": "💗", "pulse": "💓", "breathe": "🌬️", "exhale": "💨", "inhale": "🌬️",
    "promise": "🤞", "forevermore": "♾️", "always": "♾️", "endless": "♾️", "infinite": "♾️",
    "money": "💵", "wealth": "💰", "million": "💰", "billion": "💰", "rich": "💎", "luxury": "💎",
    "celebration": "🎉", "champ": "🏆", "victory": "🏆", "golden": "✨", "shiny": "✨",

    # Explicit / Profanity / Rap & Pop Slang (English + Hindi/Malayalam/Tamil)
    "fuck": "🤬", "fucked": "💥", "fucker": "🤬", "fucking": "🤬", "motherfucker": "🤬", "mf": "🤬",
    "shit": "💩", "shitty": "💩", "bullshit": "💩", "bs": "💩", "crap": "💩",
    "bitch": "🐶", "bitches": "🐶", "bastard": "😡", "ass": "🍑", "asshole": "🤬", "arse": "🍑",
    "damn": "💢", "dammit": "💢", "goddamn": "💢", "hell": "🔥", "wtf": "🤯", "stfu": "🤐",
    "dick": "🍆", "cock": "🍆", "pussy": "🐱", "pusssy": "🐱", "sex": "❤️‍🔥", "sexy": "🔥", "horny": "🥵",
    "hoe": "💋", "hoes": "💋", "whore": "💄", "slut": "💋", "baddie": "💅", "freak": "😈",
    "piss": "💢", "pissed": "😡", "suck": "👎", "sucks": "👎", "idiot": "🤡", "stupid": "🤡", "dumb": "🤡",
    "psycho": "😵‍💫", "savage": "🐺", "badass": "🕶️", "kill": "🔪", "murder": "🩸", "dead": "💀",
    "die": "💀", "death": "☠️", "grave": "🪦", "blood": "🩸", "gun": "🔫", "shoot": "🔫",
    "weed": "🌿", "kush": "🌿", "smoke": "💨", "high": "😶‍🌫️", "drunk": "🍻", "wasted": "🥴",
    "hangover": "🤕", "shots": "🥃", "vodka": "🍸", "tequila": "🍋", "henny": "🥃", "hennessy": "🥃",
    "gin": "🍸", "beer": "🍺", "lean": "🟣", "perc": "💊", "pills": "💊", "drug": "💊", "drugs": "💊",
    "flex": "💪", "drip": "💧", "racks": "💵", "bands": "💵", "cash": "💵", "bag": "💰",
    "saala": "💢", "saale": "💢", "kamina": "😈", "kaminey": "😈", "harami": "😈", "pagal": "🤪",
    "bewakoof": "🤡", "pataka": "🧨", "bawaal": "💥", "jhakaas": "🔥", "thug": "🕶️",
    "machi": "🫂", "machan": "🫂", "thala": "👑", "mass": "🔥", "pwoli": "🔥", "polichu": "💥",
    "kidu": "⚡", "aliyan": "🤜", "thendi": "💢", "poda": "👋", "podi": "👋", "myre": "🤬",
}

_CENSORED_BAD_WORDS = {
    "fck": "🤬", "fuk": "🤬", "fuq": "🤬", "fking": "🤬", "fkin": "🤬", "fk": "🤬", "mf": "🤬",
    "sht": "💩", "shyt": "💩", "btch": "🐶", "bch": "🐶", "dmn": "💢", "azz": "🍑",
    "dck": "🍆", "cck": "🍆", "pssy": "🐱", "sx": "❤️‍🔥", "a$$": "🍑", "b!tch": "🐶", "f**k": "🤬",
}

FONT_MAP = {
    "Geometric": ("segoeuib.ttf", "segoeui.ttf"),
    "Futura": ("calibrib.ttf", "calibri.ttf"),
    "Didone": ("timesbd.ttf", "times.ttf"),
    "Grotesque": ("arialbd.ttf", "arial.ttf"),
    "Rounded": ("seguisb.ttf", "segoeui.ttf"),
    "Serif": ("georgiab.ttf", "georgia.ttf"),
}


def _hex_to_rgb(hx, fallback=(236, 72, 153)):
    s = (hx or "").lstrip("#")
    if len(s) == 6:
        try:
            return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            pass
    return fallback


def _word_icon(word: str):
    if not word:
        return None
    low = word.lower().strip()
    if any(ch in low for ch in "*$@#!") and low in _CENSORED_BAD_WORDS:
        return _CENSORED_BAD_WORDS[low]
    if any(ch in low for ch in "*$@#"):
        de_cens = re.sub(r"[*$@#]+", "", low)
        de_cens_a = re.sub(r"[^a-z]", "", de_cens)
        if de_cens_a in _CENSORED_BAD_WORDS:
            return _CENSORED_BAD_WORDS[de_cens_a]
        if re.fullmatch(r"f[^a-z]*c?k\w*", low):
            return "🤬"
        if re.fullmatch(r"s[^a-z]*t\w*", low) and len(low) >= 4:
            return "💩"
        if re.fullmatch(r"b[^a-z]*t?ch\w*", low):
            return "🐶"
        if re.fullmatch(r"p[^a-z]*u*s+y\w*", low):
            return "🐱"
        if re.fullmatch(r"a[^a-z]{2,}", low):
            return "🍑"
    bare_ascii = re.sub(r"[^a-z]", "", low)
    if bare_ascii in _CENSORED_BAD_WORDS:
        return _CENSORED_BAD_WORDS[bare_ascii]
    if bare_ascii:
        hit = WORD_VISUALS.get(bare_ascii)
        if hit:
            return hit
        cands = []
        if bare_ascii.endswith("ies") and len(bare_ascii) > 4:
            cands.append(bare_ascii[:-3] + "y")
        if bare_ascii.endswith("ves") and len(bare_ascii) > 4:
            cands.append(bare_ascii[:-3] + "f")
        if bare_ascii.endswith("es") and len(bare_ascii) > 3:
            cands.append(bare_ascii[:-2])
        if bare_ascii.endswith("s") and len(bare_ascii) > 3:
            cands.append(bare_ascii[:-1])
        if bare_ascii.endswith("ing") and len(bare_ascii) > 5:
            stem = bare_ascii[:-3]
            cands.extend([stem, stem + "e"])
            if len(stem) >= 2 and stem[-1] == stem[-2]:
                cands.append(stem[:-1])
        if bare_ascii.endswith("in") and len(bare_ascii) > 4:
            stem = bare_ascii[:-2]
            cands.extend([stem, stem + "e"])
        if bare_ascii.endswith("ed") and len(bare_ascii) > 4:
            stem = bare_ascii[:-2]
            cands.extend([stem, stem + "e", bare_ascii[:-1]])
            if len(stem) >= 2 and stem[-1] == stem[-2]:
                cands.append(stem[:-1])
        if bare_ascii.endswith("ly") and len(bare_ascii) > 4:
            cands.append(bare_ascii[:-2])
        if bare_ascii.endswith("y") and len(bare_ascii) > 4:
            cands.append(bare_ascii[:-1])
        for suf in ("less", "ness", "ful", "ment", "ous"):
            if bare_ascii.endswith(suf) and len(bare_ascii) > len(suf) + 3:
                cands.append(bare_ascii[:-len(suf)])
        # Hindi / Malayalam / Tamil Romanized common inflections (plurals, case markers, vocatives)
        for ind_suf in (
            "kalil", "kalude", "kale", "galil", "galai", "gal", "kal",
            "inte", "inde", "ude", "ode", "odu", "yodu", "yil", "il",
            "iyan", "iyaan", "iyum", "um", "ein", "on", "aan", "aa", "ai", "ae", "ey",
        ):
            if bare_ascii.endswith(ind_suf) and len(bare_ascii) > len(ind_suf) + 2:
                st = bare_ascii[:-len(ind_suf)]
                cands.extend([st, st + "a", st + "u", st + "i"])
                if st.endswith("y") and len(st) > 3:
                    cands.append(st[:-1])
        if bare_ascii.startswith("un") and len(bare_ascii) > 5:
            cands.append(bare_ascii[2:])
        for c in cands:
            hit = WORD_VISUALS.get(c)
            if hit:
                return hit
    bare_uni = re.sub(r"[^\w\u0900-\u0963\u0966-\u0D7F\u200C\u200D]", "", low)
    if not bare_uni:
        return None
    hit = WORD_VISUALS.get(bare_uni)
    if hit:
        return hit
    # Common native-script inflections in Malayalam/Tamil/Hindi
    for u_suf in ("കൾ", "കൾക്ക്", "യിൽ", "ിൽ", "ന്റെ", "യുടെ", "ോടെ", "ോട്", "ഉം", "കൾ",
                  "கள்", "களை", "களில்", "ில்", "இல்", "உம்", "ஆய்", "ஓடு", "க்காக",
                  "ों", "ओं", "एं", "याँ", "ियां", "ो"):
        if bare_uni.endswith(u_suf) and len(bare_uni) > len(u_suf) + 1:
            hit = WORD_VISUALS.get(bare_uni[:-len(u_suf)])
            if hit:
                return hit
    return None


_INSTRUMENTAL_LINE_RE = re.compile(r"^[\s\u2669-\u266f\U0001f3b5\U0001f3b6\u2022\u00b7\u2026\.\-\u2014\u2013~_*|/\\()\[\]]+$")
_INSTRUMENTAL_WORDS = {"instrumental", "music", "interlude", "intro", "outro", "solo", "break", "vocal break", "instrumental break"}
_MUSIC_SYMBOL_STRIP_RE = re.compile(r"[\u2669-\u266f\U0001f3b5\U0001f3b6\u200b-\u200f\ufeff\ufe0e\ufe0f\xad]+")
_ELONGATED_WORD_RE = re.compile(r"([aeiouy])\1{1,}|^(o+h+|a+h+|m+h*m+|h+m+|e+h+|u+h+|w+h+o+a+|y+e+a+h+|h+e+y+)$", re.IGNORECASE)
_LIGHT_FUNC_WORDS = {
    "a", "an", "the", "in", "on", "at", "to", "of", "for", "and", "or",
    "but", "is", "am", "are", "be", "it", "its", "by", "as", "from", "with",
}


def _is_instrumental_marker(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if _INSTRUMENTAL_LINE_RE.match(t):
        return True
    bare = re.sub(r"[\(\)\[\]\.\-\u2014\u2013~_*\u2669-\u266f\U0001f3b5\U0001f3b6]+", " ", t).strip().lower()
    return not bare or bare in _INSTRUMENTAL_WORDS


def _sanitize_lyric_text(text: str) -> str:
    cleaned = _MUSIC_SYMBOL_STRIP_RE.sub("", text or "")
    return re.sub(r"\s+", " ", cleaned).strip()


_DUET_ARTIST_RE = re.compile(r"\b(?:feat\.?|ft\.?|featuring|with)\b|[,&/×+]", re.IGNORECASE)
_SECTION_TAG_RE = re.compile(
    r"\[?\b(verse\s*\d*|chorus|pre-?chorus|post-?chorus|hook|drop|bridge|outro|intro|part\s*\d+|interlude)\b\]?",
    re.IGNORECASE,
)
_SPEAKER_PREFIX_RE = re.compile(r"^(?:\[([A-Za-z0-9 ._-]{2,24})\]|([A-Za-z][A-Za-z0-9 ._-]{1,22}):)\s+")
_CHORUS_TAG_RE = re.compile(r"\b(chorus|drop|hook|post-?chorus)\b", re.IGNORECASE)


def _is_duet_artist(artist: str = "", title: str = "") -> bool:
    comb = f"{artist or ''} {title or ''}"
    return bool(_DUET_ARTIST_RE.search(comb))


def _tag_duet_and_sections(lines: list, artist: str = "", title: str = ""):
    """Annotates each lyric line with vocal_slot (0=accent1, 1=accent2) and is_chorus."""
    if not lines:
        return lines
    duet_track = _is_duet_artist(artist, title)
    text_counts = {}
    for ln in lines:
        norm = re.sub(r"[\(\)\[\],.!?]+", "", (ln.get("text") or "").lower()).strip()
        if len(norm) >= 6:
            text_counts[norm] = text_counts.get(norm, 0) + 1

    cur_slot = 0
    cur_speaker = ""
    in_chorus = False
    for i, ln in enumerate(lines):
        txt = (ln.get("text") or "").strip()
        t_start = float(ln.get("time", 0.0))
        prev_end = float(lines[i - 1].get("end", t_start)) if i > 0 else t_start
        gap = t_start - prev_end

        sec_m = _SECTION_TAG_RE.search(txt)
        spk_m = _SPEAKER_PREFIX_RE.match(txt)
        has_feat_inline = bool(_DUET_ARTIST_RE.search(txt))
        is_pure_paren = txt.startswith("(") and txt.endswith(")") and len(txt) > 2

        if sec_m:
            sec_word = sec_m.group(1).lower()
            in_chorus = bool(_CHORUS_TAG_RE.search(sec_word))
            cur_slot = 1 - cur_slot
        elif spk_m:
            spk = (spk_m.group(1) or spk_m.group(2) or "").strip().lower()
            if spk and spk != cur_speaker:
                cur_speaker = spk
                cur_slot = 1 - cur_slot
        elif has_feat_inline:
            cur_slot = 1
        elif is_pure_paren:
            # Call-and-response parenthesized line switches accent immediately for that line
            pass
        elif duet_track and i > 0:
            # Alternate between artists across stanza gaps (>1.6s) or verse/bridge transitions
            if gap > 1.65:
                cur_slot = 1 - cur_slot

        norm = re.sub(r"[\(\)\[\],.!?]+", "", txt.lower()).strip()
        words = ln.get("words") or []
        dur_l = max(0.35, float(ln.get("end", t_start + 1.0)) - t_start)
        wps = len(words) / dur_l
        rep_chorus = (text_counts.get(norm, 0) >= 2 and wps >= 1.6)
        ln["vocal_slot"] = (1 - cur_slot) if is_pure_paren else cur_slot
        ln["is_chorus"] = bool(in_chorus or rep_chorus)
    return lines


def _slow_cue_weight(word: str, is_final: bool, gap: float, n_words: int) -> float:
    """Estimates relative sung duration with slow-cue hold, melisma, punctuation, and Indic syllable awareness."""
    core_lat = re.sub(r"[^A-Za-z0-9]", "", word)
    core_uni = re.sub(r"[^\w\u0900-\u0963\u0966-\u0D7F\u200C\u200D]", "", word)
    if core_lat:
        alpha_len = len(core_lat)
        vowel_groups = len(re.findall(r"[aeiouy]+", core_lat.lower())) or 1
    else:
        # Count Indic aksharas (base consonants & independent vowels rather than combining signs)
        base_chars = [
            c for c in core_uni
            if not (
                0x093E <= ord(c) <= 0x094D
                or 0x0D3E <= ord(c) <= 0x0D4D
                or 0x0BBE <= ord(c) <= 0x0BCD
                or ord(c) in (0x0901, 0x0902, 0x093C, 0x0D02, 0x0D03, 0x0B82)
            )
        ]
        alpha_len = max(1, len(core_uni))
        vowel_groups = max(1, len(base_chars))
    w_base = max(1.4, float(alpha_len) * 0.72 + vowel_groups * 1.15)

    low = core_lat.lower()
    has_punct_slow = ("..." in word) or ("\u2026" in word) or ("\u2014" in word) or ("\u2013" in word) or ("~" in word)
    has_pause_punct = word.endswith((",", ";", ":", "?", "!", "।", "॥"))
    has_melisma = ("-" in word.strip("-")) or bool(_ELONGATED_WORD_RE.search(core_lat))

    if low in _LIGHT_FUNC_WORDS and not (is_final or has_punct_slow or has_pause_punct or has_melisma):
        w_base *= 0.62

    if has_melisma:
        w_base += 4.2
    if has_punct_slow:
        w_base += 4.6
    elif has_pause_punct:
        w_base += 2.6

    if is_final:
        # Only allocate excess time beyond natural multi-word speech onto the sustained closing word
        expected_spoken = max(1.1, n_words * 0.58)
        excess_tail = max(0.0, gap - expected_spoken)
        hold_factor = 1.38 + min(3.8, excess_tail * 0.72)
        w_base = w_base * hold_factor + excess_tail * 2.1
    return max(0.9, w_base)


_YRC_CREDIT_RE = re.compile(
    r"^(?:\u4f5c\u8bcd|\u4f5c\u66f2|\u7f16\u66f2|\u5236\u4f5c\u4eba|\u6df7\u97f3|\u6bcd\u5e26|"
    r"\u5f55\u97f3|\u7edf\u7b79|\u76d1\u5236|\u548c\u58f0|\u5409\u4ed6|\u8d1d\u65af|\u9f13|"
    r"\u51fa\u54c1|\u53d1\u884c|lyrics?\s*by|composed\s*by|produced\s*by|written\s*by)\s*[:\uff1a]",
    re.IGNORECASE,
)


def _is_yrc_metadata_line(text: str, title: str = "", artist: str = "") -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if _YRC_CREDIT_RE.match(t):
        return True
    low = t.lower()
    if re.fullmatch(r"[\(\uff08\[].{0,40}\b(?:feat|ft)\.?\b.{0,40}[\)\uff09\]]", low):
        return True
    if low.endswith(" lyrics") and len(t) <= 80:
        t_tok = _tokens(t)
        if t_tok & (_tokens(title) | _tokens(artist)):
            return True
    return False


def _clean_track_meta(title: str, artist: str):
    t = (title or "").strip()
    a = (artist or "").strip()
    if a.lower().endswith(" - topic"):
        a = a[:-8].strip()
    clean_a = "" if a.lower() in _GENERIC_ARTISTS else a
    if not clean_a and " - " in t:
        parts = t.split(" - ", 1)
        if len(parts[0].strip()) >= 2 and len(parts[1].strip()) >= 2:
            clean_a, t = parts[0].strip(), parts[1].strip()
    t_no_junk = _JUNK_TITLE_RE.sub("", t).strip() or t
    t_no_feat = _FEAT_RE.sub("", t_no_junk).strip() or t_no_junk
    return t, t_no_junk, t_no_feat, clean_a


def _tokens(s: str):
    return set(re.findall(r"(?:[^\W_]|[\u0900-\u0963\u0966-\u0D7F\u200C\u200D])+", (s or "").lower()))


def _detect_lyric_script(text: str) -> str:
    """Detects primary writing script across Malayalam, Hindi/Devanagari, Tamil, other Indic, CJK, or Roman."""
    ml = hi = ta = other_in = cjk = lat = 0
    for ch in (text or ""):
        o = ord(ch)
        if 0x0D00 <= o <= 0x0D7F:
            ml += 1
        elif 0x0900 <= o <= 0x097F:
            hi += 1
        elif 0x0B80 <= o <= 0x0BFF:
            ta += 1
        elif 0x0980 <= o <= 0x0CFF:
            other_in += 1
        elif (0x3040 <= o <= 0x9FFF) or (0xAC00 <= o <= 0xD7AF):
            cjk += 1
        elif ("a" <= ch.lower() <= "z"):
            lat += 1
    if ml >= max(4, hi, ta, other_in):
        return "malayalam"
    if hi >= max(4, ml, ta, other_in):
        return "hindi"
    if ta >= max(4, ml, hi, other_in):
        return "tamil"
    if other_in >= max(4, ml, hi, ta):
        return "other_indic"
    if cjk >= 4 and cjk > lat:
        return "cjk"
    return "roman"


# Phonetic Tamil -> Tanglish maps
_TA_VOWELS = {
    "\u0b85": "a", "\u0b86": "aa", "\u0b87": "i", "\u0b88": "ee", "\u0b89": "u", "\u0b8a": "oo",
    "\u0b8e": "e", "\u0b8f": "ee", "\u0b90": "ai", "\u0b92": "o", "\u0b93": "oo", "\u0b94": "au",
}
_TA_MATRAS = {
    "\u0bbe": "aa", "\u0bbf": "i", "\u0bc0": "ee", "\u0bc1": "u", "\u0bc2": "oo",
    "\u0bc6": "e", "\u0bc7": "ee", "\u0bc8": "ai", "\u0bca": "o", "\u0bcb": "oo", "\u0bcc": "au", "\u0bd7": "au",
}
_TA_CONS = {
    "\u0b95": "k", "\u0b99": "ng", "\u0b9a": "s", "\u0b9c": "j", "\u0b9e": "nj",
    "\u0b9f": "t", "\u0ba3": "n", "\u0ba4": "th", "\u0ba8": "n", "\u0ba9": "n",
    "\u0baa": "p", "\u0bae": "m", "\u0baf": "y", "\u0bb0": "r", "\u0bb1": "r",
    "\u0bb2": "l", "\u0bb3": "l", "\u0bb4": "zh", "\u0bb5": "v", "\u0bb6": "sh",
    "\u0bb7": "sh", "\u0bb8": "s", "\u0bb9": "h",
}

# Lightweight phonetic Devanagari (Hindi) & Malayalam -> Hinglish/Manglish Romanizer
_DEVA_VOWELS = {
    "\u0905": "a", "\u0906": "aa", "\u0907": "i", "\u0908": "ee", "\u0909": "u", "\u090a": "oo",
    "\u090b": "ri", "\u090f": "e", "\u0910": "ai", "\u0913": "o", "\u0914": "au", "\u0911": "o",
}
_DEVA_MATRAS = {
    "\u093e": "aa", "\u093f": "i", "\u0940": "ee", "\u0941": "u", "\u0942": "oo",
    "\u0943": "ri", "\u0947": "e", "\u0948": "ai", "\u094b": "o", "\u094c": "au", "\u0949": "o",
}
_DEVA_CONS = {
    "\u0915": "k", "\u0916": "kh", "\u0917": "g", "\u0918": "gh", "\u0919": "ng",
    "\u091a": "ch", "\u091b": "chh", "\u091c": "j", "\u091d": "jh", "\u091e": "ny",
    "\u091f": "t", "\u0920": "th", "\u0921": "d", "\u0922": "dh", "\u0923": "n",
    "\u0924": "t", "\u0925": "th", "\u0926": "d", "\u0927": "dh", "\u0928": "n",
    "\u0929": "n", "\u092a": "p", "\u092b": "ph", "\u092c": "b", "\u092d": "bh", "\u092e": "m",
    "\u092f": "y", "\u0930": "r", "\u0931": "r", "\u0932": "l", "\u0933": "l", "\u0935": "v",
    "\u0936": "sh", "\u0937": "sh", "\u0938": "s", "\u0939": "h",
    "\u0958": "q", "\u0959": "kh", "\u095a": "gh", "\u095b": "z", "\u095c": "d", "\u095d": "dh", "\u095e": "f",
}
_ML_VOWELS = {
    "\u0d05": "a", "\u0d06": "aa", "\u0d07": "i", "\u0d08": "ee", "\u0d09": "u", "\u0d0a": "oo",
    "\u0d0b": "ri", "\u0d0e": "e", "\u0d0f": "ee", "\u0d10": "ai", "\u0d12": "o", "\u0d13": "oo", "\u0d14": "au",
}
_ML_MATRAS = {
    "\u0d3e": "aa", "\u0d3f": "i", "\u0d40": "ee", "\u0d41": "u", "\u0d42": "oo", "\u0d43": "ri",
    "\u0d46": "e", "\u0d47": "ee", "\u0d48": "ai", "\u0d4a": "o", "\u0d4b": "oo", "\u0d4c": "au", "\u0d57": "au",
}
_ML_CONS = {
    "\u0d15": "k", "\u0d16": "kh", "\u0d17": "g", "\u0d18": "gh", "\u0d19": "ng",
    "\u0d1a": "ch", "\u0d1b": "chh", "\u0d1c": "j", "\u0d1d": "jh", "\u0d1e": "nj",
    "\u0d1f": "t", "\u0d20": "th", "\u0d21": "d", "\u0d22": "dh", "\u0d23": "n",
    "\u0d24": "th", "\u0d25": "th", "\u0d26": "d", "\u0d27": "dh", "\u0d28": "n", "\u0d29": "n",
    "\u0d2a": "p", "\u0d2b": "ph", "\u0d2c": "b", "\u0d2d": "bh", "\u0d2e": "m",
    "\u0d2f": "y", "\u0d30": "r", "\u0d31": "r", "\u0d32": "l", "\u0d33": "l", "\u0d34": "zh",
    "\u0d35": "v", "\u0d36": "sh", "\u0d37": "sh", "\u0d38": "s", "\u0d39": "h",
}
_ML_CHILLU = {"\u0d7a": "n", "\u0d7b": "n", "\u0d7c": "r", "\u0d7d": "l", "\u0d7e": "l", "\u0d7f": "k"}


def _romanize_indic_word(word: str) -> str:
    if not word:
        return word
    # Apply nukta pairs cleanly for Hindi (e.g., ज़, फ़, क़, ख़, ग़)
    w = (
        word.replace("\u091c\u093c", "\u095b")
        .replace("\u092b\u093c", "\u095e")
        .replace("\u0915\u093c", "\u0958")
        .replace("\u0916\u093c", "\u0959")
        .replace("\u0917\u093c", "\u095a")
        .replace("\u0921\u093c", "\u095c")
        .replace("\u0922\u093c", "\u095d")
        .replace("\u200d", "")
    )
    out = []
    i = 0
    n = len(w)
    while i < n:
        ch = w[i]
        nxt = w[i + 1] if i + 1 < n else ""
        if ch in _DEVA_VOWELS:
            out.append(_DEVA_VOWELS[ch])
            i += 1
        elif ch in _DEVA_CONS:
            out.append(_DEVA_CONS[ch])
            if nxt == "\u094d":
                i += 2
            elif nxt in _DEVA_MATRAS:
                out.append(_DEVA_MATRAS[nxt])
                i += 2
            else:
                # Trim silent schwa at end of multi-char Hindi words
                if not (i == n - 1 and len(w) > 1):
                    out.append("a")
                i += 1
        elif ch in ("\u0901", "\u0902"):
            out.append("n")
            i += 1
        elif ch == "\u0903":
            out.append("h")
            i += 1
        elif ch in _ML_CHILLU:
            out.append(_ML_CHILLU[ch])
            i += 1
        elif ch in _ML_VOWELS:
            out.append(_ML_VOWELS[ch])
            i += 1
        elif ch in _ML_CONS:
            out.append(_ML_CONS[ch])
            if nxt == "\u0d4d":
                if i + 2 >= n:
                    out.append("u")  # trailing Malayalam half-u samvruthokaram
                i += 2
            elif nxt in _ML_MATRAS:
                out.append(_ML_MATRAS[nxt])
                i += 2
            else:
                out.append("a")
                i += 1
        elif ch == "\u0d02":
            out.append("m")
            i += 1
        elif ch == "\u0d03":
            out.append("h")
            i += 1
        elif ch in _TA_VOWELS:
            out.append(_TA_VOWELS[ch])
            i += 1
        elif ch in _TA_CONS:
            c_rom = _TA_CONS[ch]
            # Soften intervocalic Tamil stops (க->g, ட->d, த->dh, ப->b) cleanly when non-initial & not geminated
            prev_ch = w[i - 1] if i > 0 else ""
            if i > 0 and prev_ch != "\u0bcd" and nxt != "\u0bcd":
                c_rom = {"k": "g", "t": "d", "th": "dh", "p": "b"}.get(c_rom, c_rom)
            out.append(c_rom)
            if nxt == "\u0bcd":
                i += 2
            elif nxt in _TA_MATRAS:
                out.append(_TA_MATRAS[nxt])
                i += 2
            else:
                out.append("a")
                i += 1
        elif ch in ("\u0b82", "\u0b83"):
            out.append("m" if ch == "\u0b82" else "h")
            i += 1
        elif ch in ("\u0964", "\u0965"):
            out.append(".")
            i += 1
        elif ch in _DEVA_MATRAS or ch in _ML_MATRAS or ch in _TA_MATRAS or ch in ("\u094d", "\u0d4d", "\u0bcd", "\u093c", "\u200c"):
            i += 1
        else:
            out.append(ch)
            i += 1
    res = "".join(out)
    # Clean common geminated aspirated clusters (khkh -> kkh, ngg -> ng)
    return res.replace("thth", "tth").replace("chchh", "cch").replace("phph", "pph")


def _romanize_indic_text(text: str) -> str:
    if not text or not any((0x0900 <= ord(c) <= 0x097F) or (0x0B80 <= ord(c) <= 0x0DFF) for c in text):
        return text
    parts = re.split(r"(\s+)", text)
    return "".join(_romanize_indic_word(p) if (p and not p.isspace()) else p for p in parts)


def _romanize_lines(lines):
    out = []
    for ln in lines:
        new_words = []
        for w in ln.get("words", []):
            rw = _romanize_indic_word(w["word"])
            new_words.append({
                "word": rw,
                "start": w["start"],
                "end": w["end"],
                "icon": _word_icon(rw) or w.get("icon"),
            })
        out.append({
            "time": ln["time"],
            "end": ln["end"],
            "text": _romanize_indic_text(ln.get("text", "")),
            "words": new_words,
            "has_stop_marker": ln.get("has_stop_marker", False),
        })
    return out


def _ease_out_cubic(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return 1.0 - (1.0 - u) ** 3


def _ease_out_back(u: float) -> float:
    u = max(0.0, min(1.0, u))
    c1 = 1.75
    c3 = c1 + 1.0
    return 1.0 + c3 * ((u - 1.0) ** 3) + c1 * ((u - 1.0) ** 2)


def _lerp_color(c1, c2, u: float):
    u = max(0.0, min(1.0, u))
    return tuple(int(c1[i] + (c2[i] - c1[i]) * u) for i in range(len(c1)))


def _scale_alpha(im, k: float):
    k = max(0.0, min(1.0, float(k)))
    out = im.copy()
    out.putalpha(im.getchannel("A").point(lambda v: int(v * k)))
    return out


def _build_fisheye_mesh(w: int, h: int, k_strength: float, zoom_base: float = 0.72, twist_rad: float = 0.0, wave_amp: float = 0.0, wave_phase: float = 0.0):
    """Builds a spherical barrel fisheye warp grid (Image.Transform.MESH) with optional 3D twist & hyperwave."""
    nx, ny = 12, 6
    cx, cy = w * 0.5, h * 0.5
    rx, ry = max(1.0, w * 0.5), max(1.0, h * 0.5)
    cw, ch = w / nx, h / ny

    def _inv(dx_px, dy_px):
        nx_n = (dx_px - cx) / rx
        ny_n = (dy_px - cy) / ry
        r2 = nx_n * nx_n + ny_n * ny_n
        factor = zoom_base + k_strength * r2
        if wave_amp > 0.0:
            factor += wave_amp * math.sin(nx_n * 3.8 + ny_n * 2.1 + wave_phase)
        ux, uy = nx_n * factor, ny_n * factor
        if abs(twist_rad) > 1e-3:
            ang = twist_rad * (1.0 - min(1.0, r2 * 0.65))
            ca, sa = math.cos(ang), math.sin(ang)
            ux, uy = ux * ca - uy * sa, ux * sa + uy * ca
        return cx + ux * rx, cy + uy * ry

    mesh = []
    for j in range(ny):
        y0, y1 = j * ch, (j + 1) * ch
        for i in range(nx):
            x0, x1 = i * cw, (i + 1) * cw
            box = (int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1)))
            nw = _inv(x0, y0)
            sw = _inv(x0, y1)
            se = _inv(x1, y1)
            ne = _inv(x1, y0)
            mesh.append((box, (nw[0], nw[1], sw[0], sw[1], se[0], se[1], ne[0], ne[1])))
    return mesh



_NONZERO_LUT = [0] + [255] * 255

def _merge_rects(rects, W, H):
    """Clips boxes to the frame and merges overlapping ones, so no pixel is composited twice."""
    boxes = []
    for (x0, y0, x1, y1) in rects:
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if x1 > x0 and y1 > y0:
            boxes.append([x0, y0, x1, y1])
    merged = True
    while merged:
        merged = False
        out = []
        while boxes:
            b = boxes.pop()
            i = 0
            while i < len(boxes):
                o = boxes[i]
                if b[0] < o[2] and o[0] < b[2] and b[1] < o[3] and o[1] < b[3]:
                    b = [min(b[0], o[0]), min(b[1], o[1]), max(b[2], o[2]), max(b[3], o[3])]
                    boxes.pop(i)
                    merged = True
                else:
                    i += 1
            out.append(b)
        boxes = out
    return [tuple(b) for b in boxes]


def _rotate_content(img, angle, resample):
    """Same as img.rotate(angle, resample) about the centre, but only the non-transparent box
    is rotated (the rest of a mostly empty overlay frame stays transparent anyway)."""
    bb = img.getbbox(alpha_only=True)
    if bb is None:
        return img
    W, H = img.size
    x0, y0 = max(0, bb[0] - 2), max(0, bb[1] - 2)
    x1, y1 = min(W, bb[2] + 2), min(H, bb[3] + 2)
    if (x1 - x0) * (y1 - y0) >= W * H * 0.8:
        return img.rotate(angle, resample=resample)
    part = img.crop((x0, y0, x1, y1)).rotate(angle, resample=resample, expand=True)
    cx, cy = W / 2.0, H / 2.0
    bx, by = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    th = math.radians(angle)
    # PIL rotates counter-clockwise on screen (y grows downward).
    rx = cx + (bx - cx) * math.cos(th) + (by - cy) * math.sin(th)
    ry = cy - (bx - cx) * math.sin(th) + (by - cy) * math.cos(th)
    out = Image.new(img.mode, (W, H), (0, 0, 0, 0))
    out.paste(part, (int(round(rx - part.width / 2.0)), int(round(ry - part.height / 2.0))))
    return out


def _glow_under(glow_layer, img, radius):
    """Same look as alpha_composite(glow_layer blurred by `radius`, img), but only around the glow,
    with the soft halo blurred at half resolution (a full-screen blur cost ~37 ms a frame)."""
    bb = glow_layer.getbbox(alpha_only=True)
    if bb is None:
        return img
    W, H = img.size
    m = int(radius * 3) + 4
    x0, y0 = max(0, bb[0] - m), max(0, bb[1] - m)
    x1, y1 = min(W, bb[2] + m), min(H, bb[3] + m)
    g = glow_layer.crop((x0, y0, x1, y1))
    if radius >= 6 and g.width >= 8 and g.height >= 8:
        gw, gh = g.size
        g = g.reduce(2).filter(ImageFilter.GaussianBlur(radius / 2.0)).resize((gw, gh), Image.Resampling.BILINEAR)
    else:
        g = g.filter(ImageFilter.GaussianBlur(radius))
    img.paste(Image.alpha_composite(g, img.crop((x0, y0, x1, y1))), (x0, y0))
    return img


class LyricsFetcher:
    """Multi-provider LRC lyrics fetcher (LRCLIB primary + NetEase fallback) with legacy cache migration."""

    def __init__(self, cache_dir=None):
        if cache_dir is None:
            cache_dir = get_app_data_dir()
        os.makedirs(cache_dir, exist_ok=True)
        self.cache_dir = cache_dir
        self.cache_file = os.path.join(cache_dir, "lyrics_cache.json")
        self.debug_log = os.path.join(cache_dir, "lyrics_debug.log")
        self._cache_lock = threading.Lock()
        self.cache = self._load_cache()

    def _log(self, msg):
        try:
            ts = time.strftime("%H:%M:%S")
            with open(self.debug_log, "a", encoding="utf-8") as f:
                f.write(f"[{ts}] {msg}\n")
        except Exception:
            pass

    def _load_cache(self):
        if not os.path.exists(self.cache_file):
            return {}
        try:
            with open(self.cache_file, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                return {}
            cleaned = {}
            dirty = False
            for k, v in raw.items():
                if any(p in k.lower() for p in _NON_MUSIC_PREFIXES):
                    dirty = True
                    continue
                if isinstance(v, dict) and v.get("cache_v", 1) < 6:
                    # Invalidate pre-v6 cache entries so Malayalam/Hindi script & word-sync upgrades apply cleanly
                    dirty = True
                    continue
                if isinstance(v, list):
                    entries = []
                    for item in v:
                        if isinstance(item, dict) and "time" in item and "text" in item:
                            entries.append((float(item["time"]), str(item["text"])))
                    if entries:
                        entries.sort(key=lambda x: x[0])
                        cleaned[k] = {"source": "Cache (Synced)", "lines": self._build_word_timings(entries)}
                    dirty = True
                elif isinstance(v, dict) and isinstance(v.get("lines"), list) and v["lines"]:
                    lines = v["lines"]
                    if "words" not in lines[0]:
                        entries = [(float(x["time"]), str(x["text"])) for x in lines if "time" in x and "text" in x]
                        if entries:
                            entries.sort(key=lambda x: x[0])
                            cleaned[k] = {"source": v.get("source", "Cache"), "lines": self._build_word_timings(entries)}
                        dirty = True
                    else:
                        for line in lines:
                            for w in line.get("words", []):
                                w["icon"] = _word_icon(w.get("word", ""))
                        cleaned[k] = v
                else:
                    dirty = True
            if dirty:
                self._write_cache(cleaned)
            return cleaned
        except Exception as e:
            self._log(f"Cache load failed: {e}")
            return {}

    def _write_cache(self, data):
        try:
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            self._log(f"Cache save error: {e}")

    def _save_cache(self):
        with self._cache_lock:
            self._write_cache(self.cache)

    def _urlopen(self, req, timeout=6):
        contexts = [_SSL_CTX] if _SSL_CTX else []
        contexts.append(None)
        last_err = None
        for ctx in contexts:
            try:
                if ctx is not None:
                    return urllib.request.urlopen(req, timeout=timeout, context=ctx)
                return urllib.request.urlopen(req, timeout=timeout)
            except ssl.SSLError as e:
                last_err = e
                continue
            except Exception as e:
                last_err = e
                break
        if last_err:
            self._log(f"HTTP error {req.full_url[:80]}: {last_err}")
        return None

    def get_lyrics(self, title, artist, album="", duration=0, force_refresh=False, script_mode="Auto"):
        t_low = (title or "").lower().strip()
        a_low = (artist or "").lower().strip()
        sm = (script_mode or "Auto").strip()
        t_no_notif = re.sub(r"^\(\d+\)\s*", "", t_low).strip()
        if any(t_low.startswith(p) for p in _NON_MUSIC_PREFIXES):
            return [], "Non-music stream"
        if a_low in _GENERIC_ARTISTS and t_no_notif in _SOCIAL_FEED_TITLES:
            return [], "Social/Browser feed"

        # Clips shorter than a song (ads, previews, social tabs) never get lyrics: a match there is
        # always a wrong song.
        if 0.0 < float(duration or 0.0) < 35.0:
            return [], "Too short for a song"

        key = f"{a_low} - {t_low} [{sm}]"
        # A recent failed lookup is not retried on every player flicker.
        miss_t = getattr(self, "_misses", {}).get(key)
        if miss_t is not None and not force_refresh and time.time() - miss_t < 600.0:
            return [], "None"
        with self._cache_lock:
            cached = None if force_refresh else self.cache.get(key)
        if isinstance(cached, dict) and cached.get("lines"):
            return _tag_duet_and_sections(cached["lines"], artist, title), cached.get("source", "Cache")
        if isinstance(cached, list) and cached:
            entries = [(float(x["time"]), str(x["text"])) for x in cached if isinstance(x, dict) and "time" in x and "text" in x]
            if entries:
                lines = _tag_duet_and_sections(self._build_word_timings(sorted(entries, key=lambda x: x[0])), artist, title)
                with self._cache_lock:
                    self.cache[key] = {"cache_v": 6, "source": "Cache (Synced)", "lines": lines}
                self._save_cache()
                return lines, "Cache (Synced)"

        self._log(f"Fetching lyrics for '{artist}' - '{title}' (dur={duration:.1f}s, script={sm})")
        lrc_res = [([], "None")]
        ne_res = [([], "None")]

        def _run_lrc():
            lrc_res[0] = self._fetch_from_lrclib(title, artist, album, duration, script_mode=sm)

        def _run_ne():
            # NetEase matches on title words alone when the artist is unknown, which pairs browser
            # tabs with random songs; only trust it when there is a real artist.
            if a_low in _GENERIC_ARTISTS or a_low in ("unknown artist", ""):
                return
            ne_res[0] = self._fetch_from_netease(title, artist, duration)

        t1 = threading.Thread(target=_run_lrc, daemon=True)
        t2 = threading.Thread(target=_run_ne, daemon=True)
        t1.start(); t2.start()
        t1.join(timeout=12.0); t2.join(timeout=8.0)

        lrc_lines, lrc_src = lrc_res[0]
        ne_lines, ne_src = ne_res[0]

        lrc_script = _detect_lyric_script(" ".join(x.get("text", "") for x in (lrc_lines or [])[:8]))
        ne_script = _detect_lyric_script(" ".join(x.get("text", "") for x in (ne_lines or [])[:8]))

        if ne_lines and "Word Synced" in ne_src:
            if sm == "Native" and lrc_script in ("malayalam", "hindi", "tamil") and ne_script not in ("malayalam", "hindi", "tamil"):
                lines, source = lrc_lines, lrc_src
            elif lrc_lines:
                lines, source = self._merge_yrc_with_lrc(ne_lines, lrc_lines, lrc_src)
            else:
                lines, source = ne_lines, ne_src
        elif lrc_lines and "Synced" in lrc_src:
            lines, source = lrc_lines, lrc_src
        elif ne_lines:
            lines, source = ne_lines, ne_src
        else:
            lines, source = lrc_lines, lrc_src

        if lines and sm == "Romanized":
            cur_script = _detect_lyric_script(" ".join(x.get("text", "") for x in lines[:8]))
            if cur_script in ("malayalam", "hindi", "tamil"):
                lines = _romanize_lines(lines)
                source = f"{source} [Romanized]"

        if lines:
            lines = _tag_duet_and_sections(lines, artist, title)
            with self._cache_lock:
                self.cache[key] = {"cache_v": 6, "source": source, "lines": lines}
            self._save_cache()
            self._log(f"Resolved {len(lines)} lines via {source} for '{title}'")
        else:
            if not hasattr(self, "_misses"):
                self._misses = {}
            if len(self._misses) > 200:
                self._misses.clear()
            self._misses[key] = time.time()
            self._log(f"No lyrics found for '{artist}' - '{title}'")
        return lines, source

    def _merge_yrc_with_lrc(self, yrc_lines, lrc_lines, lrc_src):
        """Uses studio YRC word-sync when time-aligned with LRCLIB, backfilling any missing chorus hooks."""
        # Check median time delta on lexically similar lines to guard against alternate edits/offsets
        deltas = []
        lrc_toks = [(_tokens(l["text"]), l["time"]) for l in lrc_lines]
        for yl in yrc_lines[:24]:
            yt = _tokens(yl["text"])
            if not yt:
                continue
            for lt, l_time in lrc_toks:
                if abs(l_time - yl["time"]) <= 4.0 and len(yt & lt) >= max(2, min(len(yt), len(lt)) // 2):
                    deltas.append(yl["time"] - l_time)
                    break
        if deltas:
            deltas.sort()
            med_delta = deltas[len(deltas) // 2]
            if abs(med_delta) > 2.5:
                return lrc_lines, lrc_src
        elif yrc_lines and lrc_lines and abs(yrc_lines[0]["time"] - lrc_lines[0]["time"]) > 4.5:
            return lrc_lines, lrc_src

        # Backfill LRCLIB lines in gaps not covered within +-2.2s of any YRC vocal line
        merged = list(yrc_lines)
        added = 0
        for ll in lrc_lines:
            if not any(abs(yl["time"] - ll["time"]) <= 2.2 or (yl["time"] <= ll["time"] <= yl["end"] + 0.6) for yl in yrc_lines):
                merged.append(ll)
                added += 1
        if added:
            merged.sort(key=lambda x: x["time"])
            return merged, "NetEase + LRCLIB (Word Synced)"
        return yrc_lines, "NetEase (Word Synced)"

    def _fetch_from_lrclib(self, title, artist, album, duration, script_mode="Auto"):
        raw_t, clean_t, bare_t, clean_a = _clean_track_meta(title, artist)
        seen_t = []
        for cand_t in (raw_t, clean_t, bare_t):
            if cand_t and cand_t not in seen_t:
                seen_t.append(cand_t)

        artist_cands = []
        if clean_a:
            artist_cands.append(clean_a)
            for part_a in re.split(r"[,&/;]|\bfeat\.?\b|\bft\.?\b|\bx\b", clean_a, flags=re.IGNORECASE):
                pa = part_a.strip()
                if pa and len(pa) >= 2 and pa not in artist_cands:
                    artist_cands.append(pa)

        get_fallback = None
        for cand_a in artist_cands[:1]:
            for cand_t in seen_t[:2]:
                params = {"track_name": cand_t, "artist_name": cand_a}
                if album and cand_a == clean_a:
                    params["album_name"] = album
                if duration > 10:
                    params["duration"] = int(round(duration))
                url = "https://lrclib.net/api/get?" + urllib.parse.urlencode(params)
                req = urllib.request.Request(url, headers={"User-Agent": "SoulsLights/2.2"})
                resp = self._urlopen(req, timeout=4)
                if resp:
                    try:
                        with resp:
                            data = json.loads(resp.read().decode("utf-8"))
                        if isinstance(data, dict):
                            if data.get("syncedLyrics"):
                                parsed = self._parse_lrc(data["syncedLyrics"])
                                if parsed:
                                    sc = _detect_lyric_script(" ".join(x["text"] for x in parsed[:8]))
                                    if script_mode == "Native" and sc == "roman":
                                        get_fallback = (parsed, "LRCLIB (Synced)")
                                    else:
                                        return parsed, "LRCLIB (Synced)"
                            if data.get("plainLyrics") and get_fallback is None:
                                parsed = self._fallback_plain(data["plainLyrics"], duration)
                                if parsed:
                                    get_fallback = (parsed, "LRCLIB (Timed Est.)")
                    except Exception as e:
                        self._log(f"LRCLIB get parse error: {e}")
                if get_fallback is not None:
                    break
            if get_fallback is not None:
                break

        t_tokens = _tokens(bare_t or clean_t)
        a_tokens = _tokens(clean_a)
        queries = []
        for cand_a in (artist_cands[:3] or [""]):
            for cand_t in (bare_t, clean_t):
                q = f"{cand_t} {cand_a}".strip()
                if q and q not in queries:
                    queries.append(q)
        if bare_t and bare_t not in queries:
            queries.append(bare_t)

        best_overall = None
        best_overall_score = -10**9
        for q in queries[:4]:
            search_url = "https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": q})
            req = urllib.request.Request(search_url, headers={"User-Agent": "SoulsLights/2.2"})
            resp = self._urlopen(req, timeout=6)
            if not resp:
                continue
            try:
                with resp:
                    results = json.loads(resp.read().decode("utf-8"))
                if not isinstance(results, list) or not results:
                    continue

                def _score(item):
                    lrc_raw = item.get("syncedLyrics") or item.get("plainLyrics") or ""
                    has_sync = 100 if item.get("syncedLyrics") else (20 if item.get("plainLyrics") else -1000)
                    it_name = _tokens(item.get("trackName", ""))
                    it_art = _tokens(item.get("artistName", ""))
                    t_ov = (len(t_tokens & it_name) * 18) if t_tokens else 0
                    if a_tokens:
                        a_hits = len(a_tokens & it_art)
                        a_ov = (a_hits * 22) if a_hits > 0 else -75
                    else:
                        a_ov = 0
                    dur_diff = abs(float(item.get("duration") or 0) - duration) if duration > 10 and item.get("duration") else 0.0
                    if duration > 10 and item.get("duration"):
                        if dur_diff <= 2.5:
                            dur_bonus = 48
                        elif dur_diff <= 5.0:
                            dur_bonus = 18
                        elif dur_diff <= 8.0:
                            dur_bonus = -15
                        else:
                            dur_bonus = -int(dur_diff * 4.5)
                    else:
                        dur_bonus = 0
                    karaoke_pen = -45 if ("karaoke" in item.get("artistName", "").lower() and "karaoke" not in clean_a.lower()) else 0

                    sc_type = _detect_lyric_script(lrc_raw[:900])
                    sc_bonus = 0
                    if script_mode == "Native":
                        sc_bonus = 90 if sc_type in ("malayalam", "hindi", "tamil") else (-40 if sc_type == "roman" else 15)
                    elif script_mode == "Romanized":
                        sc_bonus = 80 if sc_type == "roman" else 0
                    else:  # Auto: mild preference for native synced lyrics when duration also matches
                        if sc_type in ("malayalam", "hindi", "tamil"):
                            sc_bonus = 25
                    return has_sync + t_ov + a_ov + dur_bonus + karaoke_pen + sc_bonus

                top = sorted(results, key=_score, reverse=True)[0]
                sc_top = _score(top)
                if sc_top > best_overall_score and (top.get("syncedLyrics") or top.get("plainLyrics")):
                    best_overall_score = sc_top
                    best_overall = top
                top_dur_ok = (duration <= 10 or not top.get("duration") or abs(float(top.get("duration") or 0) - duration) <= 3.5)
                if best_overall is not None and best_overall.get("syncedLyrics") and best_overall_score >= 150 and top_dur_ok:
                    break
            except Exception as e:
                self._log(f"LRCLIB search parse error: {e}")

        if best_overall is not None:
            if best_overall.get("syncedLyrics"):
                parsed = self._parse_lrc(best_overall["syncedLyrics"])
                if parsed:
                    return parsed, "LRCLIB Search (Synced)"
            if best_overall.get("plainLyrics"):
                parsed = self._fallback_plain(best_overall["plainLyrics"], duration)
                if parsed:
                    return parsed, "LRCLIB Search (Est.)"

        if get_fallback is not None:
            return get_fallback

        return [], "None"

    def _fetch_from_netease(self, title, artist, duration=0.0):
        raw_t, clean_t, bare_t, clean_a = _clean_track_meta(title, artist)
        q = f"{bare_t or clean_t} {clean_a}".strip()
        if not q:
            return [], "None"
        t_tokens = _tokens(bare_t or clean_t)
        a_tokens = _tokens(clean_a)
        try:
            search_url = "https://music.163.com/api/search/get?" + urllib.parse.urlencode({"s": q, "type": 1, "limit": 6})
            req = urllib.request.Request(search_url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://music.163.com"})
            resp = self._urlopen(req, timeout=6)
            if not resp:
                return [], "None"
            with resp:
                data = json.loads(resp.read().decode("utf-8"))
            songs = (data.get("result") or {}).get("songs") or []

            def _ne_score(song):
                sname = song.get("name", "")
                if t_tokens and len(t_tokens & _tokens(sname)) == 0:
                    return -1000
                art_str = " ".join(ar.get("name", "") for ar in (song.get("artists") or song.get("ar") or []))
                dur_s = float(song.get("duration") or song.get("dt") or 0) / 1000.0
                if duration > 15 and dur_s > 15 and abs(dur_s - duration) > 8.5:
                    return -500
                t_ov = len(t_tokens & _tokens(sname)) * 20
                a_ov = len(a_tokens & _tokens(art_str)) * 25
                dur_b = max(-20, 15 - int(abs(dur_s - duration))) if (duration > 15 and dur_s > 15) else 0
                pen = -40 if ("remix" in sname.lower() or "live" in sname.lower() or "sped" in sname.lower()) and not any(k in raw_t.lower() for k in ("remix", "live", "sped")) else 0
                return t_ov + a_ov + dur_b + pen

            ranked = sorted(songs, key=_ne_score, reverse=True)
            best_lrc = None
            for song in ranked[:3]:
                if _ne_score(song) < -100:
                    continue
                sid = song.get("id")
                if not sid:
                    continue
                lrc_url = f"https://music.163.com/api/song/lyric?id={sid}&lv=1&yv=1"
                req2 = urllib.request.Request(lrc_url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://music.163.com"})
                resp2 = self._urlopen(req2, timeout=6)
                if not resp2:
                    continue
                with resp2:
                    ldata = json.loads(resp2.read().decode("utf-8"))
                yrc_str = (ldata.get("yrc") or {}).get("lyric", "")
                if yrc_str:
                    parsed_yrc = self._parse_yrc(yrc_str, title=bare_t or clean_t, artist=clean_a)
                    if parsed_yrc:
                        return parsed_yrc, "NetEase (Word Synced)"
                if best_lrc is None:
                    lrc_str = (ldata.get("lrc") or {}).get("lyric", "")
                    if lrc_str:
                        parsed = self._parse_lrc(lrc_str)
                        if parsed:
                            best_lrc = (parsed, "NetEase (Synced)")
            if best_lrc:
                return best_lrc
        except Exception as e:
            self._log(f"NetEase error: {e}")
        return [], "None"

    def _parse_yrc(self, yrc_text, title="", artist=""):
        """Parses NetEase YRC verbatim word-by-word lyrics, joining contractions & stripping metadata."""
        line_re = re.compile(r"^\[(\d+),(\d+)\](.+)$")
        word_re = re.compile(r"\((\d+),(\d+),\d+\)([^\(]+)")
        attach_right_punc = {"'", "\u2019", ",", ".", "!", "?", ";", ":", "\u201d", ")", "]", "\uff09"}
        attach_left_open = {'"', "\u201c", "(", "[", "\uff08"}
        raw_lines = []
        for raw_line in yrc_text.splitlines():
            m = line_re.match(raw_line.strip())
            if not m:
                continue
            l_start = int(m.group(1)) / 1000.0
            l_dur = int(m.group(2)) / 1000.0
            body = m.group(3)
            words = []
            prev_had_trail_space = True
            pending_prefix = ""
            for wm in word_re.finditer(body):
                ws = int(wm.group(1)) / 1000.0
                wd = max(0.08, int(wm.group(2)) / 1000.0)
                raw_chunk = wm.group(3)
                has_lead_sp = raw_chunk[:1].isspace()
                has_trail_sp = raw_chunk[-1:].isspace()
                wtxt = _sanitize_lyric_text(raw_chunk.strip())
                if not wtxt or _is_instrumental_marker(wtxt):
                    if words and (not wtxt or wtxt in attach_right_punc):
                        words[-1]["end"] = max(words[-1]["end"], ws + wd)
                    prev_had_trail_space = has_trail_sp
                    continue

                # Replace curly apostrophe with crisp standard ASCII apostrophe
                wtxt = wtxt.replace("\u2019", "'").replace("\u2018", "'")

                if wtxt in attach_left_open:
                    pending_prefix += "(" if wtxt == "\uff08" else wtxt
                    prev_had_trail_space = False
                    continue

                if wtxt in attach_right_punc and words:
                    if wtxt == "\uff09":
                        wtxt = ")"
                    words[-1]["word"] += wtxt
                    words[-1]["end"] = max(words[-1]["end"], ws + wd)
                    words[-1]["icon"] = _word_icon(words[-1]["word"])
                    prev_had_trail_space = has_trail_sp or wtxt not in {"'", "\u2019"}
                    continue

                # Join split contraction fragments (e.g. "It" + "'" + "s" or "wouldn" + "'" + "t")
                if (
                    words and not prev_had_trail_space and not has_lead_sp
                    and (words[-1]["word"].endswith("'") or wtxt.lower() in {"s", "t", "d", "m", "re", "ve", "ll", "em"})
                ):
                    words[-1]["word"] += wtxt
                    words[-1]["end"] = max(words[-1]["end"], ws + wd)
                    words[-1]["icon"] = _word_icon(words[-1]["word"])
                    prev_had_trail_space = has_trail_sp
                    continue

                if pending_prefix:
                    wtxt = pending_prefix + wtxt
                    pending_prefix = ""

                words.append({
                    "word": wtxt,
                    "start": ws,
                    "end": ws + wd,
                    "icon": _word_icon(wtxt),
                })
                prev_had_trail_space = has_trail_sp

            if pending_prefix and words:
                words[-1]["word"] += pending_prefix

            joined = " ".join(w["word"] for w in words)
            if words and not _is_instrumental_marker(joined) and not _is_yrc_metadata_line(joined, title, artist):
                # Stretch premature word endings across short intra-line vocal sustain gaps
                for wi in range(len(words) - 1):
                    nxt_ws = words[wi + 1]["start"]
                    if nxt_ws > words[wi]["end"] and (nxt_ws - words[wi]["end"]) <= 2.6:
                        words[wi]["end"] = max(words[wi]["end"], nxt_ws - 0.04)
                l_end = max(l_start + l_dur, words[-1]["end"])
                raw_lines.append({
                    "time": l_start,
                    "end": l_end,
                    "text": joined,
                    "words": words,
                })
            elif raw_lines and l_start > raw_lines[-1]["time"]:
                raw_lines[-1]["end"] = min(raw_lines[-1]["end"], l_start - 0.05)

        for li in range(len(raw_lines) - 1):
            nxt_t = raw_lines[li + 1]["time"]
            cur_ln = raw_lines[li]
            if cur_ln["words"]:
                tail_gap = nxt_t - cur_ln["words"][-1]["end"]
                if 0.0 < tail_gap <= 5.5:
                    cur_ln["words"][-1]["end"] = max(cur_ln["words"][-1]["end"], nxt_t - 0.10)
                    cur_ln["end"] = max(cur_ln["end"], cur_ln["words"][-1]["end"])
        return raw_lines

    def _parse_lrc(self, lrc_text):
        parsed_rows = []
        offset_sec = 0.0
        off_m = re.search(r"\[offset:\s*([+-]?\d+)\]", lrc_text, re.IGNORECASE)
        if off_m:
            try:
                offset_sec = int(off_m.group(1)) / 1000.0
            except ValueError:
                pass

        ts_pattern = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
        word_ts_pattern = re.compile(r"<(\d+):(\d+(?:[.:]\d+)?)>")
        for raw_line in lrc_text.splitlines():
            timestamps = list(ts_pattern.finditer(raw_line))
            if not timestamps:
                continue
            raw_body = ts_pattern.sub("", raw_line).strip()
            is_inst = _is_instrumental_marker(word_ts_pattern.sub("", raw_body))

            # Parse enhanced LRC (<mm:ss.xx>word) timestamps when present
            inline_words = None
            if not is_inst and word_ts_pattern.search(raw_body):
                parts = word_ts_pattern.split(raw_body)
                parsed_iw = []
                if parts[0].strip():
                    for w in _sanitize_lyric_text(parts[0]).split():
                        parsed_iw.append((None, w))
                for pi in range(1, len(parts), 3):
                    try:
                        wt = max(0.0, int(parts[pi]) * 60.0 + float(parts[pi + 1].replace(":", ".")) - offset_sec)
                    except (ValueError, IndexError):
                        wt = None
                    seg = _sanitize_lyric_text(parts[pi + 2]) if pi + 2 < len(parts) else ""
                    for wi_s, w in enumerate(seg.split()):
                        parsed_iw.append((wt if wi_s == 0 else None, w))
                if parsed_iw:
                    inline_words = parsed_iw

            text = "" if is_inst else _sanitize_lyric_text(word_ts_pattern.sub("", raw_body))
            if not is_inst and (not text or _is_instrumental_marker(text)):
                is_inst = True
                text = ""

            for m in timestamps:
                try:
                    mins = int(m.group(1))
                    secs = float(m.group(2).replace(":", "."))
                    t = max(0.0, mins * 60.0 + secs - offset_sec)
                    parsed_rows.append((t, text, inline_words, is_inst))
                except ValueError:
                    continue

        parsed_rows.sort(key=lambda x: x[0])
        raw_entries = []
        for t, text, inline_words, is_inst in parsed_rows:
            if is_inst:
                # Use instrumental marker timestamp as explicit vocal stop hint on preceding line
                if raw_entries and raw_entries[-1][3] is None and t > raw_entries[-1][0]:
                    prev_t, prev_txt, prev_iw, _ = raw_entries[-1]
                    raw_entries[-1] = (prev_t, prev_txt, prev_iw, t)
                continue
            raw_entries.append((t, text, inline_words, None))
        return self._build_word_timings(raw_entries)

    def _fallback_plain(self, plain_text, duration):
        raw_lines = [_sanitize_lyric_text(l) for l in plain_text.splitlines()]
        raw_lines = [l for l in raw_lines if l and not _is_instrumental_marker(l)]
        if not raw_lines:
            return []
        dur = duration if duration > 10 else max(60.0, len(raw_lines) * 3.5)
        step = dur / len(raw_lines)
        entries = [(i * step, txt, None, None) for i, txt in enumerate(raw_lines)]
        return self._build_word_timings(entries)

    def _build_word_timings(self, entries):
        lines = []
        for idx, entry in enumerate(entries):
            t_start, text = entry[0], _sanitize_lyric_text(entry[1])
            if not text or _is_instrumental_marker(text):
                continue
            inline_words = entry[2] if len(entry) > 2 else None
            stop_hint = entry[3] if len(entry) > 3 else None
            t_next = entries[idx + 1][0] if idx + 1 < len(entries) else (t_start + 4.2)
            has_explicit_stop = (stop_hint is not None and stop_hint > t_start)
            cap_next = min(t_next, stop_hint) if has_explicit_stop else t_next
            gap = max(0.55, cap_next - t_start)

            # Use exact enhanced-LRC per-word timestamps if available
            if inline_words and any(wt is not None for wt, _ in inline_words):
                words = []
                n_iw = len(inline_words)
                for wi, (wt, w) in enumerate(inline_words):
                    ws = wt if wt is not None else (t_start if wi == 0 else words[-1]["end"])
                    ws = max(t_start, ws)
                    nxt_t = None
                    for k in range(wi + 1, n_iw):
                        if inline_words[k][0] is not None:
                            nxt_t = inline_words[k][0]
                            break
                    if nxt_t is not None:
                        span_cnt = k - wi
                        we = ws + max(0.12, (nxt_t - ws) / span_cnt)
                    else:
                        # Allow the closing word to sustain cleanly until cap_next instead of clamping to 0.65s
                        rem_to_next = max(0.35, cap_next - ws)
                        tail_dur = rem_to_next * 0.90 if rem_to_next <= 7.5 else min(6.5, rem_to_next * 0.78)
                        we = min(cap_next - 0.05, ws + max(0.45, tail_dur))
                    words.append({
                        "word": w,
                        "start": ws,
                        "end": max(ws + 0.10, we),
                        "icon": _word_icon(w),
                    })
                line_end = max(t_start + 0.4, words[-1]["end"]) if words else (t_start + gap)
                lines.append({
                    "time": t_start,
                    "end": line_end,
                    "text": text,
                    "words": words,
                    "has_stop_marker": has_explicit_stop,
                })
                continue

            words_raw = text.split()
            main_text = re.sub(r"[\(\[][^\)\]]*[\)\]]", "", text).strip()
            n_main = max(1, len(main_text.split())) if main_text else len(words_raw)
            if gap <= 8.5:
                line_dur = max(0.55, gap * 0.94)
            elif gap <= 12.0:
                line_dur = min(gap * 0.88, max(5.6, n_main * 0.68 + 2.8))
            else:
                line_dur = min(gap * 0.84, max(3.6, min(8.0, n_main * 0.60 + 2.4)))

            # Identify final main sung word (or line final word) for trailing slow-cue hold absorption
            final_idx = len(words_raw) - 1
            weights = [
                _slow_cue_weight(w, wi_r == final_idx, line_dur, len(words_raw))
                for wi_r, w in enumerate(words_raw)
            ]
            total_w = sum(weights) or 1.0
            words = []
            cursor = t_start
            for w, wt in zip(words_raw, weights):
                w_dur = line_dur * (wt / total_w)
                words.append({
                    "word": w,
                    "start": cursor,
                    "end": cursor + w_dur,
                    "icon": _word_icon(w),
                })
                cursor += w_dur
            lines.append({
                "time": t_start,
                "end": t_start + line_dur,
                "text": text,
                "words": words,
                "has_stop_marker": has_explicit_stop,
            })
        return lines


class SyncedLyricsOverlay:
    """Standalone Verci Lyrics Engine: spherical MESH Fisheye warp + full-screen random Constellation + kinetic styles."""

    def __init__(self, config_manager=None, media_monitor=None, backdrop_engine=None):
        self.cfg_mgr = config_manager
        self.media_mon = media_monitor
        self.backdrop_engine = backdrop_engine
        self.fetcher = LyricsFetcher()

        mons = get_monitors()
        prim = [m for m in mons if m["primary"]] or mons[:1]
        self._mon = prim[0]
        self.CENTER_W = min(1440, max(820, int(self._mon["w"] * 0.86)))
        self.CENTER_H = min(720, max(440, int(self._mon["h"] * 0.74)))
        self.OVERLAY_W = self.CENTER_W
        self.OVERLAY_H = self.CENTER_H

        self.running = False
        self.thread = None
        self.hwnd = None
        self.mac_win = None
        self._lock = threading.Lock()
        self._wnd_proc_ref = None

        self.current_lyrics = []
        self._flat_words = []
        self._constellation_nodes = {}  # memoized random full-screen coords per g_idx
        self._constellation_seed = 1
        self._bg_stars = []
        self.lyrics_status = "Idle"
        self.current_track_key = ""
        self.active_index = -1

        # Settings
        self.style = "Fisheye Visual"
        self.auto_sync_colors = True
        self.duet_split = True
        self.chorus_boost = True
        self.accent_color = (236, 72, 153)
        self.secondary_color = (99, 102, 241)
        self._target_accent = (236, 72, 153)
        self._target_sec = (99, 102, 241)
        self.custom_accent = (236, 72, 153)
        self.text_color = (255, 255, 255)
        self.font_name = "Geometric"
        self.font_scale = 1.0
        self.offset_sec = 0.0
        self.click_through = True
        self.script_mode = "Auto"
        self.pos_x = None
        self.pos_y = None
        self._mon_sig = None
        self._geom_dirty = False
        self.parallax_enabled = False
        self.parallax_depth = 0.35
        self.chromatic_beat_flash = False
        self.overlay_opacity = 1.0
        self._parallax_x = 0.0
        self._parallax_y = 0.0

        self._dirty_style = False
        self._dirty_font = True
        self._font_paths = {}
        self._font_cache = {}
        self._sized_fonts = {}
        self._mesh_cache = {}
        self._icon_patch_cache = {}
        self._shaped_patch_cache = {}
        self._audio_peak = 0.0
        self._audio_bloom = 0.0
        self._audio_bloom_ema = 0.0
        self.energy_boost = 0.0
        self.on_energy_update = None

        # Reused full-screen canvases for fast Constellation dirty-rect rendering
        self._full_canvas = None
        self._full_draw = None
        self._full_glow = None
        self._full_glow_draw = None
        self._prev_dirty_rect = None

        self.reload_from_config()

    def _bloom(self) -> BloomScene:
        scene = getattr(self, "_bloom_scene", None)
        if scene is None:
            def _fallback(size_px, text):
                try:
                    from PIL import ImageFont as _IF
                    base = scene._font(size_px)
                    need = {ch for ch in text if ord(ch) >= 128 and not ch.isspace()}
                    if all(self._font_has_char(base, ch) for ch in need):
                        return None
                    return self._safe_font(self._get_font("bold", size_px), text)
                except Exception:
                    return None
            scene = BloomScene(emoji_font_path=(getattr(self, "_font_paths", {}) or {}).get("emoji", ""),
                               fallback_font=_fallback, log=self.fetcher._log)
            self._bloom_scene = scene
        return scene

    def _book(self) -> BookScene:
        scene = getattr(self, "_book_scene", None)
        if scene is None:
            def _fallback(size_px, text):
                try:
                    base = scene._font("sans", size_px)
                    need = {ch for ch in text if ord(ch) >= 128 and not ch.isspace()}
                    if all(self._font_has_char(base, ch) for ch in need):
                        return None
                    return self._safe_font(self._get_font("bold", size_px), text)
                except Exception:
                    return None
            scene = BookScene(fallback_font=_fallback, log=self.fetcher._log)
            self._book_scene = scene
        return scene

    def _upload_frame(self, surf, frame):
        """Pushes only the frame's content box into the window memory (last frame's box is
        cleared first, so nothing stale survives). Converting every pixel of a mostly-empty
        1920x1080 frame cost ~17 ms a frame on its own."""
        W, H = frame.size
        hint = getattr(self, "_frame_hint", None)
        self._frame_hint = None
        tiles = getattr(self, "_frame_tiles", None)
        self._frame_tiles = None
        if tiles is not None and tiles[0] == id(frame) and frame.mode == "RGBA" and hint is None:
            self._opaque_state = None
            self._upload_tiles(surf, frame, occ=self._tiles_from_geometry(W, H, tiles[1], tiles[2]))
            return
        if hint is not None and hint[0] == id(frame):
            # Opaque full-screen scene over a static background: only the lyric block changes,
            # so push that block plus last frame's block (the rest of the window is unchanged).
            _fid, rect, bg_id = hint
            st = getattr(self, "_opaque_state", None)
            if st is not None and st[0] == bg_id and st[1] == (W, H):
                pr = st[2]
                u = (max(0, min(rect[0], pr[0])), max(0, min(rect[1], pr[1])),
                     min(W, max(rect[2], pr[2])), min(H, max(rect[3], pr[3])))
                if u[2] > u[0] and u[3] > u[1]:
                    surf.upload_rect_rgba(frame.crop(u), u)
            else:
                surf.upload_pil_rgba(frame)
            self._opaque_state = (bg_id, (W, H), rect)
            self._prev_dirty_rect = (0, 0, W, H)
            self._tile_occ = None
            return
        self._opaque_state = None
        prev = self._prev_dirty_rect
        if hint is None and getattr(self, "_tile_occ", None) is not None and prev != (0, 0, W, H):
            self._tile_occ = None
        bb = frame.getbbox(alpha_only=True) if frame.mode == "RGBA" else (0, 0, W, H)
        if bb is None:
            if prev:
                surf.upload_rect_rgba(None, None, prev_rect=prev)
            self._prev_dirty_rect = None
            return
        x0, y0 = max(0, bb[0] - 2), max(0, bb[1] - 2)
        x1, y1 = min(W, bb[2] + 2), min(H, bb[3] + 2)
        if (x1 - x0) * (y1 - y0) >= W * H * 0.30 and frame.mode == "RGBA":
            self._upload_tiles(surf, frame)
            return
        self._tile_occ = None
        surf.upload_rect_rgba(frame.crop((x0, y0, x1, y1)), (x0, y0, x1, y1), prev_rect=prev)
        self._prev_dirty_rect = (x0, y0, x1, y1)

    _TILE = 96

    def _tiles_from_geometry(self, W, H, rects, lines):
        T = self._TILE
        cols, rows = (W + T - 1) // T, (H + T - 1) // T
        occ = bytearray(cols * rows)

        def mark(x0, y0, x1, y1):
            c0, c1 = max(0, int(x0) // T), min(cols - 1, int(x1) // T)
            r0, r1 = max(0, int(y0) // T), min(rows - 1, int(y1) // T)
            for r in range(r0, r1 + 1):
                base = r * cols
                for c in range(c0, c1 + 1):
                    occ[base + c] = 1

        for (x0, y0, x1, y1) in rects:
            if x1 > 0 and y1 > 0 and x0 < W and y0 < H:
                mark(x0, y0, x1, y1)
        # Widest beam stroke is 11 px plus the shooting-star head; samples every 24 px, so the
        # margin also covers a diagonal crossing a tile corner between two samples.
        hw = 9 + 13
        for (xa, ya, xb, yb) in lines:
            n = max(1, int(math.hypot(xb - xa, yb - ya) // 24) + 1)
            for k in range(n + 1):
                u = k / n
                x, y = xa + (xb - xa) * u, ya + (yb - ya) * u
                mark(x - hw, y - hw, x + hw, y + hw)
        return bytes(occ)

    def _upload_tiles(self, surf, frame, occ=None):
        """Pushes only the dirty 64px tiles (directly into DIB view to minimize per-tile wrapper cost)."""
        W, H = frame.size
        T = self._TILE
        cols, rows = (W + T - 1) // T, (H + T - 1) // T
        if occ is None:
            lit = _NONZERO_LUT
            occ = (frame.getchannel("A").crop((0, 0, cols * T, rows * T)).point(lit).reduce(8)
                   .point(lit).reduce(T // 8).tobytes())
        prev = getattr(self, "_tile_occ", None)
        if prev is None or len(prev) != len(occ):
            if self._prev_dirty_rect:
                surf.upload_rect_rgba(None, None, prev_rect=self._prev_dirty_rect)
            prev = bytes(len(occ))
        view = surf._pil_view() if hasattr(surf, "_pil_view") else None
        for r in range(rows):
            y0, y1 = r * T, min(H, (r + 1) * T)
            base = r * cols
            run_kind, run_start = None, 0
            for c in range(cols + 1):
                if c < cols:
                    i = base + c
                    kind = "push" if occ[i] else ("clear" if prev[i] else None)
                else:
                    kind = None
                if kind != run_kind:
                    if run_kind is not None:
                        x0, x1 = run_start * T, min(W, c * T)
                        if view is not None:
                            if run_kind == "push":
                                sub = frame.crop((x0, y0, x1, y1))
                                raw = sub.tobytes("raw", "BGRa")
                                view.paste(Image.frombuffer("RGBA", sub.size, raw, "raw", "RGBA", 0, 1), (x0, y0))
                            else:
                                view.paste((0, 0, 0, 0), (x0, y0, x1, y1))
                        else:
                            if run_kind == "push":
                                surf.upload_rect_rgba(frame.crop((x0, y0, x1, y1)), (x0, y0, x1, y1))
                            else:
                                surf.upload_rect_rgba(None, None, prev_rect=(x0, y0, x1, y1))
                    run_kind, run_start = kind, c
        self._tile_occ = occ
        self._prev_dirty_rect = (0, 0, W, H)

    def _is_fullscreen_style(self, style_name: str) -> bool:
        return style_name in ("Constellation", "Bloom", "Karaoke", "Book") or (
            getattr(self.backdrop_engine, "backdrop_style", "") == "Lyrics Cutout"
        )

    def reload_from_config(self):
        if not self.cfg_mgr:
            return
        v = self.cfg_mgr.config.get("lyrics", {})
        a = self.cfg_mgr.config.get("ambient", {})
        with self._lock:
            st = v.get("style", "Fisheye Visual")
            self.style = "Fisheye Visual" if st == "Neon Noir" else st
            self.auto_sync_colors = bool(v.get("auto_sync_colors", True))
            self.duet_split = bool(v.get("duet_split", True))
            self.chorus_boost = bool(a.get("chorus_boost", True))
            self.chromatic_beat_flash = bool(a.get("chromatic_beat_flash", False))
            self.custom_accent = _hex_to_rgb(v.get("custom_accent_color", "#EC4899"))
            self.text_color = _hex_to_rgb(v.get("custom_text_color", "#FFFFFF"), (255, 255, 255))
            self.font_name = v.get("font", "Geometric")
            self.font_scale = max(0.6, min(2.8, float(v.get("font_scale", 1.0))))
            self.offset_sec = float(v.get("sync_offset_ms", 0)) / 1000.0
            self.click_through = bool(v.get("click_through", True))
            self.fade_when_paused = bool(v.get("fade_when_paused", False))
            self.fade_delay_sec = max(1.0, min(60.0, float(v.get("fade_delay_sec", 8.0))))
            self.overlay_opacity = max(0.2, min(1.0, float(v.get("overlay_opacity", 1.0))))
            self.parallax_enabled = bool(a.get("parallax_enabled", False))
            self.parallax_depth = max(0.0, min(1.0, float(a.get("parallax_depth", 0.35))))
            self.script_mode = v.get("script_mode", "Auto")
            self.pos_x = v.get("pos_x")
            self.pos_y = v.get("pos_y")
            mons = get_monitors()
            self._mon = self._resolve_monitor(mons)
            self._mon_sig = self._monitor_sig(mons)
            self.CENTER_W, self.CENTER_H = self._stage_size_for(self._mon)
            self.OVERLAY_W = self.CENTER_W
            self.OVERLAY_H = self.CENTER_H
            self._geom_dirty = True
            self._dirty_font = True
            self._dirty_style = True

    # ---- Monitor memory, snapping and hot-plug fallback ----
    _SNAP_ANCHORS = {
        "Center": (0.5, 0.5), "Top": (0.5, 0.0), "Bottom": (0.5, 1.0),
        "Left": (0.0, 0.5), "Right": (1.0, 0.5),
        "Top Left": (0.0, 0.0), "Top Right": (1.0, 0.0),
        "Bottom Left": (0.0, 1.0), "Bottom Right": (1.0, 1.0),
    }

    @staticmethod
    def _monitor_sig(mons) -> tuple:
        return tuple(sorted(
            (str(m.get("device", "")), int(m["x"]), int(m["y"]), int(m["w"]), int(m["h"]), bool(m.get("primary")))
            for m in mons
        ))

    @staticmethod
    def _stage_size_for(m) -> tuple:
        return (min(1440, max(820, int(m["w"] * 0.86))), min(720, max(440, int(m["h"] * 0.74))))

    def _wanted_display(self) -> str:
        if not self.cfg_mgr:
            return "Primary Display"
        return str(self.cfg_mgr.config.get("lyrics", {}).get("primary_display", "Primary Display"))

    def _resolve_monitor(self, mons=None):
        """Returns the remembered monitor, or the primary one while it is disconnected.

        The remembered device name in config is never overwritten by the fallback, so the
        stage returns to its monitor (and saved position) as soon as it is plugged back in.
        """
        mons = mons or get_monitors()
        prim = next((m for m in mons if m.get("primary")), mons[0])
        wanted = self._wanted_display()
        if wanted == "Primary Display":
            return prim
        return next((m for m in mons if m.get("device") == wanted), prim)

    @staticmethod
    def _monitor_at(mons, x: int, y: int):
        for m in mons:
            if m["x"] <= x < m["x"] + m["w"] and m["y"] <= y < m["y"] + m["h"]:
                return m
        return None

    @staticmethod
    def _fit_pos_to_monitor(x: int, y: int, w: int, h: int, m):
        """Clamps a saved stage position into monitor m, or None when it belongs elsewhere."""
        mx, my, mw, mh = m["x"], m["y"], m["w"], m["h"]
        cx, cy = x + w // 2, y + h // 2
        if not (mx <= cx < mx + mw and my <= cy < my + mh):
            return None
        nx = max(mx, min(x, mx + mw - w)) if w <= mw else mx + (mw - w) // 2
        ny = max(my, min(y, my + mh - h)) if h <= mh else my + (mh - h) // 2
        return int(nx), int(ny)

    def _on_overlay_moved(self, nx: int, ny: int):
        """Called after the user drags the stage: remembers the position and the monitor it landed on."""
        mons = get_monitors()
        with self._lock:
            if self._is_fullscreen_style(self.style):
                return
            self.pos_x = int(nx)
            self.pos_y = int(ny)
            dropped_on = self._monitor_at(mons, int(nx) + self.CENTER_W // 2, int(ny) + self.CENTER_H // 2)
            if dropped_on is not None and dropped_on.get("device") != self._mon.get("device"):
                self._mon = dropped_on
                self.CENTER_W, self.CENTER_H = self._stage_size_for(dropped_on)
                self._geom_dirty = True
            if self.cfg_mgr:
                lyr = self.cfg_mgr.config.setdefault("lyrics", {})
                lyr["pos_x"] = self.pos_x
                lyr["pos_y"] = self.pos_y
                if dropped_on is not None:
                    lyr["primary_display"] = "Primary Display" if dropped_on.get("primary") else dropped_on["device"]
                self.cfg_mgr.save_config()

    def snap_position(self, where: str = "Center"):
        """Snaps the windowed stage to a centre/edge/corner anchor, or moves it to the next display.

        Fullscreen styles always fill their monitor; the snapped position is still saved so the
        windowed styles land there after switching back.
        """
        mons = get_monitors()
        if where == "Next Display":
            cur_dev = self._mon.get("device")
            idx = next((i for i, m in enumerate(mons) if m.get("device") == cur_dev), -1)
            m = mons[(idx + 1) % len(mons)]
            if self.cfg_mgr:
                self.cfg_mgr.config.setdefault("lyrics", {})["primary_display"] = (
                    "Primary Display" if m.get("primary") else m["device"]
                )
            anchor = self._SNAP_ANCHORS["Center"]
        else:
            m = self._resolve_monitor(mons)
            anchor = self._SNAP_ANCHORS.get(where, self._SNAP_ANCHORS["Center"])
        w, h = self._stage_size_for(m)
        margin = max(12, int(min(m["w"], m["h"]) * 0.03))
        free_w = m["w"] - w - 2 * margin
        free_h = m["h"] - h - 2 * margin
        nx = m["x"] + margin + int(free_w * anchor[0]) if free_w >= 0 else m["x"] + (m["w"] - w) // 2
        ny = m["y"] + margin + int(free_h * anchor[1]) if free_h >= 0 else m["y"] + (m["h"] - h) // 2
        with self._lock:
            self._mon = m
            self._mon_sig = self._monitor_sig(mons)
            self.CENTER_W, self.CENTER_H = w, h
            self.pos_x = int(nx)
            self.pos_y = int(ny)
            self._geom_dirty = True
            if self.cfg_mgr:
                lyr = self.cfg_mgr.config.setdefault("lyrics", {})
                lyr["pos_x"] = self.pos_x
                lyr["pos_y"] = self.pos_y
                self.cfg_mgr.save_config()
            hwnd = self.hwnd
            mac_win = self.mac_win
            fs = self._is_fullscreen_style(self.style)
        if fs:
            return
        if IS_WIN and hwnd:
            user32.SetWindowPos(hwnd, self._z_anchor(), int(nx), int(ny), 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)
        elif mac_win:
            mac_win.set_geometry(int(nx), int(ny))

    def _refresh_monitor_layout(self, force: bool = False) -> bool:
        """Re-resolves the stage monitor after a disconnect, reconnect or resolution change.

        Returns True when the stage geometry has to be re-applied by the render loop.
        """
        mons = get_monitors()
        sig = self._monitor_sig(mons)
        with self._lock:
            if not force and sig == getattr(self, "_mon_sig", None):
                return False
            self._mon_sig = sig
            m = self._resolve_monitor(mons)
            self._mon = m
            self.CENTER_W, self.CENTER_H = self._stage_size_for(m)
        return True

    def force_refresh_lyrics(self):
        """Clears cached lyrics for the active track and triggers an immediate re-fetch."""
        if not self.media_mon:
            return
        info = self.media_mon.current_info
        title = (info.get("title", "") or "").strip()
        artist = (info.get("artist", "") or "").strip()
        album = (info.get("album", "") or "").strip()
        dur = float(info.get("duration_sec", 0.0))
        if not title or title in _NO_MEDIA_TITLES:
            return
        with self._lock:
            self.current_lyrics = []
            self._flat_words = []
            self.active_index = -1
            self.lyrics_status = "Refreshing lyrics..."
            self._dirty_style = True
        threading.Thread(
            target=self._fetch_worker,
            args=(title, artist, album, dur, True),
            daemon=True,
        ).start()

    def start(self):
        if self.running:
            return
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.5)
        self.running = True
        self.thread = threading.Thread(target=self._run_overlay, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        if IS_WIN and self.hwnd:
            try:
                user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.5)

    def set_style(self, style_name: str):
        with self._lock:
            if style_name == "Neon Noir":
                style_name = "Fisheye Visual"
            self.style = style_name
            self._dirty_style = True

    def set_font(self, font_name: str):
        with self._lock:
            self.font_name = font_name
            self._dirty_font = True

    def set_font_scale(self, scale: float):
        with self._lock:
            self.font_scale = max(0.6, min(2.8, float(scale)))
            self._dirty_font = True

    def set_offset_ms(self, ms: int):
        with self._lock:
            self.offset_sec = ms / 1000.0
            key = self.current_track_key
        # Remember the nudge for this song only: lyric files are often off by a different
        # amount per track, so the next song starts from its own saved offset (or zero).
        if key and self.cfg_mgr:
            try:
                lyr = self.cfg_mgr.config.setdefault("lyrics", {})
                table = lyr.setdefault("song_offsets", {})
                if int(ms):
                    table[key] = int(ms)
                else:
                    table.pop(key, None)
                while len(table) > 600:
                    table.pop(next(iter(table)))
                self.cfg_mgr.save_config()
            except Exception:
                pass

    def _song_offset_ms(self, key: str) -> int:
        try:
            return int(self.cfg_mgr.config.get("lyrics", {}).get("song_offsets", {}).get(key, 0))
        except Exception:
            return 0

    def set_script_mode(self, mode: str):
        m = mode if mode in ("Auto", "Native", "Romanized") else "Auto"
        with self._lock:
            changed = (m != self.script_mode)
            self.script_mode = m
            if changed:
                self._dirty_style = True
                self._constellation_nodes.clear()
        if changed:
            self.retry_fetch()

    def set_auto_sync_colors(self, enable: bool):
        with self._lock:
            self.auto_sync_colors = bool(enable)

    def set_duet_split(self, enable: bool):
        with self._lock:
            self.duet_split = bool(enable)
            self._dirty_style = True

    def set_chorus_boost(self, enable: bool):
        with self._lock:
            self.chorus_boost = bool(enable)
            if not self.chorus_boost:
                self.energy_boost = 0.0

    def set_chromatic_beat_flash(self, enable: bool):
        with self._lock:
            self.chromatic_beat_flash = bool(enable)

    def _apply_beat_chromatic(self, image):
        """Micro RGB-split flash (1-2 px) that fires only on heavy beat transients.

        `_audio_peak` is auto-gain normalized, so loud passages sit above the peak
        threshold for long stretches. Requiring a strong `_audio_bloom` transient that
        jumps clearly above its own slow EMA turns that into a short flash per hit,
        which then decays quickly instead of holding the split on.
        """
        now = time.perf_counter()
        dt = max(0.0, min(0.2, now - getattr(self, "_chroma_t", now)))
        self._chroma_t = now
        flash = getattr(self, "_chroma_flash", 0.0) * math.exp(-dt * 11.0)
        if not self.chromatic_beat_flash:
            self._chroma_flash = 0.0
            return image
        peak = float(getattr(self, "_audio_peak", 0.0))
        bloom = float(getattr(self, "_audio_bloom", 0.0))
        rise = bloom - float(getattr(self, "_audio_bloom_ema", 0.0))
        if (peak >= 0.72 and bloom >= 0.55 and rise >= 0.18
                and now - getattr(self, "_chroma_last_hit", 0.0) >= 0.14):
            self._chroma_last_hit = now
            flash = max(flash, min(1.0, 0.35 + (peak - 0.72) * 1.8 + (bloom - 0.55) * 1.2))
        self._chroma_flash = flash
        if flash < 0.08:
            return image
        amount = min(0.70, flash * 0.70)
        shift = 2 if flash >= 0.7 else 1
        W, H = image.size
        if image.mode == "RGBA":
            bb = image.getbbox(alpha_only=True)
            if bb is None:
                return image
            if (bb[2] - bb[0]) * (bb[3] - bb[1]) < W * H * 0.55:
                x0 = max(0, bb[0] - shift); y0 = max(0, bb[1])
                x1 = min(W, bb[2] + shift); y1 = min(H, bb[3])
                sub = image.crop((x0, y0, x1, y1))
                red, green, blue, alpha = sub.split()
                split = Image.merge("RGBA", (ImageChops.offset(red, shift, 0), green,
                                             ImageChops.offset(blue, -shift, 0), alpha))
                out = image.copy()
                out.paste(Image.blend(sub, split, amount), (x0, y0))
                return out
        red, green, blue, alpha = image.split()
        split = Image.merge("RGBA", (ImageChops.offset(red, shift, 0), green,
                                      ImageChops.offset(blue, -shift, 0), alpha))
        return Image.blend(image, split, amount)

    def set_album_palette(self, hex1: str, hex2: str = None):
        with self._lock:
            self._target_accent = _hex_to_rgb(hex1)
            self._target_sec = _hex_to_rgb(hex2) if hex2 else self._target_accent

    def set_custom_accent(self, hex_color: str):
        with self._lock:
            self.custom_accent = _hex_to_rgb(hex_color)

    def set_text_color(self, hex_color: str):
        with self._lock:
            self.text_color = _hex_to_rgb(hex_color, (255, 255, 255))
            self._dirty_style = True

    def set_click_through(self, enable: bool):
        with self._lock:
            self.click_through = bool(enable)
            hwnd = self.hwnd
            mac_win = self.mac_win
            eff_ct = bool(enable) or self._is_fullscreen_style(self.style)
        if IS_WIN and hwnd:
            self._apply_ex_style(hwnd, eff_ct)
        elif mac_win:
            mac_win.set_click_through(eff_ct)

    def set_fade_when_paused(self, enable: bool):
        with self._lock:
            self.fade_when_paused = bool(enable)

    def set_overlay_opacity(self, opacity: float):
        with self._lock:
            self.overlay_opacity = max(0.2, min(1.0, float(opacity)))

    def set_fade_delay(self, seconds: float):
        with self._lock:
            self.fade_delay_sec = max(1.0, min(60.0, float(seconds)))

    def set_parallax(self, enabled: bool, depth=None):
        with self._lock:
            self.parallax_enabled = bool(enabled)
            if depth is not None:
                self.parallax_depth = max(0.0, min(1.0, float(depth)))

    def _apply_parallax(self, image, offset_x: int, offset_y: int):
        if not offset_x and not offset_y:
            return image
        W, H = image.size
        ox, oy = int(offset_x), int(offset_y)
        if abs(ox) >= W or abs(oy) >= H:
            return image
        bb = image.getbbox(alpha_only=True) if image.mode == "RGBA" else (0, 0, W, H)
        if bb is None:
            return image
        # Opaque full-screen frames fill exposed edge with corner color; sparse frames fill transparent.
        is_opaque = (image.getpixel((0, 0))[3] >= 255 and bb == (0, 0, W, H)) if image.mode == "RGBA" else False
        fill = image.getpixel((0, 0)) if is_opaque else (0, 0, 0, 0)
        if is_opaque:
            out = Image.new(image.mode, (W, H), fill)
            sx0 = max(0, -ox); sy0 = max(0, -oy)
            sx1 = min(W, W - ox); sy1 = min(H, H - oy)
            if sx1 > sx0 and sy1 > sy0:
                out.paste(image.crop((sx0, sy0, sx1, sy1)), (max(0, ox), max(0, oy)))
            return out
        # Sparse transparent frame: shift only non-empty bounding box cleanly (zero full-frame copy/warp!)
        sx0 = max(bb[0], -ox); sy0 = max(bb[1], -oy)
        sx1 = min(bb[2], W - ox); sy1 = min(bb[3], H - oy)
        out = Image.new(image.mode, (W, H), (0, 0, 0, 0))
        if sx1 > sx0 and sy1 > sy0:
            out.paste(image.crop((sx0, sy0, sx1, sy1)), (sx0 + ox, sy0 + oy))
        return out

    def reset_position(self):
        self.snap_position("Center")

    def retry_fetch(self):
        if not self.media_mon:
            return
        info = self.media_mon.current_info
        title = (info.get("title", "") or "").strip()
        artist = (info.get("artist", "") or "").strip()
        album = (info.get("album", "") or "").strip()
        dur = float(info.get("duration_sec", 0.0))
        if title and title not in _NO_MEDIA_TITLES:
            with self._lock:
                self.current_track_key = f"{artist} - {title}"
                self.current_lyrics = []
                self._flat_words = []
                self._constellation_nodes.clear()
                self.active_index = -1
                self.lyrics_status = "Searching lyrics..."
                self._dirty_style = True
            threading.Thread(
                target=self._fetch_worker,
                args=(title, artist, album, dur, True),
                daemon=True
            ).start()

    def _backdrop_mode(self) -> str:
        if self.cfg_mgr:
            return str(self.cfg_mgr.config.get("ambient", {}).get("album_backdrop", "Desktop Layer"))
        return "Desktop Layer"

    def _desired_mac_role(self, style_name: str = None) -> str:
        st = style_name or self.style
        bd_mode = self._backdrop_mode()
        if bd_mode == "Cinema Stage":
            return "cinema"
        if st in ("Constellation", "Bloom", "Karaoke", "Book"):
            return "desktop_lyrics"
        return "lyrics"

    def _z_anchor(self):
        if not IS_WIN:
            return None
        return HWND_TOPMOST if self._backdrop_mode() == "Cinema Stage" else HWND_BOTTOM

    def _sync_desktop_z_order(self, style_name: str = None):
        st = style_name or self.style
        bd_mode = self._backdrop_mode()
        if not IS_WIN:
            if self.mac_win:
                want_role = self._desired_mac_role(st)
                if self.mac_win.role != want_role:
                    self.mac_win.set_role(want_role)
            return
        if not self.hwnd:
            return
        try:
            bd_hwnds = [
                h for h in list(getattr(self.backdrop_engine, "_hwnds", []) or []) if h
            ] if self.backdrop_engine else []
            sync_desktop_overlay_z(self.hwnd, bd_hwnds, want_topmost=(bd_mode == "Cinema Stage"))
        except Exception:
            pass

    def _apply_ex_style(self, hwnd, click_through):
        if not IS_WIN:
            if self.mac_win:
                self.mac_win.set_click_through(click_through)
                self._sync_desktop_z_order(self.style)
            return
        try:
            z_anc = self._z_anchor()
            is_top = (z_anc == HWND_TOPMOST)
            style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
            if click_through:
                style |= (WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
            else:
                style &= ~WS_EX_TRANSPARENT
                style |= (WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
            if is_top:
                style |= WS_EX_TOPMOST
            else:
                style &= ~WS_EX_TOPMOST
            user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)
            user32.SetWindowPos(hwnd, z_anc, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED)
            if (not is_top) and self.backdrop_engine:
                for bd_hwnd in list(getattr(self.backdrop_engine, "_hwnds", []) or []):
                    if bd_hwnd:
                        user32.SetWindowPos(bd_hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        except Exception:
            pass

    def _ensure_fonts(self):
        self._font_paths = get_lyric_font_paths(self.font_name)
        self._fallback_font_paths = get_fallback_font_entries()
        self._notdef_cache = {}
        self._glyph_ok_cache = {}
        self._safe_font_cache = {}
        self._sized_fonts = {}
        s = self.font_scale
        self._font_cache = {
            "hero": self._get_font("bold", int(58 * s)),
            "active": self._get_font("bold", int(36 * s)),
            "active_compact": self._get_font("bold", int(26 * s)),
            "sub": self._get_font("reg", int(22 * s)),
            "small": self._get_font("reg", int(15 * s)),
            "code": self._get_font("mono", int(26 * s)),
            "emoji_hero": self._get_font("emoji", int(46 * s)) if self._font_paths.get("emoji") else None,
            "emoji": self._get_font("emoji", int(30 * s)) if self._font_paths.get("emoji") else None,
            "emoji_compact": self._get_font("emoji", int(24 * s)) if self._font_paths.get("emoji") else None,
        }
        self._dirty_font = False

    def _get_font(self, kind: str, size_px: int):
        q = max(10, min(260, int(round(size_px / 2.0) * 2)))
        key = (kind, q)
        f = self._sized_fonts.get(key)
        if f is None:
            path = self._font_paths.get(kind) or ("" if kind == "emoji" else self._font_paths.get("bold"))
            f = load_truetype_safe(path, q) if path else None
            if f is None and kind != "emoji":
                f = load_scalable_default_font(q)
            if f is not None:
                self._sized_fonts[key] = f
        return f

    def _font_has_char(self, font, ch: str) -> bool:
        if ord(ch) < 128:
            return True
        fpath = getattr(font, "path", "")
        key = (fpath, ord(ch))
        cached = self._glyph_ok_cache.get(key)
        if cached is not None:
            return cached
        try:
            f32 = self._sized_fonts.get(("__chk", fpath))
            if f32 is None:
                f32 = ImageFont.truetype(fpath, 28) if fpath else font
                self._sized_fonts[("__chk", fpath)] = f32
            nd_b = self._notdef_cache.get(fpath)
            if nd_b is None:
                im_nd = Image.new("L", (40, 40), 0)
                ImageDraw.Draw(im_nd).text((2, 2), "\uffff", font=f32, fill=255)
                nd_b = im_nd.tobytes()
                self._notdef_cache[fpath] = nd_b
            im_ch = Image.new("L", (40, 40), 0)
            ImageDraw.Draw(im_ch).text((2, 2), ch, font=f32, fill=255)
            ok = (im_ch.tobytes() != nd_b) and (im_ch.getbbox() is not None)
        except Exception:
            ok = True
        if len(self._glyph_ok_cache) > 2000:
            self._glyph_ok_cache.clear()
        self._glyph_ok_cache[key] = ok
        return ok

    def _safe_font(self, font, text: str):
        """Returns font unchanged for ASCII/supported text, or picks a script-capable Windows fallback without tofu."""
        if font is None or not text or text.isascii():
            return font
        fpath = getattr(font, "path", "")
        need = tuple(sorted({ch for ch in text if ord(ch) >= 128 and not ch.isspace()}))
        if not need:
            return font
        if all(self._font_has_char(font, ch) for ch in need):
            return font
        skey = (fpath, font.size, need)
        cached = self._safe_font_cache.get(skey)
        if cached is not None:
            return cached
        for fn, fp, _w in getattr(self, "_fallback_font_paths", []):
            fb_key = ("__fb", fp, font.size)
            fb_f = self._sized_fonts.get(fb_key)
            if fb_f is None:
                try:
                    fb_f = ImageFont.truetype(fp, font.size)
                    self._sized_fonts[fb_key] = fb_f
                except Exception:
                    continue
            if all(self._font_has_char(fb_f, ch) for ch in need):
                if len(self._safe_font_cache) > 400:
                    self._safe_font_cache.clear()
                self._safe_font_cache[skey] = fb_f
                return fb_f
        self._safe_font_cache[skey] = font
        return font

    def _get_warp_mesh(self, w: int, h: int, k_strength: float, zoom_base: float = 0.78, twist_rad: float = 0.0, wave_amp: float = 0.0, wave_phase: float = 0.0):
        qk = round(k_strength * 50.0) / 50.0
        qz = round(zoom_base, 2)
        qt = round(twist_rad, 3)
        if wave_amp > 0.0:
            return _build_fisheye_mesh(w, h, qk, zoom_base=qz, twist_rad=qt, wave_amp=wave_amp, wave_phase=wave_phase)
        key = (w, h, qk, qz, qt)
        mesh = self._mesh_cache.get(key)
        if mesh is None:
            mesh = _build_fisheye_mesh(w, h, qk, zoom_base=qz, twist_rad=qt)
            if len(self._mesh_cache) > 48:
                self._mesh_cache.clear()
            self._mesh_cache[key] = mesh
        return mesh

    def _register_class(self):
        if not IS_WIN:
            return

        def _wnd_proc(hwnd, msg, wp, lp):
            if msg == WM_ERASEBKGND:
                return 1
            if msg == WM_LBUTTONDOWN and not self.click_through and not self._is_fullscreen_style(self.style):
                user32.ReleaseCapture()
                user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0)
                rect = RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    self._on_overlay_moved(int(rect.left), int(rect.top))
                return 0
            return user32.DefWindowProcW(hwnd, msg, wp, lp)

        self._wnd_proc_ref = WNDPROC(_wnd_proc)
        global _class_registered
        if not _class_registered:
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = ctypes.cast(self._wnd_proc_ref, ctypes.c_void_p).value
            wc.hInstance = kernel32.GetModuleHandleW(None)
            wc.lpszClassName = _CLASS_NAME
            user32.RegisterClassExW(ctypes.byref(wc))
            _class_registered = True

    def _get_center_pos(self):
        with self._lock:
            px, py = self.pos_x, self.pos_y
            m = self._mon
            w, h = self.CENTER_W, self.CENTER_H
        if px is not None and py is not None:
            # A saved position only counts on the stage's current monitor; after a disconnect or
            # resolution change it is clamped in, or the stage centres on the fallback monitor.
            try:
                fit = self._fit_pos_to_monitor(int(px), int(py), w, h, m)
            except (TypeError, ValueError):
                fit = None
            if fit is not None:
                return fit
        return m["x"] + (m["w"] - w) // 2, m["y"] + (m["h"] - h) // 2

    def _build_flat_words(self, lyrics):
        flat = []
        for li, line in enumerate(lyrics):
            paren_d = 0
            sq_d = 0
            line_slot = int(line.get("vocal_slot", 0))
            is_ch = bool(line.get("is_chorus", False))
            for wi, w in enumerate(line.get("words", [])):
                w_txt = w["word"]
                in_br = (paren_d > 0 or sq_d > 0
                         or "(" in w_txt or ")" in w_txt
                         or "[" in w_txt or "]" in w_txt)
                paren_d = max(0, paren_d + w_txt.count("(") - w_txt.count(")"))
                sq_d = max(0, sq_d + w_txt.count("[") - w_txt.count("]"))
                flat.append({
                    "word": w_txt,
                    "start": float(w["start"]),
                    "end": float(w["end"]),
                    "icon": w.get("icon"),
                    "line_idx": li,
                    "word_idx": wi,
                    "g_idx": len(flat),
                    "in_brackets": in_br,
                    "vocal_slot": (1 - line_slot) if in_br else line_slot,
                    "is_chorus": is_ch,
                })
        return flat

    def _init_constellation_sky(self, W, H, seed_text):
        """Precomputes a layered starfield (3 size tiers, staggered twinkle) for the full display."""
        seed = sum(ord(c) * (i + 1) for i, c in enumerate(seed_text or "soulslights"))
        self._constellation_seed = seed
        self._constellation_nodes.clear()
        rng = random.Random(seed ^ 0x5A17)
        # (x, y, phase, size_tier)  size_tier: 0=micro(r≈1), 1=small(r≈1.8), 2=medium(r≈2.6)
        self._bg_stars = []
        for _ in range(55):
            tier = rng.choices([0, 1, 2], weights=[55, 35, 10])[0]
            self._bg_stars.append((
                rng.randint(60, max(200, W - 60)),
                rng.randint(50, max(150, H - 50)),
                rng.uniform(0.0, 6.28),
                tier,
            ))

    def _get_constellation_pos(self, g_idx: int, W: int, H: int):
        """Truly random, well-spread positions — no sequential chaining, no Lissajous path.
        Each word gets a stable random spot that avoids clustering with its recent neighbours."""
        cached = self._constellation_nodes.get(g_idx)
        if cached is not None:
            return cached

        pad_x, pad_y = int(W * 0.11), int(H * 0.13)
        rng = random.Random(self._constellation_seed * 131 + g_idx * 7919 + 42)

        # Collect recent neighbours to avoid too-close placement
        recent = [self._constellation_nodes[k]
                  for k in range(max(0, g_idx - 4), g_idx)
                  if k in self._constellation_nodes]

        best_pt = (rng.randint(pad_x, W - pad_x), rng.randint(pad_y, H - pad_y))
        best_score = -1.0
        for _ in range(22):
            cx = rng.randint(pad_x, W - pad_x)
            cy = rng.randint(pad_y, H - pad_y)
            if not recent:
                best_pt = (cx, cy)
                break
            # Maximise minimum distance to any recent neighbour + reward edge usage
            min_d = min(math.hypot(cx - rx, cy - ry) for rx, ry in recent)
            edge = abs(cx - W * 0.5) / W * 180.0 + abs(cy - H * 0.5) / H * 140.0
            score = min_d + edge
            if score > best_score:
                best_score = score
                best_pt = (cx, cy)

        self._constellation_nodes[g_idx] = best_pt
        return best_pt

    def _get_line_constellation_pts(self, line_idx: int, line_words, W: int, H: int):
        """Places all words of a line at random non-overlapping positions across the screen
        while also penalizing trajectories that cut straight behind another word's text box."""
        cache_key = ("line", line_idx, W, H, round(self.font_scale, 2))
        cached = self._constellation_nodes.get(cache_key)
        if cached is not None:
            return cached

        rng = random.Random(self._constellation_seed * 131 + line_idx * 7919 + 42)
        f_max = self._get_font("bold", int(52 * self.font_scale))
        draw = self._full_draw
        placed = []  # list of [cx, cy, hw, hh, x_lo, x_hi, y_lo, y_hi]
        star_dy = 20.0 * self.font_scale

        def _seg_dist(ax, ay, bx, by, px, py):
            vx, vy = bx - ax, by - ay
            len2 = vx * vx + vy * vy
            if len2 < 1e-4:
                return math.hypot(px - ax, py - ay)
            t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / len2))
            return math.hypot(px - (ax + t * vx), py - (ay + t * vy))

        for wobj in line_words:
            txt = re.sub(r'[\(\)\[\]]', '', wobj["word"]).strip() or wobj["word"]
            if draw is not None and f_max is not None:
                tw, th = self._measure_text(draw, txt, f_max)
            else:
                tw, th = len(txt) * 28, 52
            hw = max(84, tw * 0.56 + 44)
            hh = max(62, th * 0.60 + 50)

            x_lo = int(min(W * 0.42, max(120, hw + 24)))
            x_hi = int(max(x_lo + 20, W - max(120, hw + 24)))
            y_lo = int(min(H * 0.40, max(105, hh + 30)))
            y_hi = int(max(y_lo + 20, H - max(105, hh + 30)))

            best_pt = (rng.randint(x_lo, x_hi), rng.randint(y_lo, y_hi))
            best_score = -1e12
            for _ in range(120):
                cx = rng.randint(x_lo, x_hi)
                cy = rng.randint(y_lo, y_hi)
                if not placed:
                    best_pt = (cx, cy)
                    break
                ov_area = 0.0
                min_edge_gap = 1e9
                beam_pen = 0.0
                for px, py, phw, phh, *_ in placed:
                    ox = (hw + phw + 18) - abs(cx - px)
                    oy = (hh + phh + 16) - abs(cy - py)
                    if ox > 0 and oy > 0:
                        ov_area += ox * oy
                    gap = math.hypot(cx - px, cy - py) - (hw + phw) * 0.5
                    if gap < min_edge_gap:
                        min_edge_gap = gap
                # Penalize beam from previous star cutting behind earlier placed words
                prev_x, prev_y = placed[-1][0], placed[-1][1] + star_dy
                cur_sy = cy + star_dy
                for px, py, phw, phh, *_ in placed[:-1]:
                    d_seg = _seg_dist(prev_x, prev_y, cx, cur_sy, px, py - 10.0)
                    if d_seg < max(36.0, phh * 0.58):
                        beam_pen += (max(36.0, phh * 0.58) - d_seg) * 35.0
                score = (-1e6 * ov_area) - beam_pen + min_edge_gap
                if score > best_score:
                    best_score = score
                    best_pt = (cx, cy)
            placed.append([float(best_pt[0]), float(best_pt[1]), hw, hh, float(x_lo), float(x_hi), float(y_lo), float(y_hi)])

        for _ in range(18):
            moved = False
            for i in range(len(placed)):
                xi, yi, hwi, hhi, xlo, xhi, ylo, yhi = placed[i]
                for j in range(i + 1, len(placed)):
                    xj, yj, hwj, hhj, xlo_j, xhi_j, ylo_j, yhi_j = placed[j]
                    ox = (hwi + hwj + 16) - abs(xi - xj)
                    oy = (hhi + hhj + 16) - abs(yi - yj)
                    if ox > 0 and oy > 0:
                        moved = True
                        if ox < oy:
                            push = (ox * 0.55) * (-1.0 if xi < xj else 1.0)
                            xi = max(xlo, min(xhi, xi + push))
                            xj = max(xlo_j, min(xhi_j, xj - push))
                        else:
                            push = (oy * 0.55) * (-1.0 if yi < yj else 1.0)
                            yi = max(ylo, min(yhi, yi + push))
                            yj = max(ylo_j, min(yhi_j, yj - push))
                        placed[i][0], placed[i][1] = xi, yi
                        placed[j][0], placed[j][1] = xj, yj
            if not moved:
                break

        res = [(int(round(p[0])), int(round(p[1]))) for p in placed]
        self._constellation_nodes[cache_key] = res
        return res

    def _run_overlay(self):
        enable_high_res_timer()
        try:
            self._run_overlay_impl()
        except Exception:
            self.fetcher._log(f"_run_overlay ERROR:\n{traceback.format_exc()}")
            self.running = False
        finally:
            disable_high_res_timer()

    def _run_overlay_impl(self):
        self._register_class()
        audio = SystemAudioMeter()
        audio.init_com()

        with self._lock:
            is_fs_mode = self._is_fullscreen_style(self.style)
            ct = self.click_through

        if is_fs_mode:
            x0, y0, w0, h0 = self._mon["x"], self._mon["y"], self._mon["w"], self._mon["h"]
            eff_ct = True
        else:
            x0, y0 = self._get_center_pos()
            w0, h0 = self.CENTER_W, self.CENTER_H
            eff_ct = ct

        self.OVERLAY_W, self.OVERLAY_H = w0, h0
        if IS_WIN:
            ex_style = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            if self._backdrop_mode() == "Cinema Stage":
                ex_style |= WS_EX_TOPMOST
            if eff_ct:
                ex_style |= WS_EX_TRANSPARENT

            self.hwnd = user32.CreateWindowExW(
                ex_style, _CLASS_NAME, "SoulsLightsLyrics",
                WS_POPUP | WS_VISIBLE,
                x0, y0, w0, h0,
                None, None, kernel32.GetModuleHandleW(None), None
            )
            if not self.hwnd:
                audio.dispose()
                self.running = False
                return
            self._apply_ex_style(self.hwnd, eff_ct)
            msg = wintypes.MSG()
        else:
            def _on_mac_dragged(nx, ny):
                self._on_overlay_moved(int(nx), int(ny))

            self.mac_win = MacOverlayWindow(
                x0, y0, w0, h0, role=self._desired_mac_role(self.style), click_through=eff_ct, on_move=_on_mac_dragged
            )
            self.mac_win.set_visible(True)
            msg = None

        surf = LayeredSurface(w0, h0)
        last_render_sig = None
        curr_is_fs = is_fs_mode
        last_z_sync = 0.0
        win_hidden_fs = False
        target_dt = 1.0 / 60.0
        next_frame = time.perf_counter() + target_dt
        last_loop_t = 0.0
        pause_since = None
        overlay_alpha = 255.0
        # Scene crossfade: when the overlay switches between "no lyrics", "interlude",
        # "lyrics" and "idle" scenes, the last presented frame is frozen and blended
        # into the new scene instead of cutting (no flicker or blank frames).
        last_scene_key = None
        last_presented = None
        xfade_from = None
        xfade_t0 = 0.0
        last_mon_poll = time.perf_counter()

        try:
            while self.running:
                now_loop = time.perf_counter()
                frame_dt = min(0.25, max(0.001, now_loop - last_loop_t)) if last_loop_t else target_dt
                last_loop_t = now_loop
                if IS_WIN:
                    while user32.PeekMessageW(ctypes.byref(msg), self.hwnd, 0, 0, 1):
                        user32.TranslateMessage(ctypes.byref(msg))
                        user32.DispatchMessageW(ctypes.byref(msg))

                title, artist, album, status, dur = "", "", "", "Idle", 0.0
                live_pos = 0.0
                spawn_fetch = None
                info = {}

                if self.media_mon:
                    info = self.media_mon.current_info
                    title = (info.get("title", "") or "").strip()
                    artist = (info.get("artist", "") or "").strip()
                    album = (info.get("album", "") or "").strip()
                    status = info.get("status", "Idle")
                    dur = float(info.get("duration_sec", 0.0))
                    live_pos = self.media_mon.get_live_position_sec()

                if status == "Playing":
                    self._audio_peak, self._audio_bloom = audio.sample()
                else:
                    self._audio_peak, self._audio_bloom = 0.0, 0.0

                with self._lock:
                    if self._dirty_font or not self._font_cache:
                        self._ensure_fonts()
                    style = self.style
                    auto_sync = self.auto_sync_colors
                    tgt_acc = self._target_accent if auto_sync else self.custom_accent
                    tgt_sec = self._target_sec if auto_sync else self.custom_accent
                    lerp_c = min(1.0, frame_dt * 4.2)
                    self.accent_color = _lerp_color(self.accent_color, tgt_acc, lerp_c)
                    self.secondary_color = _lerp_color(self.secondary_color, tgt_sec, lerp_c)
                    accent = self.accent_color
                    sec = self.secondary_color
                    text_col = self.text_color
                    off_sec = self.offset_sec
                    ct = self.click_through
                    chorus_on = self.chorus_boost
                    fade_when_paused = self.fade_when_paused
                    fade_delay_sec = self.fade_delay_sec
                    parallax_on = self.parallax_enabled
                    parallax_depth = self.parallax_depth
                    # Live-tunable settings: any dashboard slider change alters this tuple,
                    # forcing a redraw on the next frame even when paused/idle.
                    live_settings_sig = (
                        self.font_name, round(self.font_scale, 3), round(off_sec, 3),
                        round(parallax_depth, 2), getattr(self, "chromatic_beat_flash", False),
                        self.script_mode,
                    )
                    dirty_style = self._dirty_style
                    self._dirty_style = False

                    if self.media_mon:
                        tkey = f"{artist} - {title}"
                        if title in _NO_MEDIA_TITLES or status == "Idle":
                            self.current_track_key = ""
                            self.current_lyrics = []
                            self._flat_words = []
                            self._constellation_nodes.clear()
                            self.active_index = -1
                            self.lyrics_status = "Idle"
                        elif tkey != self.current_track_key:
                            self.current_track_key = tkey
                            if self.cfg_mgr:
                                song_ms = self._song_offset_ms(tkey)
                                self.offset_sec = song_ms / 1000.0
                                self.cfg_mgr.config.setdefault("lyrics", {})["sync_offset_ms"] = song_ms
                            self.current_lyrics = []
                            self._flat_words = []
                            self._init_constellation_sky(self._mon["w"], self._mon["h"], tkey)
                            self.active_index = -1
                            self.lyrics_status = "Searching lyrics..."
                            spawn_fetch = (title, artist, album, dur)

                    lyrics_snap = list(self.current_lyrics)
                    flat_snap = list(self._flat_words)
                    l_status_snap = self.lyrics_status

                want_fs = self._is_fullscreen_style(style)
                # Monitor hot-plug / resolution watch: cheap enumeration every couple of seconds.
                geom_dirty = False
                if now_loop - last_mon_poll >= 2.0:
                    last_mon_poll = now_loop
                    try:
                        geom_dirty = self._refresh_monitor_layout()
                    except Exception:
                        geom_dirty = False
                with self._lock:
                    geom_dirty = geom_dirty or self._geom_dirty
                    self._geom_dirty = False
                if want_fs != curr_is_fs or geom_dirty:
                    fs_changed = want_fs != curr_is_fs
                    curr_is_fs = want_fs
                    mon = self._mon
                    if want_fs:
                        nx, ny, nw, nh = mon["x"], mon["y"], mon["w"], mon["h"]
                    else:
                        nx, ny = self._get_center_pos()
                        nw, nh = self.CENTER_W, self.CENTER_H
                    if fs_changed:
                        self._apply_ex_style(self.hwnd, True if want_fs else ct)
                    resized = fs_changed or (nw, nh) != (self.OVERLAY_W, self.OVERLAY_H)
                    self.OVERLAY_W, self.OVERLAY_H = nw, nh
                    if IS_WIN:
                        user32.SetWindowPos(self.hwnd, self._z_anchor(), nx, ny, nw, nh, SWP_NOACTIVATE)
                        self._sync_desktop_z_order(style)
                    elif self.mac_win:
                        self.mac_win.set_geometry(nx, ny, nw, nh)
                        self._sync_desktop_z_order(style)
                    if resized:
                        surf.dispose()
                        surf = LayeredSurface(nw, nh)
                        surf.clear_surface()
                        self._opaque_state = None
                        self._tile_occ = None
                        self._full_canvas = None
                        self._prev_dirty_rect = None
                        last_render_sig = None
                        if want_fs and not fs_changed:
                            with self._lock:
                                if self.current_track_key:
                                    self._init_constellation_sky(mon["w"], mon["h"], self.current_track_key)

                now_z = time.perf_counter()
                if dirty_style or (now_z - last_z_sync >= 0.45):
                    last_z_sync = now_z
                    self._sync_desktop_z_order(style)
                    if IS_WIN and self.hwnd:
                        hide_const = False
                        if want_fs and self._backdrop_mode() != "Cinema Stage":
                            ig = {self.hwnd}
                            if self.backdrop_engine:
                                ig.update(getattr(self.backdrop_engine, "_hwnds", []) or [])
                            hide_const = is_foreground_fullscreen(self._mon, ig)
                        if hide_const != win_hidden_fs:
                            win_hidden_fs = hide_const
                            user32.ShowWindow(self.hwnd, SW_HIDE if hide_const else SW_SHOWNOACTIVATE)
                            if not hide_const:
                                self._sync_desktop_z_order(style)
                                last_render_sig = None
                                self._opaque_state = None
                                self._tile_occ = None
                                self._prev_dirty_rect = None
                                self._kara_dib_bg_id = None
                                if style == "Bloom":
                                    self._bloom().reset()
                if win_hidden_fs:
                    time.sleep(0.08)
                    next_frame = time.perf_counter() + target_dt
                    continue

                win_x, win_y = (self._mon["x"], self._mon["y"]) if curr_is_fs else self._get_center_pos()
                if self.backdrop_engine is not None:
                    # Bloom / Karaoke paint an opaque full screen, so the backdrop behind them
                    # can rest (the edge glow stays: it sits above).
                    self.backdrop_engine.covered = bool(
                        curr_is_fs and style in ("Bloom", "Karaoke", "Book") and status != "Idle"
                        and title and title not in _NO_MEDIA_TITLES and overlay_alpha > 250
                        and getattr(self.backdrop_engine, "backdrop_style", "") != "Lyrics Cutout")

                if spawn_fetch:
                    threading.Thread(
                        target=self._fetch_worker,
                        args=(*spawn_fetch, False),
                        daemon=True
                    ).start()

                anim_t = now_loop
                is_playing = (status == "Playing" and bool(title) and title not in _NO_MEDIA_TITLES)
                if parallax_on:
                    cursor_x, cursor_y = get_cursor_pos()
                    pm = self._mon
                    half_w = max(1.0, pm["w"] * 0.5)
                    half_h = max(1.0, pm["h"] * 0.5)
                    target_px = max(-1.0, min(1.0, (cursor_x - (pm["x"] + half_w)) / half_w))
                    target_py = max(-1.0, min(1.0, (cursor_y - (pm["y"] + half_h)) / half_h))
                    beat = min(1.0, max(0.0, self._audio_bloom_ema)) if is_playing else 0.0
                    target_px = max(-1.0, min(1.0, target_px * 0.88 + math.sin(anim_t * 0.48) * beat * 0.12))
                    target_py = max(-1.0, min(1.0, target_py * 0.88 + math.cos(anim_t * 0.41) * beat * 0.12))
                else:
                    target_px = target_py = 0.0
                self._parallax_x += (target_px - self._parallax_x) * min(1.0, frame_dt * 3.6)
                self._parallax_y += (target_py - self._parallax_y) * min(1.0, frame_dt * 3.6)
                if is_playing:
                    pause_since = None
                    fade_target = 255.0
                else:
                    if pause_since is None:
                        pause_since = now_loop
                    fade_target = 0.0 if fade_when_paused and now_loop - pause_since >= fade_delay_sec else 255.0
                fade_target *= getattr(self, "overlay_opacity", 1.0)
                overlay_alpha += (fade_target - overlay_alpha) * min(1.0, frame_dt * 3.4)
                overlay_alpha = max(0.0, min(255.0, overlay_alpha))

                eff_pos = max(0.0, self._smooth_playhead(live_pos, is_playing, frame_dt) + off_sec)
                idx, w_idx, g_idx = self._find_active(lyrics_snap, flat_snap, eff_pos)

                # Auto Chorus Energy Boost: combine lyric word density, chorus/drop section tag, and sustained audio bloom
                self._audio_bloom_ema += (self._audio_bloom - self._audio_bloom_ema) * min(1.0, frame_dt * 1.8)
                if is_playing and chorus_on:
                    win_cnt = sum(1 for fw in flat_snap if (eff_pos - 2.2) <= fw["start"] <= (eff_pos + 2.2))
                    wps = win_cnt / 4.4
                    density_e = max(0.0, min(1.0, (wps - 1.9) / 2.2))
                    chorus_tag_e = 0.35 if (0 <= idx < len(lyrics_snap) and lyrics_snap[idx].get("is_chorus")) else 0.0
                    bloom_e = min(1.0, self._audio_bloom_ema * 1.75) * 0.45
                    target_e = min(1.0, density_e * 0.52 + chorus_tag_e + bloom_e)
                else:
                    target_e = 0.0
                e_rate = 2.4 if target_e > self.energy_boost else 0.95
                self.energy_boost += (target_e - self.energy_boost) * min(1.0, frame_dt * e_rate)
                if self.on_energy_update:
                    self.on_energy_update(self.energy_boost)

                in_interlude = self._in_instrumental_gap(lyrics_snap, idx, eff_pos)
                album_art = info.get("thumbnail_img") if self.media_mon else None
                scene_key = self._scene_key(status, title, artist, lyrics_snap, idx, in_interlude, l_status_snap, album_art)
                if scene_key != last_scene_key:
                    # Book's page runs straight through gaps (it has its own page changes),
                    # so a gap starting or ending is not a scene change there.
                    book_cont = (style == "Book" and last_scene_key is not None
                                 and scene_key[0] in ("lyrics", "gap") and last_scene_key[0] in ("lyrics", "gap")
                                 and scene_key[1:] == last_scene_key[1:])
                    if last_scene_key is not None and last_presented is not None and not book_cont:
                        xfade_from = self._snapshot_presented(last_presented)
                        xfade_t0 = now_loop
                    last_scene_key = scene_key
                xfade_u = 1.0
                if xfade_from is not None:
                    xfade_u = (now_loop - xfade_t0) / self.SCENE_XFADE_SEC
                    if xfade_u >= 1.0 or xfade_from.size != (self.OVERLAY_W, self.OVERLAY_H):
                        xfade_from = None
                        xfade_u = 1.0

                anim_tick = int(round(anim_t * 60.0)) if is_playing else (int(anim_t * 4) if not ct else 0)
                sig = (
                    style, idx, w_idx, g_idx, anim_tick, status, title,
                    accent, sec, text_col, ct, dirty_style, len(lyrics_snap), l_status_snap,
                    round(self.energy_boost, 2), self.duet_split, int(round(overlay_alpha)),
                    round(self._parallax_x, 2) if parallax_on else 0.0,
                    round(self._parallax_y, 2) if parallax_on else 0.0,
                    round(xfade_u, 3) if xfade_from is not None else 1.0,
                    live_settings_sig,
                )

                if sig != last_render_sig:
                    last_render_sig = sig
                    pres_target = self.hwnd if IS_WIN else self.mac_win
                    slot_line = int(lyrics_snap[idx].get("vocal_slot", 0)) if (0 <= idx < len(lyrics_snap)) else 0
                    eff_acc = sec if (self.duet_split and slot_line == 1) else accent
                    eff_sec = accent if (self.duet_split and slot_line == 1) else sec
                    self._update_shimmer_palette(eff_acc, eff_sec, info.get("thumbnail_img") if self.media_mon else None)
                    if (xfade_from is None and curr_is_fs and style == "Constellation" and lyrics_snap and idx >= 0 and flat_snap
                            and not in_interlude
                            and getattr(self.backdrop_engine, "backdrop_style", "") != "Lyrics Cutout"):
                        sub_img, drect = self._render_constellation_dirty(
                            flat_snap, g_idx, eff_pos, anim_t, eff_acc, eff_sec, text_col
                        )
                        sub_img = self._apply_beat_chromatic(sub_img)
                        sub_img = self._apply_parallax(
                            sub_img,
                            int(round(self._parallax_x * parallax_depth * 14)),
                            int(round(self._parallax_y * parallax_depth * 14)),
                        )
                        # Constellation layers use translucent beams and glow. Uploading only
                        # the current dirty rectangle can leave stale premultiplied pixels in
                        # the layered-window DIB as the lyric region changes shape. The full
                        # frame is already transparent outside the current composition, so
                        # replace the DIB contents atomically for this style.
                        self._upload_frame(surf, sub_img)
                        self._kara_dib_bg_id = None
                        last_presented = (sub_img, 0, 0)
                        surf.present(pres_target, win_x, win_y, master_alpha=int(overlay_alpha))
                    elif (IS_WIN and style == "Bloom" and curr_is_fs and xfade_from is None
                          and status != "Idle" and title and title not in _NO_MEDIA_TITLES
                          and getattr(self.backdrop_engine, "backdrop_style", "") != "Lyrics Cutout"
                          and surf.pixel_buffer() is not None):
                        # Bloom draws straight into the window's pixels; settled frames may skip the push.
                        buf = surf.pixel_buffer()
                        drew = self._bloom().present(
                            buf, self.OVERLAY_W, self.OVERLAY_H, flat_snap if lyrics_snap else [],
                            eff_pos, anim_t, title, artist, album_art, eff_acc, eff_sec, self.font_scale,
                            beat=(self._audio_bloom if is_playing else 0.0), text_color=text_col)
                        self._bloom_view_ref = self._bloom().dib_views(buf, self.OVERLAY_W, self.OVERLAY_H)[0]
                        last_presented = ("bloom", 0, 0)
                        self._prev_dirty_rect = (0, 0, self.OVERLAY_W, self.OVERLAY_H)
                        self._opaque_state = None
                        self._tile_occ = None
                        self._kara_dib_bg_id = None
                        if drew:
                            surf.present(pres_target, win_x, win_y, master_alpha=int(overlay_alpha))
                    elif (IS_WIN and style == "Book" and curr_is_fs and xfade_from is None
                          and status != "Idle" and title and title not in _NO_MEDIA_TITLES
                          and getattr(self.backdrop_engine, "backdrop_style", "") != "Lyrics Cutout"
                          and surf.pixel_buffer() is not None):
                        # Book inks each page once and copies it straight into the window's pixels.
                        buf = surf.pixel_buffer()
                        self._book().present(
                            buf, self.OVERLAY_W, self.OVERLAY_H, flat_snap if lyrics_snap else [],
                            eff_pos, anim_t, title, artist, album_art, eff_acc, eff_sec, self.font_scale,
                            text_color=text_col)
                        self._book_view_ref = self._book().dib_views(buf, self.OVERLAY_W, self.OVERLAY_H)[0]
                        last_presented = ("book", 0, 0)
                        self._prev_dirty_rect = (0, 0, self.OVERLAY_W, self.OVERLAY_H)
                        self._opaque_state = None
                        self._tile_occ = None
                        self._kara_dib_bg_id = None
                        surf.present(pres_target, win_x, win_y, master_alpha=int(overlay_alpha))
                    elif (IS_WIN and style == "Karaoke" and curr_is_fs and xfade_from is None
                          and status != "Idle" and title and title not in _NO_MEDIA_TITLES
                          and lyrics_snap and idx >= 0 and not in_interlude
                          and getattr(self.backdrop_engine, "backdrop_style", "") != "Lyrics Cutout"
                          and surf._pil_view() is not None):
                        w_u_k = 0.0
                        w_list_k = lyrics_snap[idx].get("words", [])
                        if w_list_k and 0 <= w_idx < len(w_list_k):
                            cw_k = w_list_k[w_idx]
                            w_u_k = max(0.0, min(1.0, (eff_pos - cw_k["start"]) / max(0.12, cw_k["end"] - cw_k["start"])))
                        self._present_karaoke_dib(
                            surf, w_list_k, w_idx, w_u_k, anim_t, eff_acc, eff_sec, text_col,
                            album_art=album_art,
                            px_dx=int(round(self._parallax_x * parallax_depth * 14)) if parallax_on else 0,
                            px_dy=int(round(self._parallax_y * parallax_depth * 14)) if parallax_on else 0,
                        )
                        last_presented = ("karaoke_dib", 0, 0)
                        self._prev_dirty_rect = (0, 0, self.OVERLAY_W, self.OVERLAY_H)
                        self._opaque_state = None
                        self._tile_occ = None
                        surf.present(pres_target, win_x, win_y, master_alpha=int(overlay_alpha))
                    elif xfade_from is None and (not curr_is_fs) and ct and style in ("Fisheye", "Fisheye Visual") and lyrics_snap and idx >= 0 and flat_snap and not in_interlude:
                        w_u_f = 0.0
                        w_list = lyrics_snap[idx].get("words", [])
                        if w_list and 0 <= w_idx < len(w_list):
                            cw = w_list[w_idx]
                            w_u_f = max(0.0, min(1.0, (eff_pos - cw["start"]) / max(0.12, cw["end"] - cw["start"])))
                        warped, ox, oy = self._render_fisheye(
                            lyrics_snap, idx, w_idx, w_u_f, eff_pos, anim_t,
                            eff_acc, eff_sec, text_col, show_icons=(style == "Fisheye Visual")
                        )
                        warped = self._apply_beat_chromatic(warped)
                        warped = self._apply_parallax(
                            warped,
                            int(round(self._parallax_x * parallax_depth * 14)),
                            int(round(self._parallax_y * parallax_depth * 14)),
                        )
                        drect = (ox, oy, ox + warped.width, oy + warped.height)
                        surf.upload_rect_rgba(warped, drect, prev_rect=self._prev_dirty_rect)
                        self._opaque_state = None
                        self._tile_occ = None
                        self._kara_dib_bg_id = None
                        last_presented = (warped, ox, oy)
                        self._prev_dirty_rect = drect
                        surf.present(pres_target, win_x, win_y, master_alpha=int(overlay_alpha))
                    else:
                        frame = self._render_frame(
                            lyrics_snap, flat_snap, l_status_snap,
                            style, idx, w_idx, g_idx, eff_pos, anim_t,
                            status, title, artist, eff_acc, eff_sec, text_col, ct,
                            album_art=album_art
                        )
                        if style != "Book":
                            # an RGB split would fringe every line of the printed page
                            frame = self._apply_beat_chromatic(frame)
                        frame = self._apply_parallax(
                            frame,
                            int(round(self._parallax_x * parallax_depth * 14)),
                            int(round(self._parallax_y * parallax_depth * 14)),
                        )
                        if xfade_from is not None:
                            frame = self._crossfade_frames(xfade_from, frame, xfade_u)
                        self._upload_frame(surf, frame)
                        self._kara_dib_bg_id = None
                        last_presented = (frame, 0, 0)
                        surf.present(pres_target, win_x, win_y, master_alpha=int(overlay_alpha))

                now_end = time.perf_counter()
                if is_playing:
                    rem_s = next_frame - now_end
                    if rem_s > 0.001:
                        time.sleep(rem_s)
                        next_frame += target_dt
                    else:
                        next_frame = now_end + target_dt
                else:
                    time.sleep(0.05)
                    next_frame = time.perf_counter() + target_dt
        finally:
            if self.backdrop_engine is not None:
                self.backdrop_engine.covered = False
            audio.dispose()
            surf.dispose()
            if IS_WIN and self.hwnd:
                user32.DestroyWindow(self.hwnd)
                self.hwnd = None
            elif self.mac_win:
                self.mac_win.dispose()
                self.mac_win = None

    def _fetch_worker(self, title, artist, album, dur, force):
        expected = f"{artist} - {title}"
        try:
            with self._lock:
                sm = self.script_mode
            lines, src = self.fetcher.get_lyrics(title, artist, album, dur, force_refresh=force, script_mode=sm)
            flat = self._build_flat_words(lines) if lines else []
            with self._lock:
                if self.current_track_key == expected or force:
                    self.current_lyrics = lines
                    self._flat_words = flat
                    self.active_index = -1
                    if lines:
                        self.lyrics_status = f"Synced • {len(lines)} lines ({src})"
                    else:
                        self.lyrics_status = "No synced lyrics found"
                    self._dirty_style = True
        except Exception:
            self.fetcher._log(f"_fetch_worker exception: {traceback.format_exc()}")
            with self._lock:
                if self.current_track_key == expected or force:
                    self.current_lyrics = []
                    self._flat_words = []
                    self.lyrics_status = "Lyrics lookup error"
                    self._dirty_style = True

    def _find_active(self, lyrics, flat_words, eff_pos):
        if not lyrics:
            return -1, -1, -1
        if eff_pos < lyrics[0]["time"]:
            return 0, -1, -1
        idx = 0
        for i, line in enumerate(lyrics):
            if line["time"] <= eff_pos:
                idx = i
            else:
                break
        words = lyrics[idx].get("words", [])
        w_idx = 0
        for wi, w in enumerate(words):
            if w["start"] <= eff_pos:
                w_idx = wi
            else:
                break
        g_idx = 0
        for gi, fw in enumerate(flat_words):
            if fw["start"] <= eff_pos:
                g_idx = gi
            else:
                break
        return idx, w_idx, g_idx

    def _composite_clamped(self, canvas_img, patch, x: int, y: int):
        if canvas_img is None or patch is None:
            return
        ix, iy = int(round(x)), int(round(y))
        pw, ph = patch.width, patch.height
        cw, ch = canvas_img.width, canvas_img.height
        if ix >= cw or iy >= ch or ix + pw <= 0 or iy + ph <= 0:
            return
        if ix >= 0 and iy >= 0 and ix + pw <= cw and iy + ph <= ch:
            canvas_img.alpha_composite(patch, (ix, iy))
            return
        sx0 = max(0, -ix)
        sy0 = max(0, -iy)
        sx1 = min(pw, cw - ix)
        sy1 = min(ph, ch - iy)
        if sx1 > sx0 and sy1 > sy0:
            canvas_img.alpha_composite(patch, (max(0, ix), max(0, iy)), (sx0, sy0, sx1, sy1))

    def _tint_mask_rgba(self, mask, rgba: tuple):
        r, g, b = int(rgba[0]), int(rgba[1]), int(rgba[2])
        a_target = max(0, min(255, int(rgba[3]) if len(rgba) > 3 else 255))
        if a_target <= 0 or mask is None:
            return None
        key = (id(mask), r, g, b, a_target)
        cached = self._shaped_patch_cache.get(key)
        if cached is not None:
            return cached
        patch = Image.new("RGBA", mask.size, (r, g, b, 255))
        if a_target < 252:
            scaled_a = mask.point(lambda p: (p * a_target) // 255)
            patch.putalpha(scaled_a)
        else:
            patch.putalpha(mask)
        if len(self._shaped_patch_cache) > 500:
            self._shaped_patch_cache.clear()
        self._shaped_patch_cache[key] = patch
        return patch

    def _text_box(self, draw, txt: str, font):
        if needs_complex_shaping(txt):
            sz = int(getattr(font, "size", 24))
            mask = shape_render_mask(txt, sz, font_is_bold(font))
            if mask is not None:
                return 0, 0, mask.width, mask.height, True, mask
        f_use = self._safe_font(font, txt)
        bb = draw.textbbox((0, 0), txt, font=f_use)
        return bb[0], bb[1], bb[2] - bb[0], bb[3] - bb[1], False, f_use

    def _get_condensation_layer(self, w: int, h: int) -> Image.Image:
        """Pre-bakes a deterministic glass-like condensation mist & smoky ember flecks texture."""
        key = (w, h, "v2")
        cached = getattr(self, "_condensation_cache", {}).get(key)
        if cached is not None:
            return cached
        import random
        rng = random.Random(7282)
        mask = Image.new("L", (w, h), 0)
        md = ImageDraw.Draw(mask)
        # Wide horizontal smoky mist patches along the center band
        for _ in range(18):
            mx = rng.randint(60, max(61, w - 60))
            my = int(h * 0.5 + rng.randint(-int(h * 0.18), int(h * 0.18)))
            rx = rng.randint(55, 145)
            ry = rng.randint(14, 38)
            md.ellipse([mx - rx, my - ry, mx + rx, my + ry], fill=rng.randint(16, 34))
        mask = mask.filter(ImageFilter.GaussianBlur(radius=20))
        # Organic ember / condensation wisps & flecks concentrated near the glow band
        md = ImageDraw.Draw(mask)
        for _ in range(135):
            dx = rng.randint(40, max(41, w - 40))
            dy = int(h * 0.5 + rng.gauss(0, h * 0.15))
            dy = max(18, min(h - 18, dy))
            dr = rng.choice((1, 1, 2, 2, 3, 4))
            if dr >= 3:
                md.line([(dx, dy), (dx + rng.randint(-5, 5), dy - rng.randint(3, 9))], fill=rng.randint(70, 145), width=2)
            else:
                md.ellipse([dx - dr, dy - dr, dx + dr, dy + dr], fill=rng.randint(55, 130))
        if not hasattr(self, "_condensation_cache"):
            self._condensation_cache = {}
        self._condensation_cache[key] = mask
        return mask

    def _render_neon_noir_scene(self, img, d, words, w_idx, w_u, anim_t, accent, text_col):
        """Pitch-black (#000000) stage with wide horizontal smoky neon band, ember flecks, and bold uppercase type."""
        W, H = self.OVERLAY_W, self.OVERLAY_H
        s = self.font_scale
        beat_k = min(1.0, max(0.0, self._audio_bloom * 1.15 + self._audio_peak * 0.35 + 0.14 * (0.5 + 0.5 * math.sin(anim_t * 3.2))))

        sx0, sy0, sx1, sy1 = 18, 12, W - 18, H - 12
        stage_mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(stage_mask).rounded_rectangle([sx0, sy0, sx1, sy1], radius=28, fill=255)

        stage_bg = Image.new("RGBA", (W, H), (0, 0, 0, 252))
        # Wide horizontal smoky neon glow band (matching reference)
        amb_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ad = ImageDraw.Draw(amb_layer)
        gx_r = int(W * (0.46 + 0.04 * beat_k))
        gy_r = int(H * (0.14 + 0.04 * beat_k))
        ad.ellipse([W // 2 - gx_r, H // 2 - gy_r, W // 2 + gx_r, H // 2 + gy_r], fill=(*accent, int(95 + 75 * beat_k)))
        amb_layer = amb_layer.filter(ImageFilter.GaussianBlur(radius=38))
        stage_bg = Image.alpha_composite(stage_bg, amb_layer)

        # Condensation mist & organic ember flecks pulsing with beat
        cond_mask = self._get_condensation_layer(W, H)
        cond_tint = _lerp_color(accent, (255, 210, 200), 0.25)
        cond_a = int(75 + 95 * beat_k)
        cond_rgb = Image.new("RGBA", (W, H), (*cond_tint, 0))
        cond_rgb.putalpha(cond_mask.point(lambda p: (p * cond_a) // 255))
        stage_bg = Image.alpha_composite(stage_bg, cond_rgb)

        img.paste(stage_bg, (0, 0), stage_mask)

        if not words:
            return img

        # Wide bold uppercase kinetic phrase centered in the neon band (with punchy scale/fade on active word)
        cur_wi = max(0, min(len(words) - 1, w_idx))
        # Show up to 5 words around active word so wide uppercase typography stays bold & legible
        win_start = max(0, cur_wi - 2)
        win_end = min(len(words), win_start + 5)
        if win_end - win_start < 5 and win_start > 0:
            win_start = max(0, win_end - 5)
        vis_words = words[win_start:win_end]

        glow_wide = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        glow_tight = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gw_d = ImageDraw.Draw(glow_wide)
        gt_d = ImageDraw.Draw(glow_tight)
        txt_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        td = ImageDraw.Draw(txt_layer)

        pop_u = _ease_out_back(min(1.0, max(0.0, w_u * 2.4)))
        fade_u = _ease_out_cubic(min(1.0, max(0.0, w_u * 3.0)))

        disp_items = []
        for idx_i, wobj in enumerate(vis_words):
            raw_w = (wobj.get("word") or "").strip()
            disp_items.append((win_start + idx_i, raw_w.upper() if raw_w.isascii() else raw_w))

        base_pt = max(26, int(52 * min(1.35, s)))
        f_base = self._get_font("bold", base_pt)
        gap_px = max(14, int(22 * min(1.3, s)))
        total_w = sum(self._measure_text(td, dw, f_base)[0] for _, dw in disp_items) + gap_px * max(0, len(disp_items) - 1)
        max_line_w = W - 96
        if total_w > max_line_w and total_w > 0:
            base_pt = max(20, int(base_pt * max_line_w / total_w))
            f_base = self._get_font("bold", base_pt)
            gap_px = max(10, int(gap_px * max_line_w / total_w))
            total_w = sum(self._measure_text(td, dw, f_base)[0] for _, dw in disp_items) + gap_px * max(0, len(disp_items) - 1)

        act_tint = _lerp_color(accent, (255, 225, 220), 0.36)
        done_tint = _lerp_color(accent, (255, 195, 190), 0.22)
        todo_tint = _lerp_color(accent, (180, 140, 140), 0.15)

        cur_x = (W - total_w) // 2
        cy = H // 2
        for wi, dw in disp_items:
            ww, _ = self._measure_text(td, dw, f_base)
            wx = cur_x + ww // 2
            is_act = (wi == cur_wi)
            is_done = (wi < cur_wi)
            if is_act:
                pt_a = max(22, int(base_pt * (0.94 + 0.11 * pop_u + 0.04 * beat_k)))
                f_act = self._get_font("bold", pt_a)
                a_core = int(170 + 75 * fade_u)
                a_gw = int((175 + 75 * beat_k) * fade_u)
                a_gt = int((195 + 50 * beat_k) * fade_u)
                for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (0, 0)):
                    gw_d.text((wx + dx, cy + dy), dw, font=f_act, fill=(*accent, a_gw), anchor="mm")
                gt_d.text((wx, cy), dw, font=f_act, fill=(*act_tint, a_gt), anchor="mm")
                self._stamp_shimmer(txt_layer, wx, cy, dw, f_act, a_core, anim_t, tone=0.22, anchor="mm")
            elif is_done:
                gw_d.text((wx, cy), dw, font=f_base, fill=(*accent, int(115 + 45 * beat_k)), anchor="mm")
                td.text((wx, cy), dw, font=f_base, fill=(*done_tint, 178), anchor="mm")
            else:
                gw_d.text((wx, cy), dw, font=f_base, fill=(*accent, 55), anchor="mm")
                td.text((wx, cy), dw, font=f_base, fill=(*todo_tint, 105), anchor="mm")
            cur_x += ww + gap_px

        blur_w = glow_wide.filter(ImageFilter.GaussianBlur(radius=16 + int(8 * beat_k)))
        blur_t = glow_tight.filter(ImageFilter.GaussianBlur(radius=5))
        out = Image.alpha_composite(img, blur_w)
        out = Image.alpha_composite(out, blur_t)
        return Image.alpha_composite(out, txt_layer)

    def _measure_text(self, draw, txt, font):
        _ox, _oy, tw, th, _sh, _f = self._text_box(draw, txt, font)
        return tw, th

    def _stamp_text(self, canvas_img, draw, x, y, text, font, fill_rgba, shadow_alpha: int = 0, lit_ratio=None, lit_rgba=None):
        if not text:
            return
        if needs_complex_shaping(text):
            sz = int(getattr(font, "size", 24))
            mask = shape_render_mask(text, sz, font_is_bold(font))
            if mask is not None and canvas_img is not None:
                if shadow_alpha > 0:
                    sh_patch = self._tint_mask_rgba(mask, (0, 0, 0, shadow_alpha))
                    self._composite_clamped(canvas_img, sh_patch, int(x) + 1, int(y) + 2)
                fg_patch = self._tint_mask_rgba(mask, fill_rgba)
                self._composite_clamped(canvas_img, fg_patch, int(x), int(y))
                if lit_ratio is not None and lit_rgba is not None:
                    lr = max(0.0, min(1.0, float(lit_ratio)))
                    lw = max(1, min(mask.width, int(round(mask.width * lr))))
                    lit_patch = self._tint_mask_rgba(mask, lit_rgba)
                    if lit_patch is not None:
                        self._composite_clamped(canvas_img, lit_patch.crop((0, 0, lw, mask.height)), int(x), int(y))
                return
        f_use = self._safe_font(font, text)
        if shadow_alpha > 0:
            draw.text((x + 1, y + 2), text, font=f_use, fill=(0, 0, 0, shadow_alpha))
        draw.text((x, y), text, font=f_use, fill=fill_rgba)
        if lit_ratio is not None and lit_rgba is not None:
            lit_n = max(1, min(len(text), int(math.ceil(len(text) * max(0.0, min(1.0, lit_ratio))))))
            draw.text((x, y), text[:lit_n], font=f_use, fill=lit_rgba)

    # ---- Active-word shimmer: album-colour gradient with a sweeping sheen ----

    @staticmethod
    def _shimmer_vivid(rgb):
        """Keeps a sampled colour bright and saturated enough to read as lit text on a dark stage."""
        import colorsys
        h, sat, val = colorsys.rgb_to_hsv(rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0)
        sat = min(0.86, sat * 1.15) if sat > 0.08 else sat
        val = max(0.86, val)
        r, g, b = colorsys.hsv_to_rgb(h, sat, val)
        return (int(r * 255), int(g * 255), int(b * 255))

    def _album_accent_colors(self, album_art):
        """Up to three dominant, colourful accents sampled from the album art (cached per image)."""
        if not isinstance(album_art, Image.Image):
            return None
        cache = getattr(self, "_shimmer_art_cache", None)
        if cache is not None and cache[0] == id(album_art):
            return cache[1]
        picks = None
        try:
            import colorsys
            thumb = album_art.convert("RGB").resize((48, 48), Image.Resampling.BILINEAR)
            quant = thumb.quantize(colors=8, method=Image.Quantize.MEDIANCUT)
            pal = quant.getpalette() or []
            scored = []
            for count, pi in quant.getcolors() or []:
                rgb = tuple(pal[pi * 3: pi * 3 + 3])
                if len(rgb) < 3:
                    continue
                _h, sat, val = colorsys.rgb_to_hsv(rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0)
                # Population matters, but a vivid accent beats a large grey or near-black field.
                scored.append((count * (0.12 + sat) * (0.25 + val), rgb))
            scored.sort(reverse=True)
            picks = []
            for _score, rgb in scored:
                if all(sum((a - b) ** 2 for a, b in zip(rgb, p)) > 48 ** 2 for p in picks):
                    picks.append(rgb)
                if len(picks) == 3:
                    break
        except Exception:
            picks = None
        self._shimmer_art_cache = (id(album_art), picks or None)
        return picks or None

    def _update_shimmer_palette(self, accent, sec, album_art=None):
        """Eases the shimmer palette toward the album's accents (or accent/secondary without art)."""
        art = self._album_accent_colors(album_art) if self.auto_sync_colors else None
        if art:
            # Lead with the sampled colour nearest the line's accent so duet switches still read.
            lead = min(art, key=lambda c: sum((a - b) ** 2 for a, b in zip(c, accent)))
            rest = [c for c in art if c is not lead]
            target = [lead] + rest
        else:
            target = [accent, sec]
        if len(target) < 3:
            target = target + [_lerp_color(target[0], target[-1], 0.5)]
            target[2] = _lerp_color(target[2], (255, 255, 255), 0.35)
        target = [self._shimmer_vivid(c) for c in target[:3]]
        cur = getattr(self, "_shimmer_palette", None)
        if not cur:
            self._shimmer_palette = target
        else:
            self._shimmer_palette = [_lerp_color(c, t, 0.12) for c, t in zip(cur, target)]

    def _shimmer_strip(self, width: int, anim_t: float, tone: float = 0.0, swap: bool = False):
        """One RGB row: a looping album-colour gradient with a soft white sheen sweeping left to right."""
        pal = getattr(self, "_shimmer_palette", None) or [(236, 72, 153), (139, 92, 246), (255, 180, 220)]
        if tone > 0.0:
            pal = [_lerp_color(c, (255, 255, 255), tone) for c in pal]
        elif tone < 0.0:
            pal = [_lerp_color(c, (0, 0, 0), -tone) for c in pal]
        if swap:
            pal = [(c[2], c[1], c[0]) for c in pal]
        n = len(pal)
        w = max(1, int(width))
        period = max(90.0, w * 1.15)
        drift = anim_t * 0.20
        sweep = 1.55
        band_w = max(10.0, w * 0.20)
        bx = ((anim_t % sweep) / sweep) * (w + band_w * 4.0) - band_w * 2.0
        sheen = (255, 255, 255) if tone >= 0.0 else _lerp_color(pal[0], (255, 255, 255), 0.55)
        inv_bw = 1.0 / band_w
        try:
            import numpy as np
            x = np.arange(w, dtype=np.float32)
            p = ((x / period + drift) % 1.0) * n
            i0 = p.astype(np.int32)
            f = p - i0
            f = f * f * (3.0 - 2.0 * f)
            pal_arr = np.asarray(pal, dtype=np.float32)
            c0 = pal_arr[i0 % n]
            c1 = pal_arr[(i0 + 1) % n]
            v = c0 + (c1 - c0) * f[:, None]
            dx = (x - bx) * inv_bw
            k = np.where((dx > -3.5) & (dx < 3.5), np.exp(-np.minimum(16.0, dx * dx)) * 0.78, 0.0)
            sh_arr = np.asarray(sheen, dtype=np.float32)
            row = np.clip(v + (sh_arr[None, :] - v) * k[:, None], 0, 255).astype(np.uint8)
            return Image.frombytes("RGB", (w, 1), row.tobytes())
        except Exception:
            row = bytearray(w * 3)
            for x in range(w):
                p = ((x / period + drift) % 1.0) * n
                i0 = int(p)
                f = p - i0
                f = f * f * (3.0 - 2.0 * f)
                c0, c1 = pal[i0 % n], pal[(i0 + 1) % n]
                dx = (x - bx) * inv_bw
                k = math.exp(-dx * dx) * 0.78 if -3.5 < dx < 3.5 else 0.0
                o = x * 3
                for ch in range(3):
                    v = c0[ch] + (c1[ch] - c0[ch]) * f
                    row[o + ch] = int(v + (sheen[ch] - v) * k)
            return Image.frombytes("RGB", (w, 1), bytes(row))

    def _shimmer_mask(self, text, font, anchor=None):
        """Glyph coverage mask plus its offset from the draw origin, matching _stamp_text placement."""
        if needs_complex_shaping(text):
            mask = shape_render_mask(text, int(getattr(font, "size", 24)), font_is_bold(font))
            if mask is not None:
                return mask, 0, 0
        f_use = self._safe_font(font, text)
        key = (text, id(f_use), anchor)
        cache = getattr(self, "_shimmer_mask_cache", None)
        if cache is None:
            cache = self._shimmer_mask_cache = {}
        hit = cache.get(key)
        if hit is not None:
            return hit
        scratch = ImageDraw.Draw(Image.new("L", (2, 2)))
        bb = scratch.textbbox((0, 0), text, font=f_use, anchor=anchor)
        mask = Image.new("L", (max(1, bb[2] - bb[0]), max(1, bb[3] - bb[1])), 0)
        ImageDraw.Draw(mask).text((-bb[0], -bb[1]), text, font=f_use, fill=255, anchor=anchor)
        if len(cache) > 160:
            cache.clear()
        cache[key] = (mask, bb[0], bb[1])
        return cache[key]

    def _shimmer_fill(self, mask, anim_t: float, alpha: int = 255, tone: float = 0.0, swap: bool = False):
        """Colours a glyph mask with the sweeping album gradient."""
        w, h = mask.size
        patch = self._shimmer_strip(w, anim_t, tone, swap=swap).resize((w, h), Image.Resampling.NEAREST).convert("RGBA")
        a = max(0, min(255, int(alpha)))
        if a >= 252:
            patch.putalpha(mask)
        else:
            luts = self.__dict__.setdefault("_shimmer_a_luts", {})
            lut = luts.get(a)
            if lut is None:
                lut = [(p * a) // 255 for p in range(256)]
                luts[a] = lut
            patch.putalpha(mask.point(lut))
        return patch

    def _stamp_shimmer(self, canvas_img, x, y, text, font, alpha: int = 255, anim_t: float = 0.0,
                       shadow_alpha: int = 0, tone: float = 0.0, anchor=None):
        """Drop-in for _stamp_text on the active word: same placement, gradient shimmer fill."""
        if not text or canvas_img is None:
            return
        mask, ox, oy = self._shimmer_mask(text, font, anchor)
        if shadow_alpha > 0:
            self._composite_clamped(canvas_img, self._tint_mask_rgba(mask, (0, 0, 0, shadow_alpha)), int(x + ox) + 1, int(y + oy) + 2)
        self._composite_clamped(canvas_img, self._shimmer_fill(mask, anim_t, alpha, tone), int(x + ox), int(y + oy))

    def _shimmer_overlay(self, patch, anim_t: float, tone: float = 0.0):
        """Recolours an already-rendered white glyph patch with the shimmer (keeps its alpha)."""
        grad = self._shimmer_strip(patch.width, anim_t, tone).resize(patch.size, Image.Resampling.NEAREST).convert("RGBA")
        return ImageChops.multiply(patch, grad)

    def _smooth_playhead(self, raw_pos: float, playing: bool, dt: float) -> float:
        """Absorbs coarse player timeline reports so word progress moves continuously.

        Players hand back their position in steps (often whole seconds), so the raw value is a
        ramp that jumps on every poll. Advance our own playhead with the frame clock and treat
        each report as a gentle correction; a real seek snaps straight through.
        """
        raw = max(0.0, float(raw_pos or 0.0))
        prev = getattr(self, "_pos_smooth", None)
        if prev is None or not playing or abs(raw - (prev + dt)) > 1.5:
            self._pos_smooth = raw
        else:
            pred = prev + dt
            corr = (raw - pred) * min(1.0, dt * 6.0)
            lim = dt * 1.5
            self._pos_smooth = pred + max(-lim, min(lim, corr))
        return self._pos_smooth

    def _in_instrumental_gap(self, lyrics, idx, eff_pos) -> bool:
        if not lyrics:
            return False
        if eff_pos < lyrics[0]["time"] - 2.0:
            return True
        if idx >= 0 and idx < len(lyrics):
            cur = lyrics[idx]
            has_stop = bool(cur.get("has_stop_marker", False))
            out_thresh = 1.4 if has_stop else 4.2
            in_thresh = 1.6 if has_stop else 4.2
            if (eff_pos - cur["end"]) > out_thresh:
                if idx + 1 >= len(lyrics) or (lyrics[idx + 1]["time"] - eff_pos) > in_thresh:
                    return True
        return False

    def _get_tinted_icon(self, ico: str, emoji_font, accent_rgb, is_active: bool, text_rgb=None):
        """Renders and caches monochrome-pearl or pastel album-duotone aesthetic icons."""
        if not ico or not emoji_font:
            return None
        base_col = tuple(int(c) for c in text_rgb[:3]) if text_rgb is not None else (
            tuple(int(c) for c in accent_rgb[:3]) if is_active else (195, 202, 215)
        )
        q_acc = (base_col[0] // 8 * 8, base_col[1] // 8 * 8, base_col[2] // 8 * 8)
        key = (ico, emoji_font.size, q_acc, bool(is_active), text_rgb is not None)
        cached = self._icon_patch_cache.get(key)
        if cached is not None:
            return cached

        pad = int(emoji_font.size * 0.4) + 10
        sz = int(emoji_font.size * 1.4) + pad * 2
        tmp = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        ImageDraw.Draw(tmp).text((pad, pad), ico, font=emoji_font, embedded_color=True)
        bb = tmp.getbbox()
        if not bb:
            return None
        # Verify the glyph is not a .notdef tofu box
        nd_tmp = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        ImageDraw.Draw(nd_tmp).text((pad, pad), "\uffff", font=emoji_font, embedded_color=True)
        if tmp.tobytes() == nd_tmp.tobytes():
            return None
        crop = tmp.crop(bb)
        a = crop.getchannel("A")
        lum = ImageOps.autocontrast(crop.convert("L"), cutoff=2)
        if is_active:
            dark = (int(base_col[0] * 0.44), int(base_col[1] * 0.44), int(base_col[2] * 0.44))
            mid = (min(255, int(base_col[0] * 0.92 + 16)), min(255, int(base_col[1] * 0.92 + 16)), min(255, int(base_col[2] * 0.92 + 16)))
            light = (min(255, int(base_col[0] * 0.52 + 122)), min(255, int(base_col[1] * 0.52 + 122)), min(255, int(base_col[2] * 0.52 + 122)))
            colored = ImageOps.colorize(lum, black=dark, mid=mid, white=light).convert("RGBA")
        else:
            dark = (int(base_col[0] * 0.36), int(base_col[1] * 0.36), int(base_col[2] * 0.36))
            mid = (min(255, int(base_col[0] * 0.78 + 18)), min(255, int(base_col[1] * 0.78 + 18)), min(255, int(base_col[2] * 0.78 + 18)))
            light = (min(255, int(base_col[0] * 0.65 + 84)), min(255, int(base_col[1] * 0.65 + 84)), min(255, int(base_col[2] * 0.65 + 84)))
            colored = ImageOps.colorize(lum, black=dark, mid=mid, white=light).convert("RGBA")
        colored.putalpha(a)

        if len(self._icon_patch_cache) > 240:
            self._icon_patch_cache.clear()
        self._icon_patch_cache[key] = colored
        return colored

    def _stamp_icon(self, canvas_img, x: int, y: int, ico: str, emoji_font, accent_rgb, is_active: bool, alpha_mul: float = 1.0, text_rgb=None):
        patch = self._get_tinted_icon(ico, emoji_font, accent_rgb, is_active, text_rgb=text_rgb)
        if patch is None:
            return
        if alpha_mul < 0.98:
            patch = patch.copy()
            a_k = max(0.0, min(1.0, alpha_mul))
            luts = self.__dict__.setdefault("_shimmer_a_luts", {})
            q_a = int(round(a_k * 255))
            lut = luts.get(q_a)
            if lut is None:
                lut = [(p * q_a) // 255 for p in range(256)]
                luts[q_a] = lut
            patch.putalpha(patch.getchannel("A").point(lut))
        canvas_img.alpha_composite(patch, (max(0, min(canvas_img.width - 1, int(x))), max(0, min(canvas_img.height - 1, int(y)))))

    def _icon_width(self, draw, ico, emoji_font):
        if not ico or not emoji_font:
            return 0
        patch = self._get_tinted_icon(ico, emoji_font, (220, 220, 230), False)
        if patch is not None:
            return patch.width + 6
        clean_ico = ico.replace("\ufe0f", "")
        raw_iw = self._measure_text(draw, clean_ico, emoji_font)[0]
        return min(raw_iw, int(emoji_font.size * 1.18)) + 6

    def _draw_text_shadow(self, draw, x, y, text, font, fill_rgba, shadow_alpha=215, canvas_img=None):
        self._stamp_text(canvas_img, draw, x, y, text, font, fill_rgba, shadow_alpha=shadow_alpha)

    def _draw_centered_with_shadow(self, draw, y, text, font, fill_rgba, shadow_alpha=205, canvas_img=None):
        ox, oy, tw, th, is_sh, _ = self._text_box(draw, text, font)
        x = max(16, (self.OVERLAY_W - tw) // 2) - (0 if is_sh else ox)
        self._stamp_text(canvas_img, draw, x, y - (0 if is_sh else oy), text, font, fill_rgba, shadow_alpha=shadow_alpha)
        return tw, th

    def _draw_word_with_opt_icon(
        self, canvas_img, draw, cx_center, y_center, word_text, font, fill_rgba,
        ico=None, emoji_font=None, accent_rgb=(236, 72, 153), is_active=True,
        shadow_a=210, glow_draw=None, glow_col=None, lit_ratio=None, lit_rgba=None, glow_img=None,
        shimmer_t=None, shimmer_tone=0.0, text_rgb=None
    ):
        ox, oy, tw, th, is_sh, f_use = self._text_box(draw, word_text, font)
        iw = self._icon_width(draw, ico, emoji_font)
        total_w = tw + (iw + 8 if iw else 0)
        x = int(cx_center - total_w * 0.5 - ox)
        y = int(y_center - (oy + th * 0.5))
        if glow_draw is not None and glow_col is not None:
            self._stamp_text(glow_img, glow_draw, x, y, word_text, f_use if not is_sh else font, glow_col)
        if shimmer_t is not None and canvas_img is not None:
            self._stamp_shimmer(canvas_img, x, y, word_text, f_use if not is_sh else font, fill_rgba[3], shimmer_t, shadow_alpha=shadow_a, tone=shimmer_tone)
        else:
            self._stamp_text(canvas_img, draw, x, y, word_text, f_use if not is_sh else font, fill_rgba, shadow_alpha=shadow_a, lit_ratio=lit_ratio, lit_rgba=lit_rgba)
        if iw and emoji_font and canvas_img is not None:
            emo_rgb = text_rgb if text_rgb is not None else fill_rgba[:3]
            patch = self._get_tinted_icon(ico, emoji_font, accent_rgb, is_active, text_rgb=emo_rgb)
            if patch is not None:
                ex = int(cx_center - total_w * 0.5) + tw + 10
                ey = int(y_center - patch.height * 0.5)
                self._stamp_icon(canvas_img, ex, ey, ico, emoji_font, accent_rgb, is_active, alpha_mul=fill_rgba[3] / 255.0, text_rgb=emo_rgb)
        return total_w, th

    def _draw_kinetic_word_cached(self, canvas_img, tx, ty, word, font_orig, f_draw, is_sh, col, shadow_alpha=215):
        """Renders and caches non-shimmered kinetic words with drop shadow to avoid per-frame font rasterization."""
        if is_sh or needs_complex_shaping(word):
            self._stamp_text(canvas_img, ImageDraw.Draw(canvas_img), tx, ty, word, f_draw, col, shadow_alpha=shadow_alpha)
            return
        cache = self.__dict__.setdefault("_kinetic_word_cache", {})
        f_sz = int(getattr(f_draw, "size", 24))
        key = (word, id(f_draw), f_sz, tuple(col), shadow_alpha)
        hit = cache.get(key)
        if hit is None:
            scratch = ImageDraw.Draw(Image.new("L", (2, 2)))
            ox, oy, ww, wh, _s, _f = self._text_box(scratch, word, f_draw)
            pad = 6
            patch = Image.new("RGBA", (max(2, ww + pad * 2), max(2, wh + pad * 2)), (0, 0, 0, 0))
            pd = ImageDraw.Draw(patch)
            px0, py0 = pad - ox, pad - oy
            if shadow_alpha > 0:
                pd.text((px0 + 1, py0 + 2), word, font=f_draw, fill=(0, 0, 0, shadow_alpha))
            pd.text((px0, py0), word, font=f_draw, fill=col)
            if len(cache) > 400:
                cache.clear()
            hit = (patch, ox - pad, oy - pad)
            cache[key] = hit
        patch, dx, dy = hit
        self._composite_clamped(canvas_img, patch, int(tx + dx), int(ty + dy))

    def _draw_word_line_kinetic(
        self, canvas_img, draw, y_center, words, w_idx, w_u, eff_pos, font, emoji_font,
        active_col, done_col, todo_col, accent_rgb=(236, 72, 153), show_icons=True, glow_layer=None,
        wave_amp=0.0, active_lift=0.0, active_pop=False, max_w=None, anim_t=0.0, sec_rgb=None,
        text_col=None
    ):
        """Draws a line with smooth per-word wave motion, spring pop, lift, and text-colored icons."""
        max_line_w = (max_w or (self.OVERLAY_W - 80))
        e_boost = self.energy_boost if self.chorus_boost else 0.0
        duet_on = bool(self.duet_split and sec_rgb is not None and sec_rgb != accent_rgb)
        wave_eff = wave_amp * (1.0 + 0.55 * e_boost) if wave_amp > 0.0 else 0.0
        lift_eff = active_lift * (1.0 + 0.35 * e_boost) if active_lift > 0.0 else 0.0
        emo_rgb = text_col if text_col is not None else active_col[:3]

        def _layout(f_txt, f_emo):
            sp = self._measure_text(draw, " ", f_txt)[0]
            toks = []
            tot = 0
            for i, wobj in enumerate(words):
                f_use = f_txt
                fe_use = f_emo
                if active_pop and i == w_idx and w_idx >= 0:
                    pop_k = 0.14 + 0.05 * e_boost
                    f_use = self._get_font("bold", int(f_txt.size * (1.0 + pop_k))) or f_txt
                    fe_use = self._get_font("emoji", int(f_emo.size * (1.0 + pop_k))) if f_emo else None
                w = wobj["word"]
                ox, oy, ww, wh, is_sh, f_real = self._text_box(draw, w, f_use)
                ico = (_word_icon(wobj["word"]) or wobj.get("icon")) if show_icons else None
                iw = self._icon_width(draw, ico, fe_use)
                toks.append((i, w, ox, oy, ww, wh, is_sh, f_use, f_real, fe_use, ico, iw))
                tot += ww + iw + (sp if i < len(words) - 1 else 0)
            return sp, toks, tot

        lcache = self.__dict__.setdefault("_kinetic_layout_cache", {})
        w_sig = tuple((wobj["word"], wobj.get("icon") or "") for wobj in words)
        pop_q = int(round((0.14 + 0.05 * e_boost) * 20)) if (active_pop and w_idx >= 0) else -1
        lkey = (w_sig, font.size, emoji_font.size if emoji_font else 0, int(max_line_w), bool(show_icons), w_idx if active_pop else -1, pop_q, self.OVERLAY_W)
        cached_lay = lcache.get(lkey)
        if cached_lay is not None:
            space_w, tokens, total_w = cached_lay
        else:
            f_cur, fe_cur = font, emoji_font
            space_w, tokens, total_w = _layout(f_cur, fe_cur)
            for _sh_pass in range(4):
                if total_w <= max_line_w or f_cur.size <= 16:
                    break
                ratio = max(0.55, min(0.84, (max_line_w - 16) / max(1, total_w)))
                f_c = self._get_font("bold", max(14, int(f_cur.size * ratio))) or f_cur
                fe_c = self._get_font("emoji", max(12, int(fe_cur.size * ratio))) if fe_cur else None
                if f_c.size >= f_cur.size:
                    break
                f_cur, fe_cur = f_c, fe_c
                space_w, tokens, total_w = _layout(f_cur, fe_cur)
            if len(lcache) > 256:
                lcache.clear()
            lcache[lkey] = (space_w, tokens, total_w)

        cx = max(24, int((self.OVERLAY_W - total_w) * 0.5))
        gd = ImageDraw.Draw(glow_layer) if glow_layer is not None else None
        for i, w, ox, oy, ww, wh, is_sh, f_orig, f_real, fe_use, ico, iw in tokens:
            is_act = (i == w_idx and w_idx >= 0)
            is_resp = duet_on and (w.startswith("(") or w.endswith(")") or w.startswith("[") or w.endswith("]"))
            w_acc = sec_rgb if is_resp else accent_rgb
            if w_idx < 0:
                col = todo_col
            elif i < w_idx:
                col = (*_lerp_color((255, 255, 255), sec_rgb, 0.52), done_col[3]) if is_resp else done_col
            elif is_act:
                col = (*_lerp_color(active_col[:3], sec_rgb, 0.35), active_col[3]) if is_resp else active_col
            else:
                col = todo_col

            wy = y_center
            if wave_eff > 0.0:
                wy += math.sin(eff_pos * (4.5 + 1.2 * e_boost) + i * 0.85) * wave_eff
            if lift_eff and is_act:
                lift_u = math.sin(max(0.0, min(1.0, w_u)) * math.pi)
                wy -= lift_eff * (0.45 + 0.55 * lift_u)

            tx = cx - ox
            ty = int(wy - (oy + wh * 0.5))
            f_draw = f_orig if is_sh else f_real

            if is_act and gd is not None:
                self._stamp_text(glow_layer, gd, tx, ty, w, f_draw, (*w_acc[:3], 235))

            if is_act and canvas_img is not None:
                self._stamp_shimmer(canvas_img, tx, ty, w, f_draw, col[3], anim_t, shadow_alpha=215)
            elif canvas_img is not None:
                self._draw_kinetic_word_cached(canvas_img, tx, ty, w, f_orig, f_draw, is_sh, col, shadow_alpha=215)
            cx += ww
            if iw and fe_use and canvas_img is not None:
                ico_dy = int(-2 * math.sin(anim_t * 2.8)) if is_act else 0
                is_lit = (w_idx >= 0 and i <= w_idx)
                patch = self._get_tinted_icon(ico, fe_use, w_acc, is_active=is_lit, text_rgb=emo_rgb)
                if patch is not None:
                    ey = int(wy - patch.height * 0.5) + ico_dy
                    self._stamp_icon(canvas_img, cx + 6, ey, ico, fe_use, w_acc, is_active=is_lit, alpha_mul=col[3] / 255.0, text_rgb=emo_rgb)
                    if is_act and gd is not None:
                        gd.ellipse([cx + 4, ey, cx + 6 + patch.width, ey + patch.height], fill=(*w_acc, 110))
                cx += iw
            cx += space_w

    def _draw_star(self, draw, cx, cy, r, fill, angle_rad=0.0):
        pts = []
        for k in range(8):
            rad = (r * 2.2) if (k % 2 == 0) else (r * 0.52)
            a = angle_rad + k * (math.pi / 4.0)
            pts.append((cx + math.cos(a) * rad, cy + math.sin(a) * rad))
        draw.polygon(pts, fill=fill)

    # ---- Scene crossfade (no-lyrics <-> lyrics <-> interlude <-> idle) ----
    SCENE_XFADE_SEC = 0.55

    @staticmethod
    def _lyrics_fetch_phase(l_status: str) -> str:
        """Collapses the free-form lyrics status into the phases the fallback card draws."""
        s = (l_status or "").lower()
        if s.startswith("searching") or s.startswith("refreshing"):
            return "loading"
        if s.startswith("synced"):
            return "synced"
        if s.startswith("idle"):
            return "idle"
        return "missing"

    def _scene_key(self, status, title, artist, lyrics, idx, in_interlude, l_status, album_art):
        if status == "Idle" or not title or title in _NO_MEDIA_TITLES:
            return ("idle",)
        if not lyrics:
            return ("nolyrics", title, artist, self._lyrics_fetch_phase(l_status), album_art is not None)
        if idx < 0 or in_interlude:
            return ("gap", title, artist)
        return ("lyrics", title, artist)

    def _snapshot_presented(self, parts):
        """Rebuilds the last presented frame as a full overlay-sized image (dirty-rect paths included)."""
        src, ox, oy = parts
        W, H = self.OVERLAY_W, self.OVERLAY_H
        if isinstance(src, str) and src == "bloom":
            view = getattr(self, "_bloom_view_ref", None)
            snap = self._bloom().snapshot_from_view(view) if view is not None else None
            return snap if (snap is not None and snap.size == (W, H)) else None
        if isinstance(src, str) and src == "book":
            view = getattr(self, "_book_view_ref", None)
            snap = self._book().snapshot_from_view(view) if view is not None else None
            return snap if (snap is not None and snap.size == (W, H)) else None
        if isinstance(src, str) and src == "karaoke_dib":
            view = getattr(self, "_kara_view_ref", None)
            if view is not None and view.size == (W, H):
                try:
                    b, g, r, a = view.split()
                    return Image.merge("RGBA", (r, g, b, a))
                except Exception:
                    return None
            return None
        if src is None:
            return None
        if src.size == (W, H) and ox == 0 and oy == 0:
            return src.copy()
        canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        canvas.paste(src, (int(ox), int(oy)))
        return canvas

    @staticmethod
    def _crossfade_frames(old, new, u):
        """Premultiplied crossfade so transparent regions never darken or dip in coverage."""
        if old is None or old.size != new.size:
            return new
        u = max(0.0, min(1.0, u))
        k = u * u * (3.0 - 2.0 * u)
        if k >= 0.999:
            return new
        mixed = Image.blend(old.convert("RGBa"), new.convert("RGBa"), k)
        return mixed.convert("RGBA")

    # ---- No-lyrics track card (album art + title/artist + ambient glow) ----
    def _fallback_art_patch(self, album_art, size: int, accent, sec):
        q_acc = tuple(c // 16 * 16 for c in accent)
        q_sec = tuple(c // 16 * 16 for c in sec)
        has_art = isinstance(album_art, Image.Image)
        key = ("fb_art", id(album_art) if has_art else None, size, None if has_art else (q_acc, q_sec))
        cache = self.__dict__.setdefault("_fallback_cache", {})
        hit = cache.get(key)
        if hit is not None:
            return hit
        if has_art:
            tile = ImageOps.fit(album_art.convert("RGB"), (size, size), method=Image.Resampling.LANCZOS).convert("RGBA")
        else:
            tile = Image.new("RGBA", (size, size), (0, 0, 0, 255))
            td = ImageDraw.Draw(tile)
            top = _lerp_color(q_acc, (18, 20, 30), 0.35)
            bot = _lerp_color(q_sec, (10, 12, 20), 0.55)
            for yi in range(size):
                td.line([(0, yi), (size, yi)], fill=(*_lerp_color(top, bot, yi / max(1, size - 1)), 255))
            # Minimal vinyl motif so a missing cover still reads as "music"
            c = size / 2.0
            for rr, a in ((0.36, 70), (0.27, 50), (0.18, 40)):
                r = size * rr
                td.ellipse([c - r, c - r, c + r, c + r], outline=(255, 255, 255, a), width=max(1, size // 90))
            r = size * 0.07
            td.ellipse([c - r, c - r, c + r, c + r], fill=(245, 246, 252, 210))
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=max(4, int(size * 0.12)), fill=255)
        tile.putalpha(mask)
        if len(cache) > 12:
            cache.clear()
        cache[key] = tile
        return tile

    def _fallback_glow_patch(self, size: int, accent):
        q_acc = tuple(c // 16 * 16 for c in accent)
        key = ("fb_glow", size, q_acc)
        cache = self.__dict__.setdefault("_fallback_cache", {})
        hit = cache.get(key)
        if hit is not None:
            return hit
        pad = int(size * 0.45)
        full = size + pad * 2
        g = Image.new("RGBA", (full, full), (0, 0, 0, 0))
        gd = ImageDraw.Draw(g)
        inset = int(size * 0.04)
        gd.rounded_rectangle([pad + inset, pad + inset, pad + size - inset, pad + size - inset],
                             radius=int(size * 0.2), fill=(*q_acc, 200))
        # Dark contact shadow slightly below the cover
        sh = Image.new("RGBA", (full, full), (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle([pad + inset, pad + int(size * 0.08), pad + size - inset, pad + size + int(size * 0.06)],
                                             radius=int(size * 0.14), fill=(0, 0, 0, 150))
        g = g.filter(ImageFilter.GaussianBlur(radius=max(4, int(size * 0.16))))
        sh = sh.filter(ImageFilter.GaussianBlur(radius=max(3, int(size * 0.07))))
        g.alpha_composite(sh)
        if len(cache) > 12:
            cache.clear()
        cache[key] = g
        return g

    def _fit_text_font(self, draw, text, kind: str, size_px: int, max_w: int, min_px: int):
        size_px = max(min_px, size_px)
        font = self._safe_font(self._get_font(kind, size_px), text)
        while self._measure_text(draw, text, font)[0] > max_w and size_px > min_px:
            size_px = max(min_px, int(size_px * 0.9))
            font = self._safe_font(self._get_font(kind, size_px), text)
        if self._measure_text(draw, text, font)[0] > max_w:
            cut = text
            while len(cut) > 1 and self._measure_text(draw, cut + "…", font)[0] > max_w:
                cut = cut[:-1]
            text = cut.rstrip() + "…"
        return text, font

    def _render_fallback_track_card(self, img, d, title, artist, l_status, anim_t, accent, sec, text_col, album_art=None):
        """No synced lyrics (missing or still loading): album cover, title and artist with an
        audio-reactive ambient glow. Layout depends only on the track, so the card stays
        rock-steady frame to frame and only the glow / status indicator animate."""
        W, H = self.OVERLAY_W, self.OVERLAY_H
        s = self.font_scale
        bloom = self._audio_bloom
        peak = self._audio_peak
        phase = self._lyrics_fetch_phase(l_status)

        art = int(58 * s)
        title_px = int(19 * s)
        artist_px = int(12.5 * s)
        status_h = int(12 * s)
        gap1, gap2, gap3 = int(11 * s), int(4 * s), int(9 * s)
        total = art + gap1 + int(title_px * 1.25) + gap2 + int(artist_px * 1.25) + gap3 + status_h
        k = min(1.0, (H * 0.86) / max(1, total))
        if k < 1.0:
            art, title_px, artist_px, status_h = int(art * k), int(title_px * k), int(artist_px * k), int(status_h * k)
            gap1, gap2, gap3 = int(gap1 * k), int(gap2 * k), int(gap3 * k)
            total = int(total * k)
        art = max(32, art)

        cx = W // 2
        float_y = int(round(1.6 * s * math.sin(anim_t * 0.9)))
        y0 = (H - total) // 2 + float_y

        # Ambient glow behind the cover, breathing gently and swelling with the music
        glow = self._fallback_glow_patch(art, accent)
        g_mul = max(0.0, min(1.0, 0.50 + 0.12 * math.sin(anim_t * 1.7) + 0.45 * bloom))
        g_mul = round(g_mul * 32) / 32.0
        if g_mul < 0.99:
            glow = glow.copy()
            glow.putalpha(glow.getchannel("A").point(lambda p, m=g_mul: int(p * m)))
        img.alpha_composite(glow, (cx - glow.width // 2, y0 + art // 2 - glow.height // 2))

        cover = self._fallback_art_patch(album_art, art, accent, sec)
        img.alpha_composite(cover, (cx - art // 2, y0))
        d.rounded_rectangle([cx - art // 2, y0, cx + art // 2 - 1, y0 + art - 1], radius=max(4, int(art * 0.12)),
                            outline=(255, 255, 255, 38), width=max(1, int(s * 0.5)))

        max_w = int(W * 0.82)
        y = y0 + art + gap1
        t_txt, t_font = self._fit_text_font(d, title or "", "bold", title_px, max_w, max(12, int(title_px * 0.55)))
        _, th = self._draw_centered_with_shadow(d, y, t_txt, t_font, (*text_col, 250), canvas_img=img)
        y += max(th, int(title_px * 1.1)) + gap2
        if artist:
            a_txt, a_font = self._fit_text_font(d, artist, "reg", artist_px, max_w, max(10, int(artist_px * 0.6)))
            _, ah = self._draw_centered_with_shadow(d, y, a_txt, a_font, (208, 215, 230, 205), shadow_alpha=170, canvas_img=img)
            y += max(ah, int(artist_px * 1.1))
        y += gap3

        f_sub = self._font_cache["small"]
        if phase == "loading":
            # Three soft pulsing dots: lyrics are on their way
            r0 = max(2.0, 3.0 * s)
            sp = 11.0 * s
            yc = y + status_h // 2
            for i in range(3):
                w = 0.5 + 0.5 * math.sin(anim_t * 4.2 - i * 0.9)
                r = r0 * (0.75 + 0.35 * w)
                col = _lerp_color((170, 178, 196), accent, 0.25 + 0.5 * w)
                x = cx + (i - 1) * sp
                d.ellipse([x - r, yc - r, x + r, yc + r], fill=(*col, int(120 + 120 * w)))
        else:
            # Small audio-reactive equaliser: the track is playing, just without synced words
            bars = 5
            bw = max(2, int(2.6 * s))
            bg = max(2, int(2.4 * s))
            x_start = cx - (bars * bw + (bars - 1) * bg) // 2
            base = y + status_h
            for i in range(bars):
                lvl = 0.22 + 0.30 * (0.5 + 0.5 * math.sin(anim_t * (2.3 + i * 0.47) + i * 1.3)) + 0.48 * max(bloom, peak * 0.8)
                bh = max(bw, int(status_h * min(1.0, lvl)))
                col = _lerp_color((200, 208, 224), accent, 0.55)
                x = x_start + i * (bw + bg)
                d.rounded_rectangle([x, base - bh, x + bw, base], radius=bw // 2, fill=(*col, 205))
            if phase == "missing":
                self._draw_centered_with_shadow(d, base + int(5 * s), "No synced lyrics for this track", f_sub,
                                                (196, 204, 220, 130), shadow_alpha=140, canvas_img=img)
        return img

    def _render_no_lyrics_visualizer(
        self, img, d, lyrics, idx, eff_pos, anim_t, l_status, title, artist, accent, sec, text_col,
        style="Fisheye Visual", album_art=None
    ):
        """Sleek Apple-Music-style animated loading dots or iOS Lock Screen + typing bubble for Native Design."""
        if style == "Karaoke":
            img.alpha_composite(self._stage_background(img.width, img.height, accent, sec, "Karaoke", album_art))
        elif style == "Lyrics Cutout":
            img.paste((5, 7, 13, 162), (0, 0, img.width, img.height))
        if style == "Native Design":
            nxt_txt = ""
            if lyrics and 0 <= idx < len(lyrics):
                next_i = 0 if eff_pos < lyrics[0]["time"] else (idx + 1 if idx + 1 < len(lyrics) else -1)
                if 0 <= next_i < len(lyrics):
                    nxt_txt = lyrics[next_i]["text"]
            return self._render_native_design_scene(
                img, d, lyrics, max(0, idx), -1, 0.0, eff_pos, anim_t,
                title, artist, lock_screen=True, preview_text=nxt_txt or title
            )
        if not lyrics:
            # Lyrics missing or still loading: show the track itself, not an empty stage
            return self._render_fallback_track_card(img, d, title, artist, l_status, anim_t, accent, sec, text_col, album_art)
        W, H = self.OVERLAY_W, self.OVERLAY_H
        cx, cy = W // 2, H // 2
        s = self.font_scale
        peak = self._audio_peak
        bloom = self._audio_bloom

        # 2x supersampled compact patch for ultra-crisp circular orbs without blurring the whole screen
        ss = 2
        pw, ph = int(240 * s), int(110 * s)
        patch_glow = Image.new("RGBA", (pw * ss, ph * ss), (0, 0, 0, 0))
        patch_core = Image.new("RGBA", (pw * ss, ph * ss), (0, 0, 0, 0))
        pgd = ImageDraw.Draw(patch_glow)
        pcd = ImageDraw.Draw(patch_core)

        pcx, pcy = (pw * ss) // 2, (ph * ss) // 2
        spacing = 32.0 * s * ss
        dot_cnt = 3
        start_dx = -0.5 * (dot_cnt - 1) * spacing

        for k in range(dot_cnt):
            phase = anim_t * 3.3 - k * 1.05
            wave = 0.5 + 0.5 * math.sin(phase)
            bounce_y = -6.0 * s * ss * math.sin(phase) - (3.5 * s * ss * bloom * (0.5 + 0.5 * wave))
            dx = start_dx + k * spacing
            px = pcx + dx
            py = pcy + bounce_y

            rad = (6.2 + 3.2 * (wave ** 1.35) + 2.8 * (bloom ** 0.8)) * s * ss
            lum_k = 0.25 + 0.75 * wave
            col = _lerp_color((165, 174, 194), _lerp_color((248, 250, 255), accent, 0.28 + 0.42 * bloom), lum_k)
            alpha = int(135 + 120 * lum_k)

            # Soft restrained outer glow + crisp dark backdrop halo, razor-sharp dot core on top
            if bloom > 0.08 or wave > 0.45:
                hr = rad * 1.55
                pgd.ellipse([px - hr, py - hr, px + hr, py + hr], fill=(*accent, int(65 * lum_k + 80 * bloom)))
            pcd.ellipse([px - rad, py - rad + 2 * ss, px + rad, py + rad + 2 * ss], fill=(0, 0, 0, int(95 * lum_k)))
            pcd.ellipse([px - rad, py - rad, px + rad, py + rad], fill=(*col, alpha))

        glow_blur = patch_glow.filter(ImageFilter.GaussianBlur(radius=max(2, int(6 * ss)))).resize((pw, ph), Image.Resampling.BILINEAR)
        core_crisp = patch_core.resize((pw, ph), Image.Resampling.LANCZOS)
        dots_patch = Image.alpha_composite(glow_blur, core_crisp)

        y_dots = cy - int(10 * s)
        img.alpha_composite(dots_patch, (cx - pw // 2, y_dots - ph // 2))

        # Minimal clean subtitle neatly beneath the dots
        f_sub = self._font_cache["small"]
        f_next = self._get_font("bold", int(22 * s))
        if lyrics and 0 <= idx < len(lyrics):
            next_i = 0 if eff_pos < lyrics[0]["time"] else (idx + 1 if idx + 1 < len(lyrics) else -1)
            if 0 <= next_i < len(lyrics):
                wait_s = max(0.0, lyrics[next_i]["time"] - eff_pos)
                if wait_s <= 3.8:
                    nxt_txt = lyrics[next_i]["text"][:54]
                    alpha_nxt = max(70, min(225, int(215 * (1.0 - max(0.0, wait_s - 0.4) / 3.4))))
                    self._draw_centered_with_shadow(d, cy + int(34 * s), nxt_txt, f_next, (*text_col, alpha_nxt), canvas_img=img)
                else:
                    self._draw_centered_with_shadow(d, cy + int(32 * s), f"Vocals in {max(1, int(math.ceil(wait_s)))}s", f_sub, (210, 218, 232, 165), canvas_img=img)
        elif l_status == "Searching lyrics...":
            self._draw_centered_with_shadow(d, cy + int(30 * s), "Searching synced lyrics", f_sub, (208, 216, 232, 165), canvas_img=img)
        else:
            caption = f"{title[:42]}" + (f"  •  {artist[:28]}" if artist else "")
            self._draw_centered_with_shadow(d, cy + int(30 * s), caption, f_sub, (212, 220, 234, 155), canvas_img=img)

        return img

    def _get_native_map_tile(self, w: int, h: int, variant: int = 0):
        """Renders and caches an authentic dark-mode Apple Maps vector mini-map tile."""
        key = ("native_map", w, h, variant % 2)
        cached = self._mesh_cache.get(key)
        if cached is not None:
            return cached

        tile = Image.new("RGBA", (w, h), (22, 26, 33, 255))
        td = ImageDraw.Draw(tile)
        if (variant % 2) == 0:
            # Apple Park Cupertino dark map aesthetic
            td.polygon([(0, 0), (w * 0.42, 0), (w * 0.34, h), (0, h)], fill=(25, 44, 34, 255))
            td.polygon([(w * 0.56, h * 0.14), (w, h * 0.08), (w, h), (w * 0.62, h)], fill=(26, 48, 37, 255))
            # Delicate arterial roads
            for pts, wid, col in (
                ([(0, h * 0.24), (w, h * 0.18)], max(1, int(h * 0.032)), (46, 52, 64, 255)),
                ([(0, h * 0.78), (w, h * 0.72)], max(1, int(h * 0.036)), (50, 56, 70, 255)),
                ([(w * 0.18, 0), (w * 0.24, h)], max(1, int(h * 0.028)), (42, 48, 58, 255)),
                ([(w * 0.80, 0), (w * 0.74, h)], max(1, int(h * 0.028)), (42, 48, 58, 255)),
                ([(w * 0.08, h * 0.52), (w * 0.92, h * 0.46)], 1, (38, 44, 54, 255)),
            ):
                td.line(pts, fill=col, width=wid)
            # Refined circular Apple Park glass ring + green courtyard
            cx, cy = w * 0.50, h * 0.49
            rx, ry = max(18, w * 0.092), max(12, h * 0.30)
            td.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=(32, 62, 46, 255), outline=(146, 154, 168, 200), width=max(2, int(h * 0.036)))
            irx, iry = rx * 0.56, ry * 0.56
            td.ellipse([cx - irx, cy - iry, cx + irx, cy + iry], fill=(25, 50, 37, 255), outline=(92, 102, 116, 140), width=1)
        else:
            # Alamo Square / San Francisco crisp dark city street grid + square park block
            td.polygon([(w * 0.36, h * 0.20), (w * 0.64, h * 0.18), (w * 0.65, h * 0.82), (w * 0.35, h * 0.84)], fill=(27, 54, 39, 255))
            for frac in (0.14, 0.36, 0.64, 0.86):
                td.line([(int(w * frac), 0), (int(w * frac) - 10, h)], fill=(45, 51, 63, 255), width=max(1, int(h * 0.030)))
            for frac in (0.20, 0.50, 0.82):
                td.line([(0, int(h * frac)), (w, int(h * frac) + 6)], fill=(50, 56, 68, 255), width=max(1, int(h * 0.032)))

        # Bottom gradient vignette so map blends smoothly into notification footer
        fade = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        fd = ImageDraw.Draw(fade)
        fh = max(12, int(h * 0.32))
        for yi in range(fh):
            alpha_f = int(130 * ((yi / max(1, fh - 1)) ** 1.5))
            fd.line([(0, h - fh + yi), (w, h - fh + yi)], fill=(24, 26, 32, alpha_f))
        tile.alpha_composite(fade)

        if len(self._mesh_cache) > 64:
            self._mesh_cache.clear()
        self._mesh_cache[key] = tile
        return tile

    def _wrap_text_to_width(self, draw, text: str, font, max_w: int):
        words = (text or "").split()
        if not words:
            return [""]
        lines = []
        cur = words[0]
        for w in words[1:]:
            cand = f"{cur} {w}"
            if self._measure_text(draw, cand, font)[0] <= max_w:
                cur = cand
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        return lines

    def _draw_imessage_bubble(self, img, draw, x_right: int, y_top: int, max_w: int, text: str, font, is_active: bool, with_tail: bool, s: float, pop_u: float = 1.0):
        """Draws an authentic iOS blue iMessage bubble with optional bottom-right curved tail."""
        wrapped = self._wrap_text_to_width(draw, text, font, max(80, max_w - 34))
        wrapped = wrapped[:2]
        line_metrics = [self._text_box(draw, ln, font) for ln in wrapped]
        tw_max = max((m[2] for m in line_metrics), default=24)
        th_sum = sum((max(int(font.size * 1.1), m[3]) for m in line_metrics)) + max(0, len(line_metrics) - 1) * 4

        bw = min(max_w, max(int(48 * s), tw_max + int(30 * s)))
        bh = th_sum + int(18 * s)
        bx0 = x_right - bw
        by0 = int(y_top + (1.0 - min(1.0, pop_u)) * 12.0 * s)

        top_col = (24, 150, 255, 252) if is_active else (14, 132, 252, 232)
        bot_col = (0, 118, 255, 254) if is_active else (10, 116, 240, 232)
        rad = min(int(18 * s), bh // 2)
        grad = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        gd = ImageDraw.Draw(grad)
        for yi in range(bh):
            c = _lerp_color(top_col, bot_col, yi / max(1, bh - 1))
            gd.line([(0, yi), (bw, yi)], fill=c)

        mask = Image.new("L", (bw, bh), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw - 1, bh - 1], radius=rad, fill=255)
        img.paste(grad, (bx0, by0), mask)

        # Classic iMessage outgoing tail on bottom-right corner of latest bubble
        if with_tail:
            tail_col = bot_col
            tx1 = x_right - 2
            ty1 = by0 + bh - 1
            tail_pts = [
                (tx1 - int(11 * s), ty1 - int(10 * s)),
                (tx1 - int(1 * s), ty1 - int(3 * s)),
                (tx1 + int(5 * s), ty1 + int(1 * s)),
                (tx1 - int(4 * s), ty1 + int(1 * s)),
                (tx1 - int(13 * s), ty1 - int(2 * s)),
            ]
            draw.polygon(tail_pts, fill=tail_col)

        cy_line = by0 + int(9 * s)
        for ln, (ox, oy, tw, th, is_sh, f_u) in zip(wrapped, line_metrics):
            lh = max(int(font.size * 1.1), th)
            self._stamp_text(
                img, draw,
                bx0 + int(15 * s) - (0 if is_sh else ox),
                cy_line + max(0, (lh - th) // 2) - (0 if is_sh else oy),
                ln, f_u if not is_sh else font, (255, 255, 255, 252 if is_active else 235),
            )
            cy_line += lh + 4
        return bh

    def _draw_imessage_typing_bubble(self, img, draw, x_right: int, y_top: int, anim_t: float, s: float):
        """Draws the signature pulsing blue '...' iMessage typing bubble from the reference video."""
        bw, bh = int(66 * s), int(34 * s)
        bx0 = x_right - bw
        rad = bh // 2
        draw.rounded_rectangle([bx0, y_top, x_right, y_top + bh], radius=rad, fill=(14, 132, 255, 248))
        # Cute two-circle typing tail on bottom-right
        draw.ellipse([x_right - int(10 * s), y_top + bh - int(8 * s), x_right + int(2 * s), y_top + bh + int(4 * s)], fill=(10, 122, 252, 245))
        draw.ellipse([x_right + int(1 * s), y_top + bh + int(1 * s), x_right + int(7 * s), y_top + bh + int(7 * s)], fill=(10, 122, 252, 225))
        dot_r = max(2, int(3.8 * s))
        gap = int(13 * s)
        cx_mid = bx0 + bw // 2
        cy_mid = y_top + bh // 2
        for k in range(3):
            wave = 0.5 + 0.5 * math.sin(anim_t * 6.5 - k * 1.15)
            dx = (k - 1) * gap
            dy = -int(2.2 * s * math.sin(anim_t * 6.5 - k * 1.15))
            a_d = int(145 + 110 * wave)
            draw.ellipse([cx_mid + dx - dot_r, cy_mid + dy - dot_r, cx_mid + dx + dot_r, cy_mid + dy + dot_r], fill=(255, 255, 255, a_d))
        return bh

    def _render_native_design_scene(
        self, img, d, lyrics, idx, w_idx, w_u, eff_pos, anim_t, title, artist,
        lock_screen: bool = False, preview_text: str = ""
    ):
        """Native Design: iOS Apple Maps dark widget + stacked iMessage bubbles + Lock Screen / typing indicator."""
        W, H = self.OVERLAY_W, self.OVERLAY_H
        # Bounded layout scale so Apple Maps card + 3 iMessage bubbles ALWAYS fit comfortably inside H
        s = min(max(0.80, self.font_scale * 0.65 + 0.32), H / 410.0, (W - 60) / 420.0)
        card_w = min(W - 84, int(390 * s))
        bx0 = (W - card_w) // 2
        bx1 = bx0 + card_w

        f_kicker = self._get_font("reg", int(11 * s))
        f_card_t = self._get_font("bold", int(16 * s))
        f_card_sub = self._get_font("reg", int(12 * s))
        f_chat = self._get_font("reg", int(15 * s))
        f_chat_b = self._get_font("bold", int(16 * s))

        # Alternate stylized locations matching the Apple Park / Alamo Square reference clip
        verse_block = (idx // 4) if lyrics else 0
        locs = ("Apple Park, Cupertino", "Alamo Square, San Francisco")
        loc_str = locs[(verse_block + (1 if lock_screen else 0)) % 2]
        map_h = int(72 * s)
        foot_h = int(60 * s)
        map_card_h = map_h + foot_h

        now_clock = time.strftime("%I:%M").lstrip("0") or "11:32"
        now_ampm = time.strftime("%I:%M %p").lstrip("0") or "11:32 PM"
        now_date = time.strftime("%a %b %d")

        if lock_screen:
            # 00:13 reference shot: Lock Screen date + bold iOS time above Apple Maps notification + typing bubble
            cy_cur = max(18, int(H * 0.12))
            self._draw_centered_with_shadow(d, cy_cur, now_date, self._get_font("bold", int(14 * s)), (222, 228, 240, 215), shadow_alpha=150, canvas_img=img)
            f_clk = self._get_font("bold", int(46 * s))
            _, _, tw_clk, th_clk, is_sh_c, f_clk_r = self._text_box(d, now_clock, f_clk)
            self._draw_centered_with_shadow(d, cy_cur + int(18 * s), now_clock, f_clk_r if not is_sh_c else f_clk, (244, 248, 255, 240), shadow_alpha=170, canvas_img=img)
            cy_map = cy_cur + int(22 * s) + th_clk + int(12 * s)
        else:
            # 00:00-00:12 reference shot: subtle "Today 11:22 PM" above Apple Maps card
            cy_hdr = max(14, int(H * 0.08))
            self._draw_centered_with_shadow(d, cy_hdr, f"Today  {now_ampm}", f_kicker, (195, 204, 220, 175), shadow_alpha=130, canvas_img=img)
            cy_map = cy_hdr + int(18 * s)

        # ---- Draw Dark-Mode Apple Maps Notification Card ----
        card_img = Image.new("RGBA", (card_w, map_card_h), (26, 28, 34, 242))
        tile = self._get_native_map_tile(card_w, map_h, variant=verse_block + (1 if lock_screen else 0))
        card_img.paste(tile, (0, 0))
        cd = ImageDraw.Draw(card_img)

        # Pulsing iOS GPS beacon dot inside the Apple Park / Alamo Square center
        gx, gy = card_w // 2, map_h // 2
        pulse = 0.5 + 0.5 * math.sin(anim_t * 3.4)
        hr = int((7 + 4.5 * pulse) * s)
        cd.ellipse([gx - hr, gy - hr, gx + hr, gy + hr], fill=(10, 132, 255, int(65 + 45 * (1.0 - pulse))))
        dr = max(3, int(4.5 * s))
        cd.ellipse([gx - dr, gy - dr, gx + dr, gy + dr], fill=(56, 189, 248, 255), outline=(255, 255, 255, 240), width=2)

        # Anchor lyric text inside the Apple Maps card (like "Baby I like your style" at 00:01-00:12)
        card_anchor_idx = verse_block * 4
        if lock_screen:
            card_title = preview_text or (title or "Music Playing")
        elif idx == card_anchor_idx and lyrics and card_anchor_idx < len(lyrics):
            w_list = lyrics[idx].get("words", [])
            card_title = " ".join(w["word"] for w in w_list[: max(1, w_idx + 1)]) if w_idx >= 0 else lyrics[idx]["text"]
        elif lyrics and card_anchor_idx < len(lyrics):
            card_title = lyrics[card_anchor_idx]["text"]
        else:
            card_title = title or "Lyrics"
        card_title = (card_title or title or "Lyrics")[:44]

        kicker_txt = "♪ Lyrics"
        ox_k, oy_k, _, _, sh_k, fk_u = self._text_box(cd, kicker_txt, f_kicker)
        self._stamp_text(card_img, cd, int(14 * s) - (0 if sh_k else ox_k), map_h + int(6 * s) - (0 if sh_k else oy_k), kicker_txt, fk_u if not sh_k else f_kicker, (162, 172, 190, 210))

        ox_t, oy_t, _, _, sh_t, ft_u = self._text_box(cd, card_title, f_card_t)
        self._stamp_text(card_img, cd, int(14 * s) - (0 if sh_t else ox_t), map_h + int(20 * s) - (0 if sh_t else oy_t), card_title, ft_u if not sh_t else f_card_t, (248, 250, 255, 252))

        pin_sub = f"⌖  {loc_str}"
        ox_s, oy_s, _, _, sh_s, fs_u = self._text_box(cd, pin_sub, f_card_sub)
        self._stamp_text(card_img, cd, int(14 * s) - (0 if sh_s else ox_s), map_h + int(41 * s) - (0 if sh_s else oy_s), pin_sub, fs_u if not sh_s else f_card_sub, (186, 195, 212, 200))

        # Rounded clip + crisp glass rim on Apple Maps card
        card_clipped = Image.new("RGBA", (card_w, map_card_h), (0, 0, 0, 0))
        c_mask = Image.new("L", (card_w, map_card_h), 0)
        ImageDraw.Draw(c_mask).rounded_rectangle([0, 0, card_w - 1, map_card_h - 1], radius=int(20 * s), fill=255)
        card_clipped.paste(card_img, (0, 0), c_mask)
        ImageDraw.Draw(card_clipped).rounded_rectangle([0, 0, card_w - 1, map_card_h - 1], radius=int(20 * s), outline=(255, 255, 255, 42), width=1)
        img.alpha_composite(card_clipped, (bx0, cy_map))

        cy_cur = cy_map + map_card_h + int(12 * s)
        d = ImageDraw.Draw(img)

        if lock_screen:
            self._draw_imessage_typing_bubble(img, d, bx1, cy_cur, anim_t, s)
            self._draw_centered_with_shadow(d, min(H - 36, cy_cur + int(56 * s)), "Touch ID or Lyrics Synced", f_kicker, (180, 190, 208, 155), shadow_alpha=120, canvas_img=img)
            return img

        curr_line = lyrics[idx]
        words = curr_line.get("words", [])
        # Verse bubbles stack below anchor card (00:08-00:12 style); pause after anchor shows '...' typing bubble (00:06-00:07)
        if idx == card_anchor_idx:
            if eff_pos > curr_line["end"] + 0.35:
                self._draw_imessage_typing_bubble(img, d, bx1, cy_cur, anim_t, s)
            return img

        start_i = max(card_anchor_idx + 1, idx - 2)
        for bi in range(start_i, idx + 1):
            is_act = (bi == idx)
            if is_act:
                w_list = words[: max(1, w_idx + 1)] if w_idx >= 0 else words
                txt = " ".join(w["word"] for w in w_list) or curr_line["text"]
                pop_u = _ease_out_back(min(1.0, max(0.0, (eff_pos - curr_line["time"]) / 0.22)))
                bh = self._draw_imessage_bubble(img, d, bx1, cy_cur, card_w - 18, txt, f_chat_b, True, True, s, pop_u=pop_u)
            else:
                txt = lyrics[bi]["text"]
                bh = self._draw_imessage_bubble(img, d, bx1, cy_cur, card_w - 28, txt, f_chat, False, False, s, pop_u=1.0)
            cy_cur += bh + int(8 * s)
        return img

    def _get_chrome_spider(self, size_px: int):
        """Renders and caches a 2x supersampled metallic chrome spider with crisp black ink outline."""
        q = max(48, min(360, int(round(size_px / 8.0) * 8)))
        key = ("chrome_spider_v3", q)
        cached = self._mesh_cache.get(key)
        if cached is not None:
            return cached

        ss = 2
        w = h = q * ss
        cx, cy = w * 0.5, h * 0.54
        sc = q * ss * 0.45

        def _p(pts):
            return [(cx + x * sc, cy + y * sc) for x, y in pts]

        # Pointed dagger abdomen + thorax + sharp twin fangs (emulating exact Y2K chrome spider silhouette)
        body_pts = _p([
            (0.00, 0.76), (-0.07, 0.42), (-0.15, 0.10), (-0.21, -0.05),
            (-0.14, -0.14), (-0.09, -0.32), (-0.05, -0.19), (0.00, -0.17),
            (0.05, -0.19), (0.09, -0.32), (0.14, -0.14), (0.21, -0.05),
            (0.15, 0.10), (0.07, 0.42),
        ])
        # Smooth multi-point outer left sweeping scythe tapering cleanly to razor tip
        leg_outer_L = _p([
            (-0.15, -0.06), (-0.36, -0.04), (-0.56, -0.09), (-0.70, -0.24),
            (-0.76, -0.46), (-0.70, -0.68), (-0.54, -0.88),
            (-0.61, -0.66), (-0.64, -0.45), (-0.60, -0.27), (-0.49, -0.15), (-0.32, -0.10), (-0.14, -0.12),
        ])
        # Smooth outer right sweeping scythe mirroring reference wing-blade arch
        leg_outer_R = _p([
            (0.15, -0.06), (0.36, -0.04), (0.56, -0.09), (0.70, -0.24),
            (0.76, -0.46), (0.70, -0.68), (0.54, -0.88),
            (0.61, -0.66), (0.64, -0.45), (0.60, -0.27), (0.49, -0.15), (0.32, -0.10), (0.14, -0.12),
        ])
        # Inner left layered scythe + horizontal web-gripping left foreleg (matching reference asymmetric poise)
        leg_inner_L = _p([
            (-0.13, -0.12), (-0.31, -0.12), (-0.47, -0.21), (-0.56, -0.39),
            (-0.53, -0.61), (-0.37, -0.84),
            (-0.44, -0.60), (-0.46, -0.40), (-0.40, -0.25), (-0.27, -0.17), (-0.12, -0.16),
        ])
        leg_grip_L = _p([
            (-0.16, 0.03), (-0.46, 0.02), (-0.68, -0.08), (-0.76, -0.20),
            (-0.62, -0.11), (-0.42, -0.04), (-0.16, -0.03),
        ])

        parts = [leg_outer_L, leg_outer_R, leg_inner_L, leg_grip_L, body_pts]

        # Build crisp silver/chrome gradient fill mask + thick dark ink silhouette
        fill_mask = Image.new("L", (w, h), 0)
        fm_d = ImageDraw.Draw(fill_mask)
        for poly in parts:
            fm_d.polygon(poly, fill=255)

        out_w = max(3, int(round(q * 0.032))) * ss
        outline_mask = fill_mask.filter(ImageFilter.MaxFilter(out_w | 1))

        # Metallic chrome vertical gradient (#FFFFFF specular -> #E2E8F0 -> #94A3B8)
        grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        gd = ImageDraw.Draw(grad)
        for yi in range(h):
            u = yi / max(1, h - 1)
            if u < 0.42:
                col = _lerp_color((255, 255, 255), (232, 238, 248), u / 0.42)
            else:
                col = _lerp_color((232, 238, 248), (156, 166, 182), (u - 0.42) / 0.58)
            gd.line([(0, yi), (w, yi)], fill=(*col, 255))

        sp_ss = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        sp_ss.paste(Image.new("RGBA", (w, h), (10, 12, 16, 248)), (0, 0), outline_mask)
        sp_ss.paste(grad, (0, 0), fill_mask)

        # Center bright chrome specular ridge down thorax/abdomen
        sd = ImageDraw.Draw(sp_ss)
        sd.polygon(_p([(0.00, -0.12), (-0.06, -0.04), (0.00, 0.52), (0.04, -0.04)]), fill=(255, 255, 255, 195))

        spider = sp_ss.resize((q, q), Image.Resampling.LANCZOS)
        if len(self._mesh_cache) > 64:
            self._mesh_cache.clear()
        self._mesh_cache[key] = spider
        return spider

    def _render_fisheye(
        self, lyrics, idx, w_idx, w_u, eff_pos, anim_t, accent, sec, text_col, show_icons
    ):
        """Silky, flicker-free spherical barrel Fisheye lens with calm gentle swipe entrance."""
        W, H = self.OVERLAY_W, self.OVERLAY_H
        LW, LH = min(1080, W - 20), min(580, H - 16)
        s = self.font_scale

        curr_line = lyrics[idx]
        next_text = lyrics[idx + 1]["text"] if idx + 1 < len(lyrics) else ""
        words = curr_line.get("words", [])

        n_w = len(words)
        if n_w >= 8:
            c1 = (n_w + 2) // 3
            c2 = c1 + (n_w - c1 + 1) // 2
            raw_chunks = [(words[:c1], 0), (words[c1:c2], c1), (words[c2:], c2)]
            base_pt, y_slots = 46, (0.25, 0.46, 0.67)
        elif n_w >= 4:
            split_i = (n_w + 1) // 2
            raw_chunks = [(words[:split_i], 0), (words[split_i:], split_i)]
            base_pt, y_slots = 56, (0.34, 0.58)
        else:
            raw_chunks = [(words, 0)]
            base_pt, y_slots = 64, (0.46,)

        track_seed = 0
        for ch_s in (self.current_track_key or "default"):
            track_seed = ((track_seed * 131) + ord(ch_s)) & 0xFFFFFFFF
        rng = random.Random((idx * 73856093) ^ track_seed ^ 0x4F1E)

        trans_mode = rng.choice(("swipe_left", "swipe_right", "swipe_up", "swipe_down"))
        warp_base_k = 0.56
        tilt_prob = 0.25 + 0.01 * (track_seed % 20)
        steady_tilt = (rng.choice((-1, 1)) * rng.uniform(3.2, 6.2)) if (rng.random() < tilt_prob) else 0.0

        # Smooth 0.24s damped entrance with ZERO abrupt font-size / shockwave flashing
        line_t = max(0.0, eff_pos - curr_line["time"])
        line_u = _ease_out_cubic(min(1.0, line_t / 0.24))
        rem = 1.0 - line_u

        dx_in, dy_in = 0, 0
        if trans_mode == "swipe_left":
            dx_in = int(120 * rem)
        elif trans_mode == "swipe_right":
            dx_in = int(-120 * rem)
        elif trans_mode == "swipe_up":
            dy_in = int(48 * rem)
        elif trans_mode == "swipe_down":
            dy_in = int(-48 * rem)

        line_canvas = Image.new("RGBA", (LW, LH), (0, 0, 0, 0))
        glow_q = Image.new("RGBA", (max(32, LW // 4), max(32, LH // 4)), (0, 0, 0, 0))
        qgd = ImageDraw.Draw(glow_q)
        ld = ImageDraw.Draw(line_canvas)

        f_line = self._get_font("bold", int(base_pt * s))
        f_emo = self._get_font("emoji", int(base_pt * 0.74 * s)) if self._font_paths.get("emoji") else None

        saved_w, saved_h = self.OVERLAY_W, self.OVERLAY_H
        self.OVERLAY_W, self.OVERLAY_H = LW, LH

        done_tint = _lerp_color(text_col, accent, 0.38) if self.auto_sync_colors else accent
        for r_i, (row_words, base_wi) in enumerate(raw_chunks):
            ry = int(LH * y_slots[r_i]) + dy_in
            local_wi = (w_idx - base_wi) if (w_idx >= base_wi and w_idx < base_wi + len(row_words)) else (-2 if w_idx < base_wi else 999)
            self._draw_word_line_kinetic(
                line_canvas, ld, ry, row_words,
                -1 if local_wi < 0 else (999 if local_wi > len(row_words) else local_wi),
                w_u, eff_pos, f_line, f_emo,
                active_col=(*text_col, 255),
                done_col=(*done_tint, 248),
                todo_col=(200, 210, 230, 148),
                accent_rgb=accent,
                show_icons=show_icons,
                glow_layer=None,
                wave_amp=0.0,
                active_lift=8.0,
                active_pop=True,
                max_w=LW - 80,
                anim_t=anim_t,
                sec_rgb=sec,
                text_col=text_col,
            )

        self.OVERLAY_W, self.OVERLAY_H = saved_w, saved_h

        # Steady, calm subtle optical edge glow around active word (no blinking/shockwave flashes)
        qcx = glow_q.width // 2
        if words and 0 <= w_idx < len(words):
            cw_txt = words[w_idx]["word"]
            f_glow_raw = self._get_font("bold", max(8, int(base_pt * s // 4)))
            ox_q, oy_q, tw_q, th_q, sh_q, f_glow_q = self._text_box(qgd, cw_txt, f_glow_raw)
            row_hit = 0
            for ri_c, (rw_c, b_wi_c) in enumerate(raw_chunks):
                if b_wi_c <= w_idx < b_wi_c + len(rw_c):
                    row_hit = ri_c
                    break
            qy = max(8, min(glow_q.height - th_q - 8,
                            int(glow_q.height * y_slots[row_hit] - (oy_q + th_q * 0.5))))
            f_use_q = f_glow_raw if sh_q else f_glow_q
            ca_r = _lerp_color(accent, (255, 85, 110), 0.50)
            ca_b = _lerp_color(sec, (85, 155, 255), 0.50)
            self._stamp_text(glow_q, qgd, max(4, qcx - tw_q // 2 - 2), qy, cw_txt, f_use_q, (*ca_r, 118))
            self._stamp_text(glow_q, qgd, max(4, qcx - tw_q // 2 + 2), qy, cw_txt, f_use_q, (*ca_b, 118))

        # Frosted upcoming whisper
        if next_text:
            f_next = self._get_font("reg", int(19 * s))
            tw_n, th_n = self._measure_text(ld, next_text[:48], f_next)
            whisper_x = max(40, (LW - tw_n) // 2)
            whisper_y = int(LH * 0.80) + int(4 * rem)
            ld.rounded_rectangle([whisper_x - 16, whisper_y - 6, whisper_x + tw_n + 16, whisper_y + th_n + 6],
                                 radius=12, fill=(255, 255, 255, 20))
            self._draw_text_shadow(ld, whisper_x, whisper_y, next_text[:48], f_next,
                                   (215, 220, 235, 128), shadow_alpha=140, canvas_img=line_canvas)

        # Blur and upscale only the part of the quarter-size glow that holds anything; the rest of
        # the lens is transparent either way (the full-lens version cost several ms a frame).
        lens_combined = line_canvas
        gbb = glow_q.getbbox(alpha_only=True)
        if gbb is not None:
            sx, sy = LW / glow_q.width, LH / glow_q.height
            gm = 14
            qx0, qy0 = max(0, gbb[0] - gm), max(0, gbb[1] - gm)
            qx1, qy1 = min(glow_q.width, gbb[2] + gm), min(glow_q.height, gbb[3] + gm)
            fx0, fy0 = int(round(qx0 * sx)), int(round(qy0 * sy))
            fx1, fy1 = min(LW, int(round(qx1 * sx))), min(LH, int(round(qy1 * sy)))
            if fx1 > fx0 and fy1 > fy0:
                g_patch = glow_q.crop((qx0, qy0, qx1, qy1)).filter(ImageFilter.GaussianBlur(radius=4.0))
                g_patch = g_patch.resize((fx1 - fx0, fy1 - fy0), Image.Resampling.BILINEAR)
                line_canvas.paste(Image.alpha_composite(g_patch, line_canvas.crop((fx0, fy0, fx1, fy1))), (fx0, fy0))

        if dx_in != 0:
            shifted = Image.new("RGBA", (LW, LH), (0, 0, 0, 0))
            shifted.alpha_composite(lens_combined, (dx_in, 0))
            lens_combined = shifted

        if rem > 0.01:
            alpha_fade = 0.50 + 0.50 * line_u
            a_orig = lens_combined.split()[3]
            lens_combined.putalpha(a_orig.point(lambda p: int(p * alpha_fade)))

        if abs(steady_tilt) > 0.2:
            lens_combined = _rotate_content(lens_combined, steady_tilt, Image.Resampling.BILINEAR)

        mesh = self._get_warp_mesh(LW, LH, warp_base_k, zoom_base=0.78)
        # Warp only the mesh cells whose source area holds lyric pixels; empty cells would come
        # out transparent anyway.
        ox = (W - LW) // 2
        oy = (H - LH) // 2
        cbb = lens_combined.getbbox(alpha_only=True)
        if cbb is None:
            return Image.new("RGBA", (2, 2), (0, 0, 0, 0)), ox, oy
        bx0, by0, bx1, by1 = cbb[0] - 3, cbb[1] - 3, cbb[2] + 3, cbb[3] + 3
        live = []
        for box, quad in mesh:
            qxs, qys = quad[0::2], quad[1::2]
            if max(qxs) >= bx0 and min(qxs) <= bx1 and max(qys) >= by0 and min(qys) <= by1:
                live.append((box, quad))
        if not live:
            return Image.new("RGBA", (2, 2), (0, 0, 0, 0)), ox, oy
        # Warp a crop around the lyric pixels into just the output cells that can receive them
        # (PIL converts the whole source and output to premultiplied form around a transform).
        o_x0 = min(b[0] for b, _q in live); o_y0 = min(b[1] for b, _q in live)
        o_x1 = max(b[2] for b, _q in live); o_y1 = max(b[3] for b, _q in live)
        s_x0 = max(0, int(math.floor(min(min(q[0::2]) for _b, q in live))) - 2)
        s_y0 = max(0, int(math.floor(min(min(q[1::2]) for _b, q in live))) - 2)
        s_x1 = min(LW, int(math.ceil(max(max(q[0::2]) for _b, q in live))) + 2)
        s_y1 = min(LH, int(math.ceil(max(max(q[1::2]) for _b, q in live))) + 2)
        src = lens_combined.crop((s_x0, s_y0, s_x1, s_y1))
        shifted = []
        for (b0, b1, b2, b3), q in live:
            shifted.append(((b0 - o_x0, b1 - o_y0, b2 - o_x0, b3 - o_y0),
                            tuple((v - s_x0) if (i % 2 == 0) else (v - s_y0) for i, v in enumerate(q))))
        warped = src.transform((o_x1 - o_x0, o_y1 - o_y0), Image.Transform.MESH, shifted,
                               resample=Image.Resampling.BILINEAR)
        return warped, ox + o_x0, oy + o_y0

    def _ensure_full_canvases(self, W, H):
        if self._full_canvas is None or self._full_canvas.size != (W, H):
            self._full_canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            self._full_draw = ImageDraw.Draw(self._full_canvas)
            self._full_glow = Image.new("RGBA", (W // 4, H // 4), (0, 0, 0, 0))
            self._full_glow_draw = ImageDraw.Draw(self._full_glow)
            self._prev_dirty_rect = None

    def _render_constellation_dirty(self, flat_words, g_idx, eff_pos, anim_t, accent, sec, text_col):
        """Premium Constellation: star-anchored beams below words, zero gray overhang shadow,
        smooth radial glow behind crisp progress-lit word layer. Tight dirty-rect upload."""
        W, H = self.OVERLAY_W, self.OVERLAY_H
        self._ensure_full_canvases(W, H)
        im = self._full_canvas
        d = self._full_draw
        gl = self._full_glow
        gd = self._full_glow_draw
        s = self.font_scale

        # These layers hold blurred word masks; clearing them prevents stale glow from
        # surviving when the next frame moves the lyric over a shooting-star beam. Only last
        # frame's box can hold anything, so only it is cleared (a full clear cost ~3 ms).
        prev_box = getattr(self, "_const_prev_box", None)
        if prev_box is None or getattr(self, "_const_prev_size", None) != (W, H):
            im.paste((0, 0, 0, 0), (0, 0, W, H))
        else:
            im.paste((0, 0, 0, 0), prev_box)
        gl.paste((0, 0, 0, 0), (0, 0, W // 4, H // 4))

        gi_safe = max(0, g_idx if g_idx >= 0 else 0)
        while gi_safe > 0 and flat_words[gi_safe].get("in_brackets"):
            gi_safe -= 1

        cur_line_idx = flat_words[gi_safe]["line_idx"]
        subset = [fw for fw in flat_words if fw["line_idx"] == cur_line_idx and not fw.get("in_brackets")]
        if not subset:
            subset = [flat_words[gi_safe]]

        rel_active = -1
        for si, fw in enumerate(subset):
            if fw["g_idx"] == gi_safe:
                rel_active = si
                break

        def _strip_brackets(txt: str) -> str:
            return re.sub(r'[\(\)\[\]]', '', txt).strip()

        base_pts = self._get_line_constellation_pts(cur_line_idx, subset, W, H)
        pts = []
        star_dy = int(18 * min(1.4, s))
        word_dy = -int(12 * min(1.4, s))
        for (bx, by), wobj in zip(base_pts, subset):
            gi = wobj["g_idx"]
            ox = 6.0 * math.cos(anim_t * 0.78 + gi * 1.37)
            oy = 4.5 * math.sin(anim_t * 0.95 + gi * 2.09)
            px = max(115, min(W - 115, int(bx + ox)))
            py = max(95, min(H - 95, int(by + oy)))
            pts.append((px, py, wobj))

        trans_u = 1.0
        shoot_u = 1.0
        word_prog = 1.0
        spark_fire = False
        if 0 <= gi_safe < len(flat_words) and rel_active >= 0:
            cur = flat_words[gi_safe]
            dur = max(0.14, cur["end"] - cur["start"])
            elapsed = max(0.0, eff_pos - cur["start"])
            trans_u = _ease_out_cubic(min(1.0, elapsed / min(0.11, dur * 0.45)))
            shoot_u = _ease_out_cubic(min(1.0, elapsed / min(0.24, dur * 0.70)))
            word_prog = min(1.0, elapsed / dur)
            spark_fire = (0.82 <= word_prog <= 0.98)

        all_xs = [p[0] for p in pts]
        all_ys = [p[1] for p in pts]
        margin_x, margin_y = 220, 125
        x0 = max(0, min(all_xs) - margin_x) if all_xs else 0
        y0 = max(0, min(all_ys) - margin_y) if all_ys else 0
        x1 = min(W, max(all_xs) + margin_x) if all_xs else W
        y1 = min(H, max(all_ys) + margin_y) if all_ys else H
        if (x1 - x0) > W * 0.52:
            x0, x1 = 0, W

        # Everything drawn below is also noted as boxes / thick segments, so the uploader can
        # tell which tiles of the window hold pixels without scanning the whole frame.
        occ_rects = []
        occ_lines = []

        # --- Layer 1: Layered ambient starfield ---
        tier_radii = (1.0, 1.9, 2.8)
        tier_base_alpha = (85, 110, 130)
        for sx, sy, sph, tier in self._bg_stars:
            if x0 + 4 <= sx <= x1 - 4 and y0 + 4 <= sy <= y1 - 4:
                ti = int(tier)
                tw_spd = (5.5, 3.2, 1.9)[ti]
                tw = 0.3 + 0.7 * (0.5 + 0.5 * math.sin(anim_t * tw_spd + sph))
                sr = tier_radii[ti]
                sa = int(tier_base_alpha[ti] * tw)
                d.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(230, 237, 255, sa))
                occ_rects.append((int(sx) - 5, int(sy) - 5, int(sx) + 6, int(sy) + 6))

        # --- Layer 2: Shooting-star lines connect STAR NODES cleanly below each word ---
        def _draw_gradient_line(draw_obj, xa, ya, xb, yb, col_rgba, widths=(5, 3, 1)):
            for w_px, alpha_mul in zip(widths, (0.25, 0.55, 1.0)):
                a = int(col_rgba[3] * alpha_mul)
                draw_obj.line([(xa, ya), (xb, yb)], fill=(*col_rgba[:3], a), width=w_px)

        for i in range(len(pts) - 1):
            x_a, y_a = pts[i][0], pts[i][1] + star_dy
            x_b, y_b = pts[i + 1][0], pts[i + 1][1] + star_dy
            occ_lines.append((x_a, y_a, x_b, y_b))
            if rel_active >= 0 and i < rel_active - 1:
                _draw_gradient_line(d, x_a, y_a, x_b, y_b, (*accent, 165), widths=(5, 2, 1))
                gd.line([(x_a // 4, y_a // 4), (x_b // 4, y_b // 4)], fill=(*accent, 125), width=2)
            elif rel_active >= 1 and i == rel_active - 1:
                d.line([(x_a, y_a), (x_b, y_b)], fill=(180, 195, 225, 48), width=1)
                mx = x_a + (x_b - x_a) * shoot_u
                my = y_a + (y_b - y_a) * shoot_u
                if shoot_u > 0.02:
                    for w_px, a_val in ((11, 32), (7, 65), (4, 130), (2, 210)):
                        d.line([(x_a, y_a), (int(mx), int(my))], fill=(*accent, a_val), width=w_px)
                    d.line([(x_a, y_a), (int(mx), int(my))], fill=(255, 250, 230, 235), width=2)
                if shoot_u < 0.98:
                    d.ellipse([int(mx) - 8, int(my) - 8, int(mx) + 8, int(my) + 8], fill=(*accent, 95))
                    d.ellipse([int(mx) - 4, int(my) - 4, int(mx) + 4, int(my) + 4], fill=(255, 252, 235, 255))
            else:
                _draw_gradient_line(d, x_a, y_a, x_b, y_b, (180, 195, 225, 52), widths=(3, 1))

        # --- Layer 3: Star markers & active word radial glow ---
        for i, (px, py, wobj) in enumerate(pts):
            is_act = (i == rel_active)
            is_done = (rel_active >= 0 and i < rel_active)
            display_word = _strip_brackets(wobj["word"])
            sy_star = py + star_dy
            wy_txt = py + word_dy
            spark_r = 96 if is_act else 26
            occ_rects.append((px - spark_r, sy_star - spark_r, px + spark_r + 1, sy_star + spark_r + 1))
            if is_act:
                sz = int((32 + 20 * trans_u) * s)
                alpha = int(185 + 70 * trans_u)
                self._draw_star(gd, px // 4, sy_star // 4, 4, (*accent, int(210 * trans_u)), angle_rad=anim_t * 1.3)
                self._draw_star(d, px, sy_star, 7.5, (255, 244, 190, alpha), angle_rad=anim_t * 1.3)
                end_glow = 0.30 + 0.70 * (word_prog ** 1.35)
                if word_prog >= 0.88:
                    end_glow *= (0.88 + 0.12 * math.sin(anim_t * 3.8))
                f_gq_raw = self._get_font("bold", max(8, sz // 4))
                ox_q, oy_q, tw_q, th_q, sh_q, f_gq = self._text_box(gd, display_word, f_gq_raw)
                qx = int(px // 4 - tw_q * 0.5 - ox_q)
                qy = int(wy_txt // 4 - (oy_q + th_q * 0.5))
                f_gq_u = f_gq_raw if sh_q else f_gq
                self._stamp_text(gl, gd, qx, qy, display_word, f_gq_u, (*accent, int(225 * end_glow)))
                if word_prog > 0.55:
                    warm_a = int(185 * ((word_prog - 0.55) / 0.45))
                    self._stamp_text(gl, gd, qx, qy, display_word, f_gq_u, (255, 250, 225, warm_a))
                if spark_fire:
                    e_sp = self.energy_boost if self.chorus_boost else 0.0
                    rng_sp = random.Random(int(anim_t * 24) ^ wobj["g_idx"])
                    for _ in range(7 + int(9 * e_sp)):
                        ang = rng_sp.uniform(0, 2 * math.pi)
                        dist = rng_sp.uniform(18, 52 + 24 * e_sp)
                        spx = int(px + math.cos(ang) * dist)
                        spy = int(sy_star + math.sin(ang) * dist)
                        d.ellipse([spx - 2, spy - 2, spx + 2, spy + 2], fill=(*accent, rng_sp.randint(140, 235)))
            elif is_done:
                is_prev = (i == rel_active - 1)
                alpha_s = int(235 - 40 * trans_u) if is_prev else 190
                self._draw_star(d, px, sy_star, 3.8, (*accent, alpha_s), angle_rad=anim_t * 0.5)
            else:
                is_next = (rel_active >= 0 and i == rel_active + 1)
                pulse = (0.5 + 0.5 * math.sin(anim_t * 3.2)) if is_next else 0.0
                d.ellipse([px - 3, sy_star - 3, px + 3, sy_star + 3],
                          fill=(*sec, int(145 + 60 * pulse)) if is_next else (195, 208, 232, 125))

        # --- Composite blurred colored glow ON TOP of starfield/beams, UNDERNEATH words ---
        if 0 <= rel_active < len(pts):
            ax, ay, _ = pts[rel_active]
            gx0 = max(x0, ax - 240)
            gy0 = max(y0, ay - 130)
            gx1 = min(x1, ax + 240)
            gy1 = min(y1, ay + 130)
            if gx1 > gx0 and gy1 > gy0:
                qx0, qy0 = max(0, gx0 // 4), max(0, gy0 // 4)
                qx1, qy1 = min(W // 4, (gx1 + 3) // 4), min(H // 4, (gy1 + 3) // 4)
                if qx1 > qx0 and qy1 > qy0:
                    g_patch = gl.crop((qx0, qy0, qx1, qy1)).filter(
                        ImageFilter.GaussianBlur(2.8)
                    ).resize((gx1 - gx0, gy1 - gy0), Image.Resampling.BILINEAR)
                    bg_patch = im.crop((gx0, gy0, gx1, gy1))
                    im.paste(Image.alpha_composite(bg_patch, g_patch), (gx0, gy0))
                    occ_rects.append((gx0, gy0, gx1, gy1))

        # --- Layer 4: Clean separated word typography (zero black offset drop-shadow over beams!) ---
        done_tint = _lerp_color(text_col, accent, 0.38)
        # Words go on one persistent full-size layer; only their own boxes are cleared and
        # composited (a full-screen layer composite cost ~15 ms a frame for a few words).
        txt_layer = getattr(self, "_const_txt", None)
        if txt_layer is None or txt_layer.size != (W, H):
            txt_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            self._const_txt = txt_layer
            self._const_txt_draw = ImageDraw.Draw(txt_layer)
            self._const_txt_prev = []
        td = self._const_txt_draw
        for r in getattr(self, "_const_txt_prev", []):
            txt_layer.paste((0, 0, 0, 0), r)
        word_rects = []

        def _approx_rect(cx, cy, txt, font):
            ox_r, oy_r, tw_r, th_r, _sh, _fu = self._text_box(td, txt, font)
            pad = 8 + int(getattr(font, "size", 24) * 0.25)
            return (int(cx - tw_r * 0.5) - pad, int(cy - th_r * 0.5) - pad,
                    int(cx + tw_r * 0.5) + pad, int(cy + th_r * 0.5) + pad)

        for i, (px, py, wobj) in enumerate(pts):
            is_act = (i == rel_active)
            is_done = (rel_active >= 0 and i < rel_active)
            display_word = _strip_brackets(wobj["word"])
            lx = px
            ly = py + word_dy

            if is_act:
                sz = int((32 + 20 * trans_u) * s)
                alpha = int(195 + 60 * trans_u)
                f_w = self._get_font("bold", sz)
                base_rgb = _lerp_color((195, 208, 232), accent, 0.42)
                # Render active word on an isolated tiny patch and wipe smoothly across its pixel width
                ox_t, oy_t, ww_t, wh_t, is_sh_t, f_u_t = self._text_box(td, display_word, f_w)
                if ww_t > 0 and wh_t > 0:
                    pw_c, ph_c = ww_t + 8, wh_t + 8
                    base_cache = self.__dict__.setdefault("_const_base_cache", {})
                    bk = (display_word, sz, tuple(base_rgb), int(alpha * 0.86))
                    base_p = base_cache.get(bk)
                    if base_p is None:
                        base_p = Image.new("RGBA", (pw_c, ph_c), (0, 0, 0, 0))
                        self._stamp_text(base_p, ImageDraw.Draw(base_p), 4 - (0 if is_sh_t else ox_t), 4 - (0 if is_sh_t else oy_t),
                                         display_word, f_u_t if not is_sh_t else f_w, (*base_rgb, int(alpha * 0.86)), shadow_alpha=0)
                        if len(base_cache) > 64:
                            base_cache.clear()
                        base_cache[bk] = base_p
                    split_x = max(0, min(pw_c, int(round(4 + ww_t * max(0.0, min(1.0, word_prog))))))
                    combined_p = base_p.copy()
                    if split_x > 0:
                        lit_mask, lox, loy = self._shimmer_mask(display_word, f_u_t if not is_sh_t else f_w)
                        tone_k = round(0.30 * (1.0 - trans_u), 2)
                        lit_full = self._shimmer_fill(lit_mask, anim_t, alpha, tone=tone_k)
                        sx_off = 4 - (0 if is_sh_t else ox_t) + lox
                        sy_off = 4 - (0 if is_sh_t else oy_t) + loy
                        mx0 = max(0, sx_off)
                        mx1 = min(split_x, sx_off + lit_full.width)
                        if mx1 > mx0:
                            combined_p.alpha_composite(lit_full, (mx0, sy_off), (mx0 - sx_off, 0, mx1 - sx_off, lit_full.height))
                    cpx, cpy = int(lx - ww_t * 0.5 - 4), int(ly - wh_t * 0.5 - 4)
                    self._composite_clamped(txt_layer, combined_p, cpx, cpy)
                    word_rects.append((cpx, cpy, cpx + pw_c, cpy + ph_c))
            elif is_done:
                is_prev = (i == rel_active - 1)
                sz = int((46 - 18 * trans_u) * s) if is_prev else int(26 * s)
                alpha = int(238 - 38 * trans_u) if is_prev else 198
                col_rgb = _lerp_color((255, 250, 224), done_tint, trans_u if is_prev else 1.0)
                f_w = self._get_font("bold", sz)
                self._draw_word_with_opt_icon(txt_layer, td, lx, ly, display_word, f_w, (*col_rgb, alpha), shadow_a=0)
                word_rects.append(_approx_rect(lx, ly, display_word, f_w))
            else:
                is_next = (rel_active >= 0 and i == rel_active + 1)
                pulse = (0.5 + 0.5 * math.sin(anim_t * 3.2)) if is_next else 0.0
                alpha = int(155 + 32 * pulse)
                f_w = self._get_font("reg", int((26 if is_next else 24) * s))
                self._draw_word_with_opt_icon(txt_layer, td, lx, ly, display_word, f_w, (218, 226, 244, alpha), shadow_a=0)
                word_rects.append(_approx_rect(lx, ly, display_word, f_w))

        merged = _merge_rects(word_rects, W, H)
        for (rx0, ry0, rx1, ry1) in merged:
            im.alpha_composite(txt_layer, (rx0, ry0), (rx0, ry0, rx1, ry1))
        self._const_txt_prev = merged
        occ_rects.extend(merged)
        self._frame_tiles = None
        self._const_prev_box = (x0, y0, x1, y1)
        self._const_prev_size = (W, H)
        # Return the complete transparent frame. The Constellation layered window uses
        # translucent beam and glow pixels, so partial DIB updates can preserve stale
        # alpha/color values where moving lyrics cross a shooting-star line.
        return im, (0, 0, W, H)

    # ---------------------------------------------------------------- BLOOM / KARAOKE
    def _stage_background(self, W: int, H: int, accent, sec, kind: str, album_art=None):
        art_key = id(album_art) if kind == "Karaoke" and isinstance(album_art, Image.Image) else None
        key = (W, H, accent, sec, kind, art_key)
        if getattr(self, "_stage_bg_key", None) == key and getattr(self, "_stage_bg", None) is not None:
            return self._stage_bg
        if kind == "Karaoke" and isinstance(album_art, Image.Image):
            bg = ImageOps.fit(album_art.convert("RGB"), (W, H), method=Image.Resampling.LANCZOS)
            bg = bg.filter(ImageFilter.GaussianBlur(radius=max(16, int(min(W, H) * 0.045))))
            bg = ImageEnhance.Color(bg).enhance(1.22)
            bg = Image.alpha_composite(bg.convert("RGBA"), Image.new("RGBA", (W, H), (5, 3, 11, 92)))
            self._stage_bg = bg
            self._stage_bg_key = key
            return bg
        sec_mix = _lerp_color(sec, accent, 0.35)
        base = (int(accent[0] * 0.30) + 10, int(accent[1] * 0.16) + 6, int(accent[2] * 0.26) + 9, 255)
        lobes = (
            (0.06, 0.96, 0.44, (*accent, 255)),
            (0.96, 0.06, 0.40, (*sec_mix, 235)),
            (0.52, 0.30, 0.26, (*_lerp_color(accent, (255, 255, 255), 0.20), 150)),
            (0.86, 1.02, 0.28, (*_lerp_color(accent, (230, 190, 70), 0.55), 175)),
            (0.24, -0.12, 0.20, (255, 236, 250, 55)),
        )
        dark = (int(accent[0] * 0.42) + 8, int(accent[1] * 0.22) + 5, int(accent[2] * 0.34) + 7, 255)
        fr_y = 0.95
        blur_k = 0.045
        vig_box = (0.16, -0.24, 0.84, 1.24)
        vig_k = 0.115
        bg = Image.new("RGBA", (W, H), base)
        gd = ImageDraw.Draw(bg)
        for fx, fy, fr, col in lobes:
            rx = int(W * fr)
            ry = int(H * fr * fr_y)
            lx = int(W * fx)
            ly = int(H * fy)
            gd.ellipse([lx - rx, ly - ry, lx + rx, ly + ry], fill=col)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=max(16, int(min(W, H) * blur_k))))
        if kind == "Karaoke":
            bg = ImageEnhance.Color(bg).enhance(1.45)
            bg = ImageEnhance.Contrast(bg).enhance(1.06)
        vig = Image.new("L", (W, H), 0)
        ImageDraw.Draw(vig).ellipse(
            [W * vig_box[0], H * vig_box[1], W * vig_box[2], H * vig_box[3]], fill=255
        )
        vig = vig.filter(ImageFilter.GaussianBlur(radius=max(20, int(min(W, H) * vig_k))))
        bg = Image.composite(Image.new("RGBA", (W, H), dark), bg, vig)
        bg.putalpha(255)
        self._stage_bg = bg
        self._stage_bg_key = key
        return bg

    def _kara_prepare_line(self, d, W: int, H: int, words, s: float):
        """Caches wrapped row layout for Karaoke so 60Hz ticks skip measuring."""
        line_txt = " ".join(w["word"] for w in words)
        k = (W, H, line_txt, round(s, 3))
        lcache = self.__dict__.setdefault("_kara_layout_cache", {})
        hit = lcache.get(k)
        if hit is not None:
            return hit
        maxw = int(W * 0.78)
        size = int(64 * s)
        rows, cur = [], []
        while size > 20:
            f_try = self._get_font("black", size)
            rows, cur = [], []
            for i in range(len(words)):
                trial = cur + [i]
                txt = " ".join(words[j]["word"] for j in trial)
                if cur and self._measure_text(d, txt, f_try)[0] > maxw:
                    rows.append(cur)
                    cur = [i]
                else:
                    cur = trial
            if cur:
                rows.append(cur)
            if len(rows) <= 2:
                break
            size -= 5
        line_h = int(size * 1.16)
        gap = int(size * 0.32)
        top = int(H * 0.50 - (line_h * len(rows)) * 0.5)
        pad = int(size * 1.4) + 40
        hint_rect = (
            max(0, int(W * 0.5 - maxw * 0.5) - pad),
            max(0, int(top) - pad),
            min(W, int(W * 0.5 + maxw * 0.5) + pad),
            min(H, int(top + line_h * len(rows)) + pad),
        )
        if len(lcache) > 128:
            lcache.clear()
        res = (size, rows, line_h, gap, top, hint_rect)
        lcache[k] = res
        return res

    def _kara_caret_glow(self, bar_w: int, bar_h: int, glow_rgb):
        cg_w, cg_h = max(24, bar_w * 8), bar_h + 28
        key = (bar_w, bar_h, tuple(glow_rgb))
        cache = self.__dict__.setdefault("_kara_caret_cache", {})
        hit = cache.get(key)
        if hit is not None:
            return hit
        cg = Image.new("RGBA", (cg_w, cg_h), (0, 0, 0, 0))
        ImageDraw.Draw(cg).rounded_rectangle(
            [cg_w // 2 - max(2, bar_w // 2), 14, cg_w // 2 + max(2, bar_w // 2), cg_h - 14],
            radius=max(2, bar_w // 2), fill=(*glow_rgb, 245))
        cg = cg.filter(ImageFilter.GaussianBlur(radius=8))
        if len(cache) > 48:
            cache.clear()
        cache[key] = cg
        return cg

    def _kara_word_patch(self, d, txt, font, fill, angle):
        pkey = (txt, int(font.size), tuple(fill), round(angle, 3))
        pcache = self.__dict__.setdefault("_kara_patch_cache", {})
        patch = pcache.get(pkey)
        if patch is None:
            fox, foy, fw, fh, is_sh, fu = self._text_box(d, txt, font)
            p_pad = int(font.size * 0.30) + 6
            patch = Image.new("RGBA", (max(2, int(fw + p_pad * 2)), max(2, int(fh + p_pad * 2))), (0, 0, 0, 0))
            pd = ImageDraw.Draw(patch)
            self._stamp_text(patch, pd, p_pad - (0 if is_sh else fox), p_pad - (0 if is_sh else foy),
                             txt, fu, fill, shadow_alpha=0)
            if abs(angle) > 0.05:
                patch = patch.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
            if len(pcache) > 192:
                pcache.clear()
            pcache[pkey] = patch
        return patch

    def _kara_gradient_mask(self, d, txt, font):
        mask_key = (txt, int(font.size))
        mask_cache = self.__dict__.setdefault("_kara_gradient_masks", {})
        glyph_mask = mask_cache.get(mask_key)
        if glyph_mask is None:
            gx, gy, gw, gh, shaped, real_font = self._text_box(d, txt, font)
            pad_g = int(font.size * 0.30) + 6
            glyph_rgba = Image.new("RGBA", (max(2, gw + pad_g * 2), max(2, gh + pad_g * 2)), (0, 0, 0, 0))
            self._stamp_text(
                glyph_rgba, ImageDraw.Draw(glyph_rgba), pad_g - (0 if shaped else gx),
                pad_g - (0 if shaped else gy), txt, real_font, (255, 255, 255, 255), shadow_alpha=0
            )
            glyph_mask = glyph_rgba.getchannel("A")
            if len(mask_cache) >= 96:
                mask_cache.clear()
            mask_cache[mask_key] = glyph_mask
        return glyph_mask

    def _kara_word_glow(self, d, txt, font, col):
        gkey = (txt, int(font.size), tuple(col))
        gcache = self.__dict__.setdefault("_kara_glow_cache", {})
        hit = gcache.get(gkey)
        if hit is not None:
            return hit
        gox, goy, gw, gh, gis_sh, gfu = self._text_box(d, txt, font)
        gpad = int(font.size * 0.55) + 8
        gp = Image.new("RGBA", (max(2, int(gw + gpad * 2)), max(2, int(gh + gpad * 2))), (0, 0, 0, 0))
        gpd = ImageDraw.Draw(gp)
        self._stamp_text(gp, gpd, gpad - (0 if gis_sh else gox), gpad - (0 if gis_sh else goy),
                         txt, gfu, col, shadow_alpha=0)
        gp_tight = gp.filter(ImageFilter.GaussianBlur(radius=max(5, int(font.size * 0.22))))
        gp_wide = gp.filter(ImageFilter.GaussianBlur(radius=max(12, int(font.size * 0.46))))
        gp = Image.alpha_composite(_scale_alpha(gp_wide, 0.62), gp_tight)
        if len(gcache) > 64:
            gcache.clear()
        gcache[gkey] = gp
        return gp

    def _present_karaoke_dib(self, surf, words, w_idx, w_u, anim_t, accent, sec, text_col, album_art=None, px_dx: int = 0, px_dy: int = 0):
        """Renders Karaoke into a tight lyric-region patch (pre-swapped BGRA) straight onto the DIB."""
        W, H = self.OVERLAY_W, self.OVERLAY_H
        view = surf._pil_view()
        if view is None:
            return
        stage_bg = self._stage_background(W, H, accent, sec, "Karaoke", album_art)
        if getattr(self, "_kara_sw_src_id", None) != id(stage_bg) or getattr(self, "_kara_bg_sw", None) is None:
            r, g, b, a = stage_bg.split()
            self._kara_bg_sw = Image.merge("RGBA", (b, g, r, a))
            self._kara_sw_src_id = id(stage_bg)
        bg_sw = self._kara_bg_sw

        if (getattr(self, "_kara_dib_bg_id", None) != id(bg_sw)
                or getattr(self, "_kara_dib_size", None) != (W, H)):
            view.paste(bg_sw, (0, 0))
            self._kara_dib_bg_id = id(bg_sw)
            self._kara_dib_size = (W, H)
            self._kara_dib_prev_box = None

        w_idx = max(0, min(len(words) - 1, w_idx))
        scratch = ImageDraw.Draw(Image.new("RGBA", (2, 2)))
        size, rows, line_h, gap, top, hint_rect = self._kara_prepare_line(scratch, W, H, words, self.font_scale)
        rx0 = max(0, hint_rect[0] + px_dx)
        ry0 = max(0, hint_rect[1] + px_dy)
        rx1 = min(W, hint_rect[2] + px_dx)
        ry1 = min(H, hint_rect[3] + px_dy)
        if rx1 <= rx0 or ry1 <= ry0:
            return

        sw = lambda c: (c[2], c[1], c[0], c[3]) if len(c) == 4 else (c[2], c[1], c[0])
        previous_col = _lerp_color((150, 153, 174), accent, 0.12)
        upcoming_col = _lerp_color((240, 232, 245), accent, 0.12)
        active_u = w_u * w_u * (3.0 - 2.0 * w_u)
        act_col = _lerp_color(_lerp_color(accent, (255, 255, 255), 0.10), (255, 255, 255), 0.52 * active_u)
        active_alpha = int(220 + 35 * active_u)

        def _karaoke_scale(wi):
            if wi == w_idx:
                return 1.04 + 0.08 * active_u
            if wi == w_idx - 1:
                return 1.08 - 0.12 * active_u
            return 0.96

        # Static ROI patch holds background + non-changing words (wi != w_idx and wi != w_idx - 1).
        line_txt = " ".join(w["word"] for w in words)
        skey = (W, H, tuple(accent), tuple(sec), tuple(text_col), id(bg_sw), line_txt, w_idx, round(self.font_scale, 3), rx0, ry0, rx1, ry1)
        if getattr(self, "_kara_static_key", None) != skey or getattr(self, "_kara_static_roi", None) is None:
            static_roi = bg_sw.crop((rx0, ry0, rx1, ry1))
            f_up = self._get_font("black", int(size * 0.96))
            f_dn = self._get_font("black", int(size * 0.96))
            for ri, row in enumerate(rows):
                row_w = 0
                for j, wi in enumerate(row):
                    f_w = self._get_font("black", int(size * _karaoke_scale(wi)))
                    row_w += self._measure_text(scratch, words[wi]["word"], f_w)[0]
                    if j:
                        row_w += gap
                x = int(W * 0.5 - row_w * 0.5) + px_dx
                cy = top + px_dy + ri * line_h + line_h * 0.5
                for wi in row:
                    txt = words[wi]["word"]
                    f_w = self._get_font("black", int(size * _karaoke_scale(wi)))
                    tw = self._measure_text(scratch, txt, f_w)[0]
                    if wi < w_idx - 1 or wi > w_idx:
                        cxw = x + tw * 0.5
                        ang = ((wi * 53) % 9 - 4) * 0.85
                        is_prev = wi < w_idx
                        w_col = previous_col if is_prev else upcoming_col
                        w_a = 176 if is_prev else 224
                        sp = self._kara_word_patch(scratch, txt, f_w, (0, 0, 0, 120), ang)
                        self._composite_clamped(static_roi, sp, int(cxw + 1 - sp.width * 0.5) - rx0, int(cy + 3 - sp.height * 0.5) - ry0)
                        wp = self._kara_word_patch(scratch, txt, f_w, (*sw(w_col), w_a), ang)
                        self._composite_clamped(static_roi, wp, int(cxw - wp.width * 0.5) - rx0, int(cy - wp.height * 0.5) - ry0)
                    x += tw + gap
            self._kara_static_roi = static_roi
            self._kara_static_key = skey

        patch_sw = self._kara_static_roi.copy()
        pd = ImageDraw.Draw(patch_sw)
        glow_col_sw = (*sw(_lerp_color(accent, (255, 255, 255), 0.48)), 238)
        caret_glow_col_sw = sw(_lerp_color(accent, (255, 255, 255), 0.30))
        caret_bar_sw = (*sw(accent), 255)

        for ri, row in enumerate(rows):
            if (w_idx not in row) and ((w_idx - 1) not in row):
                continue
            row_w = 0
            for j, wi in enumerate(row):
                f_w = self._get_font("black", int(size * _karaoke_scale(wi)))
                row_w += self._measure_text(scratch, words[wi]["word"], f_w)[0]
                if j:
                    row_w += gap
            x = int(W * 0.5 - row_w * 0.5) + px_dx
            cy = top + px_dy + ri * line_h + line_h * 0.5
            for wi in row:
                txt = words[wi]["word"]
                f_w = self._get_font("black", int(size * _karaoke_scale(wi)))
                tw = self._measure_text(scratch, txt, f_w)[0]
                cxw = x + tw * 0.5
                if wi == w_idx:
                    glow = self._kara_word_glow(scratch, txt, f_w, glow_col_sw)
                    self._composite_clamped(patch_sw, glow, int(cxw - glow.width * 0.5) - rx0, int(cy - glow.height * 0.5) - ry0)
                    sh_p = self._kara_word_patch(scratch, txt, f_w, (0, 0, 0, 130), 0.0)
                    self._composite_clamped(patch_sw, sh_p, int(cxw + 1 - sh_p.width * 0.5) - rx0, int(cy + 4 - sh_p.height * 0.5) - ry0)
                    gmask = self._kara_gradient_mask(scratch, txt, f_w)
                    grad = self._shimmer_fill(gmask, anim_t, active_alpha, tone=0.45, swap=True)
                    self._composite_clamped(patch_sw, grad, int(cxw - grad.width * 0.5) - rx0, int(cy - grad.height * 0.5) - ry0)
                    bar_h = int(size * 0.84)
                    bar_w = max(2, int(size * 0.07))
                    bar_x = int(cxw - tw * 0.5 - gap * 0.85 - bar_w)
                    cg = self._kara_caret_glow(bar_w, bar_h, caret_glow_col_sw)
                    self._composite_clamped(patch_sw, cg, int(bar_x + bar_w * 0.5 - cg.width * 0.5) - rx0, int(cy - cg.height * 0.5) - ry0)
                    pd.rounded_rectangle(
                        [bar_x - rx0, int(cy - bar_h * 0.5) - ry0, bar_x + bar_w - rx0, int(cy + bar_h * 0.5) - ry0],
                        radius=bar_w // 2, fill=caret_bar_sw
                    )
                elif wi == w_idx - 1:
                    ang = ((wi * 53) % 9 - 4) * 0.85
                    word_col = _lerp_color(act_col, previous_col, active_u)
                    word_alpha = int(230 - 54 * active_u)
                    sh_p = self._kara_word_patch(scratch, txt, f_w, (0, 0, 0, 120), ang)
                    self._composite_clamped(patch_sw, sh_p, int(cxw + 1 - sh_p.width * 0.5) - rx0, int(cy + 3 - sh_p.height * 0.5) - ry0)
                    wp = self._kara_word_patch(scratch, txt, f_w, (*sw(word_col), word_alpha), ang)
                    self._composite_clamped(patch_sw, wp, int(cxw - wp.width * 0.5) - rx0, int(cy - wp.height * 0.5) - ry0)
                x += tw + gap

        patch_sw = self._apply_beat_chromatic(patch_sw)
        prev = getattr(self, "_kara_dib_prev_box", None)
        if prev is not None and prev != (rx0, ry0, rx1, ry1):
            px0, py0, px1, py1 = prev
            if py0 < ry0:
                view.paste(bg_sw.crop((px0, py0, px1, min(py1, ry0))), (px0, py0))
            if py1 > ry1:
                view.paste(bg_sw.crop((px0, max(py0, ry1), px1, py1)), (px0, max(py0, ry1)))
            cx_top, cx_bot = max(py0, ry0), min(py1, ry1)
            if cx_bot > cx_top:
                if px0 < rx0:
                    view.paste(bg_sw.crop((px0, cx_top, min(px1, rx0), cx_bot)), (px0, cx_top))
                if px1 > rx1:
                    view.paste(bg_sw.crop((max(px0, rx1), cx_top, px1, cx_bot)), (max(px0, rx1), cx_top))
        view.paste(patch_sw, (rx0, ry0))
        self._kara_dib_prev_box = (rx0, ry0, rx1, ry1)
        self._kara_view_ref = view

    def _render_karaoke_scene(self, img, words, w_idx, w_u, anim_t, accent, sec, text_col, album_art=None):
        """Poster karaoke: black-weight wrapped line on blurred album colour, active word lit + caret."""
        W, H = img.size
        stage_bg = self._stage_background(W, H, accent, sec, "Karaoke", album_art)
        if not words:
            img.paste(stage_bg, (0, 0))
            return img
        w_idx = max(0, min(len(words) - 1, w_idx))
        scratch = ImageDraw.Draw(Image.new("RGBA", (2, 2)))
        size, rows, line_h, gap, top, hint_rect = self._kara_prepare_line(scratch, W, H, words, self.font_scale)
        rx0, ry0, rx1, ry1 = hint_rect

        previous_col = _lerp_color((150, 153, 174), accent, 0.12)
        upcoming_col = _lerp_color((240, 232, 245), accent, 0.12)
        active_u = w_u * w_u * (3.0 - 2.0 * w_u)
        act_col = _lerp_color(_lerp_color(accent, (255, 255, 255), 0.10), (255, 255, 255), 0.52 * active_u)
        active_alpha = int(220 + 35 * active_u)

        def _karaoke_scale(wi):
            if wi == w_idx:
                return 1.04 + 0.08 * active_u
            if wi == w_idx - 1:
                return 1.08 - 0.12 * active_u
            return 0.96

        line_txt = " ".join(w["word"] for w in words)
        skey = ("rgba", W, H, tuple(accent), tuple(sec), tuple(text_col), id(stage_bg), line_txt, w_idx, round(self.font_scale, 3))
        if getattr(self, "_kara_rgba_static_key", None) != skey or getattr(self, "_kara_rgba_static_roi", None) is None:
            static_roi = stage_bg.crop((rx0, ry0, rx1, ry1))
            for ri, row in enumerate(rows):
                row_w = 0
                for j, wi in enumerate(row):
                    f_w = self._get_font("black", int(size * _karaoke_scale(wi)))
                    row_w += self._measure_text(scratch, words[wi]["word"], f_w)[0]
                    if j:
                        row_w += gap
                x = int(W * 0.5 - row_w * 0.5)
                cy = top + ri * line_h + line_h * 0.5
                for wi in row:
                    txt = words[wi]["word"]
                    f_w = self._get_font("black", int(size * _karaoke_scale(wi)))
                    tw = self._measure_text(scratch, txt, f_w)[0]
                    if wi < w_idx - 1 or wi > w_idx:
                        cxw = x + tw * 0.5
                        ang = ((wi * 53) % 9 - 4) * 0.85
                        is_prev = wi < w_idx
                        w_col = previous_col if is_prev else upcoming_col
                        w_a = 176 if is_prev else 224
                        sp = self._kara_word_patch(scratch, txt, f_w, (0, 0, 0, 120), ang)
                        self._composite_clamped(static_roi, sp, int(cxw + 1 - sp.width * 0.5) - rx0, int(cy + 3 - sp.height * 0.5) - ry0)
                        wp = self._kara_word_patch(scratch, txt, f_w, (*w_col, w_a), ang)
                        self._composite_clamped(static_roi, wp, int(cxw - wp.width * 0.5) - rx0, int(cy - wp.height * 0.5) - ry0)
                    x += tw + gap
            self._kara_rgba_static_roi = static_roi
            self._kara_rgba_static_key = skey

        patch = self._kara_rgba_static_roi.copy()
        pd = ImageDraw.Draw(patch)
        glow_col = (*_lerp_color(accent, (255, 255, 255), 0.48), 238)
        caret_glow_col = _lerp_color(accent, (255, 255, 255), 0.30)

        for ri, row in enumerate(rows):
            if (w_idx not in row) and ((w_idx - 1) not in row):
                continue
            row_w = 0
            for j, wi in enumerate(row):
                f_w = self._get_font("black", int(size * _karaoke_scale(wi)))
                row_w += self._measure_text(scratch, words[wi]["word"], f_w)[0]
                if j:
                    row_w += gap
            x = int(W * 0.5 - row_w * 0.5)
            cy = top + ri * line_h + line_h * 0.5
            for wi in row:
                txt = words[wi]["word"]
                f_w = self._get_font("black", int(size * _karaoke_scale(wi)))
                tw = self._measure_text(scratch, txt, f_w)[0]
                cxw = x + tw * 0.5
                if wi == w_idx:
                    glow = self._kara_word_glow(scratch, txt, f_w, glow_col)
                    self._composite_clamped(patch, glow, int(cxw - glow.width * 0.5) - rx0, int(cy - glow.height * 0.5) - ry0)
                    sh_p = self._kara_word_patch(scratch, txt, f_w, (0, 0, 0, 130), 0.0)
                    self._composite_clamped(patch, sh_p, int(cxw + 1 - sh_p.width * 0.5) - rx0, int(cy + 4 - sh_p.height * 0.5) - ry0)
                    gmask = self._kara_gradient_mask(scratch, txt, f_w)
                    grad = self._shimmer_fill(gmask, anim_t, active_alpha, tone=0.45)
                    self._composite_clamped(patch, grad, int(cxw - grad.width * 0.5) - rx0, int(cy - grad.height * 0.5) - ry0)
                    bar_h = int(size * 0.84)
                    bar_w = max(2, int(size * 0.07))
                    bar_x = int(cxw - tw * 0.5 - gap * 0.85 - bar_w)
                    cg = self._kara_caret_glow(bar_w, bar_h, caret_glow_col)
                    self._composite_clamped(patch, cg, int(bar_x + bar_w * 0.5 - cg.width * 0.5) - rx0, int(cy - cg.height * 0.5) - ry0)
                    pd.rounded_rectangle(
                        [bar_x - rx0, int(cy - bar_h * 0.5) - ry0, bar_x + bar_w - rx0, int(cy + bar_h * 0.5) - ry0],
                        radius=bar_w // 2, fill=(*accent, 255)
                    )
                elif wi == w_idx - 1:
                    ang = ((wi * 53) % 9 - 4) * 0.85
                    word_col = _lerp_color(act_col, previous_col, active_u)
                    word_alpha = int(230 - 54 * active_u)
                    sh_p = self._kara_word_patch(scratch, txt, f_w, (0, 0, 0, 120), ang)
                    self._composite_clamped(patch, sh_p, int(cxw + 1 - sh_p.width * 0.5) - rx0, int(cy + 3 - sh_p.height * 0.5) - ry0)
                    wp = self._kara_word_patch(scratch, txt, f_w, (*word_col, word_alpha), ang)
                    self._composite_clamped(patch, wp, int(cxw - wp.width * 0.5) - rx0, int(cy - wp.height * 0.5) - ry0)
                x += tw + gap

        img.paste(stage_bg, (0, 0))
        img.paste(patch, (rx0, ry0))
        self._kara_hint_rect = hint_rect
        self._frame_hint = (id(img), hint_rect, id(stage_bg))
        return img

    # Black sheet opacity for Lyrics Cutout, and how much an upcoming (not yet sung) word is cut.
    _CUTOUT_SHEET_A = 238
    _CUTOUT_UPCOMING = 105

    def _cutout_word_mask(self, word: str, font, size: int):
        """Tight L mask of one word in the cutout font (complex scripts go through the shaper)."""
        scratch = ImageDraw.Draw(Image.new("L", (2, 2)))
        ox, oy, tw, th, is_sh, used = self._text_box(scratch, word, font)
        m = shape_render_mask(word, size, font_is_bold(font)) if needs_complex_shaping(word) else None
        if m is None:
            m = Image.new("L", (max(1, int(tw)), max(1, int(th))), 0)
            ImageDraw.Draw(m).text((0 if is_sh else -ox, 0 if is_sh else -oy), word, font=used, fill=255)
        return m

    def _render_cutout_scene(self, img, lyrics, idx, w_idx, eff_pos, title, artist):
        """Lyrics Cutout: near-opaque black sheet with the lyric line punched through to the cover.

        Sung and active words are fully transparent (the album cover shows at full strength);
        upcoming words are only partly cut, so the line reads ahead without competing. Lines
        without word timings are cut whole. Between lines the track title is cut instead.
        """
        W, H = img.size
        s = self.font_scale
        in_gap = (not lyrics) or idx < 0 or idx >= len(lyrics) or self._in_instrumental_gap(lyrics, idx, eff_pos)

        tokens = []  # (text, cut 0..255, is_active)
        if in_gap:
            label = (title or "").strip()
            tokens = [(t, 200, False) for t in label.split()] if label else []
            w_u = 1.0
            base_size = int(64 * s)
        else:
            line = lyrics[idx]
            words = line.get("words") or []
            w_u = 1.0
            if words:
                wi = max(-1, min(len(words) - 1, w_idx))
                if 0 <= wi < len(words):
                    cw = words[wi]
                    w_u = max(0.0, min(1.0, (eff_pos - cw["start"]) / max(0.10, min(0.22, cw["end"] - cw["start"]))))
                for i, w in enumerate(words):
                    if i < wi:
                        tokens.append((w["word"], 255, False))
                    elif i == wi:
                        cut = int(self._CUTOUT_UPCOMING + (255 - self._CUTOUT_UPCOMING) * _ease_out_cubic(w_u))
                        tokens.append((w["word"], cut, True))
                    else:
                        tokens.append((w["word"], self._CUTOUT_UPCOMING, False))
            else:
                tokens = [(t, 255, False) for t in str(line.get("text", "")).split()]
            base_size = int(112 * s)

        key = (W, H, round(s, 3), tuple(tokens), in_gap)
        if getattr(self, "_cutout_key", None) == key and getattr(self, "_cutout_sheet", None) is not None:
            img.alpha_composite(self._cutout_sheet)
            return img

        sheet_a = self._CUTOUT_SHEET_A
        cut = Image.new("L", (W, H), 0)
        if tokens:
            # Fit: shrink until the line wraps into at most 3 rows inside the safe area.
            scratch = ImageDraw.Draw(Image.new("L", (2, 2)))
            max_w, max_h = W * 0.84, H * 0.62
            size = base_size
            while True:
                font = self._get_font("black", size)
                space = max(6, int(size * 0.26))
                widths = [self._measure_text(scratch, t, self._safe_font(font, t))[0] for t, _, _ in tokens]
                rows, cur, cur_w = [], [], 0
                for i, wdt in enumerate(widths):
                    add = wdt if not cur else wdt + space
                    if cur and cur_w + add > max_w:
                        rows.append(cur)
                        cur, cur_w = [i], wdt
                    else:
                        cur.append(i)
                        cur_w += add
                if cur:
                    rows.append(cur)
                line_h = int(size * 1.12)
                if (len(rows) <= 3 and len(rows) * line_h <= max_h and max(widths) <= max_w) or size <= 26:
                    break
                size = max(26, int(size * 0.9))

            y = int(H * 0.5 - len(rows) * line_h * 0.5)
            for row in rows:
                row_w = sum(widths[i] for i in row) + space * (len(row) - 1)
                x = int(W * 0.5 - row_w * 0.5)
                for i in row:
                    txt, amt, is_act = tokens[i]
                    m = self._cutout_word_mask(txt, self._safe_font(font, txt), size)
                    if amt < 255:
                        m = m.point(lambda p, a=amt: p * a // 255)
                    cut.paste(ImageChops.lighter(cut.crop((x, y, x + m.width, y + m.height)), m), (x, y))
                    x += widths[i] + space
                y += line_h
            cut = cut.filter(ImageFilter.GaussianBlur(0.6))

        alpha = cut.point(lambda p: sheet_a * (255 - p) // 255)
        sheet = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sheet.putalpha(alpha)
        self._cutout_key = key
        self._cutout_sheet = sheet
        img.alpha_composite(sheet)
        return img

    def _render_frame(
        self, lyrics, flat_words, l_status, style, idx, w_idx, g_idx, eff_pos, anim_t,
        status, title, artist, accent, sec, text_col, click_through, album_art=None
    ):
        W, H = self.OVERLAY_W, self.OVERLAY_H
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        s = self.font_scale

        if not click_through and not self._is_fullscreen_style(style):
            d.rounded_rectangle([8, 8, W - 9, H - 9], radius=22, fill=(14, 17, 26, 145), outline=(*accent, 215), width=2)
            d.text((24, 16), "DRAG CENTER STAGE TO POSITION  •  Lock Click-Through in Hub when done", font=self._font_cache["small"], fill=(220, 225, 235, 225))

        if status == "Idle" or not title or title in _NO_MEDIA_TITLES:
            if not click_through and not self._is_fullscreen_style(style):
                self._draw_centered_with_shadow(d, H // 2 - 18, "SoulsLights Lyrics Stage — Ready for Music", self._font_cache["sub"], (205, 212, 225, 215), canvas_img=img)
            return img

        # Lyrics Cutout: the backdrop lays the album cover over the desktop; this frame is a black
        # sheet over it with the lyric text punched through, so the type shows the cover art.
        if style == "Lyrics Cutout" or getattr(self.backdrop_engine, "backdrop_style", "") == "Lyrics Cutout":
            return self._render_cutout_scene(img, lyrics, idx, w_idx, eff_pos, title, artist)

        # Bloom keeps its own scene through intros, gaps and missing lyrics (title card).
        if style == "Bloom":
            return self._bloom().render_rgba(
                W, H, flat_words if lyrics else [], eff_pos, anim_t, title, artist, album_art,
                accent, sec, self.font_scale, text_color=text_col)

        # Book keeps its page through intros, gaps and missing lyrics (title printed as the lyric).
        if style == "Book":
            return self._book().render_rgba(
                W, H, flat_words if lyrics else [], eff_pos, anim_t, title, artist, album_art,
                accent, sec, self.font_scale, text_color=text_col)

        # Creative Audio-Reactive Visualizer whenever no lyrics are being sung (instrumental tracks, intros, & interludes!)
        if not lyrics or idx < 0 or self._in_instrumental_gap(lyrics, idx, eff_pos):
            return self._render_no_lyrics_visualizer(
                img, d, lyrics, idx, eff_pos, anim_t, l_status, title, artist, accent, sec, text_col,
                style=style, album_art=album_art
            )

        curr_line = lyrics[idx]
        prev_text = lyrics[idx - 1]["text"] if idx > 0 else ""
        next_text = lyrics[idx + 1]["text"] if idx + 1 < len(lyrics) else ""
        words = curr_line.get("words", [])

        f_sub = self._font_cache["sub"]
        f_sm = self._font_cache["small"]
        f_code = self._font_cache["code"]
        f_emj = self._font_cache["emoji"]

        act_col = (*accent, 255)
        done_col = (*text_col, 248)
        todo_col = (205, 212, 224, 170)

        w_u = 0.0
        if words and 0 <= w_idx < len(words):
            cw = words[w_idx]
            w_u = max(0.0, min(1.0, (eff_pos - cw["start"]) / max(0.12, cw["end"] - cw["start"])))

        # ---- 1. FISHEYE / FISHEYE VISUAL (Real C spherical barrel MESH warp + randomized swipes!) ----
        if style in ("Fisheye", "Fisheye Visual") and flat_words:
            warped, ox, oy = self._render_fisheye(
                lyrics, idx, w_idx, w_u, eff_pos, anim_t, accent, sec, text_col, show_icons=("Visual" in style)
            )
            img.alpha_composite(warped, (ox, oy))
            return img

        # ---- 2. CONSTELLATION ----
        if style == "Constellation" and flat_words:
            if not self._bg_stars:
                self._init_constellation_sky(W, H, title)
            sub_img, drect = self._render_constellation_dirty(
                flat_words, g_idx, eff_pos, anim_t, accent, sec, text_col
            )
            img.alpha_composite(sub_img, (drect[0], drect[1]))
            return img

        # ---- 3. VISUAL (1:1 Verci vertical word stack + floating monochrome/accent icon beside active word) ----
        if style == "Visual" and flat_words:
            glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_layer)
            gi_v = max(0, g_idx if g_idx >= 0 else 0)
            cur_fw = flat_words[gi_v]
            pop_u = _ease_out_cubic(min(1.0, max(0.0, (eff_pos - cur_fw["start"]) / 0.14)))
            glide = int(16 * (1.0 - pop_u))

            # Stack: prev word (-1), active word (0), next1 (+1), next2 (+2)
            slots = [(-1, -int(62 * s), 30, 145), (0, 0, 54, 255), (1, int(62 * s), 30, 155), (2, int(108 * s), 24, 95)]
            for rel_off, dy, pt_base, alpha in slots:
                wi_g = gi_v + rel_off
                if wi_g < 0 or wi_g >= len(flat_words):
                    continue
                fw = flat_words[wi_g]
                w_txt = fw["word"]
                ico = _word_icon(w_txt) or fw.get("icon")
                is_act = (rel_off == 0)
                pt = int((pt_base + (6 * pop_u if is_act else 0)) * s)
                f_v = self._safe_font(self._get_font("bold" if rel_off <= 0 else "reg", pt), w_txt)
                fe_v = self._get_font("emoji", int(pt * 0.85)) if (ico and self._font_paths.get("emoji")) else None
                yy = H // 2 + dy + glide

                ox, oy, tw, th, is_sh, _ = self._text_box(d, w_txt, f_v)
                iw = self._icon_width(d, ico, fe_v)
                gap_i = 12 if iw else 0
                tot_w = tw + iw + gap_i
                # Icon on LEFT side of word (matching Verci video & Pic 2)
                x0 = int(W * 0.5 - tot_w * 0.5)
                tx = x0 + iw + gap_i - (0 if is_sh else ox)
                ty = int(yy - th * 0.5 - (0 if is_sh else oy))

                col = (255, 255, 255, alpha) if is_act else ((*text_col, alpha) if rel_off < 0 else (215, 222, 236, alpha))
                if is_act:
                    sustain_glow = 0.72 + 0.28 * (0.5 + 0.5 * math.sin(anim_t * 3.5)) * (0.4 + 0.6 * w_u)
                    self._stamp_text(glow_layer, gd, tx, ty, w_txt, f_v, (*accent, int(236 * pop_u * sustain_glow)))
                if is_act:
                    self._stamp_shimmer(img, tx, ty, w_txt, f_v, alpha, anim_t, shadow_alpha=215)
                else:
                    self._draw_text_shadow(d, tx, ty, w_txt, f_v, col, shadow_alpha=155, canvas_img=img)
                if iw and fe_v:
                    patch = self._get_tinted_icon(ico, fe_v, accent, is_active=is_act, text_rgb=text_col)
                    if patch is not None:
                        ey = int(yy - patch.height * 0.5) + (int(-4 * math.sin(anim_t * 7.0)) if is_act else 0)
                        self._stamp_icon(img, x0, ey, ico, fe_v, accent, is_active=is_act, alpha_mul=alpha / 255.0, text_rgb=text_col)
            return _glow_under(glow_layer, img, 13)

        # ---- 4. BRANCHES (1:1 Verci horizontal wave + vertical pin stems & word labels) ----
        if style == "Branches":
            glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_layer)
            y_base = int(H * 0.52)
            margin = max(140, int(W * 0.14))
            span = W - 2 * margin
            n = max(1, len(words))

            # Build dense smooth sine curve across whole line
            curve_pts = []
            steps = max(48, n * 12)
            for si in range(steps + 1):
                u = si / steps
                cx_p = margin + span * u
                cy_p = y_base + 24.0 * math.sin(u * math.pi * 2.2 + idx * 1.1) + 8.0 * math.sin(anim_t * 1.6 + u * 4.0)
                curve_pts.append((cx_p, cy_p))
            d.line(curve_pts, fill=(195, 210, 225, 115), width=2)

            prog_u = 0.0
            if n > 1 and w_idx >= 0:
                sm_u = w_u * w_u * (3.0 - 2.0 * w_u)
                prog_u = min(1.0, (w_idx + sm_u) / max(1, n - 1))
            elif w_idx >= 0:
                prog_u = w_u * w_u * (3.0 - 2.0 * w_u)

            lit_end = max(1, int(prog_u * steps))
            lit_curve = curve_pts[: lit_end + 1]
            if len(lit_curve) > 1:
                d.line(lit_curve, fill=(245, 250, 255, 235), width=2)
                gd.line(lit_curve, fill=(*accent, 185), width=5)
            # Glowing star tip on the curve
            tip_x, tip_y = curve_pts[min(steps, lit_end)]
            d.ellipse([tip_x - 4, tip_y - 4, tip_x + 4, tip_y + 4], fill=(255, 255, 255, 255))
            gd.ellipse([tip_x - 8, tip_y - 8, tip_x + 8, tip_y + 8], fill=(*accent, 220))

            # Vertical pin stems alternating up & down
            for i in range(n):
                u_i = i / max(1, n - 1) if n > 1 else 0.5
                si_i = min(steps, int(u_i * steps))
                nx, ny = int(curve_pts[si_i][0]), int(curve_pts[si_i][1])
                dir_y = -1 if i % 2 == 0 else 1
                stem_h = int((56 + 22 * ((i * 3) % 2)) * s)
                wy = ny + dir_y * stem_h
                lit = (w_idx >= 0 and i <= w_idx)
                is_cur = (i == w_idx)
                stem_col = (240, 248, 255, 215) if lit else (195, 210, 225, 85)
                d.line([(nx, ny), (nx, wy)], fill=stem_col, width=1)
                r = 5 if is_cur else (4 if lit else 3)
                d.ellipse([nx - r, wy - r, nx + r, wy + r], fill=(255, 255, 255, 255) if is_cur else ((*accent, 225) if lit else (180, 195, 215, 115)))
                f_b = self._get_font("bold" if is_cur else "reg", int((28 if is_cur else 21) * s))
                col = (255, 255, 255, 255) if is_cur else ((230, 240, 250, 220) if lit else (190, 205, 220, 130))
                self._draw_word_with_opt_icon(
                    img, d, nx, wy + dir_y * int(22 * s), words[i]["word"], f_b, col, shadow_a=185,
                    glow_draw=gd if is_cur else None, glow_col=(*accent, 210) if is_cur else None,
                    glow_img=glow_layer, shimmer_t=anim_t if is_cur else None
                )

            return _glow_under(glow_layer, img, 9)

        # ---- 5. CODESTYLE / CODESTYLE VISUAL (1:1 floating Verci code syntax, no dark window box) ----
        if style in ("Codestyle", "Codestyle Visual"):
            show_ico = ("Visual" in style)
            f_prev = self._get_font("mono", int(18 * s))
            f_ctx = self._get_font("mono", int(24 * s))

            # Line 1: subtle blurred previous lyric context
            if prev_text:
                pt = prev_text[:48]
                fp_u = self._safe_font(f_prev, pt)
                tw_p, _ = self._measure_text(d, pt, fp_u)
                self._stamp_text(img, d, (W - tw_p) // 2, int(H * 0.34), pt, fp_u, (185, 198, 220, 105))

            # Line 2: Verci dot/call notation of words leading up to active word (e.g. till.the(road) / till(the))
            ctx_words = [w["word"] for w in words[: max(0, w_idx)]] if w_idx > 0 else []
            if ctx_words:
                if len(ctx_words) == 1:
                    ctx_str = f"{ctx_words[0]}()"
                elif len(ctx_words) == 2:
                    ctx_str = f"{ctx_words[0]}({ctx_words[1]})"
                else:
                    ctx_str = ".".join(ctx_words[:-1]) + f"({ctx_words[-1]})"
                fc_u = self._safe_font(f_ctx, ctx_str)
                tw_c, _ = self._measure_text(d, ctx_str, fc_u)
                self._stamp_text(img, d, (W - tw_c) // 2, int(H * 0.42), ctx_str, fc_u, (195, 208, 232, 185))

            # Line 3: Active token + blinking RED cursor block
            cur_typed = ""
            cur_ico = None
            if words and 0 <= w_idx < len(words):
                cw = words[w_idx]["word"]
                n_chars = max(1, int(math.ceil(len(cw) * min(1.0, 0.10 + 0.90 * (w_u ** 0.92)))))
                cur_typed = cw[:n_chars]
                cur_ico = (_word_icon(cw) or words[w_idx].get("icon")) if show_ico else None

            ty = int(H * 0.53)
            if show_ico:
                # "[icon] // word █"
                prefix = "// "
                display_str = prefix + cur_typed
                fd_u = self._safe_font(f_code, display_str)
                tw_d, th_d = self._measure_text(d, display_str, fd_u)
                em_f = self._font_cache.get("emoji_compact")
                iw = self._icon_width(d, cur_ico, em_f) if (cur_ico and em_f) else 0
                tot_w = (iw + 8 if iw else 0) + tw_d + 16
                sx = (W - tot_w) // 2
                if iw and em_f:
                    patch = self._get_tinted_icon(cur_ico, em_f, accent, True, text_rgb=text_col)
                    if patch is not None:
                        self._stamp_icon(img, sx, ty + th_d // 2 - patch.height // 2, cur_ico, em_f, accent, True, text_rgb=text_col)
                    sx += iw + 8
                glow_text = display_str
                glow_col = (*accent, 118)
                cx = sx + tw_d + 5
            else:
                # "word █" in electric blue monospace
                fd_u = self._safe_font(f_code, cur_typed)
                tw_d, th_d = self._measure_text(d, cur_typed, fd_u)
                sx = (W - tw_d - 16) // 2
                glow_text = cur_typed
                glow_col = (65, 150, 255, 150)
                cx = sx + tw_d + 5

            cur_a = int(145 + 110 * (0.5 + 0.5 * math.sin(anim_t * 10.0)))
            code_glow = Image.new("RGBA", (max(1, tw_d + 32), max(1, th_d + 20)), (0, 0, 0, 0))
            glow_draw = ImageDraw.Draw(code_glow)
            glow_draw.text((12, 8), glow_text, font=fd_u, fill=glow_col)
            glow_draw.rounded_rectangle([tw_d + 15, 8, tw_d + 30, th_d + 12], radius=4, fill=(239, 68, 68, 110))
            code_glow = code_glow.filter(ImageFilter.GaussianBlur(radius=max(4, int(9 * s))))
            self._composite_clamped(img, code_glow, sx - 12, ty - 8)
            if show_ico:
                # Keep the "// " comment prefix plain; only the sung token shimmers.
                self._draw_text_shadow(d, sx, ty, prefix, fd_u, (240, 246, 255, 245), shadow_alpha=185, canvas_img=img)
                tok_x = sx + int(round(fd_u.getlength(prefix)))
                self._stamp_shimmer(img, tok_x, ty, cur_typed, fd_u, 245, anim_t, shadow_alpha=185)
            else:
                self._stamp_shimmer(img, sx, ty, cur_typed, fd_u, 255, anim_t, shadow_alpha=195)
            d.rectangle([cx, ty + 2, cx + 11, ty + th_d + 2], fill=(239, 68, 68, cur_a))
            return img

        # ---- 6. FLASHBANG / FLASHBANG VISUAL ----
        if style in ("Flashbang", "Flashbang Visual") and flat_words:
            glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_layer)
            show_ico = ("Visual" in style)
            flash_k = max(0.0, 1.0 - w_u * 2.0) if w_idx >= 0 else 0.0
            pop_scale = 1.0 + 0.36 * (flash_k ** 1.4)
            gi = max(0, g_idx)
            wobj = flat_words[gi]

            shake_x = int(5.0 * flash_k * math.sin(anim_t * 58.0))
            shake_y = int(4.0 * flash_k * math.cos(anim_t * 47.0))

            if prev_text:
                self._draw_centered_with_shadow(d, int(H * 0.24), prev_text[:60], f_sub, (180, 190, 210, 115), canvas_img=img)

            f_flash = self._get_font("bold", int(68 * s * pop_scale))
            ico = (_word_icon(wobj["word"]) or wobj.get("icon")) if show_ico else None
            f_em = self._get_font("emoji", int(56 * s * pop_scale)) if (ico and self._font_paths.get("emoji")) else None

            if flash_k > 0.02:
                prog = 1.0 - flash_k
                rx, ry = int(120 + 220 * prog), int(48 + 95 * prog)
                d.ellipse([W // 2 - rx, H // 2 - ry, W // 2 + rx, H // 2 + ry], outline=(255, 255, 255, int(195 * flash_k)), width=2)
                gd.ellipse([W // 2 - 200, H // 2 - 64, W // 2 + 200, H // 2 + 64], fill=(*accent, int(175 * flash_k)))
                for spk in range(10):
                    ang = spk * (2.0 * math.pi / 10.0) + gi * 0.7
                    dist = 45 + 165 * prog
                    spx = int(W * 0.5 + math.cos(ang) * dist * 1.4)
                    spy = int(H * 0.49 + math.sin(ang) * dist * 0.65)
                    d.ellipse([spx - 3, spy - 3, spx + 3, spy + 3], fill=(255, 250, 220, int(230 * flash_k)))

            word_col = _lerp_color(text_col, accent, 1.0 - flash_k * 0.75)
            self._draw_word_with_opt_icon(
                img, d, W * 0.5 + shake_x, H * 0.49 + shake_y, wobj["word"], f_flash, (*word_col, 255),
                ico=ico, emoji_font=f_em, accent_rgb=accent, is_active=True,
                shadow_a=235, glow_draw=gd, glow_col=(255, 255, 255, int(185 + 70 * flash_k)), glow_img=glow_layer,
                shimmer_t=anim_t, shimmer_tone=0.85 * flash_k, text_rgb=text_col
            )
            if next_text:
                self._draw_centered_with_shadow(d, int(H * 0.70), next_text[:60], f_sub, (190, 200, 215, 135), canvas_img=img)
            return _glow_under(glow_layer, img, 19)

        # ---- 6b. SHIP (1:1 Verci 3D drifting wall: words land progressively with centered white focus pill) ----
        if style == "Ship":
            wall = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            wd = ImageDraw.Draw(wall)
            drift_x = int(20.0 * math.sin(anim_t * 0.65))
            drift_y = int(10.0 * math.cos(anim_t * 0.50))
            act_i = max(0, w_idx)
            pop_u = _ease_out_back(min(1.0, w_u * 2.5)) if w_idx >= 0 else 1.0
            slide_up = int(28.0 * (1.0 - min(1.0, pop_u)))

            # Stack prev 3 words above -> active word at center in white highlight block -> next 2 below
            center_y = H // 2 + drift_y
            cx_wall = W // 2 + drift_x
            offsets = [(-3, -int(116 * s), 20, 115), (-2, -int(84 * s), 25, 165), (-1, -int(52 * s), 30, 210),
                       (0, 0, 42, 255), (1, int(52 * s), 26, 145), (2, int(84 * s), 22, 95)]
            for rel_o, dy, pt_b, alpha in offsets:
                wi = act_i + rel_o
                if wi < 0 or wi >= len(words):
                    continue
                w_txt = words[wi]["word"]
                # Subtle horizontal 3D perspective skew along the wall depth
                depth_dx = int(rel_o * -10.0 * math.sin(anim_t * 0.55) * s)
                yy = center_y + dy + (slide_up // 2 if rel_o != 0 else 0)
                xx = cx_wall + depth_dx
                if rel_o == 0:
                    hold_breathe = 1.0 + 0.03 * math.sin(anim_t * 3.2) * w_u
                    f_ship = self._safe_font(self._get_font("bold", int(pt_b * s * (0.86 + 0.14 * pop_u) * hold_breathe)), w_txt)
                    ox, oy, tw, th, is_sh, _ = self._text_box(wd, w_txt, f_ship)
                    tx = int(xx - tw * 0.5 - (0 if is_sh else ox))
                    ty = int(yy - th * 0.5 - (0 if is_sh else oy))
                    px0 = int(xx - tw * 0.5 - 14)
                    py0 = int(yy - th * 0.5 - 8)
                    halo = Image.new("RGBA", (tw + 52, th + 36), (0, 0, 0, 0))
                    ImageDraw.Draw(halo).rounded_rectangle([2, 2, tw + 50, th + 34], radius=18, fill=(*accent, 112))
                    halo = halo.filter(ImageFilter.GaussianBlur(radius=max(12, int(20 * s))))
                    self._composite_clamped(wall, halo, px0 - 12, py0 - 10)
                    wd = ImageDraw.Draw(wall)
                    wd.rounded_rectangle([px0, py0, px0 + tw + 28, py0 + th + 16], radius=6, fill=(244, 247, 255, 248))
                    self._stamp_shimmer(wall, tx, ty, w_txt, f_ship, 255, anim_t, tone=-0.42)
                else:
                    f_ship = self._safe_font(self._get_font("bold" if rel_o < 0 else "reg", int(pt_b * s)), w_txt)
                    ox, oy, tw, th, is_sh, _ = self._text_box(wd, w_txt, f_ship)
                    tx = int(xx - tw * 0.5 - (0 if is_sh else ox))
                    ty = int(yy - th * 0.5 - (0 if is_sh else oy))
                    self._draw_text_shadow(wd, tx, ty, w_txt, f_ship, (235, 242, 252, alpha), shadow_alpha=175, canvas_img=wall)
            tilt = 2.8 * math.sin(anim_t * 0.48)
            if abs(tilt) > 0.2:
                wall = _rotate_content(wall, tilt, Image.Resampling.BILINEAR)
            return wall

        # ---- 6c. WEB (Whole 360° scalloped web + centered chrome spider + Constellation-style glowing sung connections) ----
        if style == "Web":
            glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_layer)

            cx, cy = W // 2, H // 2
            max_r = min(W * 0.42, H * 0.44)
            rot = anim_t * 0.08
            n_spokes = 12
            spoke_angles = [rot + k * (2.0 * math.pi / n_spokes) for k in range(n_spokes)]

            # Whole 360-degree radial silk spokes
            for ang in spoke_angles:
                d.line(
                    [(cx, cy), (cx + math.cos(ang) * max_r, cy + math.sin(ang) * max_r)],
                    fill=(225, 232, 246, 86), width=1
                )

            # 5 concentric whole-circle inward-scalloped silk web rings + node pearls
            sub_segs = 8
            for ring_k in (0.22, 0.41, 0.60, 0.80, 1.0):
                rr = max_r * ring_k
                ring_xy = []
                for k in range(n_spokes):
                    a0 = spoke_angles[k]
                    a1 = spoke_angles[(k + 1) % n_spokes]
                    if a1 < a0:
                        a1 += 2.0 * math.pi
                    for si in range(sub_segs):
                        u = si / sub_segs
                        ang = a0 + (a1 - a0) * u
                        sag = 1.0 - 0.13 * (4.0 * u * (1.0 - u))
                        ring_xy.append((cx + math.cos(ang) * rr * sag, cy + math.sin(ang) * rr * sag))
                ring_xy.append(ring_xy[0])
                d.line(ring_xy, fill=(230, 238, 250, int(54 + 38 * ring_k)), width=1)
                for ang in spoke_angles:
                    ix = int(cx + math.cos(ang) * rr)
                    iy = int(cy + math.sin(ang) * rr)
                    d.ellipse([ix - 2, iy - 2, ix + 2, iy + 2], fill=(240, 245, 255, int(75 + 35 * ring_k)))

            # Place words cleanly around the whole 360-degree web (clear of center spider)
            n_w = max(1, len(words))
            node_coords = []
            for wi in range(n_w):
                ang = rot + wi * (2.0 * math.pi / n_w) - math.pi * 0.5
                rad = max_r * (0.78 if wi % 2 == 0 else 0.58)
                nx = max(108, min(W - 108, int(cx + math.cos(ang) * rad)))
                ny = max(62, min(H - 58, int(cy + math.sin(ang) * rad)))
                node_coords.append((nx, ny, ang))

            # Constellation-style glowing silk connections across already-sung words -> active word!
            shoot_u = _ease_out_cubic(min(1.0, w_u / 0.35)) if w_idx >= 0 else 1.0
            for i in range(len(node_coords) - 1):
                xa, ya, _ = node_coords[i]
                xb, yb, _ = node_coords[i + 1]
                if w_idx >= 0 and i < w_idx - 1:
                    # Already-sung connection: glowing accent + white silk beam
                    gd.line([(xa, ya), (xb, yb)], fill=(*accent, 195), width=7)
                    d.line([(xa, ya), (xb, yb)], fill=(*accent, 215), width=3)
                    d.line([(xa, ya), (xb, yb)], fill=(255, 252, 245, 235), width=1)
                elif w_idx >= 1 and i == w_idx - 1:
                    # Travelling silk-constellation beam from previous word to active word
                    d.line([(xa, ya), (xb, yb)], fill=(205, 215, 235, 65), width=1)
                    mx = int(xa + (xb - xa) * shoot_u)
                    my = int(ya + (yb - ya) * shoot_u)
                    if shoot_u > 0.02:
                        gd.line([(xa, ya), (mx, my)], fill=(*accent, 225), width=8)
                        d.line([(xa, ya), (mx, my)], fill=(*accent, 235), width=4)
                        d.line([(xa, ya), (mx, my)], fill=(255, 255, 255, 250), width=2)
                else:
                    # Upcoming silk guide thread
                    d.line([(xa, ya), (xb, yb)], fill=(200, 212, 232, 58), width=1)

            # Giant black-outlined chrome spider centered cleanly on the web
            sp_size = max(108, min(int(H * 0.32), int(146 * min(1.35, s))))
            spider_img = self._get_chrome_spider(sp_size)
            sp_ang_deg = 0.0
            if 0 <= w_idx < len(node_coords):
                ax, ay, aim_ang = node_coords[w_idx]
                sp_ang_deg = -math.degrees(aim_ang + math.pi * 0.5) * 0.25
                # Glowing spider anchor thread + bullseye ring at active word
                gd.line([(cx, cy), (ax, ay)], fill=(255, 255, 255, 130), width=4)
                d.line([(cx, cy), (ax, ay)], fill=(255, 255, 255, 165), width=1)
                r_out = int(11 * min(1.5, s))
                r_in = max(3, int(4 * min(1.5, s)))
                gd.ellipse([ax - r_out, ay - r_out, ax + r_out, ay + r_out], outline=(*accent, 210), width=4)
                d.ellipse([ax - r_out, ay - r_out, ax + r_out, ay + r_out], outline=(255, 255, 255, 245), width=2)
                d.ellipse([ax - r_in, ay - r_in, ax + r_in, ay + r_in], fill=(255, 255, 255, 255))

            sp_rot = spider_img.rotate(sp_ang_deg, resample=Image.Resampling.BILINEAR)
            img.alpha_composite(sp_rot, (cx - sp_rot.width // 2, cy - sp_rot.height // 2))
            d = ImageDraw.Draw(img)

            # Render words at nodes with Constellation-style glow on touched/sung words
            done_tint = _lerp_color(text_col, accent, 0.40)
            for wi, wobj in enumerate(words):
                nx, ny, _ = node_coords[wi]
                is_act = (wi == w_idx)
                is_done = (w_idx >= 0 and wi < w_idx)
                if is_act:
                    f_w = self._get_font("bold", int(30 * min(1.6, s)))
                    self._draw_word_with_opt_icon(
                        img, d, nx, ny - int(22 * min(1.5, s)), wobj["word"], f_w, (255, 255, 255, 255),
                        shadow_a=235, glow_draw=gd, glow_col=(*accent, 238), glow_img=glow_layer,
                        shimmer_t=anim_t
                    )
                elif is_done:
                    d.ellipse([nx - 4, ny - 4, nx + 4, ny + 4], fill=(*accent, 235))
                    gd.ellipse([nx - 8, ny - 8, nx + 8, ny + 8], fill=(*accent, 165))
                    f_w = self._get_font("bold", int(22 * min(1.6, s)))
                    self._draw_word_with_opt_icon(
                        img, d, nx, ny - int(18 * min(1.5, s)), wobj["word"], f_w, (*done_tint, 225),
                        shadow_a=185, glow_draw=gd, glow_col=(*accent, 120), glow_img=glow_layer
                    )
                else:
                    f_w = self._get_font("reg", int(18 * min(1.6, s)))
                    self._draw_word_with_opt_icon(img, d, nx, ny - int(16 * min(1.5, s)), wobj["word"], f_w, (215, 224, 240, 128), shadow_a=135)

            return _glow_under(glow_layer, img, 9)

        # ---- 6d. NATIVE DESIGN (Apple Maps widget + iOS Lock Screen + stacked iMessage bubbles from video) ----
        if style == "Native Design":
            return self._render_native_design_scene(
                img, d, lyrics, idx, w_idx, w_u, eff_pos, anim_t, title, artist,
                lock_screen=False, preview_text=next_text
            )

        # ---- 6e. NEON NOIR (Pitch-black condensation stage + pulsing neon stacked uppercase typography) ----
        if style == "Neon Noir":
            return self._render_neon_noir_scene(
                img, d, words, w_idx, w_u, anim_t, accent, text_col
            )

        # ---- 7. APPLE DESIGN ----
        if style == "Apple Design":
            l_u = _ease_out_cubic(min(1.0, max(0.0, (eff_pos - curr_line["time"]) * 3.8)))
            glide_y = int(16 * (1.0 - l_u))
            pulse_a = int(115 + 35 * (0.5 + 0.5 * math.sin(anim_t * 2.5)))
            d.rounded_rectangle([72, int(H * 0.24), W - 72, int(H * 0.76)], radius=28, fill=(18, 20, 30, 215), outline=(*accent, pulse_a), width=1)
            if prev_text:
                self._draw_centered_with_shadow(d, int(H * 0.30) + glide_y // 2, prev_text[:62], f_sub, (165, 175, 195, int(125 + 25 * (1.0 - l_u))), canvas_img=img)
            self._draw_word_line_kinetic(
                img, d, int(H * 0.50) + glide_y, words, max(0, w_idx), w_u, eff_pos,
                self._get_font("bold", int(38 * s)), f_emj,
                (255, 255, 255, 255), (255, 255, 255, 250), (175, 185, 205, 135),
                accent_rgb=accent, show_icons=False, wave_amp=2.0, active_lift=6.0, active_pop=False, anim_t=anim_t
            )
            if next_text:
                self._draw_centered_with_shadow(d, int(H * 0.65) + glide_y // 2, next_text[:62], f_sub, (185, 195, 215, 165), canvas_img=img)
            return img

        # ---- 7c. KARAOKE (poster black-weight line on blurred album colour) ----
        if style == "Karaoke":
            return self._render_karaoke_scene(img, words, w_idx, w_u, anim_t, accent, sec, text_col, album_art)

        # ---- 8. MINIMAL ----
        l_u = _ease_out_cubic(min(1.0, max(0.0, (eff_pos - curr_line["time"]) * 4.0)))
        tw, th = self._measure_text(d, curr_line["text"], f_sub)
        f_use = f_sub if tw <= W - 120 else f_sm
        tw, th = self._measure_text(d, curr_line["text"], f_use)
        pad_x, pad_y = 34, 18
        rx0 = max(24, (W - tw) // 2 - pad_x)
        rx1 = min(W - 24, (W + tw) // 2 + pad_x)
        ry0 = (H - th) // 2 - pad_y + int(12 * (1.0 - l_u))
        ry1 = ry0 + th + pad_y * 2
        d.rounded_rectangle([rx0, ry0, rx1, ry1], radius=22, fill=(14, 16, 24, int(205 * (0.4 + 0.6 * l_u))), outline=(*accent, 150), width=1)
        self._draw_word_line_kinetic(
            img, d, (ry0 + ry1) // 2 - 2, words, w_idx, w_u, eff_pos, f_use, None,
            act_col, (*text_col, int(255 * (0.45 + 0.55 * l_u))), (195, 205, 220, 175),
            accent_rgb=accent, show_icons=False, wave_amp=0.0, active_lift=3.0, active_pop=False, max_w=rx1 - rx0 - 20, anim_t=anim_t
        )
        line_prog = max(0.0, min(1.0, (eff_pos - curr_line["time"]) / max(0.3, curr_line["end"] - curr_line["time"])))
        bar_w = int((rx1 - rx0 - 32) * line_prog)
        if bar_w > 4:
            d.rounded_rectangle([rx0 + 16, ry1 - 5, rx0 + 16 + bar_w, ry1 - 3], radius=1, fill=(*accent, 220))
        return img
