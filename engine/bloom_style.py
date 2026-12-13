"""Bloom lyric style: words fly toward the viewer over the blurred album cover.

Layout and motion follow the reference clips. The word being sung sits large below centre and
the next few words wait above it, smaller and fainter, staggered left and right. On every new
word the whole stack moves one step toward the viewer: the old word rushes down past the camera
with a vertical smear while the next one glides into the big slot, flaring in the album's hot
colour as it lands. Faint dust drifts outward and a few speed streaks flash on each change.

Speed: every word is kept as greyscale masks (cheap to scale), the blurred cover is built once
per track, words are prepared on a background thread while they wait in the stack, settled
frames are reused, and moving frames are drawn in parallel horizontal bands straight into the
layered window's own memory (no per-frame format conversion).
"""
import bisect
import colorsys
import math
import threading
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageChops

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

# Stack slots, nearest first: (scale, baseline offset in hero font sizes, alpha, x-stagger factor).
# Slot 0 is the word being sung; the others wait above it. Measured from the reference frames.
SLOTS = (
    (1.00, 0.00, 1.00, 0.00),
    (0.55, -1.05, 0.95, 1.00),
    (0.46, -1.65, 0.62, 0.90),
    (0.38, -2.12, 0.36, 0.80),
    (0.32, -2.50, 0.00, 0.75),
)
ARRIVE_SEC = 0.46        # one step of the stack toward the viewer
LOOKAHEAD_SEC = 1.40     # upcoming words appear once they start within this window
PINK_SEC = 0.50          # how long an arriving word stays flared
EXIT_SEC = 0.17          # the old word clears the screen this fast
HOLD_AFTER_END = 2.5     # sung word lingers this long into a long instrumental gap
STREAK_LIFE = 0.34       # speed streaks after each word change
HERO_FRAC = 0.24         # hero font size as a fraction of the screen's short side
FIT_FRAC = 0.86          # widest a hero word may be, as a fraction of the screen width
DUST_COUNT = 30
BAKE_AHEAD = 6           # words prepared ahead of the one being sung


def _ease_out_cubic(u: float) -> float:
    u = 0.0 if u <= 0.0 else (1.0 if u >= 1.0 else u)
    return 1.0 - (1.0 - u) ** 3


def _hash32(n: int) -> int:
    n = (n ^ 61) ^ (n >> 16)
    n = (n + (n << 3)) & 0xFFFFFFFF
    n ^= n >> 4
    n = (n * 0x27D4EB2D) & 0xFFFFFFFF
    n ^= n >> 15
    return n


def _unit(n: int) -> float:
    return (_hash32(n) & 0xFFFF) / 65535.0


def _lerp(a, b, u):
    return a + (b - a) * u


def _lerp_rgb(a, b, u):
    return (int(round(a[0] + (b[0] - a[0]) * u)), int(round(a[1] + (b[1] - a[1]) * u)),
            int(round(a[2] + (b[2] - a[2]) * u)))


def _vivid(rgb, s_min=0.62):
    """The album colour pushed to full brightness and decent saturation (the flare tint)."""
    r, g, b = (max(0, min(255, int(c))) / 255.0 for c in rgb)
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if s < 0.12:  # greyscale artwork: fall back to the reference's hot pink
        h, s = 0.92, 0.75
    s = max(s, s_min)
    rr, gg, bb = colorsys.hsv_to_rgb(h, min(1.0, s), 1.0)
    return int(rr * 255), int(gg * 255), int(bb * 255)


_LUTS = {}
_FADED = {}


def _faded(sprite, a: float, levels: int = 16):
    """A small sprite pre-multiplied by one of a few alpha levels (cached; point() is slow in Python)."""
    q = max(1, min(levels, int(round(a * levels))))
    key = (id(sprite), q)
    hit = _FADED.get(key)
    if hit is None:
        if len(_FADED) > 4000:
            _FADED.clear()
        hit = sprite.point(_alpha_lut(q / levels))
        _FADED[key] = (sprite, hit)   # keep the source alive so its id stays unique
        return hit
    return hit[1]


