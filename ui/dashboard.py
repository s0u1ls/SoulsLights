import tkinter as tk
import customtkinter as ctk
from tkinter import colorchooser
import os
import sys
import time
import math
import random
import queue
from copy import deepcopy
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageTk, ImageChops

from core.config_manager import DEFAULT_CONFIG
from core.platform_utils import (
    IS_MAC, IS_WIN, get_monitors, get_cursor_pos,
    load_pil_font, get_resource_path, UI_FONT_FAMILY
)
from core.qr_gen import render_qr_rgba

if IS_WIN:
    import ctypes
    from ctypes import wintypes
    import uuid
    from core.win32_utils import (
        user32, kernel32, RECT, POINT, WNDCLASSEXW, WNDPROC, LRESULT,
        LayeredSurface, HWND_BOTTOM, HWND_TOPMOST, WS_POPUP,
        WS_EX_LAYERED, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE,
        SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE, SW_HIDE, SW_SHOWNOACTIVATE,
    )

    class _MINI_WINDOWPOS(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("hwndInsertAfter", wintypes.HWND),
            ("x", ctypes.c_int),
            ("y", ctypes.c_int),
            ("cx", ctypes.c_int),
            ("cy", ctypes.c_int),
            ("flags", wintypes.UINT),
        ]

    try:
        user32.SetCapture.argtypes = [wintypes.HWND]
        user32.SetCapture.restype = wintypes.HWND
    except Exception:
        pass
elif IS_MAC:
    from core.mac_utils import MacOverlayWindow, MacLayeredSurface

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

# Exact 10 styles matching Picture 2 in order, with Verci atmospheric palettes & descriptions
STYLE_CATALOG = [
    ("Ship", "Kinetic type", "Words land one by one on a wall that drifts in 3D.", (6, 46, 74), (166, 84, 38)),
    ("Fisheye", "Kinetic type", "3D spherical barrel-warped hero typography with beat bounce.", (66, 16, 84), (178, 86, 46)),
    ("Visual", "Kinetic type", "Centered kinetic word stack paired with expressive icons.", (10, 74, 64), (168, 128, 42)),
    ("Fisheye Visual", "Kinetic type", "Chromatic fisheye dome with floating expressive word icons.", (64, 22, 58), (166, 98, 56)),
    ("Codestyle", "Motion scenes", "Lyrics typed live as syntax code under a blinking red cursor.", (14, 42, 68), (118, 44, 34)),
    ("Codestyle Visual", "Motion scenes", "Live-typing comment stream paired with expressive icons.", (24, 24, 64), (146, 56, 86)),
    ("Branches", "Motion scenes", "A glowing curve draws itself as each word lights a pin node.", (12, 56, 40), (48, 134, 88)),
    ("Web", "Motion scenes", "Each line spins into an orbital spiderweb around a silver spider.", (42, 26, 14), (176, 96, 36)),
    ("Constellation", "Motion scenes", "Full-line random starfield connected by glowing shooting stars.", (24, 20, 64), (92, 72, 146)),
    ("Bloom", "Kinetic type", "The sung word glows large over the blurred album cover, the next words waiting above; each new word rushes past you.", (40, 16, 70), (236, 64, 110)),
    ("Book", "Motion scenes", "The line is printed inside a page of a novel and a highlighter sweeps through it as it is sung; each new line whips to a new page.", (64, 60, 40), (226, 196, 40)),
    ("Karaoke", "Kinetic type", "Black-weight poster line on blurred album colour, active word lit with a caret.", (58, 12, 40), (232, 92, 150)),
    ("Native Design", "Phone screens", "Lyrics arrive live as a clean iOS message thread.", (12, 46, 84), (48, 118, 176)),
]

STYLE_OPTIONS = [s[0] for s in STYLE_CATALOG]
STYLE_META = {name: (cat, desc, c1, c2) for name, cat, desc, c1, c2 in STYLE_CATALOG}


def _find_icon_path() -> str:
    if IS_MAC:
        p = get_resource_path(os.path.join("assets", "app_icon.png"))
        if p:
            return p
    return get_resource_path("app_icon.ico")


def _load_font(name: str, size: int):
    return load_pil_font(name, size)


_MASK_CACHE = {}


def _rounded_mask(w: int, h: int, radius: int) -> Image.Image:
    key = (w, h, radius)
    m = _MASK_CACHE.get(key)
    if m is None:
        if len(_MASK_CACHE) > 48:
            _MASK_CACHE.clear()
        # 2x supersampled mask for silky smooth anti-aliased corners
        m2 = Image.new("L", (w * 2, h * 2), 0)
        ImageDraw.Draw(m2).rounded_rectangle([0, 0, w * 2 - 1, h * 2 - 1], radius=radius * 2, fill=255)
        m = m2.resize((w, h), Image.Resampling.BILINEAR)
        _MASK_CACHE[key] = m
    return m


_PILL_BORDER_CACHE = {}


def _rounded_outline_overlay(w: int, h: int, radius: int, color: tuple, width: int = 1) -> Image.Image:
    key = (w, h, radius, color, width)
    cached = _PILL_BORDER_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_PILL_BORDER_CACHE) > 96:
        _PILL_BORDER_CACHE.clear()
    sc = 2
    img2 = Image.new("RGBA", (w * sc, h * sc), (0, 0, 0, 0))
    ImageDraw.Draw(img2).rounded_rectangle(
        [0, 0, w * sc - 1, h * sc - 1], radius=radius * sc, outline=color, width=max(2, width * sc)
    )
    out = img2.resize((w, h), Image.Resampling.LANCZOS)
    _PILL_BORDER_CACHE[key] = out
    return out


def _draw_frosted_pill(
    canvas_rgba: Image.Image, box: tuple, radius: int,
    tint=(24, 27, 34, 150), border_col=(255, 255, 255, 78), blur_r: int = 14
):
    """Composites a Gaussian-blurred Liquid-Glass pill with 2x LANCZOS anti-aliased border rim."""
    x0, y0, x1, y1 = [int(v) for v in box]
    x0c, y0c = max(0, x0), max(0, y0)
    x1c, y1c = min(canvas_rgba.width, x1), min(canvas_rgba.height, y1)
    if x1c <= x0c + 2 or y1c <= y0c + 2:
        return
    under = canvas_rgba.crop((x0c, y0c, x1c, y1c)).filter(ImageFilter.GaussianBlur(blur_r))
    glass = Image.new("RGBA", under.size, tint)
    blended = Image.alpha_composite(under, glass)
    r_eff = min(radius, min(under.width, under.height) // 2)
    mask = _rounded_mask(under.width, under.height, r_eff)
    canvas_rgba.paste(blended, (x0c, y0c), mask)
    if border_col and border_col[3] > 0:
        rim = _rounded_outline_overlay(under.width, under.height, r_eff, border_col, width=1)
        canvas_rgba.alpha_composite(rim, (x0c, y0c))


_ICON_CACHE = {}


def _draw_round_polyline(d: ImageDraw.ImageDraw, pts, width: float, fill):
    """Draws an anti-aliased multi-segment stroke with circular round caps & joints at 4x scale."""
    r = max(1, int(round(width * 0.5)))
    for i in range(len(pts) - 1):
        d.line([pts[i], pts[i + 1]], fill=fill, width=max(1, int(round(width))))
    for px, py in pts:
        d.ellipse([px - r, py - r, px + r, py + r], fill=fill)


def _get_hi_icon(name: str, size: int = 24, state=None) -> Image.Image:
    """Renders silky-smooth 4x supersampled LANCZOS vector icons (zero pixelation)."""
    key = (name, size, state)
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_ICON_CACHE) > 96:
        _ICON_CACHE.clear()

    sc = 4
    S = size * sc
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = S * 0.5, S * 0.5
    u = S / 24.0

    if name == "spotify":
        # Authentic Spotify circular green emblem + 3 slightly-clockwise tilted arched soundbars
        pad = 0.8 * u
        d.ellipse([pad, pad, S - pad, S - pad], fill=(29, 185, 84, 255))
        tilt = math.radians(8.5)
        cos_t, sin_t = math.cos(tilt), math.sin(tilt)
        bars = [
            (-2.6, 5.9, 2.55, 2.15),
            (1.0, 4.8, 1.95, 1.85),
            (4.3, 3.7, 1.45, 1.60),
        ]
        for y_off, half_x, arch, sw in bars:
            pts = []
            for k in range(15):
                t = (k / 14.0) * 2.0 - 1.0
                lx = t * half_x * u
                ly = (y_off - arch * (1.0 - t * t)) * u
                rx = cx + lx * cos_t - ly * sin_t
                ry = cy + lx * sin_t + ly * cos_t
                pts.append((rx, ry))
            _draw_round_polyline(d, pts, sw * u, (12, 16, 14, 255))

    elif name == "music_note":
        is_play = bool(state)
        pad = 0.8 * u
        d.ellipse([pad, pad, S - pad, S - pad], fill=(56, 60, 72, 235), outline=(255, 255, 255, 42), width=int(0.8 * u))
        fg = (242, 246, 255, 245) if is_play else (200, 206, 220, 210)
        # Double eighth note cleanly centered
        d.ellipse([5.8 * u, 14.2 * u, 10.2 * u, 17.8 * u], fill=fg)
        d.ellipse([12.8 * u, 13.0 * u, 17.2 * u, 16.6 * u], fill=fg)
        _draw_round_polyline(d, [(9.5 * u, 15.8 * u), (9.5 * u, 7.2 * u)], 1.65 * u, fg)
        _draw_round_polyline(d, [(16.5 * u, 14.6 * u), (16.5 * u, 6.0 * u)], 1.65 * u, fg)
        d.polygon([(8.8 * u, 6.8 * u), (17.2 * u, 5.4 * u), (17.2 * u, 7.9 * u), (8.8 * u, 9.3 * u)], fill=fg)

    elif name in ("lock_closed", "lock_open", "lock_dark", "unlock_dark"):
        locked = ("closed" in name or name == "lock_dark")
        dark_ink = ("dark" in name)
        col = (14, 17, 24, 255) if dark_ink else (242, 246, 255, 240)
        # Smooth shackle
        sh_pts = []
        r_sh = 3.6 * u
        sx_off = 0.0 if locked else 1.4 * u
        a_start, a_end = (180, 360) if locked else (205, 390)
        for k in range(19):
            ang = math.radians(a_start + (a_end - a_start) * (k / 18.0))
            sh_pts.append((cx + sx_off + math.cos(ang) * r_sh, 10.6 * u + math.sin(ang) * r_sh))
        if locked:
            sh_pts.append((cx + r_sh, 12.2 * u))
            sh_pts.insert(0, (cx - r_sh, 12.2 * u))
        _draw_round_polyline(d, sh_pts, 1.85 * u, col)
        # Lock body
        bx0, by0, bx1, by1 = 6.2 * u, 11.2 * u, 17.8 * u, 19.6 * u
        if locked or dark_ink:
            d.rounded_rectangle([bx0, by0, bx1, by1], radius=int(2.4 * u), fill=col)
        else:
            d.rounded_rectangle([bx0, by0, bx1, by1], radius=int(2.4 * u), outline=col, width=int(1.7 * u))

    elif name == "refresh":
        col = (242, 246, 255, 240)
        rr = 6.6 * u
        pts = []
        for k in range(28):
            ang = math.radians(48 + 275 * (k / 27.0))
            pts.append((cx + math.cos(ang) * rr, cy + math.sin(ang) * rr))
        _draw_round_polyline(d, pts, 1.9 * u, col)
        # Arrowhead at ~323 deg
        ax, ay = pts[-1]
        d.polygon([
            (ax + 1.4 * u, ay - 2.6 * u),
            (ax + 2.4 * u, ay + 2.2 * u),
            (ax - 2.5 * u, ay + 1.2 * u),
        ], fill=col)

    elif name == "power":
        is_on = bool(state)
        col = (48, 209, 88, 255) if is_on else (255, 105, 97, 240)
        rr = 6.4 * u
        pts = []
        for k in range(28):
            ang = math.radians(-50 + 280 * (k / 27.0))
            pts.append((cx + math.cos(ang) * rr, cy + 0.8 * u + math.sin(ang) * rr))
        _draw_round_polyline(d, pts, 2.1 * u, col)
        _draw_round_polyline(d, [(cx, cy - 6.6 * u), (cx, cy + 0.4 * u)], 2.2 * u, col)

    elif name == "pin":
        dark_ink = bool(state)
        col = (14, 17, 24, 255) if dark_ink else (232, 238, 248, 238)
        # Tilted sleek thumbtack glyph at 4x
        d.polygon([
            (13.8 * u, 5.2 * u), (18.8 * u, 10.2 * u),
            (16.6 * u, 11.4 * u), (14.4 * u, 14.8 * u),
            (9.2 * u, 9.6 * u), (12.6 * u, 7.4 * u),
        ], outline=col, fill=col if dark_ink else None, width=int(1.6 * u))
        _draw_round_polyline(d, [(11.8 * u, 12.2 * u), (6.0 * u, 18.0 * u)], 1.85 * u, col)

    elif name in ("chev_l", "chev_r"):
        col = (242, 246, 255, 225)
        if name == "chev_l":
            pts = [(15.2 * u, 4.8 * u), (7.8 * u, 12.0 * u), (15.2 * u, 19.2 * u)]
        else:
            pts = [(8.8 * u, 4.8 * u), (16.2 * u, 12.0 * u), (8.8 * u, 19.2 * u)]
        _draw_round_polyline(d, pts, 1.9 * u, col)

    elif name == "check":
        col = state if state else (14, 17, 24, 255)
        _draw_round_polyline(d, [(5.5 * u, 12.6 * u), (10.0 * u, 17.0 * u), (18.6 * u, 7.6 * u)], 2.4 * u, col)

    elif name == "win_min":
        _draw_round_polyline(d, [(5.5 * u, 12.5 * u), (18.5 * u, 12.5 * u)], 1.65 * u, (230, 236, 248, 220))

    elif name == "win_max":
        d.rounded_rectangle([6.2 * u, 6.2 * u, 17.8 * u, 17.8 * u], radius=int(2.2 * u), outline=(230, 236, 248, 220), width=int(1.6 * u))

    elif name == "win_close":
        col = state if state else (230, 236, 248, 225)
        _draw_round_polyline(d, [(6.6 * u, 6.6 * u), (17.4 * u, 17.4 * u)], 1.75 * u, col)
        _draw_round_polyline(d, [(17.4 * u, 6.6 * u), (6.6 * u, 17.4 * u)], 1.75 * u, col)

    out = img.resize((size, size), Image.Resampling.LANCZOS)
    _ICON_CACHE[key] = out
    return out


_PURPLE_FILL_CACHE = {}


def _get_purple_gradient_bar(w: int, h: int) -> Image.Image:
    key = (w, h)
    cached = _PURPLE_FILL_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_PURPLE_FILL_CACHE) > 48:
        _PURPLE_FILL_CACHE.clear()
    strip = Image.new("RGBA", (max(2, w), 1))
    px = strip.load()
    c0, c1, c2 = (109, 40, 217), (168, 85, 247), (216, 180, 254)
    for x in range(max(2, w)):
        u = x / max(1, w - 1)
        if u < 0.65:
            k = u / 0.65
            r = int(c0[0] + (c1[0] - c0[0]) * k)
            g = int(c0[1] + (c1[1] - c0[1]) * k)
            b = int(c0[2] + (c1[2] - c0[2]) * k)
        else:
            k = (u - 0.65) / 0.35
            r = int(c1[0] + (c2[0] - c1[0]) * k)
            g = int(c1[1] + (c2[1] - c1[1]) * k)
            b = int(c1[2] + (c2[2] - c1[2]) * k)
        px[x, 0] = (r, g, b, 255)
    bar = strip.resize((max(2, w), max(2, h)), Image.Resampling.BILINEAR)
    _PURPLE_FILL_CACHE[key] = bar
    return bar


_GRAD_CACHE = {}


