"""Book lyric style: the lyric is printed inside a page of a novel and lit with a highlighter.

Measured from the reference clips:
- The view is zoomed into a page of serif prose (Georgia, roman or italic per page), about 7.5
  rows on screen, the text running off both screen edges. Paper is near white, ink takes the
  album colour (dark olive for lime art, red for red art, blue for blue art).
- The lyric line sits mid-row near the vertical centre, right after a sentence that ends in
  ". ", set in a black-weight sans; the prose carries on after it with a new sentence.
- A rounded highlighter marker sweeps through the words letter by letter as they are sung. It
  starts as a small nub on the first letter. Sung letters under the marker turn the album's
  bright colour (or keep the ink colour when that would not read on the marker).
- While the line is sung the view pans right at about half the marker's speed.
- Each new line is on a new page: ~0.46 s before it starts the view whips off diagonally
  (accelerating, heavy directional smear), streaks for a few frames, and the new page rises
  in from the opposite side and sharpens ~0.1 s before the first word.

Added on top of the clips: the marker stroke is irregular (wandering, ragged edges, streaks,
pooled ink), the view never stops dead (slow drift plus a light hand-held shake that grows while
it chases the marker), and a long silence moves on to the next page early.

Frames are drawn straight into the window's pixel memory: each page is inked in colour once,
so a still frame is one banded copy plus the lyric row.
"""
import bisect
import colorsys
import math
import random
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

try:
    from core.platform_utils import IS_MAC, IS_WIN, needs_complex_shaping, shape_render_mask
except Exception:  # pragma: no cover - standalone use
    import sys as _sys
    IS_WIN = _sys.platform == "win32"
    IS_MAC = _sys.platform == "darwin"

    def needs_complex_shaping(_t):
        return False

    def shape_render_mask(_t, _s, _b=True):
        return None

ROWS_ON_SCREEN = 8.4      # text rows visible on the screen height (a touch wider than the clips)
EM_PER_PITCH = 0.77       # serif em size / row pitch
LYRIC_EM = 1.04           # lyric sans em relative to the serif em
LYRIC_ROW_Y = 0.52        # centre of the lyric row as a fraction of screen height
FOLLOW = 0.5              # the view pans at this fraction of the marker's speed
WHIP_SEC = 0.46           # page change duration
SETTLE_SEC = 0.10         # new page sits still this long before its first word
PAPER = (250, 248, 243)
HIGHLIGHTER = (255, 192, 0)

PROSE = [
    "It had been folded the first time.", "A moment its red light remained on the water.",
    "The wind came from the west.", "Most of the boats had gone in before the bank of clouds.",
    "Now and then he stopped to compare it with the map.", "They walked slowly along the pavement.",
    "The letter disappeared beneath the trees.", "In the morning they carried the chairs outside.",
    "For a long time nothing was heard except the turning of the wheel.",
    "By the close of the summer the small shop had closed.", "The following day the letter remained where it was.",
    "Most of those who came by the eastern road stayed the night.", "It was on the third evening that the rain began.",
    "At intervals the sound of a chair being drawn across the stones reached them.",
    "It was possible to see where the stones had been taken away.",
    "Already a faint brightness rose above the houses on the western side.",
    "The lamp on the bridge burned steadily, though the wind ruffled the surface of the river.",
    "For a moment its red light remained on the post.", "One could still hear it strike the hour.",
    "The towers stood nearly level with the long bank of clouds.", "The last light was moving slowly over the hills.",
    "Just before it reached the water the road turned.", "Nobody behind them spoke.",
    "As the train slowed the fields grew darker.", "She kept the key in the drawer by the window.",
    "There were several paths from the gate.", "None of them was of any great size, and yet each was kept.",
    "The smooth place where it had been folded was still warm.", "He had begun again.",
    "There was no answer from the house.", "The square was empty except for the birds.",
    "Somewhere a door closed and the dogs were quiet.", "They counted the steps down to the harbour.",
    "Her coat hung on the back of the door all winter.", "The clock in the hall had stopped at four.",
    "Snow lay on the sills until the middle of March.", "He wrote the date at the top of every page.",
    "The road ran on between the hedges.", "It was later than any of them had thought.",
    "A cart went by with its lantern swinging.", "In the distance the bells began.",
    "They sat by the window until the street lamps were lit.", "Nothing had been moved since the spring.",
    "The garden ended at a low wall of grey stone.", "Above the roofs the gulls turned and turned.",
]


def _hash32(n: int) -> int:
    n = (n ^ 61) ^ (n >> 16)
    n = (n + (n << 3)) & 0xFFFFFFFF
    n ^= n >> 4
    n = (n * 0x27D4EB2D) & 0xFFFFFFFF
    n ^= n >> 15
    return n


def _lin(c):
    c /= 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _lum(rgb):
    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def _contrast(a, b):
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _mix(a, b, u):
    return tuple(int(round(a[i] + (b[i] - a[i]) * u)) for i in range(3))