def _alpha_lut(a: float):
    q = max(0, min(255, int(round(a * 255))))
    lut = _LUTS.get(q)
    if lut is None:
        lut = [(v * q + 127) // 255 for v in range(256)]
        _LUTS[q] = lut
    return lut


class _Word:
    """Greyscale masks for one word at its hero size."""
    __slots__ = ("mask", "cx", "base", "glow", "glow_pad", "streak", "streak_pad", "nbytes")

    def __init__(self, mask, cx, base, glow, glow_pad, streak, streak_pad):
        self.mask = mask            # L, full resolution, crisp text (+ icon)
        self.cx = cx                # horizontal centre of the word inside the mask
        self.base = base            # baseline row inside the mask
        self.glow = glow            # L, half resolution, padded by glow_pad (full-res px)
        self.glow_pad = glow_pad
        self.streak = streak        # L, half resolution, vertically smeared, padded
        self.streak_pad = streak_pad  # (x, y) padding in full-res px
        self.nbytes = mask.width * mask.height + (glow.width * glow.height + streak.width * streak.height)


class BloomScene:
    def __init__(self, emoji_font_path: str = "", fallback_font=None, log=None):
        self._emoji_path = emoji_font_path or ""
        self._fallback_font = fallback_font      # callable(size_px, text) -> ImageFont or None
        self._log = log or (lambda _m: None)
        self._lock = threading.Lock()
        self._fonts = {}
        self._font_spec = None
        self._words = {}                         # key -> _Word
        self._word_order = []
        self._baking = set()
        self._bake_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="bloom-bake")
        self._frame_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="bloom-frame")
        self._bg_key = None
        self._bg_rgb = None
        self._bg_sw = None
        self._hot = (255, 70, 170)
        self._static_sig = None
        self._static_img = None
        self._static_swap = None
        self._dust_cache = None
        self._streak_cache = None
        self._seq_src = None
        self._seq = []
        self._starts = []
        self._last_layers = None
        self._hs_cache = {}
        self._view_key = None
        self._views = None
        self._parity = 0
        self._bg_bands = None
        self._band_prev = None
        self._prev_particle_boxes = []
        self._force_full_bg = True
        self._realize_cache = {}

    # ------------------------------------------------------------------ fonts
    def _resolve_font_spec(self):
        if self._font_spec is not None:
            return self._font_spec
        cands = []
        if IS_WIN:
            cands = [(r"C:\Windows\Fonts\SegUIVar.ttf", ("Bold Display", "Bold Text", "Bold")),
                     (r"C:\Windows\Fonts\seguibl.ttf", None), (r"C:\Windows\Fonts\segoeuib.ttf", None),
                     (r"C:\Windows\Fonts\arialbd.ttf", None)]
        elif IS_MAC:
            cands = [("/System/Library/Fonts/SFNS.ttf", ("Bold", "Heavy", "Semibold")),
                     ("/System/Library/Fonts/HelveticaNeue.ttc", None),
                     ("/Library/Fonts/Arial Bold.ttf", None)]
        else:
            cands = [("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", None)]
        for path, variations in cands:
            try:
                f = ImageFont.truetype(path, 40)
                inst = None
                if variations:
                    names = [n.decode("utf-8", "ignore") if isinstance(n, bytes) else str(n)
                             for n in f.get_variation_names()]
                    inst = next((v for v in variations if v in names), None)
                self._font_spec = (path, inst)
                return self._font_spec
            except Exception:
                continue
        self._font_spec = ("", None)
        return self._font_spec

    def _font(self, size_px: int):
        size_px = max(8, int(size_px))
        f = self._fonts.get(size_px)
        if f is not None:
            return f
        path, inst = self._resolve_font_spec()
        try:
            f = ImageFont.truetype(path, size_px) if path else ImageFont.load_default(size_px)
            if inst:
                f.set_variation_by_name(inst)
        except Exception:
            f = ImageFont.load_default(size_px)
        if len(self._fonts) > 48:
            self._fonts.clear()
        self._fonts[size_px] = f
        return f

    def _font_for(self, text: str, size_px: int):
        f = self._font(size_px)
        if text.isascii() or self._fallback_font is None:
            return f
        try:
            alt = self._fallback_font(size_px, text)
            return alt or f
        except Exception:
            return f

    # ------------------------------------------------------------------ words
    def _icon_mask(self, icon: str, size_px: int):
        if not icon or not self._emoji_path:
            return None
        try:
            try:
                ef = ImageFont.truetype(self._emoji_path, max(12, size_px))
            except OSError:
                # Bitmap emoji fonts (Apple Color Emoji) only open at their strike sizes.
                ef = next(ImageFont.truetype(self._emoji_path, s) for s in (160, 96, 64, 48)
                          if s >= 0)
            pad = size_px // 3
            canvas = Image.new("RGBA", (size_px * 2 + pad * 2, size_px * 2 + pad * 2), (0, 0, 0, 0))
            ImageDraw.Draw(canvas).text((pad, pad), icon, font=ef, embedded_color=True)
            bb = canvas.getbbox()
            if not bb:
                return None
            crop = canvas.crop(bb)
            a = crop.getchannel("A")
            lum = ImageOps.autocontrast(crop.convert("L"), cutoff=2)
            # White silhouette that keeps the emoji's inner detail as lighter/darker tones.
            tone = lum.point(lambda v: 120 + (v * 135) // 255)
            out = ImageChops.multiply(a, tone)
            if out.height > size_px * 1.15:
                k = size_px / out.height
                out = out.resize((max(1, int(out.width * k)), max(1, int(out.height * k))), Image.Resampling.LANCZOS)
            return out
        except Exception:
            return None

    def _measure(self, text: str, icon, size_px: int) -> float:
        if needs_complex_shaping(text):
            m = shape_render_mask(text, min(260, size_px), True)
            w = (m.width * size_px / min(260, size_px)) if m is not None else size_px * 0.6 * len(text)
        else:
            f = self._font_for(text, size_px)
            try:
                w = f.getlength(text)
            except Exception:
                w = size_px * 0.6 * len(text)
        if icon:
            w += size_px * 0.74
        return w

    def hero_size(self, text: str, icon, base_px: int, W: int) -> int:
        key = (text, icon or "", base_px, W)
        hit = self._hs_cache.get(key)
        if hit is not None:
            return hit
        w = self._measure(text, icon, base_px)
        fit = FIT_FRAC * W
        size = max(12, int(base_px * min(1.0, fit / max(1.0, w))))
        if len(self._hs_cache) > 4000:
            self._hs_cache.clear()
        self._hs_cache[key] = size
        return size

    def _bake(self, text: str, icon, size_px: int) -> _Word:
        stroke = max(1, int(round(size_px * 0.015)))
        pad = int(size_px * 0.10) + stroke + 2
        if needs_complex_shaping(text):
            q = min(260, size_px)
            sm = shape_render_mask(text, q, True)
            if sm is None:
                sm = Image.new("L", (max(2, int(size_px * 0.6 * len(text))), size_px), 0)
            if q != size_px:
                sm = sm.resize((max(1, round(sm.width * size_px / q)), max(1, round(sm.height * size_px / q))),
                               Image.Resampling.BICUBIC)
            if stroke > 1:
                sm = sm.filter(ImageFilter.MaxFilter(3))
            mask = ImageOps.expand(sm, pad, fill=0)
            text_w = sm.width
            # Shaped masks carry no baseline: line their centre up with Latin x-height centre.
            base = pad + sm.height // 2 + int(size_px * 0.36)
            text_x0 = pad
        else:
            f = self._font_for(text, size_px)
            asc, desc = f.getmetrics()
            try:
                text_w = int(math.ceil(f.getlength(text)))
            except Exception:
                text_w = int(size_px * 0.6 * len(text))
            mask = Image.new("L", (text_w + pad * 2, asc + desc + pad * 2), 0)
            base = pad + asc
            text_x0 = pad
            ImageDraw.Draw(mask).text((text_x0, base), text, font=f, fill=255, anchor="ls",
                                      stroke_width=stroke, stroke_fill=255)
        group_w = text_w
        im = self._icon_mask(icon, int(size_px * 0.58)) if icon else None
        if im is not None:
            gap = int(size_px * 0.14)
            ext = gap + im.width + pad
            wide = Image.new("L", (mask.width + ext, mask.height), 0)
            wide.paste(mask, (0, 0))
            iy = int(base - size_px * 0.36 - im.height / 2)
            wide.paste(im, (text_x0 + text_w + gap, max(0, iy)), im)
            mask = wide
            group_w = text_w + gap + im.width
        bb = mask.getbbox() or (0, 0, mask.width, mask.height)
        x0 = max(0, bb[0] - 2)
        y0 = max(0, bb[1] - 2)
        x1 = min(mask.width, bb[2] + 2)
        y1 = min(mask.height, bb[3] + 2)
        mask = mask.crop((x0, y0, x1, y1))
        cx = text_x0 + group_w / 2.0 - x0
        base -= y0

        half = mask.reduce(2) if mask.width >= 4 and mask.height >= 4 else mask
        rg = max(1.5, size_px * 0.050 / 2.0)
        gpad_h = int(rg * 3) + 2
        glow = ImageOps.expand(half, gpad_h, fill=0).filter(ImageFilter.GaussianBlur(rg))
        tight = ImageOps.expand(half, gpad_h, fill=0).filter(ImageFilter.GaussianBlur(max(1.0, rg * 0.30)))
        nudge = max(1, int(round(size_px * 0.006)))
        tight = ImageChops.offset(tight, nudge, nudge)
        glow = ImageChops.lighter(glow.point(_alpha_lut(0.46)), tight.point(_alpha_lut(0.55)))

        ry = max(2.0, size_px * 0.26 / 2.0)
        rx = max(0.5, size_px * 0.010 / 2.0)
        spad_y = int(ry * 1.3) + 2
        spad_x = int(rx * 2) + 2
        streak = ImageOps.expand(half, (spad_x, spad_y), fill=0)
        streak = streak.filter(ImageFilter.BoxBlur((rx, ry))).filter(ImageFilter.BoxBlur((rx, ry * 0.5)))
        streak = streak.point(lambda v: min(255, (v * 19) // 10))
        return _Word(mask, cx, base, glow, gpad_h * 2, streak, (spad_x * 2, spad_y * 2))

    def _word(self, text: str, icon, size_px: int, sync: bool = True):
        key = (text, icon or "", int(size_px))
        with self._lock:
            w = self._words.get(key)
            if w is not None:
                return w
            if not sync:
                if key in self._baking:
                    return None
                self._baking.add(key)
        if not sync:
            def _job():
                try:
                    baked = self._bake(text, icon, size_px)
                    self._store(key, baked)
                finally:
                    with self._lock:
                        self._baking.discard(key)
            self._bake_pool.submit(_job)
            return None
        baked = self._bake(text, icon, size_px)
        self._store(key, baked)
        return baked

    def _store(self, key, baked):
        with self._lock:
            if key not in self._words:
                self._word_order.append(key)
            self._words[key] = baked
            total = sum(w.nbytes for w in self._words.values())
            while (len(self._word_order) > 40 or total > 60_000_000) and len(self._word_order) > 8:
                old = self._word_order.pop(0)
                gone = self._words.pop(old, None)
                if gone is not None:
                    total -= gone.nbytes

    # ------------------------------------------------------------------ background
    def _build_background(self, W: int, H: int, art, accent, sec):
        lw, lh = max(64, W // 4), max(36, H // 4)
        r_bg = max(3.0, min(lw, lh) * 0.055)
        if art is not None:
            src = art.convert("RGB")
            sc = max(lw / src.width, lh / src.height)
            nw, nh = max(lw, int(round(src.width * sc))), max(lh, int(round(src.height * sc)))
            im = src.resize((nw, nh), Image.Resampling.LANCZOS)
            # Blur with a mirrored margin before cropping, so colour at the frame edge melts
            # outward instead of piling up against the border.
            m = int(r_bg * 2.5)
            framed = Image.new("RGB", (nw + 2 * m, nh + 2 * m))
            framed.paste(im, (m, m))
            framed.paste(ImageOps.mirror(im.crop((0, 0, m, nh))), (0, m))
            framed.paste(ImageOps.mirror(im.crop((nw - m, 0, nw, nh))), (nw + m, m))
            top = framed.crop((0, m, nw + 2 * m, 2 * m))
            framed.paste(ImageOps.flip(top), (0, 0))
            bot = framed.crop((0, nh, nw + 2 * m, nh + m))
            framed.paste(ImageOps.flip(bot), (0, nh + m))
            framed = framed.filter(ImageFilter.GaussianBlur(radius=r_bg)).filter(ImageFilter.GaussianBlur(radius=r_bg * 0.6))
            ox, oy = m + (nw - lw) // 2, m + (nh - lh) // 2
            im = framed.crop((ox, oy, ox + lw, oy + lh))
        else:
            a, b = _vivid(accent, 0.5), _vivid(sec, 0.5)
            im = Image.new("RGB", (lw, lh))
            d = ImageDraw.Draw(im)
            for y in range(lh):
                u = y / max(1, lh - 1)
                d.line([(0, y), (lw, y)], fill=_lerp_rgb(a, b, u))
            blob = Image.new("L", (lw, lh), 0)
            ImageDraw.Draw(blob).ellipse([lw * 0.25, lh * 0.15, lw * 0.75, lh * 0.95], fill=200)
            im.paste(_lerp_rgb(b, (30, 40, 200), 0.4), (0, 0), blob.filter(ImageFilter.GaussianBlur(lw * 0.08)))
            im = im.filter(ImageFilter.GaussianBlur(radius=r_bg)).filter(ImageFilter.GaussianBlur(radius=r_bg * 0.6))
        # The reference cover is melted into broad colour fields.
        im = ImageEnhance.Color(im).enhance(1.42)
        im = ImageEnhance.Contrast(im).enhance(1.04)
        grad = Image.new("L", (1, lh))
        for y in range(lh):
            u = y / max(1, lh - 1)
            if u < 0.38:
                v = 255
            else:
                k = (u - 0.38) / 0.62
                v = int(255 - 158 * (k * k * (3 - 2 * k)))
            grad.putpixel((0, y), v)
        grad = grad.resize((lw, lh))
        im = ImageChops.multiply(im, Image.merge("RGB", (grad, grad, grad)))
        big = im.resize((W, H), Image.Resampling.BICUBIC)
        # A whisper of noise breaks up 8-bit banding in the smooth gradients.
        noise = Image.effect_noise((W, H), 2.2)
        big = ImageChops.add(big, Image.merge("RGB", (noise, noise, noise)), 1.0, -128)
        return big.convert("RGBA")

    def _ensure_background(self, W, H, art, accent, sec, swap: bool):
        key = (W, H, id(art) if art is not None else None,
               None if art is not None else (tuple(accent), tuple(sec)))
        if key != self._bg_key or self._bg_rgb is None:
            self._bg_rgb = self._build_background(W, H, art, accent, sec)
            self._bg_sw = None
            self._bg_bands = None
            self._bg_key = key
            self._static_sig = None
            self._hot = (255, 64, 168)
        if swap and self._bg_sw is None:
            r, g, b, a = self._bg_rgb.split()
            self._bg_sw = Image.merge("RGBA", (b, g, r, a))
        return self._bg_sw if swap else self._bg_rgb

    @staticmethod
    def _dominant(art, accent):
        if art is None:
            return accent
        try:
            small = art.convert("RGB").resize((24, 24), Image.Resampling.BILINEAR)
            best, best_s = accent, -1.0
            for (r, g, b) in small.getdata():
                h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                score = s * v * (1.15 if (h > 0.80 or h < 0.06) else 1.0)
                if score > best_s:
                    best_s, best = score, (r, g, b)
            return best
        except Exception:
            return accent

    # ------------------------------------------------------------------ sequence and layout
    def _sequence(self, flat_words):
        if flat_words is not self._seq_src:
            seq = sorted(((float(w["start"]), float(w.get("end", w["start"])), str(w["word"]), w.get("icon"), i)
                          for i, w in enumerate(flat_words or [])), key=lambda x: x[0])
            self._seq = seq
            self._starts = [s[0] for s in seq]
            self._seq_src = flat_words
        return self._seq, self._starts

    def _stack_pos(self, starts, t: float) -> float:
        """Continuous index of the word in the big slot: each word start adds one eased step."""
        done = bisect.bisect_right(starts, t - ARRIVE_SEC)
        g = -1.0 + done
        k = done
        n = len(starts)
        while k < n and starts[k] <= t:
            g += _ease_out_cubic((t - starts[k]) / ARRIVE_SEC)
            k += 1
        return g

    def _layers(self, seq, starts, t: float, W: int, H: int, base_px: int, beat: float = 0.0):
        """Everything to draw this frame, back to front, plus whether the frame is settled."""
        layers = []
        settled = True
        if not seq:
            return layers, settled, []
        G = self._stack_pos(starts, t)
        n = len(seq)

        def world_x(k):
            # Each word keeps its own place in the scene, left or right of centre.
            if k < 0 or k >= n:
                return 0.0
            _s, _e, txt, ic, _i = seq[k]
            h = _hash32(k * 7919 + 17)
            side = 1.0 if (h & 0x100) else -1.0
            mag = 0.20 + 0.45 * ((h >> 8) & 0xFF) / 255.0
            return side * mag * self.hero_size(txt, ic, base_px, W)

        # The view pans across to the word being sung (following the same eased steps as the
        # stack), so words do not slide to the centre; the camera comes to them.
        k0 = int(math.floor(G))
        fr = G - k0
        cam = world_x(k0) + (world_x(k0 + 1) - world_x(k0)) * fr if k0 >= 0 else world_x(0) * max(0.0, 1.0 + G)
        # Vertical spacing follows the lyric size only up to what fits on screen, so the
        # waiting words never leave the top and the sung word never sinks at large sizes.
        vu = min(float(base_px), H * 0.25)
        Y0 = H * 0.565 + 0.26 * vu
        n = len(seq)
        k_lo = max(0, int(math.floor(G)) - 1)
        k_hi = min(n - 1, int(math.ceil(G)) + 5)
        latest = bisect.bisect_right(starts, t) - 1
        for k in range(k_hi, k_lo - 1, -1):
            s_k, e_k, text, icon, _src = seq[k]
            q = k - G
            if q <= -1.0 or q >= 4.0:
                continue
            Fk = self.hero_size(text, icon, base_px, W)
            alpha = 1.0
            fade = 1.0
            if k <= latest:
                # A sung word fades out late in a long gap; the fade freezes once the next word
                # comes into view, so a faded word never pops back while it leaves.
                nxt = starts[k + 1] if k + 1 < n else float("inf")
                stop_t = min(t, nxt - LOOKAHEAD_SEC)
                over = stop_t - (e_k + HOLD_AFTER_END)
                if over > 0:
                    fade = max(0.0, 1.0 - over / 0.8)
                    if 0.0 < fade < 1.0:
                        settled = False
            if q >= 0.0:
                i0 = min(3, int(math.floor(q)))
                f = q - i0
                a0, a1 = SLOTS[i0], SLOTS[i0 + 1]
                sc = _lerp(a0[0], a1[0], f)
                dy = _lerp(a0[1], a1[1], f)
                alpha = _lerp(a0[2], a1[2], f)
                xf = _lerp(a0[3], a1[3], f)
                if f > 1e-3:
                    settled = False
                if s_k > t:
                    vis = (LOOKAHEAD_SEC - (s_k - t)) / 0.30
                    vis = 0.0 if vis <= 0 else (1.0 if vis >= 1 else vis)
                    if 0.0 < vis < 1.0:
                        settled = False
                    alpha *= vis
                # Nearer words shift more than far ones as the view pans (depth parallax).
                x = W * 0.5 + (world_x(k) - cam) * sc
                y = Y0 + dy * vu
                pink = 0.0
                # Fast passages get a shorter, softer flare so the screen is not pink non-stop.
                gap = (starts[k + 1] - s_k) if k + 1 < n else PINK_SEC
                pink_len = max(0.12, min(PINK_SEC, gap * 0.8))
                if s_k <= t < s_k + pink_len:
                    strength = max(0.35, min(1.0, (gap - 0.12) / 0.40))
                    pink = strength * (1.0 - (t - s_k) / pink_len) ** 1.3
                    settled = False
                if q < 0.02 and k <= latest and beat > 0.04:
                    # The word being sung swells a touch on the beat.
                    sc *= 1.0 + 0.035 * min(1.0, beat)
                    settled = False
                alpha *= fade
                if alpha <= 0.004:
                    continue
                layers.append(("word", k, text, icon, Fk, sc, x, y, alpha, pink, 0.0))
            else:
                # The old word rushes past the camera on its own fast clock (the reference clears
                # it in 3-4 frames), accelerating downward while it grows and smears.
                if k + 1 >= n:
                    continue
                e = (t - starts[k + 1]) / EXIT_SEC
                if e >= 1.0 or e < 0.0:
                    continue
                settled = False
                sc = 1.0 + 0.95 * e
                y = Y0 + vu * (0.25 * e + 2.9 * e * e)
                alpha = (1.0 - e) ** 1.25 * fade
                if alpha <= 0.004:
                    continue
                layers.append(("exit", k, text, icon, Fk, sc, W * 0.5 + (world_x(k) - cam) * sc, y, alpha, 0.0, e))
        streaks = []
        j = bisect.bisect_right(starts, t) - 1
        while j >= 0 and t - starts[j] < STREAK_LIFE:
            if j > 0:
                streaks.append((j, t - starts[j]))
                settled = False
            j -= 1
        return layers, settled, streaks

    # ------------------------------------------------------------------ drawing
    def _ops_for(self, layer, swap, W, H, base_text=(255, 255, 255)):
        """Resizes the masks one layer needs; returns paste ops (color, x, y, mask)."""
        kind, k, text, icon, Fk, sc, x, y, alpha, pink, e = layer
        word = self._word(text, icon, Fk, sync=True)
        ops = []
        bt = tuple(int(c) for c in base_text[:3])
        white = (255, 251, 251) if bt == (255, 255, 255) else bt
        hot = self._hot

        def col(c):
            return (c[2], c[1], c[0], 255) if swap else (c[0], c[1], c[2], 255)

        mw = max(1, int(round(word.mask.width * sc)))
        mh = max(1, int(round(word.mask.height * sc)))
        tx = int(round(x - word.cx * sc))
        ty = int(round(y - word.base * sc))
        if kind == "word":
            if sc >= 0.99 or pink > 0.0:
                g_alpha = alpha * (0.85 + 0.9 * pink) * (1.0 if sc >= 0.99 else (sc - 0.55) / 0.45 * 0.6 + 0.4)
                gw = max(1, int(round(word.glow.width * 2 * sc)))
                gh = max(1, int(round(word.glow.height * 2 * sc)))
                gx = tx - int(round(word.glow_pad * sc))
                gy = ty - int(round(word.glow_pad * sc))
                glow_col = _lerp_rgb((255, 196, 228), hot, max(0.0, min(1.0, pink)))
                ops.append(("glow", col(glow_col), gx, gy, (word.glow, gw, gh), min(1.0, g_alpha)))
            text_col = _lerp_rgb(white, _lerp_rgb(white, hot, 0.62), max(0.0, min(1.0, pink * 0.85)))
            ops.append(("text", col(text_col), tx, ty, (word.mask, mw, mh), alpha))
        else:
            b = min(1.0, e / 0.12)
            sw_ = max(1, int(round(word.streak.width * 2 * sc)))
            sh_ = max(1, int(round(word.streak.height * 2 * sc)))
            sx = tx - int(round(word.streak_pad[0] * sc))
            sy = ty - int(round(word.streak_pad[1] * sc))
            smear_col = _lerp_rgb(white, hot, 0.22 * b)
            if b > 0.0:
                ops.append(("streak", col(smear_col), sx, sy, (word.streak, sw_, sh_), min(1.0, alpha * b * 1.15)))
            if b < 1.0:
                ops.append(("text", col(white), tx, ty, (word.mask, mw, mh), alpha * (1.0 - b)))
        return ops

    def _realize(self, op, W, H):
        """Turns an op into (color, x, y, mask) with only the on-screen part resized."""
        kind, color, x, y, (src, w, h), alpha = op
        if w <= 0 or h <= 0 or x >= W or y >= H or x + w <= 0 or y + h <= 0:
            return None
        vx0, vy0 = max(0, x), max(0, y)
        vx1, vy1 = min(W, x + w), min(H, y + h)
        if (vx0, vy0, vx1, vy1) == (x, y, x + w, y + h):
            if (w, h) == src.size:
                m = src
            else:
                ck = (id(src), w, h)
                hit = self._realize_cache.get(ck)
                if hit is not None and hit[0] is src:
                    m = hit[1]
                else:
                    m = src.resize((w, h), Image.Resampling.BILINEAR)
                    if len(self._realize_cache) > 96:
                        self._realize_cache.clear()
                    self._realize_cache[ck] = (src, m)
        else:
            sx = src.width / w
            sy = src.height / h
            box = ((vx0 - x) * sx, (vy0 - y) * sy, (vx1 - x) * sx, (vy1 - y) * sy)
            m = src.resize((vx1 - vx0, vy1 - vy0), Image.Resampling.BILINEAR, box=box)
            x, y = vx0, vy0
        if alpha < 0.998:
            m = m.point(_alpha_lut(alpha))
        return (color, x, y, m)

    def _dust_sprites(self):
        if self._dust_cache is None:
            sprites = []
            for d in range(2, 7):
                big = Image.new("L", (d * 4 + 8, d * 4 + 8), 0)
                ImageDraw.Draw(big).ellipse([4, 4, 4 + d * 4, 4 + d * 4], fill=255)
                sprites.append(big.filter(ImageFilter.GaussianBlur(d * 0.6)).reduce(4))
            self._dust_cache = sprites
        return self._dust_cache

    def _streak_sprite(self, diag: float, bucket: int):
        key = int(diag)
        if self._streak_cache is None or self._streak_cache[0] != key:
            self._streak_cache = (key, {})
        sprites = self._streak_cache[1]
        hit = sprites.get(bucket)
        if hit is None:
            length = int(diag * 0.085)
            for b in (bucket,):
                ang = math.radians(b * 10.0)
                ca, sa = math.cos(ang), math.sin(ang)
                ss = 2
                L = length * ss
                size = int(L * 1.05) * 2 + 8
                im = Image.new("L", (size, size), 0)
                d = ImageDraw.Draw(im)
                c = size // 2
                steps = 18
                for i in range(steps):
                    u0, u1 = i / steps, (i + 1) / steps
                    a = int(255 * (u1 ** 1.6))
                    d.line([(c - ca * L * (1 - u0), c - sa * L * (1 - u0)), (c - ca * L * (1 - u1), c - sa * L * (1 - u1))],
                           fill=a, width=3)
                im = im.reduce(ss)
                bb = im.getbbox() or (0, 0, 1, 1)
                head = (c // ss - bb[0], c // ss - bb[1])
                hit = (im.crop(bb), head)
            sprites[bucket] = hit
        return hit

    def _draw_particles(self, img, t_song: float, anim_t: float, streaks, W, H, swap, track_boxes=False):
        diag = math.hypot(W, H)
        vp = (W * 0.5, H * 0.565 + 0.26 * (HERO_FRAC * min(W, H)) - 1.75 * HERO_FRAC * min(W, H))
        dust = self._dust_sprites()
        tint = (255, 236, 246)
        col = (tint[2], tint[1], tint[0], 255) if swap else (*tint, 255)
        r_min, r_max = diag * 0.04, diag * 0.78
        boxes = [] if track_boxes else None
        for i in range(DUST_COUNT):
            ang = _unit(i * 3 + 1) * math.tau
            speed = 0.020 + 0.040 * _unit(i * 3 + 2)
            ph = (_unit(i * 3 + 3) + speed * anim_t) % 1.0
            r = r_min + (r_max - r_min) * ph ** 1.7
            px = vp[0] + math.cos(ang) * r
            py = vp[1] + math.sin(ang) * r * 0.82
            if px < -8 or py < -8 or px > W + 8 or py > H + 8:
                continue
            env = min(1.0, ph / 0.12) * min(1.0, (1.0 - ph) / 0.25)
            tw = 0.65 + 0.35 * math.sin(anim_t * (1.3 + 2.2 * _unit(i * 7)) + i)
            a = (0.18 + 0.42 * _unit(i * 5 + 4)) * env * tw
            if a < 0.03:
                continue
            si = min(len(dust) - 1, int((0.25 + 0.75 * ph) * (1 + 3 * _unit(i * 11))))
            spr = dust[si]
            dx, dy = int(px - spr.width / 2), int(py - spr.height / 2)
            img.paste(col, (dx, dy), _faded(spr, a))
            if boxes is not None:
                bx0, by0 = max(0, dx), max(0, dy)
                bx1, by1 = min(W, dx + spr.width), min(H, dy + spr.height)
                if bx1 > bx0 and by1 > by0:
                    boxes.append((bx0, by0, bx1, by1))
        if not streaks:
            return boxes
        sc_tint = _lerp_rgb((255, 255, 255), self._hot, 0.25)
        scol = (sc_tint[2], sc_tint[1], sc_tint[0], 255) if swap else (*sc_tint, 255)
        for j, age in streaks:
            u = age / STREAK_LIFE
            for i in range(9):
                hseed = j * 131 + i * 17
                ang_deg = 12.0 + 156.0 * _unit(hseed)
                r0 = diag * (0.10 + 0.22 * _unit(hseed + 1))
                spd = diag * (0.85 + 0.65 * _unit(hseed + 2))
                r = r0 + spd * age
                ang = math.radians(ang_deg)
                hx = vp[0] + math.cos(ang) * r
                hy = vp[1] + math.sin(ang) * r
                if hx < -40 or hy < -40 or hx > W + 40 or hy > H + 40:
                    continue
                a = 0.55 * (1.0 - u) ** 1.4 * min(1.0, u / 0.10) * (0.5 + 0.5 * _unit(hseed + 3))
                if a < 0.03:
                    continue
                spr, head = self._streak_sprite(diag, int(round(ang_deg / 10.0)) % 36)
                dx, dy = int(hx - head[0]), int(hy - head[1])
                img.paste(scol, (dx, dy), _faded(spr, a, 12))
                if boxes is not None:
                    bx0, by0 = max(0, dx), max(0, dy)
                    bx1, by1 = min(W, dx + spr.width), min(H, dy + spr.height)
                    if bx1 > bx0 and by1 > by0:
                        boxes.append((bx0, by0, bx1, by1))
        return boxes

    def _compose(self, target, bg, layers, swap, W, H, base_text=(255, 255, 255)):
        """Draws background + layers into target (RGBA, W x H) using parallel bands."""
        raw_ops = []
        for layer in layers:
            raw_ops.extend(self._ops_for(layer, swap, W, H, base_text))
        if not raw_ops:
            target.paste(bg, (0, 0))
            return
        realized = list(self._frame_pool.map(lambda op: self._realize(op, W, H), raw_ops))
        ops = [r for r in realized if r is not None]
        if not ops:
            target.paste(bg, (0, 0))
            return
        y_lo = max(0, min(o[2] for o in ops))
        y_hi = min(H, max(o[2] + o[3].height for o in ops))
        if y_hi - y_lo < 48:
            cuts = [0, H]
        else:
            third = (y_hi - y_lo) / 3.0
            c1 = int(y_lo + third)
            c2 = int(y_lo + 2 * third)
            cuts = [0, c1, c2, H]

        def _band(i):
            y0, y1 = cuts[i], cuts[i + 1]
            if y1 <= y0:
                return None
            band = bg.crop((0, y0, W, y1))
            for color, x, y, m in ops:
                if y >= y1 or y + m.height <= y0:
                    continue
                band.paste(color, (x, y - y0), m)
            return (band, y0)

        for res in self._frame_pool.map(_band, range(len(cuts) - 1)):
            if res is not None:
                target.paste(res[0], (0, res[1]))

    NBANDS = 4

    def dib_views(self, buf, W: int, H: int):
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
            edges = [int(round(i * H / self.NBANDS)) for i in range(self.NBANDS + 1)]
            bands = []
            for i in range(self.NBANDS):
                y0, y1 = edges[i], edges[i + 1]
                v = Image.frombuffer("RGBA", (W, y1 - y0), mv[y0 * W * 4:y1 * W * 4], "raw", "RGBA", 0, 1)
                v.readonly = 0
                bands.append((v, y0, y1))
            self._views = (full, bands)
            self._view_key = key
            self._bg_bands = None
            self._static_sig = None
        return self._views

    def _compose_bands(self, bands, bg, layers, W, H, base_text=(255, 255, 255)):
        raw_ops = []
        for layer in layers:
            raw_ops.extend(self._ops_for(layer, True, W, H, base_text))
        realized = list(self._frame_pool.map(lambda op: self._realize(op, W, H), raw_ops)) if raw_ops else []
        ops = [r for r in realized if r is not None]
        if self._bg_bands is None or len(self._bg_bands) != len(bands):
            self._bg_bands = [bg.crop((0, y0, W, y1)) for (_v, y0, y1) in bands]
            self._band_prev = [None] * len(bands)
            self._force_full_bg = True

        full_redraw = self._force_full_bg
        self._force_full_bg = False

        if full_redraw:
            def _band(i):
                v, y0, y1 = bands[i]
                bh = y1 - y0
                v.paste(self._bg_bands[i], (0, 0))
                cur = None
                for color, x, y, m in ops:
                    if y >= y1 or y + m.height <= y0:
                        continue
                    v.paste(color, (x, y - y0), m)
                    ox0 = max(0, x); oy0 = max(0, y - y0)
                    ox1 = min(W, x + m.width); oy1 = min(bh, y - y0 + m.height)
                    if ox1 > ox0 and oy1 > oy0:
                        cur = (ox0, oy0, ox1, oy1) if cur is None else (
                            min(cur[0], ox0), min(cur[1], oy0), max(cur[2], ox1), max(cur[3], oy1)
                        )
                self._band_prev[i] = cur
            list(self._frame_pool.map(_band, range(len(bands))))
            self._prev_particle_boxes = []
            return

        # Restore any dust/streak boxes outside the band word area from background
        for rx0, ry0, rx1, ry1 in self._prev_particle_boxes:
            for bi, (v, y0, y1) in enumerate(bands):
                iy0, iy1 = max(y0, ry0), min(y1, ry1)
                if iy1 > iy0:
                    pb = self._band_prev[bi]
                    ly0, ly1 = iy0 - y0, iy1 - y0
                    if pb and pb[0] <= rx0 and pb[1] <= ly0 and pb[2] >= rx1 and pb[3] >= ly1:
                        continue
                    v.paste(self._bg_bands[bi].crop((rx0, ly0, rx1, ly1)), (rx0, ly0))
        self._prev_particle_boxes = []

        def _band_dirty(i):
            v, y0, y1 = bands[i]
            bh = y1 - y0
            pb = self._band_prev[i]
            b_ops = []
            cur = None
            for op in ops:
                color, x, y, m = op
                if y >= y1 or y + m.height <= y0:
                    continue
                b_ops.append(op)
                ox0 = max(0, x); oy0 = max(0, y - y0)
                ox1 = min(W, x + m.width); oy1 = min(bh, y - y0 + m.height)
                if ox1 > ox0 and oy1 > oy0:
                    cur = (ox0, oy0, ox1, oy1) if cur is None else (
                        min(cur[0], ox0), min(cur[1], oy0), max(cur[2], ox1), max(cur[3], oy1)
                    )
            if pb is None and cur is None:
                return
            if pb is not None and cur is not None:
                ux0, uy0, ux1, uy1 = min(pb[0], cur[0]), min(pb[1], cur[1]), max(pb[2], cur[2]), max(pb[3], cur[3])
            else:
                ux0, uy0, ux1, uy1 = pb if pb is not None else cur
            if (ux1 - ux0) * (uy1 - uy0) >= W * bh * 0.72:
                v.paste(self._bg_bands[i], (0, 0))
            else:
                v.paste(self._bg_bands[i].crop((ux0, uy0, ux1, uy1)), (ux0, uy0))
            for color, x, y, m in b_ops:
                v.paste(color, (x, y - y0), m)
            self._band_prev[i] = cur

        list(self._frame_pool.map(_band_dirty, range(len(bands))))

    def _prefetch(self, seq, starts, t, base_px, W):
        k = bisect.bisect_right(starts, t) - 1
        for j in range(max(0, k), min(len(seq), k + 1 + BAKE_AHEAD)):
            _s, _e, text, icon, _src = seq[j]
            self._word(text, icon, self.hero_size(text, icon, base_px, W), sync=False)

    # ------------------------------------------------------------------ public
    def base_px(self, W: int, H: int, font_scale: float) -> int:
        # Above ~0.27 of the screen height four stacked rows can no longer fit, so Bloom's
        # size stops growing there instead of letting the words collide.
        px = HERO_FRAC * min(W, H) * max(0.4, float(font_scale or 1.0))
        return max(16, int(min(px, H * 0.27)))

    def _title_layers(self, title, artist, W, H, base_px):
        layers = []
        if title:
            Fk = self.hero_size(title, None, base_px, W)
            vu = min(float(base_px), H * 0.25)
            Y0 = H * 0.565 + 0.26 * vu
            layers.append(("word", -2, title, None, Fk, 1.0, W * 0.5, Y0, 1.0, 0.0, 0.0))
            if artist:
                Fa = self.hero_size(artist, None, base_px, W)
                layers.insert(0, ("word", -3, artist, None, Fa, SLOTS[1][0], W * 0.5,
                                  Y0 + SLOTS[1][1] * vu, 0.90, 0.0, 0.0))
        return layers

    def frame_layers(self, flat_words, t_song, title, artist, W, H, font_scale, beat: float = 0.0):
        base_px = self.base_px(W, H, font_scale)
        seq, starts = self._sequence(flat_words)
        if not seq:
            return self._title_layers(title, artist, W, H, base_px), True, [], base_px
        layers, settled, streaks = self._layers(seq, starts, t_song, W, H, base_px, beat)
        if t_song < starts[0] - LOOKAHEAD_SEC - 0.6:
            # Intro: show the track until the first words come into view.
            fade = min(1.0, (starts[0] - LOOKAHEAD_SEC - 0.6 - t_song) / 0.6)
            for lay in self._title_layers(title, artist, W, H, base_px):
                lay = list(lay)
                lay[8] *= fade
                layers.append(tuple(lay))
            if fade < 1.0:
                settled = False
        self._prefetch(seq, starts, t_song, base_px, W)
        return layers, settled, streaks, base_px

    @staticmethod
    def _sig(layers):
        return tuple((l[0], l[1], l[2], l[4], round(l[5], 4), int(round(l[6])), int(round(l[7])),
                      round(l[8], 3), round(l[9], 3), round(l[10], 3)) for l in layers)

    def render_rgba(self, W, H, flat_words, t_song, anim_t, title, artist, album_art, accent, sec, font_scale, beat=0.0, text_color=(255, 255, 255)):
        """Full frame in normal RGBA order (crossfades, macOS, previews)."""
        bg = self._ensure_background(W, H, album_art, accent, sec, swap=False)
        layers, _settled, streaks, _b = self.frame_layers(flat_words, t_song, title, artist, W, H, font_scale, beat)
        img = Image.new("RGBA", (W, H))
        self._compose(img, bg, layers, False, W, H, base_text=text_color)
        self._draw_particles(img, t_song, anim_t, streaks, W, H, False)
        return img

    def present(self, buf, W, H, flat_words, t_song, anim_t, title, artist, album_art, accent, sec, font_scale, beat=0.0, text_color=(255, 255, 255)):
        """Draws one frame straight into the layered window's BGRA pixel memory (`buf`)."""
        view, bands = self.dib_views(buf, W, H)
        bg = self._ensure_background(W, H, album_art, accent, sec, swap=True)
        layers, settled, streaks, _b = self.frame_layers(flat_words, t_song, title, artist, W, H, font_scale, beat)
        tcol = tuple(int(c) for c in text_color[:3])
        sig = (self._bg_key, tcol, self._sig(layers))
        if (settled and sig == self._static_sig and self._static_img is not None
                and self._static_swap and not self._force_full_bg):
            # Nothing but slow dust moves: refresh at half rate and restore only tiny dust boxes.
            self._parity ^= 1
            if self._parity:
                return False
            for rx0, ry0, rx1, ry1 in self._prev_particle_boxes:
                view.paste(self._static_img.crop((rx0, ry0, rx1, ry1)), (rx0, ry0))
        else:
            self._compose_bands(bands, bg, layers, W, H, base_text=tcol)
            if settled:
                self._static_img = view.copy()
                self._static_sig = sig
                self._static_swap = True
            else:
                self._static_sig = None
        self._prev_particle_boxes = self._draw_particles(view, t_song, anim_t, streaks, W, H, True, track_boxes=True) or []
        return True

    def snapshot_from_view(self, view):
        """Normal-order copy of what is on screen (for crossfading out of Bloom)."""
        try:
            b, g, r, a = view.split()
            return Image.merge("RGBA", (r, g, b, a))
        except Exception:
            return None

    def reset(self):
        self._static_sig = None
        self._static_img = None
        self._force_full_bg = True
        self._prev_particle_boxes = []
        self._band_prev = None
