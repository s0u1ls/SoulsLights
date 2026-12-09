"""Small on-screen toast that confirms Click-Through / Lock mode changes.

The dashboard's own status line is only visible while the dashboard is open,
but Lock is usually toggled from the tray or a global hotkey. This draws a
borderless, topmost, non-activating pill near the bottom of the primary screen
that fades in, holds briefly and fades out. Must be called on the Tk thread.
"""
import sys
import time
import tkinter as tk

_KEY = "#010203"  # transparent key colour used for rounded corners on Windows
_BG = "#12151c"
_FG = "#eef1f6"
_SUB = "#9aa3b2"
_LOCKED = "#3ddc84"
_UNLOCKED = "#ffb547"

_FADE_IN_MS = 140
_HOLD_MS = 1500
_FADE_OUT_MS = 380
_STEP_MS = 16
_MAX_ALPHA = 0.94

_state = {"win": None, "job": None}


def _cancel(root):
    job = _state.get("job")
    if job is not None:
        try:
            root.after_cancel(job)
        except Exception:
            pass
    _state["job"] = None


def _make_noactivate(win):
    """Windows: keep the toast from stealing focus or catching clicks."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
        GWL_EXSTYLE = -20
        WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x00080000, 0x00000020
        WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000
        get = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        put = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        ex = get(hwnd, GWL_EXSTYLE)
        put(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
    except Exception:
        pass


def _rounded(cv, x0, y0, x1, y1, r, **kw):
    pts = [
        x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
        x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
    ]
    return cv.create_polygon(pts, smooth=True, **kw)


def _build(root, locked: bool):
    win = tk.Toplevel(root)
    win.withdraw()
    win.overrideredirect(True)
    try:
        win.attributes("-topmost", True)
    except Exception:
        pass

    bg = _BG
    if sys.platform == "win32":
        bg = _KEY
        try:
            win.attributes("-transparentcolor", _KEY)
        except Exception:
            bg = _BG
    elif sys.platform == "darwin":
        try:
            win.attributes("-transparent", True)
            bg = "systemTransparent"
        except Exception:
            bg = _BG
    win.configure(bg=bg)

    title = "Overlay locked" if locked else "Overlay unlocked"
    sub = "Click-through on · clicks pass to apps below" if locked else "Click-through off · drag the lyrics to move"
    accent = _LOCKED if locked else _UNLOCKED

    f_title = ("Segoe UI Semibold", 11) if sys.platform == "win32" else ("Helvetica", 13, "bold")
    f_sub = ("Segoe UI", 9) if sys.platform == "win32" else ("Helvetica", 11)

    cv = tk.Canvas(win, bg=bg, highlightthickness=0, bd=0)
    cv.pack(fill="both", expand=True)
    t_id = cv.create_text(0, 0, text=title, font=f_title, anchor="nw")
    s_id = cv.create_text(0, 0, text=sub, font=f_sub, anchor="nw")
    tb, sb = cv.bbox(t_id), cv.bbox(s_id)
    text_w = max(tb[2] - tb[0], sb[2] - sb[0])
    pad_x, dot = 18, 10
    w = pad_x + dot + 12 + text_w + pad_x
    h = 54

    cv.configure(width=w, height=h)
    _rounded(cv, 0, 0, w - 1, h - 1, 16, fill=_BG, outline="#2a303c")
    cv.create_oval(pad_x, h / 2 - dot / 2, pad_x + dot, h / 2 + dot / 2, fill=accent, outline="")
    tx = pad_x + dot + 12
    cv.coords(t_id, tx, 9)
    cv.itemconfig(t_id, fill=_FG)
    cv.coords(s_id, tx, 29)
    cv.itemconfig(s_id, fill=_SUB)
    cv.tag_raise(t_id)
    cv.tag_raise(s_id)

    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    x = int((sw - w) / 2)
    y = int(sh - h - 96)
    win.geometry(f"{w}x{h}+{x}+{y}")
    try:
        win.attributes("-alpha", 0.0)
    except Exception:
        pass
    win.deiconify()
    win.update_idletasks()
    _make_noactivate(win)
    return win


def _destroy():
    win = _state.get("win")
    _state["win"] = None
    if win is not None:
        try:
            win.destroy()
        except Exception:
            pass


def show_mode_toast(root, locked: bool):
    """Show (or replace) the Lock / Click-Through toast. Call on the Tk thread."""
    try:
        _cancel(root)
        _destroy()
        win = _build(root, bool(locked))
        _state["win"] = win
    except Exception:
        _destroy()
        return

    def _set_alpha(a):
        try:
            win.attributes("-alpha", max(0.0, min(_MAX_ALPHA, a)))
        except Exception:
            pass

    def _fade_in(t0):
        if _state.get("win") is not win:
            return
        p = min(1.0, (time.monotonic() - t0) * 1000.0 / _FADE_IN_MS)
        _set_alpha(_MAX_ALPHA * p)
        if p < 1.0:
            _state["job"] = root.after(_STEP_MS, _fade_in, t0)
        else:
            _state["job"] = root.after(_HOLD_MS, lambda: _fade_out(time.monotonic()))

    def _fade_out(t0):
        if _state.get("win") is not win:
            return
        p = min(1.0, (time.monotonic() - t0) * 1000.0 / _FADE_OUT_MS)
        _set_alpha(_MAX_ALPHA * (1.0 - p))
        if p < 1.0:
            _state["job"] = root.after(_STEP_MS, _fade_out, t0)
        else:
            _state["job"] = None
            _destroy()

    _fade_in(time.monotonic())