def _vivid(rgb):
    h, s, v = colorsys.rgb_to_hsv(*(max(0, min(255, int(c))) / 255.0 for c in rgb[:3]))
    if s < 0.12:
        return None
    r, g, b = colorsys.hsv_to_rgb(h, max(s, 0.80), 1.0)
    return int(r * 255), int(g * 255), int(b * 255)


def book_palette(accent, sec=None):
    """(paper, body ink, lyric ink, marker, sung text) from the album colours."""
    viv = _vivid(accent) or (_vivid(sec) if sec is not None else None)
    if viv is None:
        ink = (44, 44, 48)
        return PAPER, _mix(ink, PAPER, 0.12), ink, HIGHLIGHTER, (34, 34, 38)
    h, s, _v = colorsys.rgb_to_hsv(*(c / 255.0 for c in viv))
    # Ink: the album hue darkened until it reads like printed text (red stays red, lime → olive).
    s_ink = min(s, 0.85)
    lo, hi = 0.05, 1.0
    for _ in range(18):
        mid = (lo + hi) / 2
        c = tuple(int(x * 255) for x in colorsys.hsv_to_rgb(h, s_ink, mid))
        if _lum(c) > 0.10:
            hi = mid
        else:
            lo = mid
    ink = tuple(int(x * 255) for x in colorsys.hsv_to_rgb(h, s_ink, lo))
    body = _mix(_mix(ink, (60, 60, 60), 0.25), PAPER, 0.10)
    hd = h * 360.0
    warm = hd <= 78 or hd >= 300
    marker = _mix(viv, HIGHLIGHTER, 0.7) if warm else HIGHLIGHTER
    sung = viv
    if _contrast(sung, marker) < 1.12:
        sung = ink
    return PAPER, body, ink, marker, sung


def _whip_profile(n=256):
    """Normalised position along the whip for u in [0,1]: ease in, cruise, quick ease out."""
    vel = []
    for i in range(n):
        u = (i + 0.5) / n
        if u < 0.45:
            v = (u / 0.45) ** 2
        elif u < 0.72:
            v = 1.0
        else:
            v = ((1.0 - u) / 0.28) ** 2
        vel.append(v)
    tot = sum(vel)
    pos = [0.0]
    acc = 0.0
    for v in vel:
        acc += v
        pos.append(acc / tot)
    return pos, vel


_POS, _VEL = _whip_profile()


def _whip_at(u):
    u = max(0.0, min(1.0, u))
    f = u * (len(_POS) - 1)
    i = min(len(_POS) - 2, int(f))
    p = _POS[i] + (_POS[i + 1] - _POS[i]) * (f - i)
    v = _VEL[min(len(_VEL) - 1, int(u * len(_VEL)))]
    return p, v


def _noise1d(n, step, rng):
    """Smooth value noise in [-1, 1] with features about `step` samples apart."""
    step = max(1.0, float(step))
    m = int(n / step) + 3
    pts = rng.uniform(-1.0, 1.0, m)
    x = np.arange(n, dtype=np.float32) / step
    i = x.astype(np.int32)
    f = x - i
    f = f * f * (3.0 - 2.0 * f)
    return pts[i] * (1.0 - f) + pts[i + 1] * f