def _make_grainy_gradient(w: int, h: int, c_left: tuple, c_right: tuple, grain: int = 16, seed: int = 7) -> Image.Image:
    """Fast dual-tone atmospheric gradient with authentic Picture 1 / 2 film grain."""
    bw, bh = max(48, w // 4), max(28, h // 4)
    grad = Image.new("RGB", (bw, bh))
    px = grad.load()
    # Add rich dark center contrast + warm copper/accent glow on right edge like Picture 1
    for x in range(bw):
        u = x / max(1, bw - 1)
        su = u ** 1.35
        r_b = c_left[0] * (1.0 - su) + c_right[0] * su
        g_b = c_left[1] * (1.0 - su) + c_right[1] * su
        b_b = c_left[2] * (1.0 - su) + c_right[2] * su
        for y in range(bh):
            v = y / max(1, bh - 1)
            # Subtle brighter band across middle-right matching Pic 1 radial spotlight
            spot = 1.0 - 0.24 * abs(v - 0.45) * 2.0 + 0.14 * math.sin(u * math.pi)
            px[x, y] = (
                max(0, min(255, int(r_b * spot))),
                max(0, min(255, int(g_b * spot))),
                max(0, min(255, int(b_b * spot))),
            )
    img = grad.resize((w, h), Image.Resampling.BILINEAR)
    rng = random.Random(seed)
    nw, nh = min(320, w), min(200, h)
    noise = Image.new("L", (nw, nh))
    nbuf = bytes(max(0, min(255, 128 + rng.randint(-grain, grain))) for _ in range(nw * nh))
    noise.frombytes(nbuf)
    if (nw, nh) != (w, h):
        noise = noise.resize((w, h), Image.Resampling.BILINEAR)
    n_rgb = Image.merge("RGB", (noise, noise, noise))
    return Image.blend(img, n_rgb, 0.18)


def _get_cached_gradient(w: int, h: int, c_left: tuple, c_right: tuple, grain: int, seed: int, radius: int = 0) -> Image.Image:
    key = (w, h, c_left, c_right, grain, seed, radius)
    bg = _GRAD_CACHE.get(key)
    if bg is None:
        if len(_GRAD_CACHE) > 28:
            _GRAD_CACHE.clear()
        rgb = _make_grainy_gradient(w, h, c_left, c_right, grain=grain, seed=seed)
        rgba = rgb.convert("RGBA")
        if radius > 0:
            # Round outer corners smoothly for cards (Picture 2)
            out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            out.paste(rgba, (0, 0), _rounded_mask(w, h, radius))
            rgba = out
        _GRAD_CACHE[key] = rgba
    return _GRAD_CACHE[key].copy()


def _lyric_quality_label(status: str) -> str:
    """Status text with a plain note on how precise the current lyric timing is."""
    st = status or ""
    if not st.startswith("Synced"):
        return st
    lines = st.split("(")[0].replace("Synced", "").strip(" •")
    if "Word Synced" in st:
        quality = "word-timed"
    elif "Est." in st:
        quality = "timing estimated, use Sync Offset if off"
    else:
        quality = "line-timed, words estimated"
    return f"{lines} • {quality}" if lines else quality


_PREVIEW_LAYERS = {}  # blurred preview layers that only depend on size

def _render_style_preview(style_name: str, w: int, h: int, c_left: tuple, c_right: tuple, is_hero: bool = False, t_phase: float = 0.0, radius: int = 0) -> Image.Image:
    """Renders 1:1 Verci Picture 1 hero artwork OR Picture 2 style card preview (static or animated on hover)."""
    img = _get_cached_gradient(w, h, c_left, c_right, 20 if is_hero else 16, hash(style_name) & 0xFFFF, radius=radius)
    d = ImageDraw.Draw(img)
    s = (h / 450.0) if is_hero else (h / 128.0)

    f_big = _load_font("segoeuib.ttf", max(12, int(44 * s)))
    f_med = _load_font("segoeui.ttf", max(10, int(22 * s)))
    f_sm = _load_font("segoeui.ttf", max(8, int(13 * s)))
    f_mono = _load_font("cour.ttf", max(8, int(15 * s)))

    cx = w // 2
    cy = int(h * 0.43) if is_hero else (h // 2)
    step = int(t_phase * 2.2)

    if style_name == "Ship":
        words = ["clock", "in", "the", "city", "slows", "down"]
        act_i = (3 + step) % len(words) if t_phase > 0 else 3
        drift_x = int(9 * s * math.sin(t_phase * 1.4))
        if is_hero:
            # Matches Pic 1 center preview: tilted muted "clock" + crisp bold "Every"
            if t_phase <= 0.15:
                d.text((cx - int(76 * s), cy + int(2 * s)), "clock", font=f_med, fill=(215, 228, 242, 165))
                d.text((cx - int(14 * s), cy - int(28 * s)), "Every", font=f_big, fill=(242, 248, 255, 245))
            else:
                prev_w = words[max(0, act_i - 1)]
                cur_w = words[act_i]
                d.text((cx - int(76 * s) + drift_x, cy + int(2 * s)), prev_w, font=f_med, fill=(215, 228, 242, 165))
                d.text((cx - int(10 * s) + drift_x, cy - int(28 * s)), cur_w, font=f_big, fill=(242, 248, 255, 245))
        else:
            yy = int(10 * s)
            for idx_w, wt in enumerate(words):
                bb = d.textbbox((0, 0), wt, font=f_sm)
                tw, th = bb[2] - bb[0], bb[3] - bb[1]
                dx_w = (drift_x // 2 if idx_w == act_i else 0) + (idx_w % 2 - 0.5) * 4 * s
                if idx_w == act_i:
                    px0 = int(cx - tw / 2 - 6 + dx_w)
                    py0 = int(yy - 2)
                    d.rounded_rectangle([px0, py0, px0 + tw + 12, py0 + th + 5], radius=3, fill=(244, 247, 255, 248))
                    d.text((int(cx - tw / 2 - bb[0] + dx_w), int(yy - bb[1] + 1)), wt, font=f_sm, fill=(14, 18, 26, 255))
                else:
                    d.text((int(cx - tw / 2 - bb[0] + dx_w), int(yy - bb[1])), wt, font=f_sm, fill=(225, 234, 246, 200))
                yy += int(18.5 * s)

    elif style_name in ("Fisheye", "Fisheye Visual"):
        is_vis = ("Visual" in style_name)
        rows = [("the", 0.28, False), ("moon" if is_vis else "till", 0.48, True), ("can" if is_vis else "morning", 0.68, False)]
        pulse_i = step % len(rows) if t_phase > 0 else 1
        for ri, (txt, yf, _) in enumerate(rows):
            big = (ri == pulse_i)
            f_u = f_big if (big and is_hero) else (f_med if (big or is_hero) else f_sm)
            tw = d.textlength(txt, font=f_u)
            bob = int(3 * s * math.sin(t_phase * 3.0 + ri))
            y_r = int(h * (0.28 + ri * 0.14 if is_hero else yf)) - 10 + bob
            d.text((cx - tw / 2, y_r), txt, font=f_u, fill=(255, 255, 255, 250 if big else 185))
        if is_vis:
            d.ellipse([cx + int(36 * s), int(cy - 6 * s), cx + int(46 * s), int(cy + 4 * s)], fill=(255, 238, 180, 240))

    elif style_name == "Visual":
        lines = ["water,", "fire", "in", "the"]
        act_v = step % len(lines) if t_phase > 0 else 0
        yy = int(cy - 38 * s) if is_hero else int(h * 0.16)
        f_card_b = _load_font("segoeuib.ttf", max(9, int(14 * s)))
        for idx_l, lt in enumerate(lines):
            is_a = (idx_l == act_v)
            f_u = f_big if (is_a and is_hero) else (f_med if is_hero else (f_card_b if is_a else f_sm))
            tw = d.textlength(lt, font=f_u)
            d.text((cx - tw / 2 + int(8 * s), yy), lt, font=f_u, fill=(255, 255, 255, 250 if is_a else 165))
            if idx_l <= 1 or is_a:
                r_i = int((5 if is_a else 4) * s)
                d.ellipse([cx - tw / 2 - int(9 * s), yy + 3, cx - tw / 2 - int(9 * s) + r_i * 2, yy + 3 + r_i * 2], fill=(215, 250, 235, 240 if is_a else 190))
            yy += int((36 if is_hero else 24) * s)

    elif style_name in ("Codestyle", "Codestyle Visual"):
        is_vis = ("Visual" in style_name)
        t1 = "till(the)" if is_vis else "till.the(road)"
        full_t2 = "// morning" if is_vis else "run"
        prog_c = 1.0 if t_phase <= 0.85 else (0.35 + 0.65 * ((t_phase * 0.65) % 1.0))
        t2 = full_t2[: max(1, int(math.ceil(len(full_t2) * prog_c)))]
        f_c = f_med if is_hero else f_mono
        tw1 = d.textlength(t1, font=f_c)
        tw2 = d.textlength(t2, font=f_c)
        y1 = int(cy - 18 * s)
        y2 = int(cy + 14 * s)
        d.text((cx - tw1 / 2, y1), t1, font=f_c, fill=(195, 210, 230, 175))
        if is_vis:
            r_sun = max(3, int(4 * s))
            sx = cx - tw2 / 2 - int(12 * s)
            d.ellipse([sx - r_sun, y2 + 6 - r_sun, sx + r_sun, y2 + 6 + r_sun], fill=(250, 204, 21, 240))
            d.text((cx - tw2 / 2, y2), t2, font=f_c, fill=(240, 246, 255, 245))
        else:
            d.text((cx - tw2 / 2 - 4, y2), t2, font=f_c, fill=(96, 175, 255, 250))
        if int(t_phase * 3.0) % 2 == 0:
            cur_x = cx + tw2 / 2 + 3
            d.rectangle([cur_x, y2, cur_x + max(4, int(7 * s)), y2 + max(10, int(16 * s))], fill=(239, 68, 68, 245))

    elif style_name == "Branches":
        pts = [(int(w * (0.14 + 0.18 * i)), int(cy + 11 * s * math.sin(i * 1.4 + t_phase))) for i in range(5)]
        d.line(pts, fill=(205, 242, 222, 165), width=max(1, int(2 * s)))
        lit_idx = step % len(pts) if t_phase > 0 else 2
        for bi, (px, py) in enumerate(pts):
            dy = -int(18 * s) if bi % 2 == 0 else int(18 * s)
            d.line([(px, py), (px, py + dy)], fill=(235, 250, 242, 220 if bi <= lit_idx else 110), width=1)
            rr = max(3, int((4 if bi == lit_idx else 3) * s))
            d.ellipse([px - rr, py + dy - rr, px + rr, py + dy + rr], fill=(255, 255, 255, 250 if bi == lit_idx else 170))

    elif style_name == "Web":
        mr = min(w, h) * (0.29 if is_hero else 0.38)
        rot = t_phase * 0.16
        n_sp = 10
        spokes = [rot + k * (2.0 * math.pi / n_sp) for k in range(n_sp)]
        for a in spokes:
            d.line([(cx, cy), (cx + math.cos(a) * mr, cy + math.sin(a) * mr)], fill=(235, 240, 248, 86), width=1)
        for rk in (0.28, 0.54, 0.78, 1.0):
            rr = mr * rk
            arc = []
            for k in range(n_sp):
                aa0, aa1 = spokes[k], spokes[(k + 1) % n_sp]
                if aa1 < aa0:
                    aa1 += 2.0 * math.pi
                for si in range(5):
                    u = si / 5.0
                    sag = 1.0 - 0.13 * (4.0 * u * (1.0 - u))
                    ang = aa0 + (aa1 - aa0) * u
                    arc.append((cx + math.cos(ang) * rr * sag, cy + math.sin(ang) * rr * sag))
            arc.append(arc[0])
            d.line(arc, fill=(235, 240, 248, 96), width=1)
        # Constellation-style glowing connected sung nodes around the whole web
        w_pts = [
            (int(cx + math.cos(spokes[0]) * mr * 0.72), int(cy + math.sin(spokes[0]) * mr * 0.72)),
            (int(cx + math.cos(spokes[2]) * mr * 0.65), int(cy + math.sin(spokes[2]) * mr * 0.65)),
            (int(cx + math.cos(spokes[4]) * mr * 0.75), int(cy + math.sin(spokes[4]) * mr * 0.75)),
        ]
        d.line(w_pts, fill=(255, 210, 150, 230), width=max(1, int(2 * s)))
        for wi_p, (px, py) in enumerate(w_pts):
            rt = max(3, int((5 if wi_p == 2 else 3) * s))
            d.ellipse([px - rt, py - rt, px + rt, py + rt], fill=(255, 255, 255, 245))
        d.text((w_pts[2][0] - int(14 * s), w_pts[2][1] - int(16 * s)), "paper", font=f_sm, fill=(255, 255, 255, 245))
        sc_sp = (20 if is_hero else 13) * s
        def _sp(pts):
            return [(cx + x * sc_sp, cy + y * sc_sp) for x, y in pts]
        sp_polys = [
            _sp([(-0.15, -0.06), (-0.48, -0.06), (-0.72, -0.34), (-0.52, -0.80), (-0.58, -0.44), (-0.36, -0.10)]),
            _sp([(0.15, -0.06), (0.48, -0.06), (0.72, -0.34), (0.52, -0.80), (0.58, -0.44), (0.36, -0.10)]),
            _sp([(0.0, 0.70), (-0.18, 0.02), (-0.12, -0.18), (0.0, -0.15), (0.12, -0.18), (0.18, 0.02)]),
        ]
        for poly in sp_polys:
            d.polygon(poly, fill=(242, 246, 252, 250), outline=(12, 14, 18, 255))

    elif style_name == "Constellation":
        s_pts = [(int(w * 0.28), int(cy + 16 * s)), (int(w * 0.50), int(cy - 14 * s)), (int(w * 0.72), int(cy + 8 * s))]
        d.line(s_pts, fill=(215, 225, 255, 130), width=1)
        u_m = (t_phase * 0.8) % 1.0
        mx = s_pts[0][0] + (s_pts[1][0] - s_pts[0][0]) * u_m
        my = s_pts[0][1] + (s_pts[1][1] - s_pts[0][1]) * u_m
        d.line([s_pts[0], (mx, my)], fill=(255, 250, 225, 235), width=max(1, int(2 * s)))
        for i, (px, py) in enumerate(s_pts):
            r = max(3, int((6 if i == 1 else 3) * s))
            d.ellipse([px - r, py - r, px + r, py + r], fill=(255, 248, 220, 245 if i == 1 else 160))
        d.text((s_pts[1][0] - int(18 * s), s_pts[1][1] + int(8 * s)), "coming", font=f_sm, fill=(255, 255, 255, 245))

    elif style_name == "Native Design":
        bw = int(w * (0.36 if is_hero else 0.62))
        bx0 = (w - bw) // 2
        pop = int(3 * s * abs(math.sin(t_phase * 1.8)))
        f_tiny = _load_font("segoeui.ttf", max(6, int(7.0 * s)))
        y_top = cy - int(34 * s)
        # Mini dark Apple Maps widget card + stacked iMessage blue bubbles
        mc_h = int(36 * s)
        d.rounded_rectangle([bx0, y_top, bx0 + bw, y_top + mc_h], radius=7, fill=(24, 28, 34, 242), outline=(255, 255, 255, 42))
        d.rounded_rectangle([bx0 + 1, y_top + 1, bx0 + bw - 1, y_top + int(17 * s)], radius=6, fill=(26, 48, 36, 255))
        d.ellipse([cx - int(8 * s), y_top + int(3 * s), cx + int(8 * s), y_top + int(14 * s)], outline=(145, 155, 170, 210), width=1)
        d.ellipse([cx - 2, y_top + int(7 * s), cx + 2, y_top + int(11 * s)], fill=(56, 189, 248, 255))
        d.text((bx0 + 6, y_top + int(20 * s)), "Baby I like your style", font=f_tiny, fill=(248, 250, 255, 245))
        bh_u = max(13, int(15 * s))
        b1_y0 = y_top + mc_h + 5 - pop // 2
        d.rounded_rectangle([bx0 + int(bw * 0.24), b1_y0, bx0 + bw, b1_y0 + bh_u], radius=7, fill=(10, 132, 255, 245))
        d.text((bx0 + int(bw * 0.24) + 6, b1_y0 + int(2.5 * s)), "Grips on your waist", font=f_tiny, fill=(255, 255, 255, 245))
        b2_y0 = b1_y0 + bh_u + 4 + pop // 2
        d.rounded_rectangle([bx0 + int(bw * 0.30), b2_y0, bx0 + bw, b2_y0 + bh_u], radius=7, fill=(0, 118, 255, 255))
        d.text((bx0 + int(bw * 0.30) + 6, b2_y0 + int(2.5 * s)), "You know I don't play", font=f_tiny, fill=(255, 255, 255, 255))

    elif style_name == "Bloom":
        # Blurred cover colours (warm top, red sides, blue centre, dark floor) with the sung word
        # large and the next words waiting above it, smaller and fainter.
        if radius:
            d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=(48, 26, 150, 255))
        else:
            d.rectangle([0, 0, w, h], fill=(48, 26, 150, 255))
        ck = ("bloom_bg", w, h)
        bloom_im = _PREVIEW_LAYERS.get(ck)
        if bloom_im is None:
            bloom_im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            bd = ImageDraw.Draw(bloom_im)
            bd.ellipse([-w * 0.45, -h * 0.05, w * 0.32, h * 1.10], fill=(236, 28, 92, 235))
            bd.ellipse([w * 0.68, -h * 0.05, w * 1.45, h * 1.10], fill=(236, 28, 92, 220))
            bd.ellipse([w * 0.12, -h * 0.75, w * 0.88, h * 0.26], fill=(255, 150, 40, 235))
            bd.rectangle([0, int(h * 0.78), w, h], fill=(40, 10, 40, 210))
            bloom_im = bloom_im.filter(ImageFilter.GaussianBlur(radius=max(4, int(h * 0.15))))
            _PREVIEW_LAYERS[ck] = bloom_im
        img.alpha_composite(bloom_im, (0, 0))
        if radius:
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=255)
            img.putalpha(Image.composite(img.getchannel("A"), mask, mask))
        big_px = max(9, int((116 if is_hero else 30) * s))
        y_word = int(h * 0.62)
        words = (("Baby,", 0.42, 92, 0.30, -0.10), ("you", 0.46, 158, 0.27, 0.06), ("for", 0.53, 240, 0.21, -0.06))
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        for txt, k, a_, dy, dx in words:
            fk = _load_font("segoeuib.ttf", max(6, int(big_px * k)))
            ld.text((cx + int(dx * big_px), y_word - int(dy * h) - int(big_px * 0.32)), txt, font=fk,
                    fill=(250, 246, 252, a_), anchor="ms")
        if is_hero:
            # The previous word rushing down past the viewer, smeared.
            smear_p = 0.5 + 0.5 * math.sin(t_phase * 2.2)
            ck = ("bloom_fx", w, h, big_px)
            fx = _PREVIEW_LAYERS.get(ck)
            if fx is None:
                sm = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                ImageDraw.Draw(sm).text((cx, int(h * 0.98)), "would", font=_load_font("segoeuib.ttf", int(big_px * 1.6)),
                                        fill=(255, 200, 232, 70), anchor="ms")
                sm = sm.filter(ImageFilter.BoxBlur((max(1, int(2 * s)), max(4, int(26 * s)))))
                glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                ImageDraw.Draw(glow).text((cx, y_word), "die", font=_load_font("segoeuib.ttf", big_px),
                                          fill=(255, 196, 228, 190), anchor="ms")
                glow = glow.filter(ImageFilter.GaussianBlur(radius=max(4, int(12 * s))))
                fx = (sm, glow)
                _PREVIEW_LAYERS[ck] = fx
            sm, glow = fx
            # Fade the cached smear by the pulse (alpha channel scaled, colours untouched).
            a = sm.getchannel("A").point(lambda v, k=smear_p: int(v * k))
            sm_now = sm.copy()
            sm_now.putalpha(a)
            layer.alpha_composite(sm_now)
            layer.alpha_composite(glow)
        img.alpha_composite(layer)
        d = ImageDraw.Draw(img)
        d.text((cx, y_word), "die", font=_load_font("segoeuib.ttf", big_px), fill=(255, 251, 251, 250), anchor="ms")

    elif style_name == "Book":
        # A zoomed page of serif prose with the lyric set bold mid-row under a highlighter.
        if radius:
            d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=(250, 248, 243, 255))
        else:
            d.rectangle([0, 0, w, h], fill=(250, 248, 243, 255))
        pitch = h / 6.2
        f_body = _load_font("georgia.ttf", max(6, int(pitch * 0.74)))
        f_lyr = _load_font("seguibl.ttf", max(6, int(pitch * 0.77)))
        ink = (86, 96, 30, 255)
        body = (96, 102, 66, 255)
        rows = ["ken away. In the morning they carried the chairs",
                "long time nothing was heard except the turning",
                "ver. By the close of the summer the small shop",
                None,
                "the following day the letter remained where it",
                "west. Most of those who came by the eastern road",
                "bank of clouds. It was on the third evening"]
        base0 = h * 0.52 + pitch * 0.2 - 3 * pitch
        for i, row in enumerate(rows):
            y = int(base0 + i * pitch)
            if row is not None:
                d.text((-int(pitch * 0.4), y), row, font=f_body, fill=body, anchor="ls")
                continue
            pre = "lded the first time. "
            d.text((-int(pitch * 0.4), y), pre, font=f_body, fill=body, anchor="ls")
            lx = -int(pitch * 0.4) + int(f_body.getlength(pre))
            lyr = "In my heart, I know you"
            full = f_lyr.getlength(lyr)
            prog = 0.55 if t_phase <= 0 else (0.15 + 0.85 * ((t_phase * 0.35) % 1.0))
            mw = max(int(pitch * 0.3), int(full * prog))
            d.rounded_rectangle([lx - 1, int(y - pitch * 0.62), lx + mw, int(y + pitch * 0.2)],
                                radius=int(pitch * 0.3), fill=(244, 210, 20, 255))
            d.text((lx, y), lyr, font=f_lyr, fill=ink, anchor="ls")
            hl = Image.new("L", (w, h), 0)
            ImageDraw.Draw(hl).text((lx, y), lyr, font=f_lyr, fill=255, anchor="ls")
            clip = Image.new("L", (w, h), 0)
            ImageDraw.Draw(clip).rectangle([lx - 1, 0, lx + mw - int(pitch * 0.05), h], fill=255)
            img.paste((214, 250, 40, 255), (0, 0), ImageChops.multiply(hl, clip))
            d.text((lx + int(full + pitch * 0.25), y), "In the", font=f_body, fill=body, anchor="ls")
        if radius:
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=255)
            img.putalpha(Image.composite(img.getchannel("A"), mask, mask))

    elif style_name == "Karaoke":
        if radius:
            d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=(18, 8, 22, 255))
        else:
            d.rectangle([0, 0, w, h], fill=(18, 8, 22, 255))
        bloom_im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        bd = ImageDraw.Draw(bloom_im)
        bd.ellipse([-w * 0.15, h * 0.30, w * 0.70, h * 1.45], fill=(232, 92, 150, 200))
        bd.ellipse([w * 0.45, -h * 0.35, w * 1.25, h * 0.75], fill=(190, 150, 90, 120))
        bd.ellipse([w * 0.10, -h * 0.20, w * 0.80, h * 0.55], fill=(120, 40, 90, 150))
        bloom_im = bloom_im.filter(ImageFilter.GaussianBlur(radius=max(4, int(h * 0.17))))
        img.alpha_composite(bloom_im, (0, 0))
        d = ImageDraw.Draw(img)
        f_k = _load_font("ariblk.ttf", max(9, int((26 if is_hero else 15) * s)))
        f_k_sm = _load_font("ariblk.ttf", max(7, int((18 if is_hero else 11) * s)))
        d.text((cx, int(h * 0.36)), "won't you", font=f_k_sm, fill=(255, 244, 248, 225), anchor="mm")
        act_x = cx + int(14 * s)
        d.text((act_x, int(h * 0.62)), "kiss", font=f_k, fill=(255, 150, 195, 250), anchor="mm")
        bar_h = int((14 if is_hero else 9) * s)
        bar_x = act_x - int(f_k.getlength("kiss") * 0.5) - int(7 * s)
        d.rounded_rectangle([bar_x, int(h * 0.62 - bar_h * 0.5), bar_x + max(2, int(3 * s)), int(h * 0.62 + bar_h * 0.5)],
                            radius=2, fill=(255, 150, 195, 250))

    elif style_name == "Neon Noir":
        d.rectangle([0, 0, w, h], fill=(0, 0, 0, 255))
        pulse = 0.5 + 0.5 * math.sin(t_phase * 2.6)
        glow_im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow_im)
        gr_x = int(w * (0.46 + 0.04 * pulse))
        gr_y = int(h * (0.14 + 0.04 * pulse))
        gd.ellipse([cx - gr_x, cy - gr_y, cx + gr_x, cy + gr_y], fill=(220, 38, 38, int(95 + 60 * pulse)))
        gd.text((cx, cy), "WHAT YOU WANT", font=f_med, fill=(239, 68, 68, 235), anchor="mm")
        glow_im = glow_im.filter(ImageFilter.GaussianBlur(radius=max(4, int(8 * s))))
        img.alpha_composite(glow_im, (0, 0))
        d = ImageDraw.Draw(img)
        d.text((cx, cy), "WHAT YOU WANT", font=f_med, fill=(252, 165, 165, 220), anchor="mm")

    return img