def _marker_texture(w, mh, seed):
    """One highlighter stroke, w px long and mh px tall, as an L mask.

    Real marker ink is not a clean bar: the stroke wanders a little, its top and bottom edges
    are ragged, ink pools along both edges and where the tip first touched the paper, and the
    felt leaves faint lengthwise streaks. Returns (mask, pad): the mask is mh + 2*pad tall."""
    rng = np.random.default_rng(seed & 0xFFFFFFFF)
    w = max(4, int(w))
    pad = int(mh * 0.12) + 2
    h = int(round(mh)) + 2 * pad
    xs = np.arange(w, dtype=np.float32)
    cen = (pad + mh / 2.0 + 0.045 * mh * _noise1d(w, mh * 2.6, rng)
           + rng.uniform(-0.05, 0.05) * mh * (xs / w - 0.5))
    half = mh / 2.0 * (1.0 + 0.035 * _noise1d(w, mh * 1.7, rng))
    top = cen - half + 0.015 * mh * _noise1d(w, max(3.0, mh * 0.22), rng)
    bot = cen + half + 0.015 * mh * _noise1d(w, max(3.0, mh * 0.26), rng)
    Y = np.arange(h, dtype=np.float32)[:, None] + 0.5
    cov = np.clip((Y - top) / 1.3 + 0.5, 0, 1) * np.clip((bot - Y) / 1.3 + 0.5, 0, 1)
    v = np.clip((Y - top) / np.maximum(1.0, bot - top), 0, 1)
    nst = 96
    prof_a = _noise1d(nst, nst / rng.uniform(7, 12), rng)
    prof_b = _noise1d(nst, nst / rng.uniform(7, 12), rng)
    vi = (v * (nst - 1)).astype(np.int32)
    blend = 0.5 + 0.5 * _noise1d(w, mh * 5.0, rng)
    streak = prof_a[vi] * (1.0 - blend) + prof_b[vi] * blend
    dens = 0.83 - 0.11 * streak
    dens += 0.11 * (np.exp(-v / 0.07) + np.exp(-(1.0 - v) / 0.07))
    dens += 0.13 * np.exp(-xs / (0.45 * mh))
    # elongated grain from the felt
    gw = max(2, w // 14 + 2)
    g = rng.uniform(-1.0, 1.0, (h, gw)).astype(np.float32)
    gi = Image.fromarray(((g + 1.0) * 127.5).astype(np.uint8), "L").resize((w, h), Image.Resampling.BILINEAR)
    dens += 0.06 * (np.asarray(gi, dtype=np.float32) / 127.5 - 1.0)
    # chisel start: the stroke begins on a slant, with a rounded nose
    xstart = 0.20 * mh * (1.0 - v) + 0.06 * mh * (2.0 * v - 1.0) ** 2
    cov *= np.clip((xs - xstart) / 1.2 + 0.5, 0, 1)
    a = np.clip(dens, 0, 1) * cov * 240.0
    return Image.fromarray(a.astype(np.uint8), "L"), pad


def _tip_cap(h, mh, pad):
    """Multiplier for the moving end of the stroke: a slanted chisel tip with a soft corner."""
    tw = int(0.28 * mh) + 3
    x = np.arange(tw, dtype=np.float32)[None, :] + 0.5
    Y = np.arange(h, dtype=np.float32)[:, None] + 0.5
    v = np.clip((Y - pad) / max(1.0, mh), 0, 1)
    xend = tw - 1.0 - 0.20 * mh * v - 0.05 * mh * (2.0 * v - 1.0) ** 2
    c = np.clip((xend - x) / 1.2 + 0.5, 0, 1) * 255.0
    return Image.fromarray(c.astype(np.uint8), "L")


DRIFT_MAX = 0.16   # slow drift of the view across the page, as a fraction of the width
DRIFT_TAU = 9.0    # seconds for the drift to ease out
EARLY_GAP = 2.6    # a gap longer than this moves on to the next page early
EARLY_AFTER = 1.0  # ... this long after the last word


def _drift(x, W):
    return 0.0 if x <= 0 else DRIFT_MAX * W * (1.0 - math.exp(-x / DRIFT_TAU))


class _Page:
    """One page: the prose (pre-coloured, wider than the screen) plus the lyric row."""
    __slots__ = ("mask", "rgb", "rgb_pal", "small", "lyric", "words", "x_lyric", "baseline", "cam0",
                 "k", "lw", "marker_top", "marker_bot", "lyric_y0", "italic", "em", "kt", "kx", "ka",
                 "mtex", "mpad", "mcap", "mx0")


class BookScene:
    NBANDS = 6

    def __init__(self, fallback_font=None, log=None):
        self._fallback_font = fallback_font
        self._log = log or (lambda _m: None)
        self._lock = threading.Lock()
        self._fonts = {}
        self._pages = {}
        self._order = []
        self._baking = set()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="book-bake")
        self._band_pool = ThreadPoolExecutor(max_workers=self.NBANDS, thread_name_prefix="book-band")
        self._seq_src = None
        self._lines = []
        self._starts = []
        self._wst = []
        self._wT = []
        self._view_key = None
        self._views = None
        self._tex_cache = None
        self._bgr = bool(IS_WIN)

    # ------------------------------------------------------------------ window memory
    def dib_views(self, buf, W, H):
        """A full view plus horizontal band views, all mapped onto the window's pixel memory."""
        import ctypes
        try:
            addr = ctypes.addressof(buf)
        except TypeError:
            addr = id(buf)
        key = (addr, W, H)
        if key != self._view_key or self._views is None:
            full = Image.frombuffer("RGBA", (W, H), buf, "raw", "RGBA", 0, 1)
            full.readonly = 0
            mv = memoryview(buf).cast("B")
            e = [H * i // self.NBANDS for i in range(self.NBANDS + 1)]
            bands = []
            for i in range(self.NBANDS):
                y0, y1 = e[i], e[i + 1]
                v = Image.frombuffer("RGBA", (W, y1 - y0), mv[y0 * W * 4:y1 * W * 4], "raw", "RGBA", 0, 1)
                v.readonly = 0
                bands.append((v, y0, y1))
            self._views = (full, bands)
            self._view_key = key
        return self._views

    def snapshot_from_view(self, view):
        """Normal-order copy of what is on screen (for crossfading out of Book)."""
        try:
            b, g, r, a = view.split()
            return Image.merge("RGBA", (r, g, b, a))
        except Exception:
            return None

    # ------------------------------------------------------------------ fonts
    def _font_path(self, kind):
        if IS_WIN:
            c = {"serif": [r"C:\Windows\Fonts\georgia.ttf"], "italic": [r"C:\Windows\Fonts\georgiai.ttf"],
                 "sans": [r"C:\Windows\Fonts\seguibl.ttf", r"C:\Windows\Fonts\ariblk.ttf"]}[kind]
        elif IS_MAC:
            c = {"serif": ["/System/Library/Fonts/Supplemental/Georgia.ttf", "/Library/Fonts/Georgia.ttf"],
                 "italic": ["/System/Library/Fonts/Supplemental/Georgia Italic.ttf", "/Library/Fonts/Georgia Italic.ttf"],
                 "sans": ["/System/Library/Fonts/Supplemental/Arial Black.ttf", "/System/Library/Fonts/SFNS.ttf"]}[kind]
        else:
            c = {"serif": ["/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"],
                 "italic": ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf"],
                 "sans": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]}[kind]
        return c

    def _font(self, kind, size):
        size = max(6, int(size))
        key = (kind, size)
        with self._lock:
            f = self._fonts.get(key)
        if f is not None:
            return f
        f = None
        for p in self._font_path(kind):
            try:
                f = ImageFont.truetype(p, size)
                if p.endswith("SFNS.ttf"):
                    try:
                        f.set_variation_by_name("Black")
                    except Exception:
                        pass
                break
            except Exception:
                continue
        if f is None:
            f = ImageFont.load_default(size)
        with self._lock:
            if len(self._fonts) > 40:
                self._fonts.clear()
            self._fonts[key] = f
        return f

    def _sans_for(self, text, size):
        f = self._font("sans", size)
        if text.isascii() or self._fallback_font is None:
            return f
        try:
            return self._fallback_font(size, text) or f
        except Exception:
            return f

    # ------------------------------------------------------------------ sequence
    def _sequence(self, flat_words):
        if flat_words is not self._seq_src:
            lines = {}
            for w in flat_words or []:
                lines.setdefault(int(w.get("line_idx", 0)), []).append(
                    (float(w["start"]), float(w.get("end", w["start"])), str(w["word"])))
            seq = []
            for li in sorted(lines):
                ws = sorted(lines[li], key=lambda x: x[0])
                ws = [x for x in ws if x[2].strip()]
                if ws:
                    seq.append((ws[0][0], li, tuple(ws)))
            seq.sort(key=lambda x: x[0])
            starts = [s[0] for s in seq]
            # When each page change begins and how long it takes. A long silence after a line
            # moves on to the next page early, so the view never sits on a finished line.
            wst, wT = [], []
            for j in range(len(seq)):
                T, settle = self._whip_len(starts, j)
                w0 = starts[j] - settle - T
                if j > 0:
                    end_prev = max(e for (_s, e, _t) in seq[j - 1][2])
                    if starts[j] - end_prev > EARLY_GAP:
                        w0 = max(starts[j - 1], end_prev) + EARLY_AFTER
                        T = WHIP_SEC
                    if wst and w0 < wst[-1] + wT[-1]:
                        w0 = wst[-1] + wT[-1]
                        T = max(0.08, min(T, starts[j] - w0))
                wst.append(w0)
                wT.append(T)
            if seq:
                # After the last line the view moves on to a page with the title (outro).
                end_last = max(e for (_s, e, _t) in seq[-1][2])
                w0 = max(end_last, starts[-1]) + EARLY_AFTER + 0.5
                if w0 > wst[-1] + wT[-1]:
                    wst.append(w0)
                    wT.append(WHIP_SEC)
            self._lines = seq
            self._starts = starts
            self._wst = wst
            self._wT = wT
            self._seq_src = flat_words
            with self._lock:
                self._pages.clear()
                self._order.clear()
            self._tex_cache = None
        return self._lines, self._starts

    @staticmethod
    def _whip_len(starts, j):
        if j <= 0:
            return WHIP_SEC, SETTLE_SEC
        gap = max(0.05, starts[j] - starts[j - 1])
        T = max(0.16, min(WHIP_SEC, 0.42 * gap))
        return T, max(0.03, min(SETTLE_SEC, 0.22 * T))

    # ------------------------------------------------------------------ page building
    def metrics(self, W, H, font_scale):
        pitch = H / ROWS_ON_SCREEN * max(0.6, min(1.6, float(font_scale or 1.0)))
        return pitch, pitch * EM_PER_PITCH

    def _prose(self, rng, n_chars_px, font):
        out = ""
        while font.getlength(out) < n_chars_px:
            out += (" " if out else "") + rng.choice(PROSE)
        return out

    def _build_page(self, key, W, H, font_scale, words, seed, pal):
        pitch, em = self.metrics(W, H, font_scale)
        rng = random.Random(seed)
        italic = rng.random() < 0.35
        body_f = self._font("italic" if italic else "serif", em)
        lyr_em = em * LYRIC_EM
        sans = self._font("sans", lyr_em)
        space = sans.getlength(" ")
        xs = []
        x = 0.0
        word_imgs = []
        asc, desc = sans.getmetrics()
        for (_s, _e, txt) in words:
            if needs_complex_shaping(txt):
                q = int(min(260, lyr_em))
                m = shape_render_mask(txt, q, True)
                if m is not None and q != int(lyr_em):
                    m = m.resize((max(1, round(m.width * lyr_em / q)), max(1, round(m.height * lyr_em / q))),
                                 Image.Resampling.BICUBIC)
                w = m.width if m is not None else lyr_em * 0.6 * len(txt)
                word_imgs.append(("mask", m))
            else:
                f = self._sans_for(txt, lyr_em)
                w = f.getlength(txt)
                word_imgs.append(("font", f))
            xs.append((x, x + w))
            x += w + space
        lw = max(1.0, x - space)
        xs_screen = W * (0.28 + 0.30 * rng.random())
        k = FOLLOW
        if xs_screen + (1 - k) * lw > 0.88 * W:
            xs_screen = max(0.18 * W, 0.88 * W - (1 - k) * lw)
            if xs_screen + (1 - k) * lw > 0.88 * W:
                k = min(0.95, 1.0 - (0.88 * W - xs_screen) / lw)
        # Margins: drift and shake on the left, pan + drift on the right, shake above/below.
        mxl = int(DRIFT_MAX * W + 0.04 * W)
        mxr = int(DRIFT_MAX * W + 0.05 * W)
        my = int(0.05 * H)
        PW = int(W + k * lw + mxl + mxr)
        PH = int(H + 2 * my)
        cam0 = (mxl, my)
        x_lyric = mxl + xs_screen
        baseline = my + H * LYRIC_ROW_Y + 0.25 * em
        mask = Image.new("L", (PW, PH), 0)
        d = ImageDraw.Draw(mask)
        r0 = -int(baseline / pitch) - 1
        r1 = int((PH - baseline) / pitch) + 2
        for r in range(r0, r1):
            if r == 0:
                continue
            y = baseline + r * pitch
            off = rng.uniform(0.0, 0.6) * em * 6
            line = self._prose(rng, PW + off, body_f)
            d.text((-off, y), line, font=body_f, fill=255, anchor="ls")
        before = self._prose(rng, x_lyric + em * 4, body_f)
        sp = body_f.getlength(" ")
        cut = None
        for i in range(len(before) - 1, 0, -1):
            if before[i] == "." and body_f.getlength(before[:i + 1]) + sp <= x_lyric - em * 0.25:
                cut = i + 1
                break
        if cut is None:
            before = rng.choice(PROSE)
            cut = len(before)
        before = before[:cut]
        bw = body_f.getlength(before)
        d.text((x_lyric - sp - bw, baseline), before, font=body_f, fill=255, anchor="ls")
        lead = self._prose(rng, x_lyric, body_f)
        lead_w = body_f.getlength(lead + " ")
        if x_lyric - sp - bw > 0:
            d.text((x_lyric - sp - bw - lead_w, baseline), lead, font=body_f, fill=255, anchor="ls")
        after = self._prose(rng, PW, body_f)
        d.text((x_lyric + lw + sp * 1.4, baseline), after, font=body_f, fill=255, anchor="ls")
        top = int(baseline - asc - em * 0.25)
        bot = int(baseline + desc + em * 0.25)
        lm = Image.new("L", (int(lw) + 8, max(4, bot - top)), 0)
        ld = ImageDraw.Draw(lm)
        for (x0, _x1), (kind, obj), (_s, _e, txt) in zip(xs, word_imgs, words):
            if kind == "font":
                ld.text((x0 + 2, baseline - top), txt, font=obj, fill=255, anchor="ls")
            elif obj is not None:
                lm.paste(255, (int(x0) + 2, int(baseline - top - lyr_em * 0.36 - obj.height / 2)), obj)
        pg = _Page()
        pg.mask = mask
        pg.rgb = None
        pg.rgb_pal = None
        pg.small = None
        pg.lyric = lm
        pg.lyric_y0 = top
        pg.words = [(s, e, x_lyric + a, x_lyric + b) for (s, e, _t), (a, b) in zip(words, xs)]
        pg.x_lyric = x_lyric
        pg.baseline = baseline
        pg.cam0 = cam0
        pg.k = k
        pg.lw = lw
        pg.italic = italic
        pg.em = lyr_em
        pg.marker_top = baseline - lyr_em * 0.80
        pg.marker_bot = baseline + lyr_em * 0.26
        mh = pg.marker_bot - pg.marker_top
        pg.mx0 = x_lyric - lyr_em * 0.10
        pg.mtex, pg.mpad = _marker_texture(lw + lyr_em * 0.5, mh, seed * 31 + 7)
        pg.mcap = _tip_cap(pg.mtex.height, mh, pg.mpad)
        self._knots(pg)
        self._colour(pg, pal)
        return pg

    def _colour(self, pg, pal):
        """Paper + prose ink at full size (window pixel order) and a quarter-size copy for the smear."""
        if pg.rgb_pal == pal and pg.rgb is not None:
            return
        paper, body = pal[0], pal[1]
        rgb = Image.new("RGBA", pg.mask.size, (*paper, 255))
        rgb.paste((*body, 255), (0, 0), pg.mask)
        pg.rgb = rgb
        pg.small = rgb.reduce(4)
        pg.rgb_pal = pal

    @staticmethod
    def _knots(pg):
        """Marker head as a piecewise-linear path (time, offset from the lyric start), plus its
        running integral so the camera can average it exactly."""
        ws = pg.words
        T, X = [], []
        if ws and all(math.isfinite(s) for (s, _e, _a, _b) in ws):
            xl = pg.x_lyric
            n = len(ws)
            for i, (s, e, x0, x1) in enumerate(ws):
                e2 = max(s + 0.05, e)
                pts = [(s, x0 - xl)]
                if i + 1 < n:
                    ns = ws[i + 1][0]
                    e2 = min(e2, ns)
                    pts.append((e2, x1 - xl))
                    pts.append((max(e2, ns - 0.12), x1 - xl))
                else:
                    pts.append((e2, x1 - xl))
                for (t, xv) in pts:
                    if T and t < T[-1]:
                        t = T[-1]
                    T.append(t)
                    X.append(xv)
        A = [0.0]
        for i in range(1, len(T)):
            A.append(A[-1] + (X[i] + X[i - 1]) * 0.5 * (T[i] - T[i - 1]))
        pg.kt, pg.kx, pg.ka = T, X, A

    # ------------------------------------------------------------------ page cache
    def _page(self, key, W, H, font_scale, words, seed, pal, sync=True):
        with self._lock:
            pg = self._pages.get(key)
            if pg is not None:
                if pg.rgb_pal != pal:
                    self._colour(pg, pal)
                return pg
            if not sync:
                if key in self._baking:
                    return None
                self._baking.add(key)
        if not sync:
            def _job():
                try:
                    self._store(key, self._build_page(key, W, H, font_scale, words, seed, pal))
                except Exception as e:
                    self._log(f"book bake failed: {e}")
                finally:
                    with self._lock:
                        self._baking.discard(key)
            self._pool.submit(_job)
            return None
        pg = self._build_page(key, W, H, font_scale, words, seed, pal)
        self._store(key, pg)
        return pg

    def _store(self, key, pg):
        with self._lock:
            if key not in self._pages:
                self._order.append(key)
            self._pages[key] = pg
            while len(self._order) > 4:
                self._pages.pop(self._order.pop(0), None)

    def _key(self, j, W, H, font_scale):
        return (j, W, H, round(float(font_scale or 1.0), 3))

    def _line_page(self, seq, j, W, H, font_scale, title, pal, sync=True):
        if j < 0 or j >= len(seq):
            words = ((float("inf"), float("inf"), title or "SoulsLights"),)
            seed = _hash32(sum(ord(c) for c in (title or "")) + (7 if j < 0 else 13))
        else:
            words = seq[j][2]
            seed = _hash32(seq[j][1] * 7919 + 101)
        return self._page(self._key(j, W, H, font_scale), W, H, font_scale, words, seed, pal, sync)

    # ------------------------------------------------------------------ marker + camera
    @staticmethod
    def _head(pg, t):
        """Marker head x in page coords, or None before the first word."""
        T, X = pg.kt, pg.kx
        if not T or t < T[0]:
            return None
        i = bisect.bisect_right(T, t) - 1
        if i >= len(T) - 1:
            return pg.x_lyric + X[-1]
        dt = T[i + 1] - T[i]
        u = 1.0 if dt <= 1e-9 else (t - T[i]) / dt
        return pg.x_lyric + X[i] + (X[i + 1] - X[i]) * u

    @staticmethod
    def _F(pg, t):
        T, X, A = pg.kt, pg.kx, pg.ka
        if not T or t <= T[0]:
            return 0.0
        i = bisect.bisect_right(T, t) - 1
        if i >= len(T) - 1:
            return A[-1] + X[-1] * (t - T[-1])
        dt = t - T[i]
        seg = T[i + 1] - T[i]
        xt = X[i + 1] if seg <= 1e-9 else X[i] + (X[i + 1] - X[i]) * dt / seg
        return A[i] + (X[i] + xt) * 0.5 * dt

    def _follow(self, pg, t):
        """The marker's offset, averaged twice over short windows: the view eases into each
        move and out of it instead of jerking at word boundaries."""
        if not pg.kt:
            return 0.0
        w1, w2, n = 0.26, 0.22, 6
        acc = 0.0
        for i in range(n):
            tt = t - w2 * (i + 0.5) / n
            acc += (self._F(pg, tt) - self._F(pg, tt - w1)) / w1
        return acc / n

    def _cam(self, pg, j, t, W):
        """Page coords of the screen's top-left (floats, before shake)."""
        f = self._follow(pg, t)
        if 0 <= j < len(self._wst):
            ta = self._wst[j] + self._wT[j]
            off = _drift(t - ta, W)
            if j < len(self._starts):
                off -= _drift(self._starts[j] - ta, W)
        else:
            off = _drift(t, W)
        return pg.cam0[0] + pg.k * f + off, pg.cam0[1], f

    def _shake(self, pg, t, W, H):
        """Hand-held wobble: always a little, more while the view chases the marker."""
        act = 0.0
        if pg is not None and pg.kt:
            sp = abs(self._follow(pg, t) - self._follow(pg, t - 0.08)) / 0.08 * pg.k
            act = min(1.0, sp / (0.10 * W))
        amp = H * (0.0013 + 0.0030 * act)
        sx = (math.sin(t * 3.33 + 0.7) + 0.55 * math.sin(t * 8.23 + 2.1) + 0.22 * math.sin(t * 18.2 + 4.0))
        sy = (math.sin(t * 4.46 + 1.9) + 0.50 * math.sin(t * 10.5 + 0.3) + 0.20 * math.sin(t * 21.4 + 5.2))
        return sx * amp, sy * amp * 0.8

    # ------------------------------------------------------------------ drawing
    def _marker_mask(self, pg, x0, x1, scale=1.0):
        w = int(round(min(pg.mtex.width, max(2.0, x1 - x0))))
        m = pg.mtex.crop((0, 0, w, pg.mtex.height))
        cap = pg.mcap
        tw = min(w, cap.width)
        tail = m.crop((w - tw, 0, w, m.height))
        m.paste(ImageChops.multiply(tail, cap.crop((cap.width - tw, 0, cap.width, cap.height))), (w - tw, 0))
        if scale != 1.0:
            m = m.resize((max(1, int(m.width * scale)), max(1, int(m.height * scale))), Image.Resampling.BILINEAR)
        return m

    def _draw_lyric(self, img, pg, cx, cy, head, pal, scale=1.0, oy_img=0):
        """Marker + lyric (unsung ink / sung colour) onto img whose origin is page (cx, cy)."""
        _paper, _body, ink, marker, sung = pal
        ink4, marker4, sung4 = (*ink, 255), (*marker, 255), (*sung, 255)
        lx = pg.x_lyric - 2
        ox = int(math.floor((lx - cx) * scale))
        oy = int(math.floor((pg.lyric_y0 - cy) * scale)) - oy_img
        lm = pg.lyric
        if scale != 1.0:
            lm = lm.resize((max(1, int(lm.width * scale)), max(1, int(lm.height * scale))), Image.Resampling.BILINEAR)
        if head is None:
            img.paste(ink4, (ox, oy), lm)
            return
        x0 = pg.mx0
        x1 = max(head + pg.em * 0.10, x0 + pg.em * 0.34)
        mm = self._marker_mask(pg, x0, x1, scale)
        mx_ = int(math.floor((x0 - cx) * scale))
        my_ = int(math.floor((pg.marker_top - pg.mpad - cy) * scale)) - oy_img
        img.paste(marker4, (mx_, my_), mm)
        split = int(round((x1 - pg.em * 0.04 - lx) * scale))
        split = max(0, min(lm.width, split))
        if split > 0:
            img.paste(sung4, (ox, oy), lm.crop((0, 0, split, lm.height)))
        if split < lm.width:
            img.paste(ink4, (ox + split, oy), lm.crop((split, 0, lm.width, lm.height)))

    def _draw_sharp(self, full, bands, W, H, pg, cx, cy, head, pal):
        ix, iy = int(math.floor(cx)), int(math.floor(cy))
        src = pg.rgb
        list(self._band_pool.map(lambda b: b[0].paste(src, (-ix, -iy - b[1])), bands))
        self._draw_lyric(full, pg, ix, iy, head, pal)

    def _lowres_page(self, pg, pal, head):
        """Colour page (with the lyric state) at 1/4, 1/8 and 1/16 size, for the whip smear."""
        key = (id(pg), None if head is None else round(head / 2), pal)
        hit = self._tex_cache
        if hit is not None and hit[0] == key and hit[1] is pg:
            return hit[2]
        sm = pg.small.copy()
        self._draw_lyric(sm, pg, 0, 0, head, pal, scale=0.25)
        t4 = sm.convert("RGB")
        texs = {4: t4, 8: t4.reduce(2), 16: t4.reduce(4)}
        self._tex_cache = (key, pg, texs)
        return texs

    def _draw_smear(self, bands, W, H, texs, cx, cy, ang, blur_px):
        """View of the page at (cx, cy), smeared along ang, drawn at low res and upscaled.

        The heavier the smear the less detail survives, so the work is done at 1/4, 1/8 or
        1/16 size (rotating a quarter-size region alone cost ~20 ms)."""
        s = 4 if blur_px / 4.0 < 20 else (8 if blur_px / 8.0 < 20 else 16)
        tex = texs[s]
        ws, hs = max(8, W // s), max(8, H // s)
        rb = max(0.0, blur_px / s / 2.0)
        if s == 4:
            # Light smear (start and end of the whip): blur along the two axes in proportion
            # to the direction. Rotating a quarter-size region costs too much at this size.
            mrg = int(rb) + 3
            Dx, Dy = ws + 2 * mrg, hs + 2 * mrg
        else:
            Dx = Dy = int(math.hypot(ws, hs) + blur_px / s) + 10
        fx = (cx + W / 2.0) / s - Dx / 2.0
        fy = (cy + H / 2.0) / s - Dy / 2.0
        qx, qy = int(math.floor(fx)), int(math.floor(fy))
        rx, ry = fx - qx, fy - qy
        tw, th = tex.size
        reg = Image.new("RGB", (Dx, Dy))
        sx = qx % tw
        sy = qy % th
        y = -sy
        while y < Dy:
            x = -sx
            while x < Dx:
                reg.paste(tex, (x, y))
                x += tw
            y += th
        if s == 4:
            r = reg
            if rb >= 0.5:
                r = r.filter(ImageFilter.BoxBlur((max(0.3, rb * abs(math.cos(ang))), max(0.3, rb * abs(math.sin(ang))))))
            r = r.convert("RGBA")
        else:
            deg = math.degrees(ang)
            r = reg.rotate(deg, resample=Image.Resampling.BILINEAR)
            if rb >= 0.5:
                r = r.filter(ImageFilter.BoxBlur((rb, 0))).filter(ImageFilter.BoxBlur((rb * 0.6, 0.4)))
            r = r.rotate(-deg, resample=Image.Resampling.BILINEAR).convert("RGBA")
        bx = (Dx - ws) / 2.0 + rx
        by = (Dy - hs) / 2.0 + ry
        # Smooth upscale to half size, then pixel-double into the window: a full-size bilinear
        # resize costs ~11 ms here, this ~7 ms, and 2 px blocks of a smear are invisible.
        W2, H2 = (W + 1) // 2, (H + 1) // 2
        half = r.resize((W2, H2), Image.Resampling.BILINEAR, box=(bx, by, bx + ws, by + hs))

        def _band(b):
            v, a, z = b
            v.paste(half.resize((W, z - a), Image.Resampling.NEAREST,
                                box=(0, a / 2.0, W2, z / 2.0)), (0, 0))
        list(self._band_pool.map(_band, bands))

    # ------------------------------------------------------------------ frame
    def _draw(self, full, bands, W, H, flat_words, t_song, title, accent, sec, font_scale):
        pal = book_palette(accent, sec)
        if self._bgr:
            pal = tuple((c[2], c[1], c[0]) for c in pal)
        seq, starts = self._sequence(flat_words)
        n = len(seq)
        wst, wT = self._wst, self._wT
        m = bisect.bisect_right(wst, t_song) - 1
        whip = None
        if m >= 0 and t_song < wst[m] + wT[m]:
            whip = (m - 1, m, (t_song - wst[m]) / wT[m])
        cur = m
        for jj in (cur + 1, cur + 2):
            if 0 <= jj < len(wst):
                self._line_page(seq, jj, W, H, font_scale, title, pal, sync=False)
        if whip is None:
            pg = self._line_page(seq, cur, W, H, font_scale, title, pal)
            cx, cy, _f = self._cam(pg, cur, t_song, W)
            sx, sy = self._shake(pg, t_song, W, H)
            self._draw_sharp(full, bands, W, H, pg, cx + sx, cy + sy, self._head(pg, t_song), pal)
            return
        a, b, u = whip
        pa = self._line_page(seq, a, W, H, font_scale, title, pal)
        pb = self._line_page(seq, b, W, H, font_scale, title, pal)
        seed = _hash32((b + 3) * 2654435761 & 0xFFFFFFFF)
        # content moves left .. up-left .. up .. slightly up-right
        ang = math.radians(185.0 + 105.0 * ((seed & 0xFFFF) / 65535.0))
        dx, dy = math.cos(ang), math.sin(ang)
        p, v = _whip_at(u)
        travel = 3.6 * W
        blur = 0.45 * W * v
        if p < 0.5:
            pg, j, dist = pa, a, p * travel
            head = self._head(pg, t_song)
        else:
            pg, j, dist = pb, b, (p - 1.0) * travel
            head = None
        cx, cy, _f = self._cam(pg, j, t_song, W)
        sx, sy = self._shake(pg, t_song, W, H)
        cx = cx - dx * dist + sx
        cy = cy - dy * dist + sy
        in_page = (0 <= cx and cx + W <= pg.rgb.width and 0 <= cy and cy + H <= pg.rgb.height)
        if blur < 2.0 and in_page:
            self._draw_sharp(full, bands, W, H, pg, cx, cy, head, pal)
            return
        self._draw_smear(bands, W, H, self._lowres_page(pg, pal, head), cx, cy, ang, max(blur, 2.0))

    def present(self, buf, W, H, flat_words, t_song, anim_t, title, artist, album_art, accent, sec,
                font_scale, beat=0.0, text_color=(255, 255, 255)):
        """Draws one frame straight into the layered window's BGRA pixel memory (`buf`)."""
        full, bands = self.dib_views(buf, W, H)
        self._bgr = True
        self._draw(full, bands, W, H, flat_words, t_song, title, accent, sec, font_scale)
        return True

    def render_rgba(self, W, H, flat_words, t_song, anim_t, title, artist, album_art, accent, sec,
                    font_scale, beat=0.0, text_color=(255, 255, 255)):
        """Full frame in normal RGBA order (crossfades, macOS, previews)."""
        img = Image.new("RGBA", (W, H))
        self._draw(img, [(img, 0, H)], W, H, flat_words, t_song, title, accent, sec, font_scale)
        if self._bgr:
            b, g, r, a = img.split()
            img = Image.merge("RGBA", (r, g, b, a))
        return img

    def reset(self):
        self._tex_cache = None