class MiniPlayerPill:
    """Desktop-only per-pixel transparent Liquid-Glass pill (album art + live waveform + playback)."""

    PILL_W = 370
    PILL_H = 68
    SCALE_STEPS = (0.8, 0.9, 1.0, 1.15, 1.3, 1.5)
    HOVER_LINGER_S = 0.45   # keep controls up briefly after the cursor leaves
    FADE_IN_TAU = 0.07      # seconds; exponential ease time constants
    FADE_OUT_TAU = 0.16
    OPACITY_TAU = 0.12

    def __init__(self, dashboard):
        self.dash = dashboard
        self._art_sig = None
        self._art_patch = None
        self._hits = []
        self._phase = 0.0
        self._bars = [0.22] * 12
        self._visible = False
        self._tick_job = None
        self._disposed = False
        self._hover_controls = False
        self._controls_alpha = 0.0
        self._last_inside_t = 0.0
        self._last_frame_t = time.monotonic()

        mons = get_monitors()
        prim = [m for m in mons if m["primary"]] or mons[:1]
        m = prim[0]
        sys_cfg = dashboard.cfg_mgr.config.get("system", {})
        self._scale = self._snap_scale(sys_cfg.get("mini_player_scale", 1.0))
        pw, ph = self._w, self._h
        saved_x, saved_y = sys_cfg.get("mini_player_x"), sys_cfg.get("mini_player_y")
        default_x = m["x"] + max(16, m["w"] - pw - 28)
        default_y = m["y"] + max(16, m["h"] - ph - 96)
        saved_x = int(saved_x) if saved_x is not None else None
        saved_y = int(saved_y) if saved_y is not None else None
        saved_is_visible = saved_x is not None and saved_y is not None and any(
            saved_x + 80 > mon["x"] and saved_x < mon["x"] + mon["w"] - 80
            and saved_y + 32 > mon["y"] and saved_y < mon["y"] + mon["h"] - 32
            for mon in mons
        )
        self._win_x = saved_x if saved_is_visible else default_x
        self._win_y = saved_y if saved_is_visible else default_y
        self._opacity = max(130, min(255, int(sys_cfg.get("mini_player_opacity", 255))))
        self._shown_opacity = float(self._opacity)
        self._pinned_on_top = bool(sys_cfg.get("mini_player_pin_on_top", False))
        self._position_save_job = None

        self._hwnd = None
        self._surf = None
        self._wndproc_ref = None
        self._cls_name = None
        self._dragging = False
        self._drag_off = None
        self._last_fg = None
        self._mac_win = None
        self._mac_surf = None

    # ---- geometry helpers -------------------------------------------------
    @classmethod
    def _snap_scale(cls, value) -> float:
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = 1.0
        return min(cls.SCALE_STEPS, key=lambda s: abs(s - v))

    @property
    def _w(self) -> int:
        return int(round(self.PILL_W * self._scale))

    @property
    def _h(self) -> int:
        return int(round(self.PILL_H * self._scale))

    def _mac_role(self) -> str:
        return "cinema" if self._pinned_on_top else "desktop_lyrics"

    def _step_scale(self, direction: int):
        """Grow (+1) or shrink (-1) the pill one step, keeping its centre in place."""
        steps = self.SCALE_STEPS
        idx = steps.index(self._scale)
        new_idx = max(0, min(len(steps) - 1, idx + (1 if direction > 0 else -1)))
        if new_idx == idx or self._disposed:
            return
        old_w, old_h = self._w, self._h
        self._scale = steps[new_idx]
        new_w, new_h = self._w, self._h
        self._win_x -= (new_w - old_w) // 2
        self._win_y -= (new_h - old_h) // 2
        if IS_WIN and self._hwnd:
            old = self._surf
            self._surf = LayeredSurface(new_w, new_h)
            if old:
                try:
                    old.dispose()
                except Exception:
                    pass
        elif IS_MAC and self._mac_win:
            self._mac_surf = MacLayeredSurface(new_w, new_h)
            self._mac_win.set_geometry(self._win_x, self._win_y, new_w, new_h)
        if self._visible:
            self._render()
        self._schedule_save()

    def _ensure_native_window(self):
        if self._disposed:
            return
        if IS_WIN and not self._hwnd:
            self._surf = LayeredSurface(self._w, self._h)
            self._wndproc_ref = WNDPROC(self._wnd_proc)
            hinst = kernel32.GetModuleHandleW(None)
            cls_name = f"SoulsLightsMiniPill_{uuid.uuid4().hex[:8]}"
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.style = 0
            wc.lpfnWndProc = ctypes.cast(self._wndproc_ref, ctypes.c_void_p).value
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassExW(ctypes.byref(wc))
            self._cls_name = cls_name
            ex_style = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            self._hwnd = user32.CreateWindowExW(
                ex_style, cls_name, "SoulsLights Mini", WS_POPUP,
                self._win_x, self._win_y, self._w, self._h,
                None, None, hinst, None,
            )
        elif IS_MAC and not self._mac_win:
            self._mac_surf = MacLayeredSurface(self._w, self._h)
            self._mac_win = MacOverlayWindow(
                self._win_x, self._win_y, self._w, self._h,
                role=self._mac_role(), click_through=False,
                on_move=self._on_mac_move, on_click=self._on_mac_click,
                on_scroll=self._on_mac_scroll,
            )

    def _ensure_desktop_z(self):
        """Keeps the mini player on the desktop, unless the user pins it above windows."""
        if not IS_WIN or not self._hwnd:
            return
        try:
            if self._pinned_on_top:
                user32.SetWindowPos(
                    self._hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                )
                return
            user32.SetWindowPos(
                self._hwnd, HWND_BOTTOM, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
            bd = getattr(getattr(self.dash, "engine", None), "backdrop_engine", None)
            if bd and getattr(bd, "mode", "Desktop Layer") != "Cinema Stage":
                for bh in list(getattr(bd, "_hwnds", []) or []):
                    if bh:
                        user32.SetWindowPos(
                            bh, self._hwnd, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                        )
        except Exception:
            pass

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == 0x0021:  # WM_MOUSEACTIVATE -> MA_NOACTIVATE
            return 3
        if msg == 0x0046:  # WM_WINDOWPOSCHANGING
            try:
                wp = ctypes.cast(lparam, ctypes.POINTER(_MINI_WINDOWPOS))
                wp.contents.hwndInsertAfter = HWND_TOPMOST if self._pinned_on_top else HWND_BOTTOM
                wp.contents.flags |= SWP_NOACTIVATE
            except Exception:
                pass
            return 0
        if msg == 0x0201:  # WM_LBUTTONDOWN
            lx = ctypes.c_short(lparam & 0xFFFF).value
            ly = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            self._last_inside_t = time.monotonic()
            if self._controls_alpha < 0.5:
                # A click on faded controls should land, so show them at once
                self._hover_controls = True
                self._controls_alpha = 1.0
                self._render()
            act = self._hit(lx, ly)
            if act:
                self._dragging = False
                self._drag_off = None
                try:
                    self.dash.after(0, lambda a=act: self._trigger_hit(a))
                except Exception:
                    pass
            else:
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                self._drag_off = (int(pt.x) - self._win_x, int(pt.y) - self._win_y)
                self._dragging = True
                try:
                    user32.SetCapture(hwnd)
                except Exception:
                    pass
            return 0
        if msg == 0x0200:  # WM_MOUSEMOVE
            # Hover is also polled every frame (_update_hover); this just makes fade-in start instantly
            self._last_inside_t = time.monotonic()
            if self._dragging and self._drag_off is not None:
                if not (wparam & 0x0001):
                    self._dragging = False
                    self._save_position()
                    try:
                        user32.ReleaseCapture()
                    except Exception:
                        pass
                    return 0
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                self._win_x = int(pt.x) - self._drag_off[0]
                self._win_y = int(pt.y) - self._drag_off[1]
                user32.SetWindowPos(
                    hwnd, HWND_TOPMOST if self._pinned_on_top else HWND_BOTTOM, self._win_x, self._win_y, 0, 0,
                    SWP_NOSIZE | SWP_NOACTIVATE,
                )
                self._ensure_desktop_z()
            return 0
        if msg == 0x020A:  # WM_MOUSEWHEEL -> resize the pill
            delta = ctypes.c_short((wparam >> 16) & 0xFFFF).value
            if delta:
                d = 1 if delta > 0 else -1
                try:
                    self.dash.after(0, lambda: self._step_scale(d))
                except Exception:
                    pass
            return 0
        if msg == 0x0202:  # WM_LBUTTONUP
            if self._dragging:
                self._dragging = False
                self._drag_off = None
                self._save_position()
                try:
                    user32.ReleaseCapture()
                except Exception:
                    pass
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _on_mac_move(self, nx: int, ny: int):
        self._win_x, self._win_y = int(nx), int(ny)
        self._schedule_save()

    def _on_mac_click(self, lx: int, ly: int) -> bool:
        self._last_inside_t = time.monotonic()
        if self._controls_alpha < 0.5:
            self._hover_controls = True
            self._controls_alpha = 1.0
            self._render()
        act = self._hit(lx, ly)
        if not act:
            return False
        self._trigger_hit(act)
        return True

    def _on_mac_scroll(self, dy: float):
        if dy:
            d = 1 if dy > 0 else -1
            try:
                self.dash.after(0, lambda: self._step_scale(d))
            except Exception:
                pass

    def _schedule_save(self):
        if self._position_save_job:
            try:
                self.dash.after_cancel(self._position_save_job)
            except Exception:
                pass
        self._position_save_job = self.dash.after(350, self._save_position)

    def _trigger_hit(self, act: str):
        if act == "prev":
            self.dash.media_mon.send_previous()
        elif act == "play":
            self.dash.media_mon.send_play_pause()
        elif act == "next":
            self.dash.media_mon.send_next()
        elif act == "opacity":
            self._opacity = 195 if self._opacity >= 230 else 255
            self.dash.cfg_mgr.config["system"]["mini_player_opacity"] = self._opacity
            self.dash.cfg_mgr.save_config()
        elif act == "pin":
            self._pinned_on_top = not self._pinned_on_top
            self.dash.cfg_mgr.config["system"]["mini_player_pin_on_top"] = self._pinned_on_top
            self.dash.cfg_mgr.save_config()
            self._ensure_desktop_z()
            if IS_MAC and self._mac_win:
                self._mac_win.set_role(self._mac_role())

    def _save_position(self):
        self._position_save_job = None
        sys_cfg = self.dash.cfg_mgr.config.setdefault("system", {})
        sys_cfg["mini_player_x"] = int(self._win_x)
        sys_cfg["mini_player_y"] = int(self._win_y)
        sys_cfg["mini_player_scale"] = float(self._scale)
        self.dash.cfg_mgr.save_config()

    def show_pill(self):
        if self._disposed or self._visible:
            return
        self._visible = True
        self._ensure_native_window()
        self._render()
        if IS_WIN and self._hwnd:
            user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
            self._ensure_desktop_z()
        elif IS_MAC and self._mac_win:
            self._mac_win.set_role(self._mac_role())
            self._mac_win.set_visible(True)
        self._schedule_tick()

    def hide_pill(self):
        self._visible = False
        if self._tick_job:
            try:
                self.dash.after_cancel(self._tick_job)
            except Exception:
                pass
            self._tick_job = None
        if IS_WIN and self._hwnd:
            try:
                user32.ShowWindow(self._hwnd, SW_HIDE)
            except Exception:
                pass
        elif IS_MAC and self._mac_win:
            try:
                self._mac_win.set_visible(False)
            except Exception:
                pass

    def destroy(self):
        self.hide_pill()
        if self._position_save_job:
            # Flush a pending debounced save so the last move/resize survives an immediate quit
            try:
                self.dash.after_cancel(self._position_save_job)
            except Exception:
                pass
            try:
                self._save_position()
            except Exception:
                pass
        self._disposed = True
        if IS_WIN:
            if self._hwnd:
                try:
                    user32.DestroyWindow(self._hwnd)
                except Exception:
                    pass
                self._hwnd = None
            if self._surf:
                try:
                    self._surf.dispose()
                except Exception:
                    pass
                self._surf = None
        elif IS_MAC and self._mac_win:
            try:
                self._mac_win.dispose()
            except Exception:
                pass
            self._mac_win = None
            self._mac_surf = None

    def _schedule_tick(self):
        if not self._visible or self._disposed:
            return
        self._render()
        # Tick faster while a fade is in flight so hover/opacity transitions stay smooth
        fading = (0.01 < self._controls_alpha < 0.99) or abs(self._shown_opacity - self._opacity) > 0.5
        self._tick_job = self.dash.after(16 if fading else 40, self._schedule_tick)

    def _update_hover(self, now: float):
        """Polls the cursor so hover works on both platforms even if leave events are missed."""
        try:
            cx, cy = get_cursor_pos()
            if self._win_x <= cx < self._win_x + self._w and self._win_y <= cy < self._win_y + self._h:
                self._last_inside_t = now
        except Exception:
            pass
        if self._dragging:
            self._last_inside_t = now
        self._hover_controls = (now - self._last_inside_t) < self.HOVER_LINGER_S

    def _hit(self, x: int, y: int):
        x, y = x / self._scale, y / self._scale
        for act, (x0, y0, x1, y1) in self._hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return act
        return None

    def _render(self):
        W, H = self.PILL_W, self.PILL_H
        R = 22
        info = self.dash.current_media or {}
        title = (info.get("title") or "SoulsLights Ready").strip()
        artist = (info.get("artist") or info.get("source") or "Idle").strip()
        is_play = (info.get("status") == "Playing")
        cols = info.get("colors") or ["#6366F1", "#EC4899"]

        def _hx(s, fb):
            st = (s or "").lstrip("#")
            if len(st) == 6:
                try:
                    return tuple(int(st[i:i + 2], 16) for i in (0, 2, 4))
                except ValueError:
                    pass
            return fb

        c1 = _hx(cols[0], (168, 85, 247))
        c2 = _hx(cols[1] if len(cols) > 1 else cols[0], (236, 72, 153))
        e_lvl = float(getattr(self.dash.engine.lyrics_engine, "energy_boost", 0.0))
        now = time.monotonic()
        dt = max(0.0, min(0.25, now - self._last_frame_t))
        self._last_frame_t = now
        self._update_hover(now)
        target_control_alpha = 1.0 if self._hover_controls else 0.0
        tau = self.FADE_IN_TAU if target_control_alpha > self._controls_alpha else self.FADE_OUT_TAU
        self._controls_alpha += (target_control_alpha - self._controls_alpha) * (1.0 - math.exp(-dt / tau))
        if abs(target_control_alpha - self._controls_alpha) < 0.005:
            self._controls_alpha = target_control_alpha
        self._shown_opacity += (self._opacity - self._shown_opacity) * (1.0 - math.exp(-dt / self.OPACITY_TAU))
        a = max(0.0, min(1.0, self._controls_alpha))
        control_alpha = a * a * (3.0 - 2.0 * a)  # smoothstep for a soft ease-in/out curve

        self._phase += 0.24 if is_play else 0.04
        panel_fill = Image.new("RGBA", (W, H), (22, 20, 38, 214))
        wash = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(wash).ellipse([-40, -30, 170, 92], fill=(*c1, 64))
        ImageDraw.Draw(wash).ellipse([W - 140, -25, W + 30, 90], fill=(*c2, 52))
        wash = wash.filter(ImageFilter.GaussianBlur(radius=16))
        panel_fill = Image.alpha_composite(panel_fill, wash)

        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        img.paste(panel_fill, (0, 0), _rounded_mask(W, H, R))
        img.alpha_composite(_rounded_outline_overlay(W, H, R, (216, 180, 254, 140), width=1), (0, 0))

        # Mini Album Art (44x44)
        thumb = info.get("thumbnail_img")
        sig = (title, artist, id(thumb) if thumb is not None else 0)
        if sig != self._art_sig:
            self._art_sig = sig
            art_sz = 44
            if thumb is not None:
                try:
                    ar = thumb.convert("RGB").resize((art_sz, art_sz), Image.Resampling.LANCZOS).convert("RGBA")
                except Exception:
                    ar = Image.new("RGBA", (art_sz, art_sz), (*c1, 255))
            else:
                ar = Image.new("RGBA", (art_sz, art_sz), (*c1, 255))
                ar.alpha_composite(_get_hi_icon("music_note", 24, True), (10, 10))
            patch = Image.new("RGBA", (art_sz, art_sz), (0, 0, 0, 0))
            patch.paste(ar, (0, 0), _rounded_mask(art_sz, art_sz, 10))
            patch.alpha_composite(_rounded_outline_overlay(art_sz, art_sz, 10, (255, 255, 255, 88), width=1), (0, 0))
            self._art_patch = patch

        if self._art_patch is not None:
            img.alpha_composite(self._art_patch, (12, 12))

        d = ImageDraw.Draw(img)
        f_t = _load_font("segoeuib.ttf", 12)
        f_a = _load_font("segoeui.ttf", 10)
        tx = 66
        max_tw = 148
        t_disp = title
        while len(t_disp) > 4 and d.textlength(t_disp, font=f_t) > max_tw:
            t_disp = t_disp[:-2] + "…"
        a_disp = artist
        while len(a_disp) > 4 and d.textlength(a_disp, font=f_a) > max_tw:
            a_disp = a_disp[:-2] + "…"
        d.text((tx, 10), t_disp, font=f_t, fill=(248, 249, 255, 252))
        d.text((tx, 25), a_disp, font=f_a, fill=(192, 198, 222, 224))

        # 12-bar reactive waveform strip
        bx0 = tx
        by_base = 56
        for bi in range(12):
            if is_play:
                tgt = 0.25 + 0.55 * abs(math.sin(self._phase * 1.15 + bi * 0.65)) * (0.75 + 0.55 * e_lvl)
                tgt = min(1.0, tgt + 0.20 * abs(math.cos(self._phase * 0.7 - bi * 0.9)))
            else:
                tgt = 0.14
            self._bars[bi] += (tgt - self._bars[bi]) * 0.35
            bh = max(3, int(14 * self._bars[bi]))
            u_b = bi / 11.0
            b_col = (
                int(c1[0] + (c2[0] - c1[0]) * u_b),
                int(c1[1] + (c2[1] - c1[1]) * u_b),
                int(c1[2] + (c2[2] - c1[2]) * u_b),
                240 if is_play else 130,
            )
            bx = bx0 + bi * 7
            d.rounded_rectangle([bx, by_base - bh, bx + 4, by_base], radius=2, fill=b_col)

        # Inline translucent playback controls (no close/fullscreen buttons — toggled inside app)
        hits = []
        ctrl_x = 228
        btn_specs = [
            ("prev", ctrl_x, 20, 28, False),
            ("play", ctrl_x + 33, 16, 36, True),
            ("next", ctrl_x + 74, 20, 28, False),
            ("pin", 308, 22, 22, False),
            ("opacity", 336, 22, 22, False),
        ]
        for bid, bx, by, bsz, is_pri in btn_specs:
            if control_alpha < 0.035:
                continue
            bm = _rounded_mask(bsz, bsz, bsz // 2)
            base_a = 240 if is_pri else 196
            fill_b = (*c2, int(base_a * control_alpha)) if is_pri else (58, 52, 92, int(base_a * control_alpha))
            img.paste(Image.new("RGBA", (bsz, bsz), fill_b), (bx, by), bm)
            img.alpha_composite(_rounded_outline_overlay(bsz, bsz, bsz // 2, (255, 255, 255, int((145 if is_pri else 118) * control_alpha))), (bx, by))
            bd = ImageDraw.Draw(img)
            mcx, mcy = bx + bsz // 2, by + bsz // 2
            fg = (255, 255, 255, int(250 * control_alpha))
            if bid == "prev":
                bd.polygon([(mcx + 3, mcy - 4), (mcx - 3, mcy), (mcx + 3, mcy + 4)], fill=fg)
                bd.rectangle([mcx - 5, mcy - 4, mcx - 3, mcy + 4], fill=fg)
            elif bid == "next":
                bd.polygon([(mcx - 3, mcy - 4), (mcx + 3, mcy), (mcx - 3, mcy + 4)], fill=fg)
                bd.rectangle([mcx + 3, mcy - 4, mcx + 5, mcy + 4], fill=fg)
            elif bid == "play":
                if is_play:
                    bd.rectangle([mcx - 4, mcy - 5, mcx - 1, mcy + 5], fill=fg)
                    bd.rectangle([mcx + 1, mcy - 5, mcx + 4, mcy + 5], fill=fg)
                else:
                    bd.polygon([(mcx - 3, mcy - 5), (mcx + 5, mcy), (mcx - 3, mcy + 5)], fill=fg)
            elif bid == "opacity":
                bd.ellipse([mcx - 5, mcy - 5, mcx + 5, mcy + 5], outline=fg, width=1)
                bd.rectangle([mcx, mcy - 4, mcx + 4, mcy + 4], fill=fg if self._opacity >= 230 else (fg[0], fg[1], fg[2], 92))
            elif bid == "pin":
                bd.line([(mcx - 4, mcy - 5), (mcx + 4, mcy - 5)], fill=fg, width=2)
                bd.line([(mcx, mcy - 5), (mcx, mcy + 1)], fill=fg, width=2)
                bd.line([(mcx - 5, mcy + 1), (mcx + 5, mcy + 1)], fill=fg, width=2)
                bd.line([(mcx, mcy + 1), (mcx - 3, mcy + 6)], fill=fg, width=2)
                if self._pinned_on_top:
                    bd.ellipse([mcx + 3, mcy - 6, mcx + 6, mcy - 3], fill=(255, 210, 140, int(255 * control_alpha)))
            if control_alpha > 0.035:
                hits.append((bid, (bx, by, bx + bsz, by + bsz)))

        self._hits = hits
        if self._scale != 1.0:
            W, H = self._w, self._h
            img = img.resize((W, H), Image.Resampling.LANCZOS)
        master_alpha = int(round(self._shown_opacity))
        # Premultiply RGB by alpha for silky per-pixel compositing with zero dark fringing
        a_ch = img.split()[3]
        premul = Image.composite(img.convert("RGB"), Image.new("RGB", (W, H), (0, 0, 0)), a_ch)
        premul.putalpha(a_ch)
        if IS_WIN and self._surf and self._hwnd:
            self._surf.upload_pil_rgba(premul)
            self._surf.present(self._hwnd, self._win_x, self._win_y, master_alpha=master_alpha)
            fg = user32.GetForegroundWindow()
            if fg != self._last_fg:
                self._last_fg = fg
                self._ensure_desktop_z()
        elif IS_MAC and self._mac_surf and self._mac_win:
            self._mac_surf.upload_pil_rgba(premul)
            self._mac_surf.present(self._mac_win, master_alpha=master_alpha)


class UnifiedDashboard(ctk.CTk):
    """SoulsLights Studio — 1:1 Verci Picture 1 & Picture 2 interface rendered via true PIL RGBA Liquid Glass."""

    WIN_W = 1120
    WIN_H = 780
    HERO_H = 540
    PAD_X = 24
    GRID_TOP = 600
    CARD_W = 246
    CARD_H = 134
    CARD_GAP_X = 28
    CARD_ROW_H = 196

    def __init__(self, config_manager, engine_ctrl, media_monitor, on_quit_callback=None):
        super().__init__()
        self.cfg_mgr = config_manager
        self.engine = engine_ctrl
        self.media_mon = media_monitor
        self.on_quit_callback = on_quit_callback

        self.style_catalog = STYLE_CATALOG
        self.style_options = [s[0] for s in self.style_catalog]
        self.style_meta = {name: (cat, desc, c1, c2) for name, cat, desc, c1, c2 in self.style_catalog}

        self.title("SoulsLights")
        self.geometry(f"{self.WIN_W}x{self.WIN_H}")
        self.minsize(980, 660)

        ico = _find_icon_path()
        if ico:
            try:
                if IS_WIN and ico.lower().endswith(".ico"):
                    self.iconbitmap(ico)
                else:
                    ic_img = Image.open(ico).convert("RGBA").resize((128, 128), Image.Resampling.LANCZOS)
                    self._app_icon_photo = ImageTk.PhotoImage(ic_img)
                    self.iconphoto(True, self._app_icon_photo)
            except Exception:
                pass
        self._saved_geom = None
        self._cw, self._ch = self.CARD_W, self.CARD_H
        self._card_img_w = self.CARD_W
        self._card_resize_job = None

        self.COLOR_BG = "#000000"
        self.COLOR_SURFACE = "#14161C"
        self.COLOR_PILL = "#1E2129"
        self.COLOR_BORDER = "#383D4A"
        self.COLOR_PLATINUM = "#D4E2EE"
        self.COLOR_EMERALD = "#30D158"
        self.COLOR_TEXT = "#F5F5F7"
        self.COLOR_TEXT_DIM = "#8E929B"

        self.configure(fg_color=self.COLOR_BG)

        self.current_media = dict(self.media_mon.current_info)
        self._last_pushed_colors = None
        self._ui_queue = queue.SimpleQueue()
        self._active_popover = None
        self._hovered_style = None
        self._hovered_nav = None
        self._hovered_pop = None
        self._hovered_hero = None
        self._style_query = ""
        self._visible_styles = list(STYLE_OPTIONS)
        self._pinned_top = False
        self._is_maximized = False
        self._anim_phase = 0.0
        self._scroll_y = 0
        self._max_scroll = 360
        self._drag_origin = None
        self._active_slider = None
        self._popover_rect = None
        self._popover_hits = []
        self._popover_sliders = []

        self._hit_regions = []
        self._tk_photos = {}
        self._card_items = {}
        self._badge_items = {}

        cfg = self.cfg_mgr.config
        amb = cfg["ambient"]
        lyr = cfg["lyrics"]
        sys_cfg = cfg["system"]
        self.master_switch_var = ctk.BooleanVar(value=cfg.get("master_enabled", True))
        self.lumn_switch_var = ctk.BooleanVar(value=cfg.get("ambient_enabled", True))
        self.verci_switch_var = ctk.BooleanVar(value=cfg.get("lyrics_enabled", True))
        self.click_through_var = ctk.BooleanVar(value=lyr.get("click_through", True))
        self.auto_sync_var = ctk.BooleanVar(value=lyr.get("auto_sync_colors", True))
        self.duet_split_var = ctk.BooleanVar(value=lyr.get("duet_split", True))
        self.override_var = ctk.BooleanVar(value=amb.get("override_album_color", False))
        self.audio_react_var = ctk.BooleanVar(value=amb.get("audio_reactive", True))
        self.chorus_boost_var = ctk.BooleanVar(value=amb.get("chorus_boost", True))
        self.fs_var = ctk.BooleanVar(value=amb.get("show_over_fullscreen", True))
        self.tray_var = ctk.BooleanVar(value=sys_cfg.get("minimize_to_tray", True))
        self.startup_var = ctk.BooleanVar(value=sys_cfg.get("start_with_windows", False))
        self.mini_player_var = ctk.BooleanVar(value=sys_cfg.get("mini_player", False))
        self._qr_cache = {}
        self._mini_pill = MiniPlayerPill(self)

        if lyr.get("style") not in self.style_meta:
            lyr["style"] = "Ship"

        self._build_canvas_ui()
        self.media_mon.on_update_callback = self._on_media_update
        self.after(40, self._apply_frameless_liquid_glass)
        self.after(80, self._tick_previews)
        self.after(60, self._poll_ui_queue)
        self.after(1000, self._periodic_status_check)
        if self.mini_player_var.get():
            self.after(220, self._mini_pill.show_pill)
        self.protocol("WM_DELETE_WINDOW", self._on_close_window)

    def enqueue_ui(self, fn, *args, **kwargs):
        self._ui_queue.put((fn, args, kwargs))

    def _poll_ui_queue(self):
        if IS_MAC:
            try:
                from core.mac_utils import drain_main_tasks
                drain_main_tasks()
            except Exception:
                pass
        try:
            while True:
                fn, args, kwargs = self._ui_queue.get_nowait()
                try:
                    fn(*args, **kwargs)
                except Exception:
                    pass
        except queue.Empty:
            pass
        self.after(30 if IS_MAC else 60, self._poll_ui_queue)

    def _apply_frameless_liquid_glass(self):
        """Applies clean borderless rounded styling on Windows (DWM) and Dark Aqua titlebar on macOS."""
        if IS_MAC:
            # Never call synchronous AppKit NSWindow mutations inside Tk PythonCmd:
            # defer lightweight appearance/titlebar polish onto NSOperationQueue.mainQueue()
            # so Cocoa runs safely outside _tkinter's non-reentrant PythonCmd frame.
            try:
                import Foundation
                import AppKit

                def _style_mac():
                    try:
                        dark_name = getattr(AppKit, "NSAppearanceNameDarkAqua", "NSAppearanceNameDarkAqua")
                        dark_app = AppKit.NSAppearance.appearanceNamed_(dark_name)
                        if dark_app is not None:
                            AppKit.NSApp.setAppearance_(dark_app)
                        for win in AppKit.NSApp.windows():
                            if str(win.title() or "") == "SoulsLights":
                                if dark_app is not None:
                                    win.setAppearance_(dark_app)
                                win.setTitlebarAppearsTransparent_(True)
                                win.setTitleVisibility_(getattr(AppKit, "NSWindowTitleHidden", 1))
                                win.setBackgroundColor_(AppKit.NSColor.blackColor())
                                break
                    except Exception:
                        pass

                Foundation.NSOperationQueue.mainQueue().addOperationWithBlock_(_style_mac)
            except Exception:
                pass
            return
        if not IS_WIN:
            return
        try:
            hwnd = self.get_native_hwnd()
            if not hwnd:
                return
            GWL_STYLE = -16
            WS_CAPTION = 0x00C00000
            SWP_FRAMECHANGED = 0x0020
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            st = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
            if st & WS_CAPTION:
                user32.SetWindowLongPtrW(hwnd, GWL_STYLE, st & ~WS_CAPTION)
                user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
            dwm = ctypes.windll.dwmapi
            dwm.DwmSetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
            dwm.DwmSetWindowAttribute.restype = ctypes.c_long
            for attr, val in ((20, 1), (33, 2)):
                c_val = ctypes.c_int(val)
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(c_val), ctypes.sizeof(c_val))
        except Exception:
            pass

    def _build_canvas_ui(self):
        self.canvas = tk.Canvas(self, bg="#000000", highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)

        self.hero_item = self.canvas.create_image(0, 0, anchor="nw")
        self.all_styles_lbl_item = self.canvas.create_text(
            self.PAD_X, 566, text="All styles", anchor="nw",
            fill="#F5F5F7", font=(UI_FONT_FAMILY, 17, "bold")
        )
        self.status_txt_item = self.canvas.create_text(
            self.WIN_W - self.PAD_X, 572, text="", anchor="ne",
            fill="#8E929B", font=(UI_FONT_FAMILY, 10)
        )

        # Create 4-column style cards
        for idx_s, (sname, cat, _desc, _c1, _c2) in enumerate(self.style_catalog):
            r_i, c_i = divmod(idx_s, 4)
            cx0 = self.PAD_X + c_i * (self.CARD_W + self.CARD_GAP_X)
            cy0 = self.GRID_TOP + r_i * self.CARD_ROW_H
            item_img = self.canvas.create_image(cx0, cy0, anchor="nw")
            item_lbl = self.canvas.create_text(
                cx0 + 2, cy0 + self.CARD_H + 10, text=sname, anchor="nw",
                fill="#F5F5F7", font=(UI_FONT_FAMILY, 11, "bold")
            )
            item_cat = self.canvas.create_text(
                cx0 + 2, cy0 + self.CARD_H + 30, text=cat, anchor="nw",
                fill="#8E929B", font=(UI_FONT_FAMILY, 10)
            )
            self._card_items[sname] = (item_img, item_lbl, item_cat, cx0, cy0)

        # Sticky Liquid-Glass Floating Header + Floating Liquid-Glass Popover Sheet (zero opaque CTk boxes!)
        self.header_item = self.canvas.create_image(0, 0, anchor="nw")
        self.popover_item = self.canvas.create_image(0, 0, anchor="nw", state="hidden")

        self.canvas.bind("<Motion>", self._on_mouse_move)
        self.canvas.bind("<Button-1>", self._on_mouse_click)
        self.canvas.bind("<Button-3>", self._on_mouse_right_click)
        if IS_MAC:
            self.canvas.bind("<Button-2>", self._on_mouse_right_click)
            self.canvas.bind("<Control-Button-1>", self._on_mouse_right_click)
            self.bind("<Command-w>", lambda _e: self._on_close_window())
            self.bind("<Command-q>", lambda _e: self.quit_app())
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_release)
        self.canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self.canvas.bind("<Configure>", self._on_resize)
        self._bind_window_shortcuts()

        # One-click favourite looks from the keyboard: Ctrl+1/2/3 (Cmd on macOS)
        mod = "Command" if IS_MAC else "Control"
        for i in range(3):
            self.bind(f"<{mod}-Key-{i + 1}>", lambda _e, s=i: self._load_favorite(s))

        # Instant style search: filters the style grid by name, category or description as you type
        self._search_var = tk.StringVar(value="")
        self.search_entry = ctk.CTkEntry(
            self.canvas, textvariable=self._search_var, width=230, height=30, corner_radius=15,
            placeholder_text="Search styles…  (Ctrl+F)", fg_color="#1C1830", border_color="#4C3F78",
            border_width=1, text_color="#F5F5F7", placeholder_text_color="#8E929B", bg_color="#000000",
            font=(UI_FONT_FAMILY, 12),
        )
        self.search_item = self.canvas.create_window(self.PAD_X + 112, 562, window=self.search_entry, anchor="nw")
        self.no_match_item = self.canvas.create_text(
            self.PAD_X, self.GRID_TOP + 8, text="", anchor="nw", fill="#8E929B", font=(UI_FONT_FAMILY, 12)
        )
        self._search_var.trace_add("write", lambda *_a: self._on_style_search())
        self.search_entry.bind("<Return>", lambda _e: self._select_first_search_match())
        self.search_entry.bind("<Escape>", lambda _e: self._clear_style_search())
        self.bind(f"<{mod}-f>", lambda _e: self._focus_style_search())

        self._render_all_cards()
        self._render_hero_stage()
        self._render_sticky_header()

    def _cur_size(self):
        w = max(920, self.winfo_width() if self.winfo_width() > 200 else self.WIN_W)
        h = max(620, self.winfo_height() if self.winfo_height() > 200 else self.WIN_H)
        return w, h

    def _on_resize(self, _evt=None):
        w, _h = self._cur_size()
        if abs(w - getattr(self, "_last_w", w)) > 8:
            self._last_w = w
            self._reposition_grid()
            self._render_hero_stage()
            self._render_sticky_header()
            if self._active_popover:
                self._render_popover()
            cw, ch, _g, _r = self._card_metrics(w)
            if abs(cw - self._card_img_w) > 6:
                if self._card_resize_job is not None:
                    try:
                        self.after_cancel(self._card_resize_job)
                    except Exception:
                        pass
                self._card_resize_job = self.after(170, self._rescale_cards)

    def _card_metrics(self, w: int):
        """Card size follows the window width, so the grid scales instead of stretching gaps."""
        w = max(920, int(w))
        gap = self.CARD_GAP_X
        cw = int((w - 2 * self.PAD_X - 3 * gap) / 4)
        cw = max(self.CARD_W, min(int(self.CARD_W * 1.9), cw))
        ch = max(self.CARD_H, int(round(cw * (self.CARD_H / float(self.CARD_W)))))
        return cw, ch, gap, ch + 62

    def _reposition_grid(self):
        w, h = self._cur_size()
        cw, ch, col_gap, row_h = self._card_metrics(w)
        self._cw, self._ch = cw, ch
        sy = self._scroll_y
        self.canvas.coords(self.hero_item, 0, -sy)
        self.canvas.coords(self.all_styles_lbl_item, self.PAD_X, 566 - sy)
        self.canvas.coords(self.status_txt_item, w - self.PAD_X, 572 - sy)
        fs = max(10, int(round(11 * cw / float(self.CARD_W))))
        fs_cat = max(9, fs - 1)
        max_y = 600
        visible = getattr(self, "_visible_styles", self.style_options)
        search_item = getattr(self, "search_item", None)
        if search_item is not None:
            sy_search = 562 - sy
            self.canvas.coords(search_item, self.PAD_X + 112, sy_search)
            show = (not self._active_popover) and sy_search >= 58 and sy_search <= h
            self.canvas.itemconfig(search_item, state="normal" if show else "hidden")
            self.canvas.coords(self.no_match_item, self.PAD_X, self.GRID_TOP + 8 - sy)
        for sname, item in self._card_items.items():
            if sname not in visible:
                for it in item[:3]:
                    self.canvas.itemconfig(it, state="hidden")
        for idx_s, sname in enumerate(visible):
            r_i, c_i = divmod(idx_s, 4)
            cx0 = self.PAD_X + c_i * (cw + col_gap)
            cy0 = self.GRID_TOP + r_i * row_h - sy
            item_img, item_lbl, item_cat, _, _ = self._card_items[sname]
            for it in (item_img, item_lbl, item_cat):
                self.canvas.itemconfig(it, state="normal")
            self.canvas.coords(item_img, cx0, cy0)
            self.canvas.coords(item_lbl, cx0 + 2, cy0 + ch + 10)
            self.canvas.coords(item_cat, cx0 + 2, cy0 + ch + 30)
            self.canvas.itemconfig(item_lbl, font=(UI_FONT_FAMILY, fs, "bold"))
            self.canvas.itemconfig(item_cat, font=(UI_FONT_FAMILY, fs_cat))
            self._card_items[sname] = (item_img, item_lbl, item_cat, cx0, cy0 + sy)
            max_y = max(max_y, self.GRID_TOP + (r_i + 1) * row_h + 20)
        self._max_scroll = max(0, max_y - h)

    def _rescale_cards(self):
        self._card_resize_job = None
        if getattr(self, "_disposed", False):
            return
        self._render_all_cards()

    def _render_single_card(self, sname: str, t_phase: float = 0.0):
        cat, _desc, c1, c2 = self.style_meta[sname]
        cur_style = self.cfg_mgr.config["lyrics"].get("style", "Ship")
        is_sel = (sname == cur_style)
        is_hov = (sname == self._hovered_style)

        cw, ch = self._cw, self._ch
        self._card_img_w = cw
        card_pil = _render_style_preview(sname, cw, ch, c1, c2, is_hero=False, t_phase=t_phase, radius=14)
        d = ImageDraw.Draw(card_pil)
        if is_sel:
            rim = _rounded_outline_overlay(cw, ch, 14, (255, 255, 255, 240), width=2)
            card_pil.alpha_composite(rim, (0, 0))
            d = ImageDraw.Draw(card_pil)
            # Picture 2 crisp white 4x vector-checkmark + "Selected" pill at top right
            f_b = _load_font("segoeuib.ttf", 11)
            bx1, by0 = cw - 10, 10
            bx0, by1 = bx1 - 78, by0 + 22
            pill_m = _rounded_mask(bx1 - bx0, by1 - by0, 11)
            card_pil.paste(Image.new("RGBA", (bx1 - bx0, by1 - by0), (255, 255, 255, 248)), (bx0, by0), pill_m)
            card_pil.alpha_composite(_get_hi_icon("check", 14, (14, 17, 24, 255)), (bx0 + 6, by0 + 4))
            d = ImageDraw.Draw(card_pil)
            d.text((bx0 + 23, by0 + 4), "Selected", font=f_b, fill=(14, 17, 24, 255))
        elif is_hov:
            card_pil.alpha_composite(_rounded_outline_overlay(cw, ch, 14, (216, 180, 254, 195), width=2), (0, 0))
        else:
            card_pil.alpha_composite(_rounded_outline_overlay(cw, ch, 14, (255, 255, 255, 38), width=1), (0, 0))

        tk_img = ImageTk.PhotoImage(card_pil)
        self._tk_photos[f"card_{sname}"] = tk_img
        item_img = self._card_items[sname][0]
        self.canvas.itemconfig(item_img, image=tk_img)

    def _render_all_cards(self):
        self._reposition_grid()
        for sname in self.style_options:
            self._render_single_card(sname, t_phase=self._anim_phase if sname == self._hovered_style else 0.0)

    def _render_hero_stage(self):
        """Renders Picture 1 Hero banner onto a single clean PIL RGBA image (zero opaque box artifacts)."""
        w, _ = self._cur_size()
        hh = self.HERO_H
        cur_style = self.cfg_mgr.config["lyrics"].get("style", "Ship")
        cat, desc, c1, c2 = self.style_meta.get(cur_style, self.style_meta[self.style_options[0]])

        hero = _render_style_preview(cur_style, w, hh, c1, c2, is_hero=True, t_phase=self._anim_phase, radius=0)
        # Smooth alpha-composited dark fade at bottom edge into #000000 (keeps alpha=255!)
        fade_band = Image.new("RGBA", (w, 42), (0, 0, 0, 0))
        fd = ImageDraw.Draw(fade_band)
        for y in range(42):
            a = int(255 * (y / 41.0) ** 1.4)
            fd.line([(0, y), (w, y)], fill=(0, 0, 0, a))
        hero.alpha_composite(fade_band, (0, hh - 42))
        d = ImageDraw.Draw(hero)

        # Left < and Right > 4x supersampled smooth vector chevrons in translucent circular pills
        _draw_frosted_pill(hero, (12, hh // 2 - 22, 56, hh // 2 + 22), radius=22, tint=(44, 38, 72, 188), border_col=(235, 222, 255, 112))
        _draw_frosted_pill(hero, (w - 56, hh // 2 - 22, w - 12, hh // 2 + 22), radius=22, tint=(44, 38, 72, 188), border_col=(235, 222, 255, 112))
        hero.alpha_composite(_get_hi_icon("chev_l", 32), (18, hh // 2 - 16))
        hero.alpha_composite(_get_hi_icon("chev_r", 32), (w - 50, hh // 2 - 16))
        d = ImageDraw.Draw(hero)

        # Bottom-Left Category + Large Georgia Serif Title + Subtitle (matching Pic 1)
        f_cat = _load_font("segoeui.ttf", 12)
        f_title = _load_font("georgiab.ttf", 36)
        f_desc = _load_font("segoeui.ttf", 13)
        x_info = 48
        d.text((x_info, hh - 178), cat, font=f_cat, fill=(210, 222, 234, 195))
        d.text((x_info, hh - 158), cur_style, font=f_title, fill=(255, 255, 255, 252))
        d.text((x_info, hh - 110), desc, font=f_desc, fill=(215, 226, 238, 195))

        # White "🔒 Unlock" pill + Frosted Circular Pin Button (matching Pic 1, 2x/4x smooth!)
        is_locked = self.click_through_var.get()
        cta_x0, cta_y0, cta_x1, cta_y1 = x_info, hh - 80, x_info + 114, hh - 40
        cta_m = _rounded_mask(cta_x1 - cta_x0, cta_y1 - cta_y0, 20)
        hero.paste(Image.new("RGBA", (cta_x1 - cta_x0, cta_y1 - cta_y0), (255, 255, 255, 250)), (cta_x0, cta_y0), cta_m)
        hero.alpha_composite(_get_hi_icon("lock_dark" if is_locked else "unlock_dark", 18), (cta_x0 + 14, cta_y0 + 11))
        d = ImageDraw.Draw(hero)
        f_cta = _load_font("segoeuib.ttf", 13)
        d.text((cta_x0 + 38, cta_y0 + 11), "Unlock" if is_locked else "Lock", font=f_cta, fill=(14, 17, 24, 255))

        # Circular Liquid Glass Pin button next to Unlock
        px0, py0, px1, py1 = cta_x1 + 10, cta_y0, cta_x1 + 50, cta_y1
        if self._pinned_top:
            pm = _rounded_mask(40, 40, 20)
            hero.paste(Image.new("RGBA", (40, 40), (255, 255, 255, 248)), (px0, py0), pm)
        else:
            _draw_frosted_pill(hero, (px0, py0, px1, py1), radius=20, tint=(46, 40, 74, 192), border_col=(235, 222, 255, 118))
        hero.alpha_composite(_get_hi_icon("pin", 20, self._pinned_top), (px0 + 10, py0 + 10))
        fav_hits = self._draw_hero_favorites(hero, w, cta_y0, cta_y1, min_x=px1 + 24)
        d = ImageDraw.Draw(hero)

        # Bottom-center 10 pagination dots
        dot_span = (len(self.style_options) - 1) * 16
        dx_start = w // 2 - dot_span // 2
        dy_dot = hh - 24
        for idx_d, nm in enumerate(self.style_options):
            dx = dx_start + idx_d * 16
            r_d = 3 if nm == cur_style else 2
            col_d = (255, 255, 255, 245) if nm == cur_style else (255, 255, 255, 85)
            d.ellipse([dx - r_d, dy_dot - r_d, dx + r_d, dy_dot + r_d], fill=col_d)

        tk_hero = ImageTk.PhotoImage(hero)
        self._tk_photos["hero"] = tk_hero
        self.canvas.itemconfig(self.hero_item, image=tk_hero)
        self._hero_hits = [
            ("step_prev", (10, hh // 2 - 40, 66, hh // 2 + 40)),
            ("step_next", (w - 66, hh // 2 - 40, w - 10, hh // 2 + 40)),
            ("toggle_lock", (cta_x0, cta_y0, cta_x1, cta_y1)),
            ("toggle_pin", (px0, py0, px1, py1)),
        ] + fav_hits
        for idx_d, nm in enumerate(self.style_options):
            dx = dx_start + idx_d * 16
            self._hero_hits.append((f"select:{nm}", (dx - 7, dy_dot - 7, dx + 7, dy_dot + 7)))

    def _draw_hero_favorites(self, hero: Image.Image, w: int, y0: int, y1: int, min_x: int) -> list:
        """Right-aligned "Save Look" button and one-click favourite slots on the hero banner.

        Click a saved slot to load it, click an empty slot to save into it, right-click a slot to
        replace it with the current look. The slot that matches the current look is highlighted.
        """
        favs = self.cfg_mgr.get_favorites()
        active = self.cfg_mgr.matching_favorite()
        h = y1 - y0
        f_num = _load_font("segoeuib.ttf", 12)
        f_name = _load_font("segoeui.ttf", 12)
        f_save = _load_font("segoeuib.ttf", 13)
        d = ImageDraw.Draw(hero)
        save_lbl = "+  Save Look"
        save_w = int(d.textlength(save_lbl, font=f_save)) + 32
        labels = [self._favorite_label(i) for i in range(len(favs))]
        slot_ws = [max(96, int(d.textlength(lbl, font=f_name)) + 48) for lbl in labels]
        gap = 8
        total = save_w + sum(slot_ws) + gap * len(slot_ws)
        x = w - 48 - total
        if x < min_x:
            # Narrow window: shrink slot names rather than collide with the Lock / Pin buttons.
            labels = [self._favorite_label(i, 8) for i in range(len(favs))]
            slot_ws = [max(72, int(d.textlength(lbl, font=f_name)) + 44) for lbl in labels]
            total = save_w + sum(slot_ws) + gap * len(slot_ws)
            x = max(min_x, w - 48 - total)
        hits = []
        for i, (lbl, sw) in enumerate(zip(labels, slot_ws)):
            act = f"fav_slot:{i}"
            is_hov = (self._hovered_hero == act)
            if i == active:
                hero.paste(_get_purple_gradient_bar(sw, h), (x, y0), _rounded_mask(sw, h, h // 2))
                hero.alpha_composite(_rounded_outline_overlay(sw, h, h // 2, (233, 213, 255, 215)), (x, y0))
            else:
                tint = (72, 58, 114, 206) if is_hov else (44, 38, 72, 188)
                _draw_frosted_pill(hero, (x, y0, x + sw, y1), radius=h // 2, tint=tint,
                                   border_col=(235, 222, 255, 150 if is_hov else 112))
            d = ImageDraw.Draw(hero)
            filled = favs[i] is not None
            d.text((x + 14, y0 + 11), str(i + 1), font=f_num, fill=(216, 180, 254, 250) if i != active else (255, 255, 255, 255))
            d.text((x + 30, y0 + 11), lbl, font=f_name,
                   fill=(255, 255, 255, 250) if filled else (205, 200, 222, 150))
            hits.append((act, (x, y0, x + sw, y1)))
            x += sw + gap
        sm = _rounded_mask(save_w, h, h // 2)
        hero.paste(Image.new("RGBA", (save_w, h), (255, 255, 255, 250 if self._hovered_hero == "fav_save" else 232)), (x, y0), sm)
        d = ImageDraw.Draw(hero)
        d.text((x + 16, y0 + 11), save_lbl, font=f_save, fill=(14, 17, 24, 255))
        hits.append(("fav_save", (x, y0, x + save_w, y1)))
        return hits

    def _render_sticky_header(self):
        """Renders Picture 1's floating Liquid-Glass top bar with 4x smooth icons & purple accents."""
        w, _ = self._cur_size()
        hdr_h = 56
        cur_style = self.cfg_mgr.config["lyrics"].get("style", "Ship")
        _, _, c1, c2 = self.style_meta.get(cur_style, self.style_meta[self.style_options[0]])

        if self._scroll_y < self.HERO_H - hdr_h:
            base = _get_cached_gradient(w, self.HERO_H, c1, c2, 20, hash(cur_style) & 0xFFFF).crop((0, self._scroll_y, w, self._scroll_y + hdr_h))
        else:
            base = Image.new("RGBA", (w, hdr_h), (6, 7, 10, 255))

        d = ImageDraw.Draw(base)
        f_brand = _load_font("segoeui.ttf", 12)
        d.text((18, 19), "SoulsLights", font=f_brand, fill=(235, 240, 248, 225))

        # Center Liquid-Glass Nav Capsule: Lyrics | Glow | Screen | Options
        nav_w = 340
        nx0, ny0, nx1, ny1 = w // 2 - nav_w // 2, 10, w // 2 + nav_w // 2, 46
        _draw_frosted_pill(base, (nx0, ny0, nx1, ny1), radius=18, tint=(38, 32, 62, 198), border_col=(230, 210, 255, 112))

        nav_hits = []
        f_nav = _load_font("segoeuib.ttf", 12)
        f_nav_r = _load_font("segoeui.ttf", 12)
        items = ("Lyrics", "Glow", "Screen", "Options")
        slot_w = nav_w // len(items)
        for ii, label in enumerate(items):
            sx0 = nx0 + ii * slot_w
            sx1 = sx0 + slot_w
            is_act = (self._active_popover == label)
            is_hov = (self._hovered_nav == label)
            if is_act or is_hov:
                pw_s, ph_s = sx1 - sx0 - 8, ny1 - ny0 - 8
                pm = _rounded_mask(pw_s, ph_s, 14)
                fill_col = (147, 51, 234, 178) if is_act else (72, 58, 114, 196)
                base.paste(Image.new("RGBA", (pw_s, ph_s), fill_col), (sx0 + 4, ny0 + 4), pm)
                if is_act:
                    base.alpha_composite(_rounded_outline_overlay(pw_s, ph_s, 14, (216, 180, 254, 155)), (sx0 + 4, ny0 + 4))
            d = ImageDraw.Draw(base)
            f_u = f_nav if is_act else f_nav_r
            tw = d.textlength(label, font=f_u)
            d.text((sx0 + (slot_w - tw) / 2, ny0 + 10), label, font=f_u, fill=(255, 255, 255, 252 if (is_act or is_hov) else 225))
            nav_hits.append((f"nav:{label}", (sx0, ny0, sx1, ny1)))

        # Right Liquid-Glass Pills (shift right on macOS since native titlebar holds traffic lights)
        right_edge = w - 20 if IS_MAC else w - 102
        ap_x1 = right_edge
        ap_x0 = ap_x1 - 88
        mp_x1 = ap_x0 - 8
        mp_x0 = mp_x1 - 76

        # Right Liquid-Glass Pill 1: Authentic Spotify Emblem + Double Eighth Music Note (4x smooth!)
        _draw_frosted_pill(base, (mp_x0, 10, mp_x1, 46), radius=18, tint=(38, 32, 62, 198), border_col=(235, 222, 255, 112))
        is_play = (self.current_media.get("status") == "Playing")
        base.alpha_composite(_get_hi_icon("spotify", 24), (mp_x0 + 8, 16))
        base.alpha_composite(_get_hi_icon("music_note", 24, is_play), (mp_x0 + 42, 16))
        # Crisp 2x smoothed active status indicator dot
        dot_4 = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        ImageDraw.Draw(dot_4).ellipse([2, 2, 30, 30], fill=(48, 209, 88, 255) if is_play else (142, 146, 155, 230), outline=(14, 16, 22, 255), width=4)
        base.alpha_composite(dot_4.resize((8, 8), Image.Resampling.LANCZOS), (mp_x0 + 26, 33))
        nav_hits.append(("media_toggle", (mp_x0, 10, mp_x1, 46)))

        # Right Liquid-Glass Pill 2: Lock + Refresh + Power (all 4x supersampled!)
        _draw_frosted_pill(base, (ap_x0, 10, ap_x1, 46), radius=18, tint=(38, 32, 62, 198), border_col=(235, 222, 255, 112))
        is_lk = self.click_through_var.get()
        is_pwr = self.master_switch_var.get()
        base.alpha_composite(_get_hi_icon("lock_closed" if is_lk else "lock_open", 18), (ap_x0 + 11, 19))
        base.alpha_composite(_get_hi_icon("refresh", 18), (ap_x0 + 36, 19))
        base.alpha_composite(_get_hi_icon("power", 18, is_pwr), (ap_x0 + 61, 19))
        nav_hits.append(("toggle_lock", (ap_x0, 10, ap_x0 + 32, 46)))
        nav_hits.append(("refresh_lyrics", (ap_x0 + 33, 10, ap_x0 + 58, 46)))
        nav_hits.append(("toggle_power", (ap_x0 + 59, 10, ap_x1, 46)))

        if IS_WIN:
            # Translucent Liquid-Glass capsule behind top-right window controls (— □ ×)
            _draw_frosted_pill(base, (w - 94, 10, w - 6, 46), radius=18, tint=(38, 32, 62, 198), border_col=(235, 222, 255, 112))
            base.alpha_composite(_get_hi_icon("win_min", 18), (w - 86, 19))
            base.alpha_composite(_get_hi_icon("win_max", 18), (w - 58, 19))
            base.alpha_composite(_get_hi_icon("win_close", 18), (w - 31, 19))
            nav_hits.append(("win_min", (w - 92, 6, w - 66, 42)))
            nav_hits.append(("win_max", (w - 65, 6, w - 38, 42)))
            nav_hits.append(("win_close", (w - 37, 6, w - 8, 42)))

        tk_hdr = ImageTk.PhotoImage(base)
        self._tk_photos["header"] = tk_hdr
        self.canvas.itemconfig(self.header_item, image=tk_hdr)
        self._header_hits = nav_hits

    # ---- Mouse Interaction (Hover Preview, Popover Sliders, Drag, Scroll, Clicks) ----
    def _hit_test(self, x: int, y: int):
        if self._active_popover and self._popover_rect:
            px0, py0, px1, py1 = self._popover_rect
            if px0 <= x <= px1 and py0 <= y <= py1:
                # Reset badges sit just above slider tracks; let them win over the slider's padded hit box.
                for act, (ax0, ay0, ax1, ay1) in self._popover_hits:
                    if act.startswith("pop:reset") and ax0 <= x <= ax1 and ay0 <= y <= ay1:
                        return act
                for sid, (sx0, sy0, sx1, sy1), smin, smax in self._popover_sliders:
                    if sx0 - 10 <= x <= sx1 + 10 and sy0 - 8 <= y <= sy1 + 8:
                        return f"slider:{sid}"
                for act, (ax0, ay0, ax1, ay1) in self._popover_hits:
                    if ax0 <= x <= ax1 and ay0 <= y <= ay1:
                        return act
                return "popover_bg"
        for act, (x0, y0, x1, y1) in getattr(self, "_header_hits", []):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return act
        hy = y + self._scroll_y
        for act, (x0, y0, x1, y1) in getattr(self, "_hero_hits", []):
            if x0 <= x <= x1 and y0 <= hy <= y1:
                return act
        for sname, (_i1, _i2, _i3, cx0, cy0) in self._card_items.items():
            if sname not in self._visible_styles:
                continue
            if cx0 <= x <= cx0 + self.CARD_W and (cy0 - self._scroll_y) <= y <= (cy0 - self._scroll_y + self.CARD_H):
                return f"select:{sname}"
        if y <= 60 or (self._scroll_y == 0 and y <= 105):
            return "drag_hdr"
        return None

    def _on_mouse_move(self, evt):
        hit = self._hit_test(evt.x, evt.y)
        new_hov = hit[7:] if (hit and hit.startswith("select:") and evt.y + self._scroll_y >= self.HERO_H and not (hit and hit.startswith("pop:"))) else None
        new_nav = hit[4:] if (hit and hit.startswith("nav:")) else None
        new_pop = hit if (hit and (hit.startswith("pop:") or hit.startswith("slider:"))) else None

        if new_hov != self._hovered_style:
            old = self._hovered_style
            self._hovered_style = new_hov
            if old:
                self._render_single_card(old, t_phase=0.0)
            if new_hov:
                self._render_single_card(new_hov, t_phase=self._anim_phase)
        if new_nav != self._hovered_nav:
            self._hovered_nav = new_nav
            self._render_sticky_header()
        if new_pop != self._hovered_pop:
            self._hovered_pop = new_pop
            if self._active_popover:
                self._render_popover()
        new_hero = hit if (hit and hit.startswith("fav_")) else None
        if new_hero != self._hovered_hero:
            self._hovered_hero = new_hero
            self._render_hero_stage()

        if hit and hit.startswith("slider:"):
            self.canvas.configure(cursor="sb_h_double_arrow")
        elif hit and hit not in ("drag_hdr", "popover_bg"):
            self.canvas.configure(cursor="hand2")
        else:
            self.canvas.configure(cursor="")

    def _cursor_xy(self, evt):
        return get_cursor_pos(evt)

    def _slider_by_id(self, sid: str):
        for item in self._popover_sliders:
            if item[0] == sid:
                return item
        return None

    def _apply_slider_x(self, sid: str, mouse_x: int, save: bool = False):
        spec = self._slider_by_id(sid)
        if not spec:
            return
        _, (sx0, _sy0, sx1, _sy1), vmin, vmax = spec
        u = max(0.0, min(1.0, (mouse_x - sx0) / max(1, sx1 - sx0)))
        val = vmin + u * (vmax - vmin)
        if sid == "font_scale":
            sc = round(val * 20.0) / 20.0
            self.cfg_mgr.config["lyrics"]["font_scale"] = sc
            self.engine.lyrics_engine.set_font_scale(sc)
        elif sid == "sync_offset":
            ms = int(round(val / 25.0) * 25)
            self.cfg_mgr.config["lyrics"]["sync_offset_ms"] = ms
            self.engine.lyrics_engine.set_offset_ms(ms)
        elif sid == "glow_intensity":
            gi = round(val, 2)
            self.cfg_mgr.config["ambient"]["glow_intensity"] = gi
            self.engine.ambient_engine.set_intensity(gi)
        elif sid == "color_balance":
            bal = round(val, 2)
            self.cfg_mgr.config["ambient"]["color_balance"] = bal
            self.engine.ambient_engine.set_balance(bal)
        elif sid == "parallax_depth":
            depth = round(val, 2)
            self.cfg_mgr.config["ambient"]["parallax_depth"] = depth
            self.engine.backdrop_engine.set_parallax(self.cfg_mgr.config["ambient"].get("parallax_enabled", False), depth)
            self.engine.lyrics_engine.set_parallax(self.cfg_mgr.config["ambient"].get("parallax_enabled", False), depth)
        elif sid == "bg_depth":
            bd = round(val, 2)
            self.cfg_mgr.config["ambient"]["backdrop_darkness"] = bd
            self.engine.backdrop_engine.set_darkness(bd)
        elif sid == "bg_blur":
            bl = round(val, 2)
            self.cfg_mgr.config["ambient"]["backdrop_blur"] = bl
            self.engine.backdrop_engine.set_blur(bl)
        elif sid == "fade_delay":
            sec = round(val)
            self.cfg_mgr.config["lyrics"]["fade_delay_sec"] = sec
            self.engine.lyrics_engine.set_fade_delay(sec)
        if save:
            self.cfg_mgr.save_config()
        self._render_popover()

    def _on_mouse_click(self, evt):
        self._drag_origin = None
        self._active_slider = None
        self.canvas.focus_set()
        hit = self._hit_test(evt.x, evt.y)

        if hit and hit.startswith("slider:"):
            sid = hit[7:]
            self._active_slider = sid
            self._apply_slider_x(sid, evt.x, save=False)
            return

        if hit and hit.startswith("pop:"):
            self._handle_popover_action(hit[4:])
            return

        if hit == "popover_bg":
            return

        if self._active_popover and not (hit and hit.startswith("nav:")):
            self._close_popover()

        if hit == "drag_hdr":
            try:
                if self._is_maximized:
                    self._toggle_maximize()
                    self.update_idletasks()
                cx, cy = self._cursor_xy(evt)
                if IS_WIN:
                    hwnd = self.get_native_hwnd()
                    if hwnd:
                        rect = RECT()
                        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                            self._drag_origin = (hwnd, cx - rect.left, cy - rect.top)
                else:
                    self._drag_origin = ("tk", cx - self.winfo_rootx(), cy - self.winfo_rooty())
            except Exception:
                self._drag_origin = None
            return
        if not hit:
            return
        if hit.startswith("select:"):
            self._select_style(hit[7:])
        elif hit == "step_prev":
            self._step_style(-1)
        elif hit == "step_next":
            self._step_style(1)
        elif hit == "toggle_lock":
            self._toggle_lock()
        elif hit == "toggle_pin":
            self._toggle_pin()
        elif hit == "fav_save":
            self._save_favorite()
        elif hit.startswith("fav_slot:"):
            self._load_favorite(int(hit[9:]))
        elif hit == "toggle_power":
            self._toggle_master_power()
        elif hit == "refresh_lyrics":
            self.engine.lyrics_engine.force_refresh_lyrics()
        elif hit == "media_toggle":
            self.media_mon.send_play_pause()
        elif hit.startswith("nav:"):
            self._toggle_popover(hit[4:])
        elif hit == "win_min":
            self.iconify()
        elif hit == "win_max":
            self._toggle_maximize()
        elif hit == "win_close":
            self._on_close_window()

    def _toggle_maximize(self):
        self._is_maximized = not self._is_maximized
        if IS_WIN:
            self.state("zoomed" if self._is_maximized else "normal")
            return
        if self._is_maximized:
            self._saved_geom = self.geometry()
            mons = get_monitors()
            m = (mons or [{"x": 0, "y": 28, "w": 1440, "h": 872}])[0]
            self.geometry(f"{m['w']}x{max(620, m['h'] - 32)}+{m['x']}+{m['y'] + 28}")
        elif self._saved_geom:
            self.geometry(self._saved_geom)

    def _on_mouse_right_click(self, evt):
        hit = self._hit_test(evt.x, evt.y)
        if hit and hit.startswith("fav_slot:"):
            self._save_favorite(int(hit[9:]))
            return
        if hit and hit.startswith("pop:pick_cidx:"):
            idx_c = int(hit.split(":")[-1])
            self._remove_custom_color(idx_c)
            if self._active_popover:
                self._render_popover()

    def _on_mouse_drag(self, evt):
        if self._active_slider:
            self._apply_slider_x(self._active_slider, evt.x, save=False)
            return
        if not self._drag_origin:
            return
        try:
            target_h, off_x, off_y = self._drag_origin
            cx, cy = self._cursor_xy(evt)
            if IS_WIN and isinstance(target_h, int):
                user32.SetWindowPos(target_h, 0, cx - off_x, cy - off_y, 0, 0, 0x0001 | 0x0004 | 0x0010)
            else:
                self.geometry(f"+{cx - off_x}+{cy - off_y}")
        except Exception:
            self._drag_origin = None

    def _on_mouse_release(self, _evt):
        if self._active_slider:
            self.cfg_mgr.save_config()
            self._active_slider = None
        self._drag_origin = None

    def _on_mouse_wheel(self, evt):
        delta = (-int(evt.delta * 16)) if IS_MAC else (-int(evt.delta / 3))
        nxt = max(0, min(self._max_scroll, self._scroll_y + delta))
        if nxt != self._scroll_y:
            self._scroll_y = nxt
            self._reposition_grid()
            self._render_sticky_header()
            if self._active_popover:
                self._render_popover()

    def _tick_previews(self):
        """Smoothly animates the Hero artwork and whichever style card is hovered.

        The phase advances with the clock (not per tick) so the motion runs at the same speed
        whatever the timer does. The hovered card repaints every tick, while the large hero
        composition keeps its own slower cadence so it never ties up the UI thread.
        """
        try:
            # Only animate while the dashboard is actually on screen (minimized counts as hidden;
            # redrawing the hero art there cost a sizeable share of a CPU core for nothing).
            if self.state() in ("normal", "zoomed") and self.winfo_viewable():
                now = time.perf_counter()
                dt = now - getattr(self, "_last_preview_t", now - 0.09)
                self._last_preview_t = now
                self._anim_phase += min(0.30, max(0.02, dt)) * 1.55
                if self._scroll_y < self.HERO_H and (now - getattr(self, "_last_hero_t", 0.0)) >= 0.09:
                    self._last_hero_t = now
                    self._render_hero_stage()
                if self._hovered_style:
                    self._render_single_card(self._hovered_style, t_phase=self._anim_phase)
        except Exception:
            pass
        self.after(55, self._tick_previews)

    # ---- Liquid-Glass Purple Popover Settings Sheet (100% Unified PIL Glass Canvas) ----
    def _select_style(self, style_name: str):
        lyr_cfg = self.cfg_mgr.config["lyrics"]
        lyr_cfg["style"] = style_name
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_style(style_name)
        self._render_hero_stage()
        self._render_all_cards()
        self._render_sticky_header()

    # ---- Instant style search ----
    def _on_style_search(self):
        q = self._search_var.get().strip().lower()
        self._style_query = q
        if q:
            terms = q.split()
            self._visible_styles = [
                name for name, cat, desc, _c1, _c2 in self.style_catalog
                if all(t in f"{name} {cat} {desc}".lower() for t in terms)
            ]
        else:
            self._visible_styles = list(self.style_options)
        self.canvas.itemconfig(
            self.no_match_item,
            text=(f"No styles match “{self._search_var.get().strip()}”  •  Esc to clear"
                  if q and not self._visible_styles else ""),
        )
        if self._hovered_style and self._hovered_style not in self._visible_styles:
            self._hovered_style = None
        self._reposition_grid()
        if self._scroll_y > self._max_scroll:
            self._scroll_y = self._max_scroll
            self._reposition_grid()
            self._render_sticky_header()

    def _clear_style_search(self):
        self._search_var.set("")
        self.canvas.focus_set()

    def _focus_style_search(self):
        if self._active_popover:
            self._close_popover()
        if self._scroll_y < self.HERO_H - 120:
            self._scroll_y = min(self._max_scroll, self.HERO_H - 120)
            self._reposition_grid()
            self._render_sticky_header()
        self.search_entry.focus_set()

    def _select_first_search_match(self):
        if self._visible_styles:
            self._select_style(self._visible_styles[0])

    def _step_style(self, delta: int):
        cur = self.cfg_mgr.config["lyrics"].get("style", "Ship")
        idx = self.style_options.index(cur) if cur in self.style_options else 0
        self._select_style(self.style_options[(idx + delta) % len(self.style_options)])

    def _close_popover(self):
        self._active_popover = None
        self._active_slider = None
        self._popover_rect = None
        self._popover_hits = []
        self._popover_sliders = []
        self.canvas.itemconfig(self.popover_item, state="hidden")
        self._reposition_grid()
        self._render_sticky_header()

    def _toggle_popover(self, key: str):
        if self._active_popover == key:
            self._close_popover()
            return
        self._active_popover = key
        self._reposition_grid()
        self._render_sticky_header()
        self._render_popover()

    def _compose_under_rect(self, rx0: int, ry0: int, rw: int, rh: int) -> Image.Image:
        """Composites actual scrolled background beneath (rx0, ry0, rw, rh) for genuine glass blur."""
        w, _ = self._cur_size()
        cur_style = self.cfg_mgr.config["lyrics"].get("style", "Ship")
        _, _, c1, c2 = self.style_meta.get(cur_style, self.style_meta[self.style_options[0]])
        bg = Image.new("RGBA", (rw, rh), (6, 7, 11, 255))
        sy = self._scroll_y
        # Intersection with Hero stage
        hero_vis_bottom = self.HERO_H - sy
        if hero_vis_bottom > ry0:
            y_src_0 = max(0, ry0 + sy)
            y_src_1 = min(self.HERO_H, ry0 + rh + sy)
            if y_src_1 > y_src_0:
                hero_grad = _get_cached_gradient(w, self.HERO_H, c1, c2, 20, hash(cur_style) & 0xFFFF)
                slice_h = hero_grad.crop((rx0, y_src_0, rx0 + rw, y_src_1))
                bg.paste(slice_h, (0, max(0, -ry0)))
        # Subtle glow hint from top grid cards under the bottom portion of tall popovers
        for sname, (_i1, _i2, _i3, cx0, cy0) in self._card_items.items():
            cy_s = cy0 - sy
            ix0, iy0 = max(rx0, cx0), max(ry0, cy_s)
            ix1, iy1 = min(rx0 + rw, cx0 + self.CARD_W), min(ry0 + rh, cy_s + self.CARD_H)
            if ix1 > ix0 and iy1 > iy0:
                _, _, cc1, cc2 = self.style_meta[sname]
                cg = _get_cached_gradient(self.CARD_W, self.CARD_H, cc1, cc2, 12, hash(sname) & 0xFFFF, radius=14)
                crop_c = cg.crop((ix0 - cx0, iy0 - cy_s, ix1 - cx0, iy1 - cy_s))
                bg.alpha_composite(crop_c, (ix0 - rx0, iy0 - ry0))
        return bg

    def _draw_pop_toggle(self, panel: Image.Image, px: int, py: int, label: str, is_on: bool, act: str, off_x: int, off_y: int, font_lbl):
        d = ImageDraw.Draw(panel)
        d.text((px, py + 2), label, font=font_lbl, fill=(240, 238, 250, 238))
        tw = int(d.textlength(label, font=font_lbl))
        sx = px + tw + 12
        sy = py
        sw, sh = 40, 22
        sc = 2
        swg = Image.new("RGBA", (sw * sc, sh * sc), (0, 0, 0, 0))
        sd = ImageDraw.Draw(swg)
        if is_on:
            bar = _get_purple_gradient_bar(sw * sc, sh * sc)
            m = _rounded_mask(sw * sc, sh * sc, sh)
            swg.paste(bar, (0, 0), m)
            sd = ImageDraw.Draw(swg)
            sd.rounded_rectangle([0, 0, sw * sc - 1, sh * sc - 1], radius=sh, outline=(216, 180, 254, 150), width=2)
            kx = (sw - sh + 3) * sc
        else:
            sd.rounded_rectangle([0, 0, sw * sc - 1, sh * sc - 1], radius=sh, fill=(58, 50, 90, 196), outline=(216, 180, 254, 128), width=2)
            kx = 3 * sc
        kr = (sh - 6) * sc
        sd.ellipse([kx, 3 * sc, kx + kr, 3 * sc + kr], fill=(255, 255, 255, 248))
        panel.alpha_composite(swg.resize((sw, sh), Image.Resampling.LANCZOS), (sx, sy))
        self._popover_hits.append((f"pop:{act}", (off_x + px - 4, off_y + sy - 4, off_x + sx + sw + 6, off_y + sy + sh + 4)))
        return sx + sw

    def _draw_pop_slider(self, panel: Image.Image, x0: int, y0: int, sw: int, label: str, val_text: str, norm: float, sid: str, vmin: float, vmax: float, off_x: int, off_y: int, font_lbl, font_val, reset_act: str = None):
        if reset_act is None and sid in self.SLIDER_DEFAULT_KEYS:
            reset_act = f"reset_slider:{sid}"
        d = ImageDraw.Draw(panel)
        d.text((x0, y0), label, font=font_lbl, fill=(235, 232, 248, 225))
        # Purple pill readout badge on right (clicking resets this slider to its default)
        vw = int(d.textlength(val_text, font=font_val)) + 18
        vx0 = x0 + sw - vw
        vy0 = y0 - 2
        vm = _rounded_mask(vw, 20, 10)
        panel.paste(Image.new("RGBA", (vw, 20), (147, 51, 234, 65)), (vx0, vy0), vm)
        panel.alpha_composite(_rounded_outline_overlay(vw, 20, 10, (192, 132, 252, 115)), (vx0, vy0))
        d = ImageDraw.Draw(panel)
        d.text((vx0 + 9, vy0 + 3), val_text, font=font_val, fill=(233, 213, 255, 248))
        if reset_act:
            self._popover_hits.append((f"pop:{reset_act}", (off_x + vx0, off_y + vy0, off_x + vx0 + vw, off_y + vy0 + 20)))

        # 2x LANCZOS smooth rounded purple track + soft glow + circular thumb
        ty = y0 + 24
        tr_h = 8
        sc = 2
        tr = Image.new("RGBA", (sw * sc, 24 * sc), (0, 0, 0, 0))
        td = ImageDraw.Draw(tr)
        mid_y = 12 * sc
        gy0, gy1 = mid_y - (tr_h * sc) // 2, mid_y + (tr_h * sc) // 2
        td.rounded_rectangle([0, gy0, sw * sc - 1, gy1], radius=(tr_h * sc) // 2, fill=(64, 56, 94, 180))
        u = max(0.0, min(1.0, float(norm)))
        fill_w = max(tr_h * sc, int(sw * sc * u))
        if u > 0.005:
            pgrad = _get_purple_gradient_bar(fill_w, tr_h * sc)
            fm = _rounded_mask(fill_w, tr_h * sc, (tr_h * sc) // 2)
            tr.paste(pgrad, (0, gy0), fm)
        # Soft purple thumb halo + smooth white knob
        kx = int(max(9 * sc, min(sw * sc - 9 * sc, sw * sc * u)))
        td.ellipse([kx - 11 * sc, mid_y - 11 * sc, kx + 11 * sc, mid_y + 11 * sc], fill=(168, 85, 247, 82))
        td.ellipse([kx - 7 * sc, mid_y - 7 * sc, kx + 7 * sc, mid_y + 7 * sc], fill=(255, 255, 255, 252), outline=(192, 132, 252, 235), width=2 * sc)
        panel.alpha_composite(tr.resize((sw, 24), Image.Resampling.LANCZOS), (x0, ty - 8))
        self._popover_sliders.append((sid, (off_x + x0, off_y + ty - 6, off_x + x0 + sw, off_y + ty + 14), vmin, vmax))

    def _draw_pop_chips(self, panel: Image.Image, x0: int, y0: int, max_w: int, options: list, cur_val: str, prefix: str, off_x: int, off_y: int, font_chip, labels_map: dict = None) -> int:
        d = ImageDraw.Draw(panel)
        cx, cy = x0, y0
        ch = 26
        gap_x, gap_y = 8, 8
        for val in options:
            disp = (labels_map.get(val, val) if labels_map else val)
            tw = int(d.textlength(disp, font=font_chip))
            cw = tw + 22
            if cx + cw > x0 + max_w and cx > x0:
                cx = x0
                cy += ch + gap_y
            act_full = f"pop:{prefix}:{val}"
            is_sel = (str(val) == str(cur_val))
            is_hov = (self._hovered_pop == act_full)
            cm = _rounded_mask(cw, ch, 13)
            if is_sel:
                bg_bar = _get_purple_gradient_bar(cw, ch)
                panel.paste(bg_bar, (cx, cy), cm)
                panel.alpha_composite(_rounded_outline_overlay(cw, ch, 13, (233, 213, 255, 195)), (cx, cy))
                tcol = (255, 255, 255, 255)
            else:
                fill_c = (74, 58, 118, 212) if is_hov else (48, 42, 78, 194)
                panel.paste(Image.new("RGBA", (cw, ch), fill_c), (cx, cy), cm)
                rim_c = (216, 180, 254, 165) if is_hov else (255, 255, 255, 96)
                panel.alpha_composite(_rounded_outline_overlay(cw, ch, 13, rim_c), (cx, cy))
                tcol = (248, 245, 255, 245 if is_hov else 225)
            d = ImageDraw.Draw(panel)
            d.text((cx + 11, cy + 5), disp, font=font_chip, fill=tcol)
            self._popover_hits.append((act_full, (off_x + cx, off_y + cy, off_x + cx + cw, off_y + cy + ch)))
            cx += cw + gap_x
        return cy + ch

    _GLOW_STYLE_CARDS = (
        ("Rim", "A line of light", "running round the edge"),
        ("Edges", "Edge light with", "a soft inner glow"),
        ("Corners", "Light brackets in", "the four corners"),
        ("Sides", "Smooth lines down", "both sides"),
    )

    def _glow_style_thumb(self, style: str, tw: int, th: int, rgb) -> Image.Image:
        """Small screen thumbnail showing where each edge-glow style lights up (cached)."""
        cache = self.__dict__.setdefault("_glow_thumb_cache", {})
        key = (style, tw, th, tuple(rgb))
        if key in cache:
            return cache[key]
        r = 9
        field = Image.new("L", (tw, th), 0)
        fd = ImageDraw.Draw(field)
        if style == "Rim":
            fd.rounded_rectangle([1, 1, tw - 2, th - 2], radius=r, outline=255, width=2)
            # little camera notch, as on the reference card
            fd.rounded_rectangle([tw // 2 - 7, -4, tw // 2 + 7, 5], radius=4, outline=255, width=2)
            field = ImageChops.lighter(field, field.filter(ImageFilter.GaussianBlur(2.2)))
        elif style == "Edges":
            # Line round the edge with a soft inner glow
            fd.rounded_rectangle([1, 1, tw - 2, th - 2], radius=r, outline=255, width=2)
            ring = Image.new("L", (tw, th), 0)
            ImageDraw.Draw(ring).rounded_rectangle([0, 0, tw - 1, th - 1], radius=r, outline=200, width=6)
            field = ImageChops.lighter(field, ring.filter(ImageFilter.GaussianBlur(4)))
        elif style == "Corners":
            # L-shaped brackets of light fading along the edges, with a glow in each corner
            fd.rounded_rectangle([1, 1, tw - 2, th - 2], radius=r, outline=255, width=2)
            fade = Image.new("L", (tw, th), 0)
            fpx = fade.load()
            arm = min(tw, th) * 0.62
            for y in range(th):
                for x in range(tw):
                    rr = min(math.hypot(x - cx, y - cy) for cx, cy in ((0, 0), (tw, 0), (0, th), (tw, th)))
                    fpx[x, y] = int(255 * math.exp(-(rr / arm) ** 1.6))
            field = ImageChops.multiply(field, fade)
            spot = Image.new("L", (tw, th), 0)
            sd = ImageDraw.Draw(spot)
            rs = int(min(tw, th) * 0.26)
            for cx, cy in ((0, 0), (tw, 0), (0, th), (tw, th)):
                sd.ellipse([cx - rs, cy - rs, cx + rs, cy + rs], fill=170)
            field = ImageChops.lighter(field.filter(ImageFilter.GaussianBlur(0.6)),
                                       spot.filter(ImageFilter.GaussianBlur(rs * 0.45)))
        else:
            # Lines down both sides, easing out at the top and bottom
            for y in range(th):
                t = min(1.0, min(y, th - 1 - y) / (th * 0.24))
                v = int(255 * t * t * (3 - 2 * t))
                fd.line([(0, y), (2, y)], fill=v)
                fd.line([(tw - 3, y), (tw - 1, y)], fill=v)
                fd.line([(3, y), (8, y)], fill=v * 2 // 5)
                fd.line([(tw - 9, y), (tw - 4, y)], fill=v * 2 // 5)
            field = ImageChops.lighter(field, field.filter(ImageFilter.GaussianBlur(3.5)))
        thumb = Image.new("RGBA", (tw, th), (20, 17, 26, 255))
        thumb = Image.composite(Image.new("RGBA", (tw, th), (*rgb, 255)), thumb, field)
        mask = _rounded_mask(tw, th, r)
        out = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        out.paste(thumb, (0, 0), mask)
        cache[key] = out
        return out

    def _draw_glow_style_cards(self, panel: Image.Image, x0: int, y0: int, max_w: int, cur_val: str, rgb, off_x: int, off_y: int, font_desc) -> int:
        """Rim / Edges / Corners / Sides picker drawn as preview cards with a short description."""
        n = len(self._GLOW_STYLE_CARDS)
        gap = 8
        cw = (max_w - gap * (n - 1)) // n
        th = 56
        f_title = _load_font("segoeuib.ttf", 13)
        f_desc = _load_font("segoeui.ttf", 10)
        for i, (val, l1, l2) in enumerate(self._GLOW_STYLE_CARDS):
            cx = x0 + i * (cw + gap)
            act_full = f"pop:glow_style:{val}"
            is_sel = str(val) == str(cur_val)
            is_hov = self._hovered_pop == act_full
            thumb = self._glow_style_thumb(val, cw, th, rgb)
            panel.alpha_composite(thumb, (cx, y0))
            if is_sel or is_hov:
                ring_c = (*rgb, 240) if is_sel else (216, 180, 254, 170)
                panel.alpha_composite(_rounded_outline_overlay(cw, th, 9, ring_c, width=2 if is_sel else 1), (cx, y0))
            else:
                panel.alpha_composite(_rounded_outline_overlay(cw, th, 9, (255, 255, 255, 60)), (cx, y0))
            d = ImageDraw.Draw(panel)
            d.text((cx + 2, y0 + th + 6), val, font=f_title, fill=(255, 255, 255, 250 if is_sel else 225))
            d.text((cx + 2, y0 + th + 24), l1, font=f_desc, fill=(214, 208, 228, 200))
            d.text((cx + 2, y0 + th + 37), l2, font=f_desc, fill=(214, 208, 228, 200))
            self._popover_hits.append((act_full, (off_x + cx, off_y + y0, off_x + cx + cw, off_y + y0 + th + 50)))
        return y0 + th + 50

    def _render_popover(self):
        key = self._active_popover
        if not key:
            return
        self._popover_hits = []
        self._popover_sliders = []

        w, _ = self._cur_size()
        cfg = self.cfg_mgr.config
        amb = cfg["ambient"]
        lyr = cfg["lyrics"]
        sys_cfg = cfg["system"]

        colors_list = list(amb.get("custom_colors") or [amb.get("color_1", "#6366F1"), amb.get("color_2", "#EC4899")])
        pop_w = 604 if key == "Glow" else 584
        extra_col_rows = max(0, (len(colors_list) + 2) // 13) if key == "Glow" else 0
        pop_h = {"Lyrics": 650, "Glow": 698 + extra_col_rows * 30, "Screen": 662, "Options": 700}.get(key, 340)
        px0 = max(18, (w - pop_w) // 2)
        py0 = 56
        self._popover_rect = (px0, py0, px0 + pop_w, py0 + pop_h)

        # True blurred refraction matching Picture 1 Liquid Glass
        under = self._compose_under_rect(px0, py0, pop_w, pop_h).filter(ImageFilter.GaussianBlur(22))
        glass = Image.new("RGBA", (pop_w, pop_h), (16, 13, 27, 200))
        panel_full = Image.alpha_composite(under, glass)
        # Smooth seamless top violet specular wash (zero horizontal cutoff line!)
        sheen = Image.new("RGBA", (pop_w, 84), (0, 0, 0, 0))
        sd_sh = ImageDraw.Draw(sheen)
        for sy_i in range(84):
            a_s = int(22 * ((1.0 - sy_i / 83.0) ** 1.6))
            sd_sh.line([(0, sy_i), (pop_w, sy_i)], fill=(168, 85, 247, a_s))
        panel_full.alpha_composite(sheen, (0, 0))
        # Mask outer shape with 2x antialiased 22px rounded corners
        panel = Image.new("RGBA", (pop_w, pop_h), (0, 0, 0, 0))
        panel.paste(panel_full, (0, 0), _rounded_mask(pop_w, pop_h, 22))
        panel.alpha_composite(_rounded_outline_overlay(pop_w, pop_h, 22, (192, 132, 252, 118), width=1), (0, 0))

        d = ImageDraw.Draw(panel)
        f_title = _load_font("segoeuib.ttf", 15)
        f_sec = _load_font("segoeuib.ttf", 11)
        f_lbl = _load_font("segoeui.ttf", 12)
        f_val = _load_font("segoeuib.ttf", 11)
        f_chip = _load_font("segoeui.ttf", 11)

        pad = 22
        inner_w = pop_w - pad * 2
        titles = {
            "Lyrics": "Lyrics Settings",
            "Glow": "Edge Glow Settings",
            "Screen": "Screen & Backdrop",
            "Options": "Keybinds & General Options",
        }
        d.text((pad, 16), titles.get(key, key), font=f_title, fill=(248, 246, 255, 250))
        if key in self.RESET_GROUPS:
            reset_label = "Reset to Defaults"
            reset_font = _load_font("segoeui.ttf", 10)
            reset_w = int(d.textlength(reset_label, font=reset_font)) + 18
            reset_x = pop_w - pad - 26 - reset_w - 8
            reset_mask = _rounded_mask(reset_w, 26, 13)
            panel.paste(Image.new("RGBA", (reset_w, 26), (62, 52, 92, 185)), (reset_x, 14), reset_mask)
            panel.alpha_composite(_rounded_outline_overlay(reset_w, 26, 13, (216, 180, 254, 112)), (reset_x, 14))
            ImageDraw.Draw(panel).text((reset_x + 9, 20), reset_label, font=reset_font, fill=(236, 225, 255, 245))
            self._popover_hits.append(("pop:reset_defaults", (px0 + reset_x, py0 + 14, px0 + reset_x + reset_w, py0 + 40)))
        cx_btn = pop_w - pad - 26
        cm_x = _rounded_mask(26, 26, 13)
        panel.paste(Image.new("RGBA", (26, 26), (62, 52, 92, 205)), (cx_btn, 14), cm_x)
        panel.alpha_composite(_rounded_outline_overlay(26, 26, 13, (216, 180, 254, 130)), (cx_btn, 14))
        panel.alpha_composite(_get_hi_icon("win_close", 14, (245, 242, 255, 245)), (cx_btn + 6, 20))
        self._popover_hits.append(("pop:close", (px0 + cx_btn, py0 + 14, px0 + cx_btn + 26, py0 + 40)))
        d = ImageDraw.Draw(panel)
        d.line([(pad, 48), (pop_w - pad, 48)], fill=(216, 180, 254, 42), width=1)

        y = 60

        if key == "Lyrics":
            self._draw_pop_toggle(panel, pad, y, "Enable Lyrics", self.verci_switch_var.get(), "toggle_lyrics", px0, py0, f_lbl)
            self._draw_pop_toggle(panel, pad + 260, y, "Lock Click-Through", self.click_through_var.get(), "toggle_lock", px0, py0, f_lbl)
            y += 32
            self._draw_pop_toggle(panel, pad, y, "Album Colors", self.auto_sync_var.get(), "toggle_lyr_sync", px0, py0, f_lbl)
            self._draw_pop_toggle(panel, pad + 260, y, "Duet Vocal Split", self.duet_split_var.get(), "toggle_duet_split", px0, py0, f_lbl)
            y += 38
            sc = float(lyr.get("font_scale", 1.0))
            norm_sc = (max(0.6, min(2.8, sc)) - 0.6) / 2.2
            self._draw_pop_slider(panel, pad, y, inner_w, "Lyric Size (click badge to reset)", f"{int(round(sc * 100))}%", norm_sc, "font_scale", 0.6, 2.8, px0, py0, f_lbl, f_val, reset_act="reset_scale")
            y += 50

            off_ms = int(lyr.get("sync_offset_ms", 0))
            norm_off = (max(-2000, min(2000, off_ms)) + 2000) / 4000.0
            self._draw_pop_slider(panel, pad, y, inner_w, "Sync Timing Offset (click badge to reset)", f"{off_ms:+d} ms" if off_ms else "0 ms", norm_off, "sync_offset", -2000.0, 2000.0, px0, py0, f_lbl, f_val, reset_act="reset_offset")
            y += 50

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "FONT FAMILY", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            fonts = ["Geometric", "Futura", "Didone", "Grotesque", "Rounded", "Serif"]
            y = self._draw_pop_chips(panel, pad, y, inner_w, fonts, lyr.get("font", "Geometric"), "font", px0, py0, f_chip) + 10

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "LYRICS SCRIPT  (HINDI / MALAYALAM / TAMIL)", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            script_map = {
                "Auto": "Auto (Best Match)",
                "Native": "Native Script",
                "Romanized": "Romanized (ABC)",
            }
            y = self._draw_pop_chips(panel, pad, y, inner_w, ["Auto", "Native", "Romanized"], lyr.get("script_mode", "Auto"), "script", px0, py0, f_chip, labels_map=script_map) + 10

            d = ImageDraw.Draw(panel)
            cur_tc = (lyr.get("custom_text_color") or "#FFFFFF").upper()
            d.text((pad, y), f"FONT COLOR  ({cur_tc})", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            tc_presets = ["#FFFFFF", "#FDE047", "#38BDF8", "#F472B6", "#A78BFA", "#4ADE80", "#FB7185"]
            tsx = pad
            for hxc in tc_presets:
                rgb_t = tuple(int(hxc.lstrip("#")[k:k + 2], 16) for k in (0, 2, 4))
                swm = _rounded_mask(26, 22, 11)
                panel.paste(Image.new("RGBA", (26, 22), (*rgb_t, 255)), (tsx, y), swm)
                is_sel_t = (cur_tc == hxc)
                rim_t = (233, 213, 255, 255) if is_sel_t else (255, 255, 255, 130)
                panel.alpha_composite(_rounded_outline_overlay(26, 22, 11, rim_t, width=2 if is_sel_t else 1), (tsx, y))
                self._popover_hits.append((f"pop:set_txt_col:{hxc}", (px0 + tsx, py0 + y, px0 + tsx + 26, py0 + y + 22)))
                tsx += 32
            pk_w = 88
            pkm = _rounded_mask(pk_w, 22, 11)
            panel.paste(Image.new("RGBA", (pk_w, 22), (56, 48, 88, 198)), (tsx, y), pkm)
            panel.alpha_composite(_rounded_outline_overlay(pk_w, 22, 11, (216, 180, 254, 145)), (tsx, y))
            d = ImageDraw.Draw(panel)
            d.text((tsx + 12, y + 3), "Custom...", font=f_chip, fill=(248, 245, 255, 245))
            self._popover_hits.append(("pop:pick_txt_col", (px0 + tsx, py0 + y, px0 + tsx + pk_w, py0 + y + 22)))
            y += 30

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "MEDIA SOURCE", font=f_sec, fill=(192, 132, 252, 220))
            d.text((pad + 340, y), "STAGE ACTIONS", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            self._draw_pop_chips(panel, pad, y, 332, ["Music Apps First", "Music Apps Only", "All Media"], lyr.get("player_preference", "Music Apps First"), "lyr_act", px0, py0, f_chip)
            self._draw_pop_chips(panel, pad + 340, y, inner_w - 340, ["Center Stage", "Refresh Lyrics"], "", "lyr_act", px0, py0, f_chip)

        elif key == "Glow":
            self._draw_pop_toggle(panel, pad, y, "Enable Glow", self.lumn_switch_var.get(), "toggle_glow", px0, py0, f_lbl)
            self._draw_pop_toggle(panel, pad + 260, y, "Beat Sync", self.audio_react_var.get(), "toggle_beat", px0, py0, f_lbl)
            y += 30
            self._draw_pop_toggle(panel, pad, y, "Chorus Energy Boost", self.chorus_boost_var.get(), "toggle_chorus_boost", px0, py0, f_lbl)
            self._draw_pop_toggle(panel, pad + 260, y, "Custom Colors", self.override_var.get(), "toggle_override", px0, py0, f_lbl)
            y += 36
            self._draw_pop_toggle(panel, pad, y, "Chromatic Beat Flash", amb.get("chromatic_beat_flash", False), "toggle_chromatic", px0, py0, f_lbl)
            y += 30
            self._draw_pop_toggle(panel, pad, y, "3D Mouse & Beat Parallax", amb.get("parallax_enabled", False), "toggle_parallax", px0, py0, f_lbl)
            y += 30
            p_depth = float(amb.get("parallax_depth", 0.35))
            self._draw_pop_slider(panel, pad, y, inner_w, "Parallax Depth", f"{int(round(p_depth * 100))}%", max(0.0, min(1.0, p_depth)), "parallax_depth", 0.0, 1.0, px0, py0, f_lbl, f_val)
            y += 46

            gi = float(amb.get("glow_intensity", 1.35))
            self._draw_pop_slider(panel, pad, y, inner_w, "Edge Glow Intensity", f"{int(round(gi * 100))}%", max(0.0, min(1.0, gi / 3.0)), "glow_intensity", 0.0, 3.0, px0, py0, f_lbl, f_val)
            y += 46

            bal = float(amb.get("color_balance", 0.5))
            self._draw_pop_slider(panel, pad, y, inner_w, "Color Balance", f"{int(round(bal * 100))}%", (max(0.15, min(0.85, bal)) - 0.15) / 0.70, "color_balance", 0.15, 0.85, px0, py0, f_lbl, f_val)
            y += 46

            # Dynamic Multi-Color Palette Row (add unlimited colors, edit on click, remove via - / right-click)
            d = ImageDraw.Draw(panel)
            d.text((pad, y), f"CUSTOM PALETTE ({len(colors_list)} COLORS • CLICK TO EDIT, RIGHT-CLICK TO REMOVE)", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            sx, sy = pad, y
            sw_w, sw_h = 28, 22
            for ci, hx_col in enumerate(colors_list):
                if sx + sw_w > pad + inner_w - 130:
                    sx = pad
                    sy += 28
                s_clean = (hx_col or "#A855F7").lstrip("#")
                rgb = tuple(int(s_clean[k:k + 2], 16) for k in (0, 2, 4)) if len(s_clean) == 6 else (168, 85, 247)
                cm_s = _rounded_mask(sw_w, sw_h, 11)
                panel.paste(Image.new("RGBA", (sw_w, sw_h), (*rgb, 255)), (sx, sy), cm_s)
                panel.alpha_composite(_rounded_outline_overlay(sw_w, sw_h, 11, (255, 255, 255, 195)), (sx, sy))
                self._popover_hits.append((f"pop:pick_cidx:{ci}", (px0 + sx, py0 + sy, px0 + sx + sw_w, py0 + sy + sw_h)))
                sx += sw_w + 6
            # "+ Add" and "- Remove" frosted action pills inline after swatches
            act_pills = ["+ Add Color"] + (["- Remove"] if len(colors_list) > 2 else [])
            for ap in act_pills:
                d = ImageDraw.Draw(panel)
                ap_w = int(d.textlength(ap, font=f_chip)) + 18
                if sx + ap_w > pad + inner_w:
                    sx = pad
                    sy += 28
                am = _rounded_mask(ap_w, 22, 11)
                is_add = ap.startswith("+")
                fill_a = (147, 51, 234, 178) if is_add else (54, 46, 84, 196)
                rim_a = (216, 180, 254, 175) if is_add else (255, 255, 255, 110)
                panel.paste(Image.new("RGBA", (ap_w, 22), fill_a), (sx, sy), am)
                panel.alpha_composite(_rounded_outline_overlay(ap_w, 22, 11, rim_a), (sx, sy))
                d = ImageDraw.Draw(panel)
                d.text((sx + 9, sy + 3), ap, font=f_chip, fill=(248, 245, 255, 245))
                act_name = "add_color" if is_add else "rem_last_color"
                self._popover_hits.append((f"pop:{act_name}", (px0 + sx, py0 + sy, px0 + sx + ap_w, py0 + sy + 22)))
                sx += ap_w + 6
            y = sy + 32

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "STYLE", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            s_clean = ((colors_list[0] if colors_list else "") or "#FF4696").lstrip("#")
            glow_rgb = tuple(int(s_clean[k:k + 2], 16) for k in (0, 2, 4)) if len(s_clean) == 6 else (255, 70, 150)
            y = self._draw_glow_style_cards(panel, pad, y, inner_w, amb.get("glow_style", "Rim"), glow_rgb, px0, py0, f_chip) + 12

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "THICKNESS  &  GRADIENT", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            thk_map = {"subtle": "Subtle", "normal": "Normal", "thick": "Thick", "immersive": "Immersive"}
            y_end_t = self._draw_pop_chips(panel, pad, y, 326, ["subtle", "normal", "thick", "immersive"], str(amb.get("thickness", "normal")).lower(), "thickness", px0, py0, f_chip, labels_map=thk_map)
            cur_grad = "Multi Colors" if amb.get("gradient_mode", "Multi Colors") in ("2 Colors", "Multi Colors") else "1 Color"
            self._draw_pop_chips(panel, pad + 342, y, inner_w - 342, ["Multi Colors", "1 Color"], cur_grad, "grad", px0, py0, f_chip)
            y = y_end_t + 12

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "ANIMATION MODE", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            y = self._draw_pop_chips(panel, pad, y, inner_w, ["Water Drop", "Liquid Flow", "Neon Prism", "Beat Pulse", "Breathing"], amb.get("animation_mode", "Water Drop"), "anim", px0, py0, f_chip) + 12

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "TARGET DISPLAY", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            mons = ["All Displays", "Primary Display"] + [m["device"] for m in get_monitors()]
            self._draw_pop_chips(panel, pad, y, inner_w, mons, amb.get("target_displays", "All Displays"), "display", px0, py0, f_chip)

        elif key == "Screen":
            d = ImageDraw.Draw(panel)
            d.text((pad, y), "ALBUM COVER BACKDROP MODE", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            nx_b = self._draw_pop_chips(panel, pad, y, inner_w, ["Desktop Layer", "Cinema Stage", "Off"], amb.get("album_backdrop", "Desktop Layer"), "bd_mode", px0, py0, f_chip)
            y = nx_b + 10

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "BACKDROP STYLE", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            nx_bs = self._draw_pop_chips(panel, pad, y, inner_w, ["2-Blob Aura", "Lyrics Cutout", "Spinning Vinyl", "Music Video"], amb.get("backdrop_style", "2-Blob Aura"), "bd_style", px0, py0, f_chip)
            y = nx_bs + 10

            bd_d = float(amb.get("backdrop_darkness", 0.34))
            self._draw_pop_slider(panel, pad, y, inner_w, "Background Depth", f"{int(round(bd_d * 100))}%", (max(0.15, min(1.0, bd_d)) - 0.15) / 0.85, "bg_depth", 0.15, 1.0, px0, py0, f_lbl, f_val)
            y += 44

            bd_bl = float(amb.get("backdrop_blur", 7.5))
            self._draw_pop_slider(panel, pad, y, inner_w, "Cover Blur", f"{int(round(max(0.0, min(12.0, bd_bl)) / 12.0 * 100))}%", max(0.0, min(12.0, bd_bl)) / 12.0, "bg_blur", 0.0, 12.0, px0, py0, f_lbl, f_val)
            y += 44

            self._draw_pop_toggle(panel, pad, y, "Show Over Fullscreen Windows", self.fs_var.get(), "toggle_fs", px0, py0, f_lbl)
            y += 32
            self._draw_pop_toggle(panel, pad, y, "Soft Film Grain", amb.get("backdrop_film_grain", True), "toggle_grain", px0, py0, f_lbl)
            self._draw_pop_toggle(panel, pad + 260, y, "Frosted Edge Vignette", amb.get("backdrop_frost_vignette", True), "toggle_frost", px0, py0, f_lbl)
            y += 32

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "DISPLAY OUTPUT", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            mons = ["All Displays", "Primary Display"] + [m["device"] for m in get_monitors()]
            y = self._draw_pop_chips(panel, pad, y, inner_w, mons, amb.get("target_displays", "All Displays"), "display", px0, py0, f_chip) + 12

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "LYRIC MONITOR ASSIGNMENT", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            monitor_choices = ["Primary Display"] + [m["device"] for m in get_monitors()]
            y = self._draw_pop_chips(panel, pad, y, inner_w, monitor_choices, lyr.get("primary_display", "Primary Display"), "lyrdisplay1", px0, py0, f_chip) + 12

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "SNAP LYRICS STAGE", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            snap_choices = ["Center", "Top", "Bottom", "Top Left", "Top Right", "Bottom Left", "Bottom Right", "Next Display"]
            y = self._draw_pop_chips(panel, pad, y, inner_w, snap_choices, "", "lyrsnap", px0, py0, f_chip) + 8

            sp_cfg = cfg.get("spotify", {})
            sp_on = bool(sp_cfg.get("refresh_token") or sp_cfg.get("access_token"))
            sp_lbl = f"Connected: {sp_cfg.get('user_name') or 'Spotify'}" if sp_on else "Connect Spotify for Track Sync & Music Video BG"
            d = ImageDraw.Draw(panel)
            d.text((pad, y), f"SPOTIFY ACCOUNT  ({sp_lbl.upper()})", font=f_sec, fill=(34, 197, 94, 235) if sp_on else (192, 132, 252, 220))
            y += 18
            sp_opts = ["Connect Spotify", "Set Client ID", "Copy Redirect URI"] + (["Disconnect"] if sp_on else [])
            self._draw_pop_chips(panel, pad, y, inner_w, sp_opts, "Connect Spotify" if sp_on else "", "spotify", px0, py0, f_chip)

        elif key == "Options":
            d = ImageDraw.Draw(panel)
            d.text((pad, y), "GLOBAL KEYBINDS", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            binds = [
                ("Ctrl + Shift + L", "Toggle Edge Glow"),
                ("Ctrl + Shift + V", "Toggle Lyrics"),
                ("Ctrl + Shift + B", "Cycle Backdrop"),
                ("Ctrl + Shift + U", "Show Hub"),
                ("Ctrl + Shift + K", "Cycle Lyric Style"),
                ("Ctrl + Shift + O", "Mini Player Opacity"),
                ("Ctrl + Shift + P", "Toggle Click-Through"),
            ]
            col_w = (inner_w - 14) // 2
            for bi, (hk, desc_hk) in enumerate(binds):
                rx = pad + (bi % 2) * (col_w + 14)
                ry = y + (bi // 2) * 34
                km = _rounded_mask(col_w, 28, 10)
                panel.paste(Image.new("RGBA", (col_w, 28), (44, 38, 70, 192)), (rx, ry), km)
                panel.alpha_composite(_rounded_outline_overlay(col_w, 28, 10, (192, 132, 252, 112)), (rx, ry))
                km_k = _rounded_mask(108, 20, 7)
                panel.paste(Image.new("RGBA", (108, 20), (147, 51, 234, 88)), (rx + 6, ry + 4), km_k)
                d = ImageDraw.Draw(panel)
                d.text((rx + 12, ry + 7), hk, font=f_val, fill=(243, 232, 255, 250))
                d.text((rx + 122, ry + 7), desc_hk, font=f_chip, fill=(220, 222, 236, 220))
            y += max(74, ((len(binds) + 1) // 2) * 34 + 6)

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "GENERAL SETTINGS", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            self._draw_pop_toggle(panel, pad, y, "Master Power", self.master_switch_var.get(), "toggle_master", px0, py0, f_lbl)
            self._draw_pop_toggle(panel, pad + 260, y, "Minimize to Tray", self.tray_var.get(), "toggle_tray", px0, py0, f_lbl)
            y += 28
            self._draw_pop_toggle(panel, pad, y, "Floating Mini Player", self.mini_player_var.get(), "toggle_mini_player", px0, py0, f_lbl)
            startup_lbl = "Launch at Login" if IS_MAC else "Start with Windows"
            self._draw_pop_toggle(panel, pad + 260, y, startup_lbl, self.startup_var.get(), "toggle_startup", px0, py0, f_lbl)
            y += 34

            self._draw_pop_toggle(panel, pad, y, "Fade Stage When Paused", lyr.get("fade_when_paused", False), "toggle_fade_paused", px0, py0, f_lbl)
            y += 28
            fade_delay = float(lyr.get("fade_delay_sec", 8.0))
            self._draw_pop_slider(panel, pad, y, inner_w, "Pause Fade Delay", f"{fade_delay:.0f} s", (max(1.0, min(30.0, fade_delay)) - 1.0) / 29.0, "fade_delay", 1.0, 30.0, px0, py0, f_lbl, f_val)
            y += 44

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "STUDIO PRESETS  &  UTILITIES", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            cur_pr = cfg.get("active_preset", "studio")
            pr_map = {"studio": "Studio", "ambient_only": "Glow Only", "karaoke": "Karaoke", "night_mode": "Night Dim"}
            y = self._draw_pop_chips(panel, pad, y, inner_w, ["studio", "ambient_only", "karaoke", "night_mode"], cur_pr, "preset", px0, py0, f_chip, labels_map=pr_map) + 8
            d = ImageDraw.Draw(panel)
            d.text((pad, y), "MY FAVOURITE LOOKS  •  CTRL + 1 / 2 / 3", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            n_fav = len(self.cfg_mgr.get_favorites())
            match = self.cfg_mgr.matching_favorite()
            load_keys = [f"Load {i}" for i in range(1, n_fav + 1)]
            load_map = {k: f"{i + 1}  {self._favorite_label(i, 18)}" for i, k in enumerate(load_keys)}
            y = self._draw_pop_chips(panel, pad, y, inner_w, load_keys, f"Load {match + 1}" if match is not None else "",
                                     "favorite", px0, py0, f_chip, labels_map=load_map) + 8
            manage = [f"Save {i}" for i in range(1, n_fav + 1)] + [f"Clear {i}" for i in range(1, n_fav + 1)]
            manage_map = {k: k.replace("Save ", "Save to ") for k in manage}
            y = self._draw_pop_chips(panel, pad, y, inner_w, manage, "", "favorite", px0, py0, f_chip, labels_map=manage_map) + 8
            y = self._draw_pop_chips(panel, pad, y, inner_w, ["Restart Engines", "Refresh Lyrics", "Reset Lyrics Pos"], "", "util", px0, py0, f_chip) + 12

            d = ImageDraw.Draw(panel)
            d.text((pad, y), "INSTANT QR CODE  •  IPAD / PHONE / OBS COMPANION", font=f_sec, fill=(192, 132, 252, 220))
            y += 18
            srv = getattr(self.engine, "mobile_server", None)
            mob_url = srv.get_url() if srv else "http://localhost:8765"
            qr_img = self._qr_cache.get(mob_url)
            if qr_img is None:
                try:
                    qr_raw = render_qr_rgba(mob_url, target_size=90)
                    qr_img = Image.new("RGBA", (90, 90), (0, 0, 0, 0))
                    qr_img.paste(qr_raw, (0, 0), _rounded_mask(90, 90, 12))
                    self._qr_cache[mob_url] = qr_img
                except Exception:
                    qr_img = None
            if qr_img is not None:
                panel.alpha_composite(qr_img, (pad, y))

            rx_mob = pad + 104
            rw_mob = inner_w - 104
            um = _rounded_mask(rw_mob, 28, 10)
            panel.paste(Image.new("RGBA", (rw_mob, 28), (44, 38, 70, 192)), (rx_mob, y), um)
            panel.alpha_composite(_rounded_outline_overlay(rw_mob, 28, 10, (192, 132, 252, 120)), (rx_mob, y))
            d = ImageDraw.Draw(panel)
            d.text((rx_mob + 12, y + 7), mob_url, font=f_val, fill=(243, 232, 255, 250))
            self._draw_pop_chips(panel, rx_mob, y + 36, rw_mob, ["Copy URL", "Open", "Copy OBS"], "", "mob", px0, py0, f_chip)
            d = ImageDraw.Draw(panel)
            d.text((rx_mob, y + 70), "Scan QR on Wi-Fi  •  Add /obs as transparent OBS Browser Source", font=f_chip, fill=(178, 184, 206, 200))

        tk_pop = ImageTk.PhotoImage(panel)
        self._tk_photos["popover"] = tk_pop
        self.canvas.coords(self.popover_item, px0, py0)
        self.canvas.itemconfig(self.popover_item, image=tk_pop, state="normal")
        self.canvas.tag_raise(self.popover_item)

    def _handle_popover_action(self, act: str):
        if act == "close":
            self._close_popover()
            return
        if act == "toggle_lyrics":
            self.verci_switch_var.set(not self.verci_switch_var.get())
            self._on_verci_toggle()
        elif act == "toggle_lock":
            self._toggle_lock()
        elif act == "toggle_lyr_sync":
            self.auto_sync_var.set(not self.auto_sync_var.get())
            self._on_auto_sync_toggle()
        elif act == "toggle_duet_split":
            self._on_duet_split_toggle()
        elif act.startswith("lyrdisplay1:"):
            value = act.split(":", 1)[1]
            lyr_cfg = self.cfg_mgr.config["lyrics"]
            lyr_cfg["primary_display"] = value
            monitors = get_monitors()
            self.cfg_mgr.save_config()
            self.engine.restart_lyrics()
            self._render_popover()
        elif act.startswith("lyrsnap:"):
            self.engine.lyrics_engine.snap_position(act[8:])
            self._render_popover()
        elif act == "reset_scale":
            self._on_font_scale_change(1.0)
        elif act == "reset_offset":
            self._nudge_offset(0, reset=True)
        elif act == "reset_defaults":
            self._reset_popover_defaults()
        elif act.startswith("reset_slider:"):
            self._reset_slider_default(act[13:])
        elif act.startswith("font:"):
            self._on_font_change(act[5:])
        elif act.startswith("spotify:"):
            self._handle_spotify_action(act[8:])
        elif act.startswith("script:"):
            self._on_script_mode_change(act[7:])
        elif act.startswith("set_txt_col:"):
            self._set_lyric_text_color(act[12:])
        elif act == "pick_txt_col":
            self._pick_lyric_text_color()
        elif act.startswith("lyr_act:"):
            sub = act[8:]
            if sub in ("Reset Stage Pos", "Center Stage"):
                self.engine.lyrics_engine.reset_position()
            elif sub == "Refresh Lyrics":
                self.engine.lyrics_engine.force_refresh_lyrics()
            else:
                self._on_player_pref_change(sub)
        elif act == "toggle_glow":
            self.lumn_switch_var.set(not self.lumn_switch_var.get())
            self._on_lumn_toggle()
        elif act == "toggle_beat":
            self.audio_react_var.set(not self.audio_react_var.get())
            self._on_audio_react_toggle()
        elif act == "toggle_chorus_boost":
            self._on_chorus_boost_toggle()
        elif act == "toggle_override":
            self.override_var.set(not self.override_var.get())
            self._on_override_toggle()
        elif act == "toggle_chromatic":
            val = not self.cfg_mgr.config["ambient"].get("chromatic_beat_flash", False)
            self.cfg_mgr.config["ambient"]["chromatic_beat_flash"] = val
            self.cfg_mgr.save_config()
            self.engine.lyrics_engine.set_chromatic_beat_flash(val)
            self._render_popover()
        elif act == "toggle_parallax":
            val = not self.cfg_mgr.config["ambient"].get("parallax_enabled", False)
            self.cfg_mgr.config["ambient"]["parallax_enabled"] = val
            self.cfg_mgr.save_config()
            depth = self.cfg_mgr.config["ambient"].get("parallax_depth", 0.35)
            self.engine.backdrop_engine.set_parallax(val, depth)
            self.engine.lyrics_engine.set_parallax(val, depth)
            self._render_popover()
        elif act.startswith("pick_cidx:"):
            self._pick_custom_color_idx(int(act[10:]))
        elif act == "add_color":
            self._add_custom_color()
        elif act == "rem_last_color":
            self._remove_custom_color(-1)
        elif act == "pick_c1":
            self._pick_custom_color_idx(0)
        elif act == "pick_c2":
            self._pick_custom_color_idx(1)
        elif act.startswith("thickness:"):
            self._on_thickness_change(act[10:])
        elif act.startswith("grad:"):
            self._on_gradient_mode_change(act[5:])
        elif act.startswith("anim:"):
            self._on_anim_change(act[5:])
        elif act.startswith("display:"):
            self._on_display_change(act[8:])
        elif act.startswith("glow_style:"):
            val = act[11:]
            self.cfg_mgr.config["ambient"]["glow_style"] = val
            self.cfg_mgr.save_config()
            if hasattr(self.engine.ambient_engine, "set_glow_style"):
                self.engine.ambient_engine.set_glow_style(val)
            self._render_popover()
        elif act.startswith("bd_mode:"):
            self._on_backdrop_mode_change(act[8:])
        elif act.startswith("bd_style:"):
            self._on_backdrop_style_change(act[9:])
        elif act == "toggle_fs":
            self.fs_var.set(not self.fs_var.get())
            self._on_fs_toggle()
        elif act == "toggle_grain":
            val = not self.cfg_mgr.config["ambient"].get("backdrop_film_grain", True)
            self.cfg_mgr.config["ambient"]["backdrop_film_grain"] = val
            self.cfg_mgr.save_config()
            self.engine.backdrop_engine.set_film_grain(val)
            self._render_popover()
        elif act == "toggle_frost":
            val = not self.cfg_mgr.config["ambient"].get("backdrop_frost_vignette", True)
            self.cfg_mgr.config["ambient"]["backdrop_frost_vignette"] = val
            self.cfg_mgr.save_config()
            self.engine.backdrop_engine.set_frost_vignette(val)
            self._render_popover()
        elif act == "toggle_fade_paused":
            val = not self.cfg_mgr.config["lyrics"].get("fade_when_paused", False)
            self.cfg_mgr.config["lyrics"]["fade_when_paused"] = val
            self.cfg_mgr.save_config()
            self.engine.lyrics_engine.set_fade_when_paused(val)
            self._render_popover()
        elif act == "toggle_master":
            self._toggle_master_power()
        elif act == "toggle_tray":
            val = not self.tray_var.get()
            self.tray_var.set(val)
            self.cfg_mgr.config["system"]["minimize_to_tray"] = val
            self.cfg_mgr.save_config()
        elif act == "toggle_mini_player":
            self._on_mini_player_toggle()
        elif act == "toggle_startup":
            self._on_startup_toggle()
        elif act.startswith("preset:"):
            self._apply_preset_key(act[7:])
        elif act.startswith("favorite:"):
            self._handle_quick_favorite(act[9:])
        elif act.startswith("util:"):
            u = act[5:]
            if u == "Restart Engines":
                self.engine.restart_all()
            elif u == "Refresh Lyrics":
                self.engine.lyrics_engine.force_refresh_lyrics()
            elif u == "Reset Lyrics Pos":
                self.engine.lyrics_engine.reset_position()
        elif act.startswith("mob:"):
            m_act = act[4:]
            srv = getattr(self.engine, "mobile_server", None)
            mob_url = srv.get_url() if srv else "http://localhost:8765"
            if m_act == "Copy URL":
                try:
                    self.clipboard_clear()
                    self.clipboard_append(mob_url)
                except Exception:
                    pass
            elif m_act == "Copy OBS":
                try:
                    self.clipboard_clear()
                    self.clipboard_append(f"{mob_url}/obs")
                except Exception:
                    pass
            elif m_act == "Open":
                try:
                    import webbrowser
                    webbrowser.open(mob_url)
                except Exception:
                    pass

        if self._active_popover:
            self._render_popover()
        self._render_sticky_header()
        self._render_hero_stage()

    # ---- Status & Handlers ----
    def _sync_ui_from_config(self):
        cfg = self.cfg_mgr.config
        self.master_switch_var.set(cfg.get("master_enabled", True))
        self.lumn_switch_var.set(cfg.get("ambient_enabled", True))
        self.verci_switch_var.set(cfg.get("lyrics_enabled", True))
        self.auto_sync_var.set(cfg["lyrics"].get("auto_sync_colors", True))
        self.duet_split_var.set(cfg["lyrics"].get("duet_split", True))
        self.chorus_boost_var.set(cfg["ambient"].get("chorus_boost", True))
        mp = bool(cfg.get("system", {}).get("mini_player", False))
        self.mini_player_var.set(mp)
        if getattr(self, "_mini_pill", None):
            if mp:
                self._mini_pill.show_pill()
            else:
                self._mini_pill.hide_pill()
        if self._active_popover:
            self._render_popover()
        self._render_sticky_header()
        self._render_hero_stage()
        self._render_all_cards()

    def _on_media_update(self, info):
        colors = tuple(info.get("colors", ["#D4E2EE", "#6B7280"]))
        if colors != self._last_pushed_colors:
            self._last_pushed_colors = colors
        self.engine.apply_media_state(info)
        self.enqueue_ui(self._render_media_update, info)

    def _render_media_update(self, info):
        self.current_media = info
        self._render_sticky_header()

    def _periodic_status_check(self):
        if time.monotonic() >= getattr(self, "_toast_until", 0.0):
            l_status = _lyric_quality_label(self.engine.get_lyrics_status())
            amb_on = self.engine.is_ambient_active()
            lyr_on = self.engine.is_lyrics_active()
            self.canvas.itemconfig(
                self.status_txt_item,
                text=f"Edge Light: {'On' if amb_on else 'Off'}  •  Lyrics: {l_status if lyr_on else 'Off'}"
            )
        self.after(1000, self._periodic_status_check)

    def _show_status_toast(self, message: str):
        self._toast_until = time.monotonic() + 1.8
        self.canvas.itemconfig(self.status_txt_item, text=message)

    def _toggle_lock(self):
        val = not self.click_through_var.get()
        self.click_through_var.set(val)
        self.cfg_mgr.config["lyrics"]["click_through"] = val
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_click_through(val)
        self._show_status_toast(f"Click-through {'enabled' if val else 'disabled'}")
        self._show_lock_mode_toast(val)
        self._render_hero_stage()
        self._render_sticky_header()

    def _show_lock_mode_toast(self, locked: bool):
        try:
            from ui.mode_toast import show_mode_toast
            show_mode_toast(self, locked)
        except Exception:
            pass

    def _toggle_pin(self):
        self._pinned_top = not self._pinned_top
        try:
            self.attributes("-topmost", self._pinned_top)
        except Exception:
            pass
        self._render_hero_stage()

    def _on_verci_toggle(self):
        val = self.verci_switch_var.get()
        self.cfg_mgr.config["lyrics_enabled"] = val
        self.cfg_mgr.save_config()
        if val and self.master_switch_var.get():
            self.engine.start_lyrics()
        else:
            self.engine.stop_lyrics()

    def _toggle_master_power(self):
        val = not self.master_switch_var.get()
        self.master_switch_var.set(val)
        self._on_master_toggle()

    def _on_master_toggle(self):
        val = bool(self.master_switch_var.get())
        self.cfg_mgr.config["master_enabled"] = val
        self.cfg_mgr.save_config()
        self.engine.sync_state(val, self.lumn_switch_var.get(), self.verci_switch_var.get())
        self._render_sticky_header()

    def _on_click_through_toggle(self):
        val = bool(self.click_through_var.get())
        self.cfg_mgr.config["lyrics"]["click_through"] = val
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_click_through(val)
        self._show_status_toast(f"Click-through {'enabled' if val else 'disabled'}")
        self._show_lock_mode_toast(val)
        self._render_hero_stage()
        self._render_sticky_header()

    def _cycle_backdrop_mode(self):
        modes = ["Desktop Layer", "Cinema Stage", "Off"]
        cur = self.cfg_mgr.config["ambient"].get("album_backdrop", "Desktop Layer")
        nxt = modes[(modes.index(cur) + 1) % len(modes)] if cur in modes else "Desktop Layer"
        self._on_backdrop_mode_change(nxt)

    def _apply_preset_key(self, key: str):
        self.cfg_mgr.apply_preset(key)
        cfg = self.cfg_mgr.config
        st = cfg["lyrics"].get("style", "Ship")
        if st not in self.style_meta:
            st = "Native Design" if st == "Apple Design" else "Ship"
            cfg["lyrics"]["style"] = st
        self.master_switch_var.set(cfg.get("master_enabled", True))
        self.lumn_switch_var.set(cfg.get("ambient_enabled", True))
        self.verci_switch_var.set(cfg.get("lyrics_enabled", True))
        self.engine.lyrics_engine.set_style(st)
        self.engine.sync_state(cfg.get("master_enabled", True), cfg.get("ambient_enabled", True), cfg.get("lyrics_enabled", True))
        self._render_hero_stage()
        self._render_all_cards()
        self._render_sticky_header()

    def _handle_quick_favorite(self, action: str):
        """Popover chip actions: "Load 1".."Load 3", "Save 1".., "Clear 1".."""
        parts = action.rsplit(" ", 1)
        if len(parts) != 2 or not parts[1].isdigit():
            return
        slot = int(parts[1]) - 1
        if parts[0] in ("Save", "Save Slot"):
            self._save_favorite(slot)
        elif parts[0] == "Clear":
            if self.cfg_mgr.clear_favorite(slot):
                self._show_status_toast(f"Cleared favourite {slot + 1}")
                self._render_hero_stage()
        else:
            self._load_favorite(slot)

    def _favorite_label(self, slot: int, max_chars: int = 14) -> str:
        fav = self.cfg_mgr.get_favorites()[slot]
        if not fav:
            return "Empty"
        name = str(fav.get("name") or f"Look {slot + 1}")
        return name if len(name) <= max_chars else name[:max_chars - 1].rstrip() + "…"

    def _save_favorite(self, slot=None):
        """Saves the current look. With no slot: the first empty one (or reports that it is saved/full)."""
        if slot is None:
            match = self.cfg_mgr.matching_favorite()
            if match is not None:
                self._show_status_toast(f"This look is already favourite {match + 1}")
                return
            slot = self.cfg_mgr.first_empty_favorite()
            if slot is None:
                self._show_status_toast("All 3 favourites are full: right-click one to replace it")
                return
        if not self.cfg_mgr.save_favorite(slot):
            return
        self._show_status_toast(f"Saved “{self._favorite_label(slot, 24)}” to favourite {slot + 1}")
        self._render_hero_stage()
        if self._active_popover:
            self._render_popover()

    def _load_favorite(self, slot: int):
        if not 0 <= slot < len(self.cfg_mgr.get_favorites()):
            return
        if self.cfg_mgr.get_favorites()[slot] is None:
            self._save_favorite(slot)
            return
        if not self.cfg_mgr.apply_favorite(slot):
            return
        cfg = self.cfg_mgr.config
        if cfg["lyrics"].get("style") not in self.style_meta:
            cfg["lyrics"]["style"] = "Ship"
            self.cfg_mgr.save_config()
        self.master_switch_var.set(cfg["master_enabled"])
        self.lumn_switch_var.set(cfg["ambient_enabled"])
        self.verci_switch_var.set(cfg["lyrics_enabled"])
        self.override_var.set(cfg["ambient"].get("override_album_color", False))
        self.audio_react_var.set(cfg["ambient"].get("audio_reactive", True))
        amb = cfg["ambient"]
        try:
            # These setters do the cross-fade / style swap that a plain reload skips.
            self.engine.backdrop_engine.set_backdrop_style(amb.get("backdrop_style", "2-Blob Aura"))
            self.engine.backdrop_engine.set_mode(amb.get("album_backdrop", "Desktop Layer"))
            self.engine.ambient_engine.set_glow_style(amb.get("glow_style", "Rim"))
        except Exception as e:
            print(f"[Dashboard] favourite style apply failed: {e}")
        for eng_name in ("ambient_engine", "backdrop_engine", "lyrics_engine"):
            eng = getattr(self.engine, eng_name, None)
            if eng is not None and hasattr(eng, "reload_from_config"):
                try:
                    eng.reload_from_config()
                except Exception as e:
                    print(f"[Dashboard] {eng_name} reload failed: {e}")
        self.engine.lyrics_engine._dirty_style = True
        self.engine.sync_state(self.master_switch_var.get(), self.lumn_switch_var.get(), self.verci_switch_var.get())
        self._sync_ui_from_config()
        self._show_status_toast(f"Loaded “{self._favorite_label(slot, 24)}”")

    def _cycle_lyric_style(self):
        options = STYLE_OPTIONS
        current = self.cfg_mgr.config["lyrics"].get("style", options[0])
        try:
            index = options.index(current)
        except ValueError:
            index = -1
        style = options[(index + 1) % len(options)]
        self.cfg_mgr.config["lyrics"]["style"] = style
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_style(style)
        self._render_hero_stage()
        self._render_all_cards()

    def _toggle_mini_opacity(self):
        if getattr(self, "_mini_pill", None):
            self._mini_pill._trigger_hit("opacity")

    # ── Keyboard shortcut / tray quick actions ──
    def _shortcut_toggle_overlay(self):
        self.verci_switch_var.set(not self.verci_switch_var.get())
        self._on_verci_toggle()
        self._show_status_toast(f"Lyrics overlay {'on' if self.verci_switch_var.get() else 'off'}")
        self._render_sticky_header()

    def _shortcut_toggle_click_through(self):
        self.click_through_var.set(not self.click_through_var.get())
        self._on_click_through_toggle()

    def _shortcut_cycle_style(self, step: int = 1):
        options = STYLE_OPTIONS
        current = self.cfg_mgr.config["lyrics"].get("style", options[0])
        index = options.index(current) if current in options else -1
        style = options[(index + step) % len(options)]
        self.cfg_mgr.config["lyrics"]["style"] = style
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_style(style)
        self._show_status_toast(f"Lyric style: {style}")
        self._render_hero_stage()
        self._render_all_cards()

    def _shortcut_cycle_backdrop_style(self):
        styles = ["2-Blob Aura", "Lyrics Cutout", "Spinning Vinyl", "Music Video"]
        cur = self.cfg_mgr.config["ambient"].get("backdrop_style", styles[0])
        nxt = styles[(styles.index(cur) + 1) % len(styles)] if cur in styles else styles[0]
        self._on_backdrop_style_change(nxt)
        self._show_status_toast(f"Backdrop style: {nxt}")

    def _shortcut_adjust_opacity(self, delta: float):
        lyr = self.cfg_mgr.config["lyrics"]
        try:
            cur = float(lyr.get("overlay_opacity", 1.0))
        except (TypeError, ValueError):
            cur = 1.0
        val = round(max(0.2, min(1.0, cur + delta)), 2)
        lyr["overlay_opacity"] = val
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_overlay_opacity(val)
        self._show_status_toast(f"Lyrics opacity {int(round(val * 100))}%")

    def _bind_window_shortcuts(self):
        """Window-level shortcuts (active while the dashboard has focus).

        Same keys as the global hotkeys, so they still work if another app
        already owns a global combo. On macOS Command is accepted too.
        """
        mods = ["Control-Shift"] + (["Command-Shift"] if sys.platform == "darwin" else [])
        up = lambda: self._shortcut_adjust_opacity(0.1)
        down = lambda: self._shortcut_adjust_opacity(-0.1)
        actions = (
            (("v", "V"), self._shortcut_toggle_overlay),
            (("k", "K"), self._shortcut_toggle_click_through),
            (("y", "Y"), lambda: self._shortcut_cycle_style(1)),
            (("t", "T"), lambda: self._shortcut_cycle_style(-1)),
            (("d", "D"), self._shortcut_cycle_backdrop_style),
            (("bracketright", "braceright", "Up"), up),
            (("bracketleft", "braceleft", "Down"), down),
        )
        for mod in mods:
            for keys, fn in actions:
                for k in keys:
                    try:
                        self.bind_all(f"<{mod}-{k}>", lambda _e, f=fn: (f(), "break")[1])
                    except Exception:
                        pass

    def _on_lumn_toggle(self):
        val = self.lumn_switch_var.get()
        self.cfg_mgr.config["ambient_enabled"] = val
        self.cfg_mgr.save_config()
        if val and self.master_switch_var.get():
            self.engine.start_ambient()
        else:
            self.engine.stop_ambient()

    def _on_lumn_intensity_change(self, val):
        self.cfg_mgr.config["ambient"]["glow_intensity"] = round(float(val), 2)
        self.cfg_mgr.save_config()
        self.engine.ambient_engine.set_intensity(val)

    def _on_thickness_change(self, val: str):
        self.cfg_mgr.config["ambient"]["thickness"] = val.lower()
        self.cfg_mgr.save_config()
        self.engine.ambient_engine.set_thickness(val)

    def _on_gradient_mode_change(self, val: str):
        self.cfg_mgr.config["ambient"]["gradient_mode"] = val
        self.cfg_mgr.save_config()
        self.engine.ambient_engine.set_gradient_mode(val)

    def _on_anim_change(self, val):
        self.cfg_mgr.config["ambient"]["animation_mode"] = val
        self.cfg_mgr.save_config()
        self.engine.ambient_engine.set_animation_mode(val)

    def _on_backdrop_mode_change(self, val):
        self.cfg_mgr.config["ambient"]["album_backdrop"] = val
        self.cfg_mgr.save_config()
        self.engine.backdrop_engine.set_mode(val)
        self.engine.lyrics_engine._dirty_style = True
        if val == "Off":
            self.engine.stop_backdrop()
        elif self.master_switch_var.get():
            self.engine.start_backdrop()

    def _on_backdrop_style_change(self, val):
        self.cfg_mgr.config["ambient"]["backdrop_style"] = val
        self.cfg_mgr.save_config()
        self.engine.backdrop_engine.set_backdrop_style(val)
        self.engine.lyrics_engine._dirty_style = True
        if val == "Music Video" and hasattr(self.media_mon, "refresh_music_video"):
            self.media_mon.refresh_music_video()

    # Settings each popover's "Reset to Defaults" restores. Placement-type settings
    # (lyric style, monitor assignment, window position, media source) are left alone.
    RESET_GROUPS = {
        "Lyrics": ("lyrics", (
            "auto_sync_colors", "duet_split", "custom_accent_color", "custom_text_color",
            "font", "font_scale", "sync_offset_ms", "click_through", "script_mode",
        )),
        "Glow": ("ambient", (
            "glow_intensity", "glow_style", "thickness", "gradient_mode", "animation_mode",
            "override_album_color", "color_1", "color_2", "custom_colors", "color_balance",
            "audio_reactive", "chorus_boost", "chromatic_beat_flash",
            "parallax_enabled", "parallax_depth",
        )),
        "Screen": ("ambient", (
            "album_backdrop", "backdrop_style", "backdrop_darkness", "backdrop_blur",
            "backdrop_film_grain", "backdrop_frost_vignette", "show_over_fullscreen",
        )),
        "Options": ("lyrics", ("fade_when_paused", "fade_delay_sec")),
    }

    # Slider id -> (config section, key) for per-slider "click badge to reset".
    SLIDER_DEFAULT_KEYS = {
        "font_scale": ("lyrics", "font_scale"),
        "sync_offset": ("lyrics", "sync_offset_ms"),
        "glow_intensity": ("ambient", "glow_intensity"),
        "color_balance": ("ambient", "color_balance"),
        "parallax_depth": ("ambient", "parallax_depth"),
        "bg_depth": ("ambient", "backdrop_darkness"),
        "bg_blur": ("ambient", "backdrop_blur"),
        "fade_delay": ("lyrics", "fade_delay_sec"),
    }

    def _reset_slider_default(self, sid: str):
        """Restore one slider's default and push it to its renderer immediately."""
        spec = self.SLIDER_DEFAULT_KEYS.get(sid)
        if not spec:
            return
        sec, key = spec
        val = deepcopy(DEFAULT_CONFIG[sec][key])
        self.cfg_mgr.config[sec][key] = val
        eng = self.engine
        amb = self.cfg_mgr.config["ambient"]
        if sid == "font_scale":
            eng.lyrics_engine.set_font_scale(val)
        elif sid == "sync_offset":
            eng.lyrics_engine.set_offset_ms(val)
        elif sid == "glow_intensity":
            eng.ambient_engine.set_intensity(val)
        elif sid == "color_balance":
            eng.ambient_engine.set_balance(val)
        elif sid == "parallax_depth":
            on = amb.get("parallax_enabled", False)
            eng.backdrop_engine.set_parallax(on, val)
            eng.lyrics_engine.set_parallax(on, val)
        elif sid == "bg_depth":
            eng.backdrop_engine.set_darkness(val)
        elif sid == "bg_blur":
            eng.backdrop_engine.set_blur(val)
        elif sid == "fade_delay":
            eng.lyrics_engine.set_fade_delay(val)
        self.cfg_mgr.save_config()

    def _reset_popover_defaults(self, section: str = None):
        """Restore the open popover's style/effect settings to defaults, live."""
        section = section or self._active_popover
        group = self.RESET_GROUPS.get(section)
        if not group:
            return
        sec, keys = group
        target = self.cfg_mgr.config[sec]
        prev = {k: deepcopy(target.get(k)) for k in keys}
        for k in keys:
            target[k] = deepcopy(DEFAULT_CONFIG[sec][k])
        self.cfg_mgr.save_config()

        eng = self.engine
        if section == "Lyrics":
            lyr = self.cfg_mgr.config["lyrics"]
            self.auto_sync_var.set(lyr["auto_sync_colors"])
            self.duet_split_var.set(lyr["duet_split"])
            self.click_through_var.set(lyr["click_through"])
            eng.lyrics_engine.reload_from_config()
            if prev.get("click_through") != lyr["click_through"]:
                eng.lyrics_engine.set_click_through(lyr["click_through"])
            if prev.get("script_mode") != lyr["script_mode"]:
                eng.lyrics_engine.retry_fetch()
        elif section == "Glow":
            amb = self.cfg_mgr.config["ambient"]
            self.override_var.set(amb["override_album_color"])
            self.audio_react_var.set(amb["audio_reactive"])
            self.chorus_boost_var.set(amb["chorus_boost"])
            eng.ambient_engine.reload_from_config()
            if hasattr(eng.ambient_engine, "set_glow_style"):
                eng.ambient_engine.set_glow_style(amb["glow_style"])
            eng.ambient_engine.set_intensity(amb["glow_intensity"])
            eng.backdrop_engine.set_audio_reactive(amb["audio_reactive"])
            eng.backdrop_engine.set_chorus_boost(amb["chorus_boost"])
            eng.backdrop_engine.set_parallax(amb["parallax_enabled"], amb["parallax_depth"])
            eng.lyrics_engine.set_chorus_boost(amb["chorus_boost"])
            eng.lyrics_engine.set_chromatic_beat_flash(amb["chromatic_beat_flash"])
            eng.lyrics_engine.set_parallax(amb["parallax_enabled"], amb["parallax_depth"])
        elif section == "Screen":
            amb = self.cfg_mgr.config["ambient"]
            self.fs_var.set(amb["show_over_fullscreen"])
            eng.backdrop_engine.reload_from_config()
            eng.backdrop_engine.set_darkness(amb["backdrop_darkness"])
            eng.backdrop_engine.set_blur(amb["backdrop_blur"])
            eng.backdrop_engine.set_film_grain(amb["backdrop_film_grain"])
            eng.backdrop_engine.set_frost_vignette(amb["backdrop_frost_vignette"])
            eng.backdrop_engine.set_show_over_fullscreen(amb["show_over_fullscreen"])
            eng.ambient_engine.set_show_over_fullscreen(amb["show_over_fullscreen"])
            eng.lyrics_engine._dirty_style = True
            if prev.get("album_backdrop") != amb["album_backdrop"] or prev.get("backdrop_style") != amb["backdrop_style"]:
                if amb["album_backdrop"] == "Off":
                    eng.stop_backdrop()
                elif self.master_switch_var.get():
                    eng.start_backdrop()
        elif section == "Options":
            lyr = self.cfg_mgr.config["lyrics"]
            eng.lyrics_engine.set_fade_when_paused(lyr["fade_when_paused"])
            eng.lyrics_engine.set_fade_delay(lyr["fade_delay_sec"])
        if hasattr(self, "_show_status_toast"):
            self._show_status_toast(f"{section} settings reset to defaults")
        self._render_popover()

    def _set_lyric_text_color(self, hex_color: str):
        hx = (hex_color or "#FFFFFF").strip().upper()
        if not hx.startswith("#"):
            hx = "#" + hx
        self.cfg_mgr.config["lyrics"]["custom_text_color"] = hx
        self.cfg_mgr.save_config()
        if hasattr(self.engine.lyrics_engine, "set_text_color"):
            self.engine.lyrics_engine.set_text_color(hx)

    def _pick_lyric_text_color(self):
        cur = self.cfg_mgr.config["lyrics"].get("custom_text_color", "#FFFFFF")
        chosen = colorchooser.askcolor(color=cur, title="Choose Lyric Font Color", parent=self)
        if chosen and chosen[1]:
            self._set_lyric_text_color(chosen[1])

    def _handle_spotify_action(self, sub: str):
        import webbrowser
        from tkinter import simpledialog, messagebox
        srv = getattr(self.engine, "mobile_server", None)
        sp_cfg = self.cfg_mgr.config.setdefault("spotify", {})
        redir_uri = srv.get_spotify_redirect_uri() if srv else "http://127.0.0.1:8765/spotify_callback"
        if sub == "Copy Redirect URI":
            try:
                self.clipboard_clear()
                self.clipboard_append(redir_uri)
            except Exception:
                pass
            return
        if sub == "Disconnect":
            sp_cfg["access_token"] = ""
            sp_cfg["refresh_token"] = ""
            sp_cfg["expires_at"] = 0
            sp_cfg["user_name"] = ""
            self.cfg_mgr.save_config()
            return
        if sub == "Set Client ID" or not (sp_cfg.get("client_id") or "").strip():
            cid = simpledialog.askstring(
                "Spotify Developer Client ID",
                f"Paste your Spotify App Client ID.\nSet its Redirect URI in Spotify Dashboard to:\n{redir_uri}",
                initialvalue=sp_cfg.get("client_id", ""),
                parent=self,
            )
            if cid is None:
                return
            cid = cid.strip()
            if cid:
                sp_cfg["client_id"] = cid
                self.cfg_mgr.save_config()
            if sub == "Set Client ID":
                return
        if sub == "Connect Spotify":
            auth_url = srv.build_spotify_auth_url() if srv else ""
            if auth_url:
                webbrowser.open(auth_url)
            else:
                messagebox.showinfo("Spotify", "Please enter a valid Spotify Client ID first.", parent=self)

    def _on_backdrop_darkness_change(self, val):
        d = round(float(val), 2)
        self.cfg_mgr.config["ambient"]["backdrop_darkness"] = d
        self.cfg_mgr.save_config()
        self.engine.backdrop_engine.set_darkness(d)

    def _on_override_toggle(self):
        val = self.override_var.get()
        self.cfg_mgr.config["ambient"]["override_album_color"] = val
        self.cfg_mgr.save_config()
        self.engine.ambient_engine.set_override_album(val)

    def _sync_custom_palette(self, colors_list):
        clean = [c.upper() for c in colors_list if c]
        if not clean:
            clean = ["#6366F1", "#EC4899"]
        amb = self.cfg_mgr.config["ambient"]
        amb["custom_colors"] = clean
        amb["color_1"] = clean[0]
        amb["color_2"] = clean[1] if len(clean) > 1 else clean[0]
        amb["override_album_color"] = True
        self.override_var.set(True)
        self.cfg_mgr.save_config()
        self.engine.ambient_engine.set_custom_palette(clean)
        self.engine.ambient_engine.set_override_album(True)

    def _add_custom_color(self):
        colors_list = list(self.cfg_mgr.config["ambient"].get("custom_colors") or [self.cfg_mgr.config["ambient"]["color_1"], self.cfg_mgr.config["ambient"]["color_2"]])
        seed = colors_list[-1] if colors_list else "#A855F7"
        chosen = colorchooser.askcolor(color=seed, title=f"Add Glow Color #{len(colors_list) + 1}")
        if chosen and chosen[1]:
            colors_list.append(chosen[1].upper())
            self._sync_custom_palette(colors_list)

    def _pick_custom_color_idx(self, idx_c: int):
        colors_list = list(self.cfg_mgr.config["ambient"].get("custom_colors") or [self.cfg_mgr.config["ambient"]["color_1"], self.cfg_mgr.config["ambient"]["color_2"]])
        while len(colors_list) <= idx_c:
            colors_list.append("#A855F7")
        chosen = colorchooser.askcolor(color=colors_list[idx_c], title=f"Choose Glow Color #{idx_c + 1}")
        if chosen and chosen[1]:
            colors_list[idx_c] = chosen[1].upper()
            self._sync_custom_palette(colors_list)

    def _remove_custom_color(self, idx_c: int):
        colors_list = list(self.cfg_mgr.config["ambient"].get("custom_colors") or [self.cfg_mgr.config["ambient"]["color_1"], self.cfg_mgr.config["ambient"]["color_2"]])
        if len(colors_list) <= 2:
            return
        if idx_c < 0 or idx_c >= len(colors_list):
            colors_list.pop()
        else:
            colors_list.pop(idx_c)
        self._sync_custom_palette(colors_list)

    def _pick_ambient_color(self, slot):
        self._pick_custom_color_idx(max(0, int(slot) - 1))

    def _on_display_change(self, val):
        self.cfg_mgr.config["ambient"]["target_displays"] = val
        self.cfg_mgr.save_config()
        self.engine.ambient_engine.set_target_displays(val)
        self.engine.backdrop_engine.set_target_displays(val)

    def _on_audio_react_toggle(self):
        val = self.audio_react_var.get()
        self.cfg_mgr.config["ambient"]["audio_reactive"] = val
        self.cfg_mgr.save_config()
        self.engine.ambient_engine.set_audio_reactive(val)
        self.engine.backdrop_engine.set_audio_reactive(val)

    def _on_chorus_boost_toggle(self):
        val = not self.chorus_boost_var.get()
        self.chorus_boost_var.set(val)
        self.cfg_mgr.config["ambient"]["chorus_boost"] = val
        self.cfg_mgr.save_config()
        self.engine.ambient_engine.set_chorus_boost(val)
        self.engine.backdrop_engine.set_chorus_boost(val)
        self.engine.lyrics_engine.set_chorus_boost(val)

    def _on_duet_split_toggle(self):
        val = not self.duet_split_var.get()
        self.duet_split_var.set(val)
        self.cfg_mgr.config["lyrics"]["duet_split"] = val
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_duet_split(val)

    def _on_mini_player_toggle(self):
        val = not self.mini_player_var.get()
        self.mini_player_var.set(val)
        self.cfg_mgr.config.setdefault("system", {})["mini_player"] = val
        self.cfg_mgr.save_config()
        if getattr(self, "_mini_pill", None):
            if val:
                self._mini_pill.show_pill()
            else:
                self._mini_pill.hide_pill()

    def _on_fs_toggle(self):
        val = self.fs_var.get()
        self.cfg_mgr.config["ambient"]["show_over_fullscreen"] = val
        self.cfg_mgr.save_config()
        self.engine.ambient_engine.set_show_over_fullscreen(val)
        self.engine.backdrop_engine.set_show_over_fullscreen(val)

    def _on_startup_toggle(self):
        val = not self.startup_var.get()
        self.startup_var.set(val)
        exe_p = sys.executable if getattr(sys, "frozen", False) else os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(__file__)), "main.py"))
        self.cfg_mgr.set_startup_registry(val, exe_p)

    def _on_auto_sync_toggle(self):
        val = self.auto_sync_var.get()
        self.cfg_mgr.config["lyrics"]["auto_sync_colors"] = val
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_auto_sync_colors(val)

    def _on_font_change(self, val):
        self.cfg_mgr.config["lyrics"]["font"] = val
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_font(val)

    def _on_script_mode_change(self, val):
        self.cfg_mgr.config["lyrics"]["script_mode"] = val
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_script_mode(val)

    def _on_font_scale_change(self, val):
        sc = round(float(val), 2)
        self.cfg_mgr.config["lyrics"]["font_scale"] = sc
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_font_scale(sc)

    def _nudge_offset(self, delta, reset=False):
        new_val = 0 if reset else (self.cfg_mgr.config["lyrics"].get("sync_offset_ms", 0) + delta)
        new_val = max(-5000, min(5000, int(new_val)))
        self.cfg_mgr.config["lyrics"]["sync_offset_ms"] = new_val
        self.cfg_mgr.save_config()
        self.engine.lyrics_engine.set_offset_ms(new_val)

    def _on_player_pref_change(self, val):
        self.cfg_mgr.config["lyrics"]["player_preference"] = val
        self.cfg_mgr.save_config()
        self.media_mon.set_player_preference(val)

    def _on_close_window(self):
        if self.cfg_mgr.config["system"].get("minimize_to_tray", True):
            self.withdraw()
        else:
            self.quit_app()

    def quit_app(self):
        try:
            if getattr(self, "_mini_pill", None):
                self._mini_pill.hide_pill()
                self._mini_pill.destroy()
        except Exception:
            pass
        if self.on_quit_callback:
            self.on_quit_callback()
        else:
            self.destroy()

    def get_native_hwnd(self) -> int:
        if not IS_WIN:
            try:
                return int(self.winfo_id())
            except Exception:
                return 0
        try:
            self.update_idletasks()
            return int(user32.GetParent(self.winfo_id()) or self.winfo_id())
        except Exception:
            return 0

    def show_window(self):
        try:
            self.deiconify()
            if IS_WIN:
                self.state("normal")
            self.update_idletasks()
            self.lift()
            self.focus_force()
            if IS_MAC:
                try:
                    import AppKit
                    AppKit.NSRunningApplication.currentApplication().activateWithOptions_(2)
                except Exception:
                    pass
            self.attributes("-topmost", True)
            self.after(150, lambda: self.attributes("-topmost", False))
        except Exception:
            pass
