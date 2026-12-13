import os
import sys
import hashlib
import shutil
import threading
import time
import math
import random
import colorsys
import traceback
import urllib.request
from PIL import Image, ImageDraw, ImageFilter, ImageEnhance, ImageChops

from core.platform_utils import IS_MAC, IS_WIN, get_app_data_dir, get_monitors, get_cursor_pos

try:
    import certifi
    import ssl
    _MV_SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    _MV_SSL_CTX = None


class _WinMusicVideoDecoder:
    """Zero-dependency native Windows Media Foundation H.264 -> RGB32 frame decoder."""

    def __init__(self, file_path: str, out_w: int = 640, out_h: int = 360):
        import uuid
        self.file_path = file_path
        self.out_w = out_w
        self.out_h = out_h
        self._reader = None
        self._vw = 0
        self._vh = 0
        self._read_fn = None
        self._lock = threading.Lock()

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_ulong),
                ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort),
                ("Data4", ctypes.c_ubyte * 8),
            ]
            def __init__(self, s):
                u = uuid.UUID(s)
                super().__init__(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))

        self._GUID = _GUID
        self._open()

    def _open(self):
        if not IS_WIN:
            return
        self.close()
        ole32 = ctypes.windll.ole32
        mfplat = ctypes.windll.mfplat
        mfrw = ctypes.windll.mfreadwrite
        ole32.CoInitializeEx(None, 0)
        mfplat.MFStartup(0x00020070, 0)
        GUID = self._GUID

        attrs = ctypes.c_void_p()
        mfplat.MFCreateAttributes(ctypes.byref(attrs), 3)
        if not attrs.value:
            return
        vt_attr = ctypes.cast(ctypes.cast(attrs, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        set_u32 = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.c_uint32)(vt_attr[21])
        set_u32(attrs, ctypes.byref(GUID("FB394F3D-CCF1-42EE-BBB3-F9B845D56D81")), 1)
        set_u32(attrs, ctypes.byref(GUID("0F81DA2C-B537-4672-A8B2-A681B17307A3")), 1)
        set_u32(attrs, ctypes.byref(GUID("A6A28B0B-1786-45C2-B030-9802AC4FB7B1")), 1)

        reader = ctypes.c_void_p()
        hr = mfrw.MFCreateSourceReaderFromURL(self.file_path, attrs, ctypes.byref(reader))
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt_attr[2])(attrs)
        if hr != 0 or not reader.value:
            return

        vt_rdr = ctypes.cast(ctypes.cast(reader, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        mt = ctypes.c_void_p()
        mfplat.MFCreateMediaType(ctypes.byref(mt))
        vt_mt = ctypes.cast(ctypes.cast(mt, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        set_guid = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(GUID))(vt_mt[24])
        set_guid(mt, ctypes.byref(GUID("48eba18e-f8c9-4687-bf11-0a74c9f96a8f")), ctypes.byref(GUID("73646976-0000-0010-8000-00AA00389B71")))
        set_guid(mt, ctypes.byref(GUID("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")), ctypes.byref(GUID("00000016-0000-0010-8000-00AA00389B71")))
        hr_mt = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p)(vt_rdr[7])(reader, 0xFFFFFFFC, None, mt)
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt_mt[2])(mt)
        if hr_mt != 0:
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt_rdr[2])(reader)
            return

        cur_mt = ctypes.c_void_p()
        ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p))(vt_rdr[6])(reader, 0xFFFFFFFC, ctypes.byref(cur_mt))
        if cur_mt.value:
            vt_cmt = ctypes.cast(ctypes.cast(cur_mt, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
            fsz = ctypes.c_uint64()
            ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_uint64))(vt_cmt[8])(
                cur_mt, ctypes.byref(GUID("1652c33d-d6b2-4012-b834-72030849a37d")), ctypes.byref(fsz)
            )
            self._vw = (fsz.value >> 32) & 0xFFFFFFFF
            self._vh = fsz.value & 0xFFFFFFFF
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt_cmt[2])(cur_mt)

        self._reader = reader
        self._read_fn = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_int64), ctypes.POINTER(ctypes.c_void_p)
        )(vt_rdr[9])

    def next_frame(self):
        with self._lock:
            if not self._reader or not self._read_fn or self._vw <= 0 or self._vh <= 0:
                return None
            for _ in range(3):
                st_i = ctypes.c_uint32()
                fl = ctypes.c_uint32()
                ts = ctypes.c_int64()
                smp = ctypes.c_void_p()
                hr = self._read_fn(self._reader, 0xFFFFFFFC, 0, ctypes.byref(st_i), ctypes.byref(fl), ctypes.byref(ts), ctypes.byref(smp))
                if (fl.value & 2) or hr != 0:
                    if smp.value:
                        vt_s = ctypes.cast(ctypes.cast(smp, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt_s[2])(smp)
                    self._open()
                    continue
                if not smp.value:
                    continue
                try:
                    vt_s = ctypes.cast(ctypes.cast(smp, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                    buf = ctypes.c_void_p()
                    hr_b = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(vt_s[41])(smp, ctypes.byref(buf))
                    if hr_b == 0 and buf.value:
                        try:
                            vt_b = ctypes.cast(ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                            ptr = ctypes.c_void_p()
                            mlen = ctypes.c_uint32()
                            clen = ctypes.c_uint32()
                            if ctypes.WINFUNCTYPE(
                                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)
                            )(vt_b[3])(buf, ctypes.byref(ptr), ctypes.byref(mlen), ctypes.byref(clen)) == 0:
                                need = self._vw * self._vh * 4
                                if ptr.value and clen.value >= need:
                                    raw = ctypes.string_at(ptr.value, need)
                                    im = Image.frombytes("RGB", (self._vw, self._vh), raw, "raw", "BGRX")
                                    target_ar = self.out_w / max(1, self.out_h)
                                    src_ar = self._vw / max(1, self._vh)
                                    if abs(src_ar - target_ar) > 0.02:
                                        if src_ar > target_ar:
                                            nw = max(1, int(round(self._vh * target_ar)))
                                            x0 = (self._vw - nw) // 2
                                            im = im.crop((x0, 0, x0 + nw, self._vh))
                                        else:
                                            nh = max(1, int(round(self._vw / target_ar)))
                                            y0 = (self._vh - nh) // 2
                                            im = im.crop((0, y0, self._vw, y0 + nh))
                                    im = im.resize((self.out_w, self.out_h), Image.Resampling.BILINEAR)
                                    ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vt_b[4])(buf)
                                    return im
                                ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vt_b[4])(buf)
                        finally:
                            vt_b = ctypes.cast(ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt_b[2])(buf)
                finally:
                    vt_s = ctypes.cast(ctypes.cast(smp, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt_s[2])(smp)
            return None

    def close(self):
        if self._reader:
            try:
                vt_rdr = ctypes.cast(ctypes.cast(self._reader, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt_rdr[2])(self._reader)
            except Exception:
                pass
            self._reader = None
            self._read_fn = None


class _MacMusicVideoDecoder:
    """Zero-subprocess macOS AVFoundation hardware-accelerated frame reader for local .m4v clips."""

    def __init__(self, file_path: str, out_w: int = 640, out_h: int = 360):
        self.file_path = file_path
        self.out_w = out_w
        self.out_h = out_h
        self._lock = threading.Lock()
        self._gen = None
        self._CoreMedia = None
        self._Quartz = None
        self._duration = 0.0
        self._cur_t = 0.0
        self._open()

    def _open(self):
        if not IS_MAC:
            return
        try:
            import Foundation
            import AVFoundation
            import CoreMedia
            import Quartz
            url = Foundation.NSURL.fileURLWithPath_(self.file_path)
            asset = AVFoundation.AVURLAsset.URLAssetWithURL_options_(url, None)
            dur_s = float(CoreMedia.CMTimeGetSeconds(asset.duration()))
            if not (0.1 < dur_s < 36000.0):
                return
            gen = AVFoundation.AVAssetImageGenerator.assetImageGeneratorWithAsset_(asset)
            gen.setAppliesPreferredTrackTransform_(True)
            gen.setMaximumSize_(Quartz.CGSizeMake(float(self.out_w), float(self.out_h)))
            gen.setRequestedTimeToleranceBefore_(CoreMedia.CMTimeMake(1, 24))
            gen.setRequestedTimeToleranceAfter_(CoreMedia.CMTimeMake(1, 24))
            self._gen = gen
            self._CoreMedia = CoreMedia
            self._Quartz = Quartz
            self._duration = dur_s
            self._cur_t = 0.0
        except Exception:
            self._gen = None

    def next_frame(self):
        with self._lock:
            if not self._gen or self._duration <= 0.1:
                return None
            try:
                cm_t = self._CoreMedia.CMTimeMake(int(round(self._cur_t * 240.0)), 240)
                self._cur_t += 1.0 / 24.0
                if self._cur_t >= self._duration:
                    self._cur_t = 0.0
                cg_img, _actual, _err = self._gen.copyCGImageAtTime_actualTime_error_(cm_t, None, None)
                if cg_img is None:
                    return None
                q = self._Quartz
                iw = max(1, int(q.CGImageGetWidth(cg_img)))
                ih = max(1, int(q.CGImageGetHeight(cg_img)))
                target_ar = self.out_w / max(1, self.out_h)
                src_ar = iw / ih
                if abs(src_ar - target_ar) > 0.02:
                    if src_ar > target_ar:
                        cw = int(round(ih * target_ar))
                        crop_r = q.CGRectMake(float((iw - cw) // 2), 0.0, float(cw), float(ih))
                    else:
                        ch = int(round(iw / target_ar))
                        crop_r = q.CGRectMake(0.0, float((ih - ch) // 2), float(iw), float(ch))
                    cg_img = q.CGImageCreateWithImageInRect(cg_img, crop_r) or cg_img
                cs = q.CGColorSpaceCreateDeviceRGB()
                buf = bytearray(self.out_w * self.out_h * 4)
                binfo = q.kCGBitmapByteOrder32Big | q.kCGImageAlphaNoneSkipLast
                ctx = q.CGBitmapContextCreate(buf, self.out_w, self.out_h, 8, self.out_w * 4, cs, binfo)
                if ctx is None:
                    return None
                q.CGContextDrawImage(ctx, q.CGRectMake(0.0, 0.0, float(self.out_w), float(self.out_h)), cg_img)
                return Image.frombytes("RGB", (self.out_w, self.out_h), bytes(buf), "raw", "RGBX")
            except Exception:
                return None

    def close(self):
        with self._lock:
            self._gen = None

if IS_WIN:
    import ctypes
    from ctypes import wintypes
    from core.win32_utils import (
        user32, kernel32, gdi32, is_foreground_fullscreen,
        ScaledBlitSurface, SystemAudioMeter, WNDCLASSEXW, WNDPROC, PAINTSTRUCT,
        enable_high_res_timer, disable_high_res_timer,
        WS_POPUP, WS_VISIBLE, WS_EX_LAYERED, WS_EX_TRANSPARENT,
        WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE,
        HWND_TOP, HWND_BOTTOM, LWA_ALPHA, SW_HIDE, SW_SHOWNOACTIVATE,
        SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE, WM_CLOSE, WM_PAINT, WM_ERASEBKGND
    )
else:
    from core.mac_utils import (
        MacScaledBlitSurface as ScaledBlitSurface,
        MacOverlayWindow,
        SystemAudioMeter,
        enable_high_res_timer,
        disable_high_res_timer,
    )

_CLASS_NAME = "SoulsLightsAlbumBackdrop"
_class_registered = False
_OV_BY_HWND = {}
_BACKDROP_WNDPROC_REF = None


def _backdrop_wnd_proc(hwnd, msg, wp, lp):
    if msg == WM_ERASEBKGND:
        return 1
    if msg == WM_PAINT:
        ps = PAINTSTRUCT()
        hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
        try:
            ov = _OV_BY_HWND.get(int(hwnd))
            if ov and hdc:
                surf = ov.get("surf")
                mon = ov.get("mon")
                if surf is not None and mon and surf.hdc_mem:
                    gdi32.SetStretchBltMode(hdc, 4)
                    gdi32.StretchBlt(
                        hdc, 0, 0, int(mon["w"]), int(mon["h"]),
                        surf.hdc_mem, 0, 0, surf.width, surf.height, 0x00CC0020
                    )
        finally:
            user32.EndPaint(hwnd, ctypes.byref(ps))
        return 0
    return user32.DefWindowProcW(hwnd, msg, wp, lp)


def _register_class():
    if not IS_WIN:
        return
    global _class_registered, _BACKDROP_WNDPROC_REF
    if not _class_registered:
        _BACKDROP_WNDPROC_REF = WNDPROC(_backdrop_wnd_proc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = ctypes.cast(_BACKDROP_WNDPROC_REF, ctypes.c_void_p).value
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = _CLASS_NAME
        user32.RegisterClassExW(ctypes.byref(wc))
        _class_registered = True


def _hex_to_rgb(hx, fallback=(99, 102, 241)):
    s = (hx or "").lstrip("#")
    if len(s) == 6:
        try:
            return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            pass
    return fallback


def _tune_blob_rgb(rgb, lum_mul: float, sat_boost: float = 1.18):
    r, g, b = rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    s = min(1.0, max(0.45, s * sat_boost)) if s > 0.04 else 0.55
    v = max(0.18, min(1.0, max(0.55, v) * lum_mul))
    nr, ng, nb = colorsys.hsv_to_rgb(h, s, v)
    return (int(nr * 255), int(ng * 255), int(nb * 255))


def _make_radial_blob(w: int, h: int, rgb: tuple, power: float = 1.85) -> Image.Image:
    """Pre-bakes a velvety radial-falloff luminous blob sprite once per track."""
    try:
        import numpy as np
        cx = w * 0.5
        cy = h * 0.5
        dy = (np.arange(h, dtype=np.float32) + 0.5 - cy) / max(1.0, cy)
        dx = (np.arange(w, dtype=np.float32) + 0.5 - cx) / max(1.0, cx)
        d2 = dy[:, None] * dy[:, None] + dx[None, :] * dx[None, :]
        inside = d2 < 1.0
        k = np.zeros((h, w), dtype=np.float32)
        k[inside] = np.minimum(1.0, ((1.0 - np.sqrt(d2[inside])) ** power) * 1.18)
        col = np.array(rgb, dtype=np.float32)
        out = np.clip(k[:, :, None] * col[None, None, :], 0, 255).astype(np.uint8)
        return Image.frombytes("RGB", (w, h), out.tobytes())
    except Exception:
        buf = bytearray(w * h * 3)
        cx = w * 0.5
        cy = h * 0.5
        inv_rx = 1.0 / max(1.0, cx)
        inv_ry = 1.0 / max(1.0, cy)
        rr, gg, bb = rgb
        pos = 0
        for y in range(h):
            dy = (y + 0.5 - cy) * inv_ry
            dy2 = dy * dy
            for x in range(w):
                dx = (x + 0.5 - cx) * inv_rx
                d2 = dx * dx + dy2
                if d2 < 1.0:
                    k = min(1.0, ((1.0 - math.sqrt(d2)) ** power) * 1.18)
                    buf[pos] = int(rr * k)
                    buf[pos + 1] = int(gg * k)
                    buf[pos + 2] = int(bb * k)
                pos += 3
        return Image.frombytes("RGB", (w, h), bytes(buf))


class AlbumBackdropEngine:
    """Renders 2-blob, full-cover album, or Music Video backdrops beneath the overlays."""

    SRC_W = 960
    SRC_H = 540

    def __init__(self, config_manager=None):
        self.cfg_mgr = config_manager
        self.running = False
        self.thread = None
        self._lock = threading.Lock()
        self._hwnds = []

        self.mode = "Desktop Layer"       # Desktop Layer, Cinema Stage, Off
        self.backdrop_style = "2-Blob Aura"  # 2-Blob Aura, Lyrics Cutout, Music Video
        self.darkness = 0.34              # 0.15 .. 1.0 (brightness multiplier)
        self.blur_radius = 7.5            # 0.0 (sharp) .. 12.0 (soft)
        self.target_displays = "All Displays"
        self.show_over_fullscreen = True
        self.film_grain_enabled = True
        self.frost_vignette_enabled = True
        self.parallax_enabled = False
        self.parallax_depth = 0.35
        self._parallax_x = 0.0
        self._parallax_y = 0.0
        self.audio_reactive = True
        self.chorus_boost = True
        self.energy_boost = 0.0

        self._thumb_img = None
        self._colors = ["#6366F1", "#EC4899", "#8B5CF6"]
        self._is_playing = False
        self._has_media = False
        self._dirty_art = True
        self._dirty_monitors = False
        self._dirty_mode = True

        # Music Video stream & native decoder state
        self._mv_url = ""
        self._mv_local_path = ""
        self._mv_gen = 0
        self._mv_decoder = None
        self._mv_frame = None
        self._mv_last_dec_t = 0.0
        self._mv_frame_lock = threading.Lock()
        self._mv_dir = os.path.join(get_app_data_dir(), "mv_cache")

        # Smooth Track Crossfades & Transition Blur + Spinning Vinyl Turntable state
        self._prev_frame = None
        self._last_rendered_frame = None
        self._xfer_u = 1.0
        self._vinyl_disc = None
        self._vinyl_outer = None
        self._vinyl_label = None
        self._vinyl_spindle = None
        self._vinyl_sheen = self._build_vinyl_sheen()
        self._vinyl_angle = 0.0
        self._vinyl_omega = 0.0
        self._vinyl_spin_u = 0.0   # platter motor progress 0..1 (eased into omega)
        self._vinyl_beat_w = 0.0   # low-passed bloom so beats never jerk the platter
        self._tonearm_u = 0.0      # tonearm cue progress: 0 = at rest, 1 = on the groove

        # Pre-baked animated cover art, matching luminous blobs, light-leak, and grain
        self._base_bg = None
        self._blob_base = None
        self._cover_src = None
        self._blob_1 = None
        self._blob_2 = None
        self._reel_leak = None
        self._grain_frames = self._build_grain_frames()
        self._grain_tick = 0
        self._tmp_a = Image.new("RGB", (self.SRC_W, self.SRC_H), (0, 0, 0))
        self._tmp_b = Image.new("RGB", (self.SRC_W, self.SRC_H), (0, 0, 0))
        self._depth_motes = self._build_depth_motes(self._MOTE_COUNT)
        self._mote_sprites = {}
        self._mote_color_key = None
        self._mote_env = 0.0
        self._vig_mul = self._build_vignette_mul()
        self._mv_vig_mul = self._build_vignette_mul(edge_level=205)
        self._frost_mask, self._frost_milk, self._frost_tint = self._build_frost_masks()
        self._vig_small = self._vig_mul.resize(self._frost_tint.size, Image.Resampling.BILINEAR)
        self._mv_vig_small = self._mv_vig_mul.resize(self._frost_tint.size, Image.Resampling.BILINEAR)

        self.reload_from_config()

    def _build_vinyl_sheen(self):
        """Anisotropic studio-light specular for the LP: a soft 'bow-tie' streak that
        catches individual grooves, like a key light raking across a real record.
        The reflection stays fixed relative to the viewer while the disc spins under it."""
        sz = 468
        c = sz // 2
        light_axis = 232.0  # degrees (PIL: 0 = east, clockwise); opposite lobe at +180

        # Angular lobes: two narrow highlights on opposite sides of the spindle
        ang = Image.new("L", (sz, sz), 0)
        ad = ImageDraw.Draw(ang)
        for deg in range(0, 360, 2):
            diff = math.radians(deg + 1.0 - light_axis)
            lobe = abs(math.cos(diff)) ** 18                 # main streak
            lobe += 0.35 * abs(math.cos(diff)) ** 4          # soft shoulder
            lobe *= 1.0 if math.cos(diff) > 0 else 0.72      # far lobe a little dimmer
            ad.pieslice([0, 0, sz - 1, sz - 1], deg, deg + 2, fill=int(min(1.0, lobe) * 255))
        ang = ang.filter(ImageFilter.GaussianBlur(radius=3))

        # Groove mask: fine bright ridges so the light breaks up into thin arcs,
        # plus darker blank bands between tracks
        grv = Image.new("L", (sz, sz), 0)
        gd = ImageDraw.Draw(grv)
        gd.ellipse([c - 214, c - 214, c + 214, c + 214], fill=70)
        for rg in range(94, 214, 2):
            v = 255 if (rg // 2) % 3 else 150
            if rg in (128, 129, 160, 161, 188, 189):
                v = 40
            gd.ellipse([c - rg, c - rg, c + rg, c + rg], outline=v, width=1)
        gd.ellipse([c - 90, c - 90, c + 90, c + 90], fill=0)
        grv = grv.filter(ImageFilter.GaussianBlur(radius=0.6))

        # Radial envelope: strongest mid-disc, fading at the label and outer rim
        env = Image.new("L", (sz, sz), 0)
        ed = ImageDraw.Draw(env)
        for rg in range(216, 88, -2):
            u = (rg - 90) / 126.0
            v = math.sin(math.pi * max(0.0, min(1.0, u))) ** 0.7
            ed.ellipse([c - rg, c - rg, c + rg, c + rg], fill=int(v * 255))

        alpha = ImageChops.multiply(ImageChops.multiply(ang, grv), env)
        alpha = alpha.point(lambda p: int(p * 0.36))  # keep it subtle (~92 peak)
        # A broad, very soft bloom under the streak so it reads as light, not stripes
        glow = ImageChops.multiply(ang, env).filter(ImageFilter.GaussianBlur(radius=10)).point(lambda p: int(p * 0.09))
        alpha = ImageChops.add(alpha, glow)
        img = Image.new("RGBA", (sz, sz), (236, 242, 255, 0))
        img.putalpha(alpha)
        return img

    # Turntable choreography timings (seconds)
    _VINYL_SPIN_UP_S = 1.3     # motor torque ramp to full speed
    _VINYL_SPIN_DOWN_S = 2.6   # platter coasts down after the arm is lifted
    _TONEARM_CUE_S = 1.9       # full lift -> swing -> drop sequence
    _VINYL_BASE_OMEGA = 0.95   # rad/s at rest tempo

    @staticmethod
    def _ease(u: float) -> float:
        u = max(0.0, min(1.0, u))
        return u * u * (3.0 - 2.0 * u)

    def _step_vinyl(self, dt: float, playing: bool, bloom: float):
        """Advances the turntable: platter spin-up/coast-down and the tonearm cue.

        On play the platter spins up first and the arm only cues in once it is
        turning; on pause the arm lifts off first and only then does the platter
        coast to a stop, mirroring how a real deck is handled."""
        arm_down = self._tonearm_lowered()
        spin_on = playing or arm_down > 0.02
        if spin_on:
            self._vinyl_spin_u = min(1.0, self._vinyl_spin_u + dt / self._VINYL_SPIN_UP_S)
        else:
            self._vinyl_spin_u = max(0.0, self._vinyl_spin_u - dt / self._VINYL_SPIN_DOWN_S)
        self._vinyl_beat_w += (bloom - self._vinyl_beat_w) * min(1.0, dt * 1.4)
        self._vinyl_omega = self._VINYL_BASE_OMEGA * self._ease(self._vinyl_spin_u) * (1.0 + 0.3 * self._vinyl_beat_w)
        self._vinyl_angle = (self._vinyl_angle + dt * self._vinyl_omega) % (2.0 * math.pi)

        arm_target = 1.0 if (playing and self._vinyl_spin_u > 0.35) else 0.0
        step = dt / self._TONEARM_CUE_S
        if arm_target > self._tonearm_u:
            self._tonearm_u = min(1.0, self._tonearm_u + step)
        else:
            self._tonearm_u = max(0.0, self._tonearm_u - step)

    # Tonearm cue phases along _tonearm_u: lift [0, .18], swing [.18, .72], drop [.72, 1]
    def _tonearm_swing(self) -> float:
        return self._ease((self._tonearm_u - 0.18) / 0.54)

    def _tonearm_lowered(self) -> float:
        return self._ease((self._tonearm_u - 0.72) / 0.28)

    def _tonearm_height(self) -> float:
        return max(0.0, self._ease(self._tonearm_u / 0.18) - self._tonearm_lowered())

    def _vinyl_sheen_for(self, tilt_deg: float):
        """Returns the sheen rotated by a small, quantised light tilt (cached)."""
        key = int(round(max(-8.0, min(8.0, tilt_deg)) / 2.0)) * 2
        cache = self.__dict__.setdefault("_vinyl_sheen_cache", {})
        im = cache.get(key)
        if im is None:
            im = self._vinyl_sheen if key == 0 else self._vinyl_sheen.rotate(key, resample=Image.Resampling.BICUBIC)
            cache[key] = im
        return im

    def _download_mv_worker(self, url: str, gen: int):
        if not url:
            return
        try:
            os.makedirs(self._mv_dir, exist_ok=True)
            key = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
            out_p = os.path.join(self._mv_dir, f"{key}.m4v")
            if not os.path.exists(out_p) or os.path.getsize(out_p) < 65536:
                tmp_p = out_p + ".part"
                req = urllib.request.Request(url, headers={"User-Agent": "SoulsLights/2.3"})
                with urllib.request.urlopen(req, timeout=20.0, context=_MV_SSL_CTX) as r, open(tmp_p, "wb") as f:
                    # Media metadata can arrive just before the backdrop window starts.
                    # Keep the download tied to the track generation, not window state,
                    # so a fast startup cannot leave a zero-byte cached video behind.
                    while gen == self._mv_gen:
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
                if gen != self._mv_gen:
                    try:
                        os.remove(tmp_p)
                    except Exception:
                        pass
                    return
                shutil.move(tmp_p, out_p)
            # Prune cache to keep at most 2 recent videos
            try:
                files = sorted(
                    [os.path.join(self._mv_dir, fn) for fn in os.listdir(self._mv_dir) if fn.endswith(".m4v")],
                    key=lambda p: os.path.getmtime(p),
                    reverse=True,
                )
                for old_f in files[2:]:
                    try:
                        os.remove(old_f)
                    except Exception:
                        pass
            except Exception:
                pass
            if gen == self._mv_gen and os.path.exists(out_p):
                dec = None
                if IS_WIN:
                    dec = _WinMusicVideoDecoder(out_p, self.SRC_W, self.SRC_H)
                elif IS_MAC:
                    dec = _MacMusicVideoDecoder(out_p, self.SRC_W, self.SRC_H)
                if dec is not None:
                    # Skip black intro fade frames so paused / initial MV snapshots are never blank
                    first_fr = None
                    for _ in range(18):
                        cand = dec.next_frame()
                        if cand is None:
                            break
                        first_fr = cand
                        st_px = cand.resize((24, 14)).convert("L").getdata()
                        if (sum(st_px) / max(1, len(st_px))) > 20.0:
                            break
                    with self._mv_frame_lock:
                        if gen == self._mv_gen:
                            if self._mv_decoder:
                                self._mv_decoder.close()
                            self._mv_decoder = dec
                            self._mv_local_path = out_p
                            self._mv_frame = first_fr
                        else:
                            dec.close()
        except Exception:
            pass

    def _clear_mv_decoder(self):
        with self._mv_frame_lock:
            if self._mv_decoder:
                self._mv_decoder.close()
                self._mv_decoder = None
            self._mv_local_path = ""
            self._mv_frame = None

    def update_media_state(self, thumb_img, colors, is_playing: bool, has_media: bool, music_video_url: str = ""):
        mv_url = (music_video_url or "").strip()
        start_dl = None
        with self._lock:
            art_changed = (thumb_img is not self._thumb_img) or (list(colors or []) != self._colors)
            self._thumb_img = thumb_img
            if colors:
                self._colors = list(colors)
            self._is_playing = bool(is_playing)
            self._has_media = bool(has_media)
            if art_changed:
                if self._last_rendered_frame is not None:
                    self._prev_frame = self._last_rendered_frame
                    self._xfer_u = 0.0
                self._dirty_art = True
            if mv_url != self._mv_url:
                self._mv_url = mv_url
                self._mv_gen += 1
                gen = self._mv_gen
                start_dl = (mv_url, gen)
        if start_dl is not None:
            self._clear_mv_decoder()
            if start_dl[0]:
                threading.Thread(target=self._download_mv_worker, args=start_dl, daemon=True).start()

    def _build_vignette_mul(self, edge_level: int = 145):
        """Builds an RGB corner/edge darkening mask so outer ambient rim pops strongly."""
        vig = Image.new("L", (self.SRC_W, self.SRC_H), edge_level)
        ImageDraw.Draw(vig).rounded_rectangle([44, 32, self.SRC_W - 45, self.SRC_H - 33], radius=72, fill=255)
        vig = vig.filter(ImageFilter.GaussianBlur(radius=44))
        return Image.merge("RGB", (vig, vig, vig))

    GRAIN_FRAMES = 6        # cached grain plates, cycled to make the grain "live"
    GRAIN_HOLD = 2          # render frames each plate is held (~24-30 grain fps at 60 fps)
    GRAIN_SIGMA = 38.0      # effect_noise sigma (around 128)
    GRAIN_GAIN = 0.34       # plate deviation from neutral 128; keeps the grain subtle

    def _build_grain_frames(self):
        """Pre-bakes a few monochrome grain plates centred on neutral grey (128).

        They are blended with soft light: 128 leaves the pixel unchanged, so the grain
        neither lightens nor darkens the scene, and like real film it shows most in the
        midtones and least in deep blacks and highlights. Per frame the cost is one
        C-level ImageChops pass; no noise is generated after startup.
        """
        frames = []
        size = (self.SRC_W, self.SRC_H)
        g = self.GRAIN_GAIN
        lut = [max(0, min(255, int(round(128 + (v - 128) * g)))) for v in range(256)]
        try:
            for _ in range(self.GRAIN_FRAMES):
                n = Image.effect_noise(size, self.GRAIN_SIGMA).point(lut)
                frames.append(Image.merge("RGB", (n, n, n)))
        except Exception:
            frames = []
        return frames

    def _build_frost_masks(self):
        """Pre-bakes the frosted-glass edge masks.

        frost_mask: full-res L mask, 255 at the rim (blurred glass) fading to 0 in the clear center.
        frost_milk: 1/8-res mask, a faint fraction of the rim, lifting it toward a cool milky tint.
        frost_tint: 1/8-res tint plate. Tint and edge darkening are both done at 1/8 res,
        so the only full-res work per frame is one masked paste.
        """
        w, h = self.SRC_W, self.SRC_H
        mask = Image.new("L", (w, h), 255)
        ix, iy = int(w * 0.10), int(h * 0.13)
        ImageDraw.Draw(mask).rounded_rectangle([ix, iy, w - ix - 1, h - iy - 1], radius=96, fill=0)
        mask = mask.filter(ImageFilter.GaussianBlur(radius=58))
        small = (max(1, w // 8), max(1, h // 8))
        milk = mask.resize(small, Image.Resampling.BILINEAR).point(lambda v: int(v * 0.10))
        tint = Image.new("RGB", small, (226, 232, 244))
        return mask, milk, tint

    def _apply_frost(self, scene, small_vig):
        """Frosted glass rim: wide blur via 1/8 downscale, milky lift and edge darkening at low res,
        then the glass is laid over the rim of the sharp scene through the soft mask."""
        w, h = self.SRC_W, self.SRC_H
        glass = scene.reduce(8)
        if glass.size != self._frost_tint.size:
            glass = glass.resize(self._frost_tint.size, Image.Resampling.BILINEAR)
        glass = glass.filter(ImageFilter.GaussianBlur(radius=2))
        glass = Image.composite(self._frost_tint, glass, self._frost_milk)
        glass =ImageChops.multiply(glass, small_vig).resize((w, h), Image.Resampling.BILINEAR)
        # Paste in place; never modify the cached base layers that some styles return as-is.
        if scene is self._base_bg or scene is self._blob_base:
            scene = scene.copy()
        scene.paste(glass, (0, 0), self._frost_mask)
        return scene

    def _apply_post_fx(self, scene, mv: bool = False):
        """Optional cinematic finish shared by every backdrop style: frosted edge, then film grain."""
        if scene is None or scene.size != (self.SRC_W, self.SRC_H):
            return scene
        if scene.mode != "RGB":
            scene = scene.convert("RGB")
        if self.frost_vignette_enabled:
            scene = self._apply_frost(scene, self._mv_vig_small if mv else self._vig_small)
        if self.film_grain_enabled and self._grain_frames:
            self._grain_tick += 1
            plate = self._grain_frames[(self._grain_tick // self.GRAIN_HOLD) % len(self._grain_frames)]
            scene = ImageChops.soft_light(scene, plate)
        return scene

    def reload_from_config(self):
        if not self.cfg_mgr:
            return
        a = self.cfg_mgr.config.get("ambient", {})
        with self._lock:
            new_mode = str(a.get("album_backdrop", "Desktop Layer"))
            new_style = str(a.get("backdrop_style", "2-Blob Aura"))
            if new_style == "Video Reel":
                new_style = "Lyrics Cutout"
            new_dark = max(0.12, min(1.0, float(a.get("backdrop_darkness", 0.34))))
            new_blur = max(0.0, min(12.0, float(a.get("backdrop_blur", 7.5))))
            new_disp = str(a.get("target_displays", "All Displays"))
            if new_disp != self.target_displays:
                self._dirty_monitors = True
            if new_mode != self.mode:
                self._dirty_mode = True
            if abs(new_dark - self.darkness) > 0.01 or abs(new_blur - self.blur_radius) > 0.05:
                self._dirty_art = True
            self.mode = new_mode
            self.backdrop_style = new_style
            self.darkness = new_dark
            self.blur_radius = new_blur
            self.target_displays = new_disp
            self.show_over_fullscreen = bool(a.get("show_over_fullscreen", True))
            self.film_grain_enabled = bool(a.get("backdrop_film_grain", True))
            self.frost_vignette_enabled = bool(a.get("backdrop_frost_vignette", True))
            self.parallax_enabled = bool(a.get("parallax_enabled", False))
            self.parallax_depth = max(0.0, min(1.0, float(a.get("parallax_depth", 0.35))))
            self.audio_reactive = bool(a.get("audio_reactive", True))
            self.chorus_boost = bool(a.get("chorus_boost", True))

    def set_mode(self, mode_str: str):
        with self._lock:
            if self.mode != mode_str:
                self.mode = mode_str
                self._dirty_mode = True

    def set_backdrop_style(self, style_str: str):
        with self._lock:
            if self.backdrop_style != style_str:
                if self._last_rendered_frame is not None:
                    self._prev_frame = self._last_rendered_frame
                    self._xfer_u = 0.0
                self.backdrop_style = style_str

    def set_darkness(self, val: float):
        with self._lock:
            self.darkness = max(0.12, min(1.0, float(val)))
            self._dirty_art = True

    def set_blur(self, val: float):
        with self._lock:
            self.blur_radius = max(0.0, min(12.0, float(val)))
            self._dirty_art = True

    def set_film_grain(self, enabled: bool):
        with self._lock:
            self.film_grain_enabled = bool(enabled)

    def set_frost_vignette(self, enabled: bool):
        with self._lock:
            self.frost_vignette_enabled = bool(enabled)

    def set_parallax(self, enabled: bool, depth=None):
        with self._lock:
            self.parallax_enabled = bool(enabled)
            if depth is not None:
                self.parallax_depth = max(0.0, min(1.0, float(depth)))

    # ---- 3D depth motes: a floating-particle midground between backdrop and lyrics ----
    _MOTE_COUNT = 26

    @staticmethod
    def _build_depth_motes(count: int):
        """Deterministic field of soft light motes. z: 0 = far (behind), 1 = near (in front)."""
        rng = random.Random(1337)
        motes = []
        for i in range(count):
            z = rng.random()
            motes.append({
                "x": rng.random(),
                "y": rng.random(),
                "z": z,
                "r": 2.0 + z * 6.5,
                "rise": 0.004 + 0.010 * z,
                "sway_f": 0.18 + rng.random() * 0.25,
                "sway_a": 0.006 + rng.random() * 0.012,
                "ph": rng.random() * math.tau,
                "ci": i % 3,
            })
        return motes

    def _mote_sprite(self, radius: int, level: int, ci: int):
        key = (radius, level, ci)
        spr = self._mote_sprites.get(key)
        if spr is not None:
            return spr
        try:
            base = self._colors[ci % len(self._colors)].lstrip("#")
            cr, cg, cb = int(base[0:2], 16), int(base[2:4], 16), int(base[4:6], 16)
        except Exception:
            cr, cg, cb = 200, 200, 255
        # Lift palette towards white so motes read as light, not as colour blobs
        col = (int(cr + (255 - cr) * 0.6), int(cg + (255 - cg) * 0.6), int(cb + (255 - cb) * 0.6))
        size = radius * 2 + 1
        mask = Image.new("L", (size, size), 0)
        md = ImageDraw.Draw(mask)
        peak = int(255 * level / 8.0)
        for k in range(radius, 0, -1):
            u = k / float(radius)
            md.ellipse([radius - k, radius - k, radius + k, radius + k], fill=int(peak * (1.0 - u) ** 1.6))
        spr = (Image.new("RGB", (size, size), col), mask)
        if len(self._mote_sprites) > 600:
            self._mote_sprites.clear()
        self._mote_sprites[key] = spr
        return spr

    def _composite_depth_motes(self, frame_rgb, t_anim: float, bloom: float, px: float, py: float, depth: float, env: float):
        """Screens drifting motes over the backdrop. Far motes slide against the cursor with the
        backdrop, near motes slide with it like the lyrics, so the layers separate in depth."""
        if env <= 0.01 or frame_rgb is None or frame_rgb.size != (self.SRC_W, self.SRC_H):
            return frame_rgb
        ckey = tuple(self._colors[:3])
        if ckey != self._mote_color_key:
            self._mote_color_key = ckey
            self._mote_sprites.clear()
        # Paste straight onto the frame: a masked paste of a near-white sprite reads like a screen
        # blend at a fraction of the full-frame cost. Only copy when the frame is a cached base.
        shared = (frame_rgb is self._base_bg or frame_rgb is self._blob_base or frame_rgb is self._cover_src)
        layer = frame_rgb.copy() if shared else frame_rgb
        shift_k = self.SRC_W * 0.032 * depth
        for m in self._depth_motes:
            z = m["z"]
            yy = (m["y"] - t_anim * m["rise"]) % 1.0
            xx = m["x"] + math.sin(t_anim * m["sway_f"] + m["ph"]) * m["sway_a"]
            dz = z - 0.4
            cx = xx * self.SRC_W + px * dz * shift_k
            cy = yy * (self.SRC_H + 40) - 20 + py * dz * shift_k * 0.7
            twinkle = 0.72 + 0.28 * math.sin(t_anim * (0.6 + z) + m["ph"] * 2.0)
            a = (0.22 + 0.38 * z) * twinkle * (1.0 + bloom * (0.35 + 0.5 * z)) * env
            level = max(0, min(8, int(round(a * 8))))
            if level <= 0:
                continue
            rad = max(1, int(round(m["r"] * (1.0 + bloom * 0.25 * z))))
            col_img, mask = self._mote_sprite(rad, level, m["ci"])
            layer.paste(col_img, (int(cx) - rad, int(cy) - rad), mask)
        return layer

    def set_target_displays(self, target: str):
        with self._lock:
            if self.target_displays != target:
                self.target_displays = target
                self._dirty_monitors = True

    def set_show_over_fullscreen(self, enable: bool):
        with self._lock:
            self.show_over_fullscreen = bool(enable)

    def set_audio_reactive(self, enable: bool):
        with self._lock:
            self.audio_reactive = bool(enable)

    def set_chorus_boost(self, enable: bool):
        with self._lock:
            self.chorus_boost = bool(enable)

    def set_energy_boost(self, val: float):
        with self._lock:
            self.energy_boost = max(0.0, min(1.0, float(val)))

    def start(self):
        if self.running:
            return
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.5)
        self.running = True
        with self._lock:
            pending_mv = (self._mv_url, self._mv_gen)
        if pending_mv[0]:
            with self._mv_frame_lock:
                needs_decoder = self._mv_decoder is None
            if needs_decoder:
                threading.Thread(target=self._download_mv_worker, args=pending_mv, daemon=True).start()
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        with self._lock:
            self._mv_gen += 1
        if IS_WIN:
            for hwnd in list(self._hwnds):
                try:
                    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                except Exception:
                    pass
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.5)

    def _select_monitors(self):
        all_mons = get_monitors()
        target = self.target_displays
        if target == "All Displays":
            return all_mons
        if target == "Primary Display":
            prim = [m for m in all_mons if m["primary"]]
            return prim or all_mons[:1]
        matched = [m for m in all_mons if m["device"] == target]
        return matched or all_mons[:1]

    def _rebuild_blurred_art_canvases(self, thumb_img, colors, darkness: float, blur_radius: float = 7.5):
        """Precomputes an oversized album cover, matching blobs, and edge light-leak once per song."""
        c1 = _hex_to_rgb(colors[0] if colors else "#6366F1", (99, 102, 241))
        c2 = _hex_to_rgb(colors[1] if len(colors) > 1 else "#EC4899", (236, 72, 153))

        # Oversized (1200x675) aspect-filled album cover so we can smoothly pan & zoom in real time
        cov_w, cov_h = 1200, 675
        if thumb_img is not None:
            try:
                src_rgb = thumb_img.convert("RGB")
                sw, sh = src_rgb.size
                target_ar = cov_w / cov_h
                src_ar = sw / max(1, sh)
                if src_ar > target_ar:
                    nw = int(sh * target_ar)
                    x0 = (sw - nw) // 2
                    src_rgb = src_rgb.crop((x0, 0, x0 + nw, sh))
                elif src_ar < target_ar:
                    nh = int(sw / target_ar)
                    y0 = (sh - nh) // 2
                    src_rgb = src_rgb.crop((0, y0, sw, y0 + nh))
                cover = src_rgb.resize((cov_w, cov_h), Image.Resampling.LANCZOS)
                if blur_radius > 0.08:
                    cover = cover.filter(ImageFilter.GaussianBlur(radius=blur_radius))
                cover_raw = cover
                cover = ImageEnhance.Brightness(cover_raw).enhance(max(0.18, min(1.0, darkness)))
                cover = ImageEnhance.Color(cover).enhance(1.16)
                self._cover_src = cover
                self._base_bg = cover.crop((80, 45, 80 + self.SRC_W, 45 + self.SRC_H))
                # Deep velvet-dimmed bokeh canvas for 2-Blob Aura so the 2 plasma blobs stand out vividly
                blob_canvas = src_rgb.resize((self.SRC_W, self.SRC_H), Image.Resampling.BILINEAR).filter(
                    ImageFilter.GaussianBlur(radius=max(14.0, blur_radius * 2.0))
                )
                blob_canvas = ImageEnhance.Brightness(blob_canvas).enhance(max(0.08, min(0.28, darkness * 0.42)))
                self._blob_base = ImageEnhance.Color(blob_canvas).enhance(1.25)
                # Sample rich album colors from diagonally opposite regions
                c1 = cover_raw.getpixel((int(cov_w * 0.28), int(cov_h * 0.30)))
                c2 = cover_raw.getpixel((int(cov_w * 0.72), int(cov_h * 0.70)))
            except Exception:
                self._cover_src = None
                self._base_bg = None
                self._blob_base = None
        else:
            self._cover_src = None
            self._base_bg = None
            self._blob_base = None

        if self._base_bg is None:
            self._base_bg = Image.new("RGB", (self.SRC_W, self.SRC_H), _tune_blob_rgb(c1, darkness * 0.25, 0.90))
        if self._blob_base is None:
            self._blob_base = Image.new("RGB", (self.SRC_W, self.SRC_H), _tune_blob_rgb(c1, darkness * 0.14, 0.95))

        # Guarantee crisp two-tone chromatic separation between Blob 1 & Blob 2
        if sum(abs(c1[i] - c2[i]) for i in range(3)) < 80:
            import colorsys
            h1, s1, v1 = colorsys.rgb_to_hsv(c1[0] / 255.0, c1[1] / 255.0, c1[2] / 255.0)
            r2, g2, b2 = colorsys.hsv_to_rgb((h1 + 0.36) % 1.0, max(0.75, s1), max(0.72, v1))
            c2 = (int(r2 * 255), int(g2 * 255), int(b2 * 255))

        # Large luminous saturated nebula blobs that visibly dominate the 2-Blob Aura backdrop
        blob_lum = max(0.52, min(1.0, 0.38 + darkness * 1.15))
        rgb1 = _tune_blob_rgb(c1, blob_lum, 1.52)
        rgb2 = _tune_blob_rgb(c2, blob_lum * 0.96, 1.54)
        # Store target size alongside half-res smooth radial sprite (4x faster resize, identical gradient)
        self._blob_1_sz = (388, 336)
        self._blob_2_sz = (372, 372)
        self._blob_1 = _make_radial_blob(194, 168, rgb1, power=1.58)
        self._blob_2 = _make_radial_blob(186, 186, rgb2, power=1.62)
        # Subtle edge light-leak sprite for full-cover album scenes
        leak_rgb = _tune_blob_rgb(c1, max(0.14, min(0.42, darkness * 0.48)), 1.25)
        self._reel_leak_sz = (420, 280)
        self._reel_leak = _make_radial_blob(210, 140, leak_rgb, power=2.3).resize((420, 280), Image.Resampling.BILINEAR)

        # Realistic Spinning Vinyl LP disc: static radially-symmetric outer LP body + grooves + shadow,
        # separated from the rotating circular center label so only the 162x162 label rotates per frame.
        v_sz = 468
        outer = Image.new("RGBA", (v_sz, v_sz), (0, 0, 0, 0))
        vd = ImageDraw.Draw(outer)
        vc = v_sz // 2
        outer_r = 222
        vd.ellipse([vc - outer_r - 6, vc - outer_r - 3, vc + outer_r + 6, vc + outer_r + 9], fill=(0, 0, 0, 125))
        vd.ellipse([vc - outer_r, vc - outer_r, vc + outer_r, vc + outer_r], fill=(14, 15, 20, 255), outline=(65, 70, 86, 220), width=3)
        for rg in range(92, outer_r - 8, 5):
            g_col = (28, 30, 38, 210) if (rg % 10 == 0) else (20, 21, 28, 175)
            vd.ellipse([vc - rg, vc - rg, vc + rg, vc + rg], outline=g_col, width=1)
        vd.ellipse([vc - 87, vc - 87, vc + 87, vc + 87], fill=(22, 24, 30, 255), outline=(*rgb1, 210), width=3)
        lbl_sz = 162
        if thumb_img is not None:
            try:
                sq_src = thumb_img.convert("RGB")
                sw_v, sh_v = sq_src.size
                mn_v = min(sw_v, sh_v)
                sq_src = sq_src.crop(((sw_v - mn_v) // 2, (sh_v - mn_v) // 2, (sw_v + mn_v) // 2, (sh_v + mn_v) // 2))
                lbl = sq_src.resize((lbl_sz, lbl_sz), Image.Resampling.LANCZOS).convert("RGBA")
            except Exception:
                lbl = Image.new("RGBA", (lbl_sz, lbl_sz), (*rgb1, 255))
        else:
            lbl = Image.new("RGBA", (lbl_sz, lbl_sz), (*rgb1, 255))
        lbl_mask = Image.new("L", (lbl_sz, lbl_sz), 0)
        ImageDraw.Draw(lbl_mask).ellipse([0, 0, lbl_sz - 1, lbl_sz - 1], fill=255)
        lbl.putalpha(lbl_mask)
        spindle = Image.new("RGBA", (36, 36), (0, 0, 0, 0))
        sd = ImageDraw.Draw(spindle)
        sd.ellipse([2, 2, 34, 34], fill=(225, 232, 244, 240), outline=(24, 26, 34, 255), width=3)
        sd.ellipse([11, 11, 25, 25], fill=(8, 9, 14, 255))
        self._vinyl_outer = outer
        self._vinyl_label = lbl
        self._vinyl_spindle = spindle
        self._vinyl_disc = outer

    def _create_windows(self, monitors, mode_str):
        overlays = []
        hwnds = []
        if IS_WIN:
            ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            z_anchor = HWND_TOP if mode_str == "Cinema Stage" else HWND_BOTTOM
            for mon in monitors:
                hwnd = user32.CreateWindowExW(
                    ex_style, _CLASS_NAME, f"SoulsLightsBackdrop_{mon['device']}",
                    WS_POPUP,
                    mon["x"], mon["y"], mon["w"], mon["h"],
                    None, None, kernel32.GetModuleHandleW(None), None
                )
                if hwnd:
                    user32.SetLayeredWindowAttributes(hwnd, 0, 0, LWA_ALPHA)
                    user32.SetWindowPos(hwnd, z_anchor, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                    surf = ScaledBlitSurface(self.SRC_W, self.SRC_H)
                    ov = {
                        "mon": mon,
                        "hwnd": hwnd,
                        "win": None,
                        "surf": surf,
                        "visible": False,
                    }
                    _OV_BY_HWND[int(hwnd)] = ov
                    overlays.append(ov)
                    hwnds.append(hwnd)
        else:
            role = "cinema" if mode_str == "Cinema Stage" else "desktop"
            for mon in monitors:
                win_obj = MacOverlayWindow(mon["x"], mon["y"], mon["w"], mon["h"], role=role, click_through=True)
                surf = ScaledBlitSurface(self.SRC_W, self.SRC_H)
                overlays.append({
                    "mon": mon,
                    "hwnd": None,
                    "win": win_obj,
                    "surf": surf,
                    "visible": False,
                })
        self._hwnds = hwnds
        return overlays

    def _destroy_windows(self, overlays):
        for ov in overlays:
            try:
                if ov.get("hwnd"):
                    _OV_BY_HWND.pop(int(ov["hwnd"]), None)
            except Exception:
                pass
            try:
                ov["surf"].dispose()
            except Exception:
                pass
            try:
                if IS_WIN and ov.get("hwnd"):
                    user32.DestroyWindow(ov["hwnd"])
                elif ov.get("win"):
                    ov["win"].dispose()
            except Exception:
                pass
        self._hwnds = []

    def _process_mv_frame(self, mv_raw, bloom: float, darkness: float, blur_r: float):
        fr = mv_raw
        if blur_r > 3.5:
            fr = fr.filter(ImageFilter.GaussianBlur(radius=min(3.5, (blur_r - 3.5) * 0.42)))
        lum = max(0.62, min(1.0, 0.48 + darkness * 0.60 + bloom * 0.10))
        fr = ImageEnhance.Brightness(fr).enhance(lum)
        fr = ImageEnhance.Color(fr).enhance(1.16)
        return self._apply_post_fx(fr, mv=True)

    def _screen_patch(self, scene, patch, cx: int, cy: int):
        """Screen-blends a sprite only inside its overlapping rectangle (avoids full-frame fills)."""
        pw, ph = patch.size
        bx, by = cx - pw // 2, cy - ph // 2
        x0 = max(0, bx); y0 = max(0, by)
        x1 = min(self.SRC_W, bx + pw); y1 = min(self.SRC_H, by + ph)
        if x1 <= x0 or y1 <= y0:
            return
        sub = patch if (x0 == bx and y0 == by and x1 == bx + pw and y1 == by + ph) else patch.crop(
            (x0 - bx, y0 - by, x1 - bx, y1 - by)
        )
        scene.paste(ImageChops.screen(scene.crop((x0, y0, x1, y1)), sub), (x0, y0))

    def _render_anim_frame(self, t_anim: float, peak: float = 0.0, bloom: float = 0.0, style: str = "2-Blob Aura", darkness: float = 0.34, blur_r: float = 7.5, parallax_x: float = 0.0, parallax_y: float = 0.0, parallax_depth: float = 0.35):
        """Composites 2 fluid blobs, the Lyrics Cutout scene, or a live Music Video behind lyrics."""
        if style == "Music Video":
            mv_raw = None
            now_mv = time.perf_counter()
            with self._mv_frame_lock:
                if self._mv_decoder is not None:
                    if (self._is_playing and (now_mv - self._mv_last_dec_t) >= 0.032) or self._mv_frame is None:
                        fr = self._mv_decoder.next_frame()
                        if fr is not None:
                            self._mv_frame = fr
                            self._mv_last_dec_t = now_mv
                    mv_raw = self._mv_frame
            if mv_raw is not None:
                return self._process_mv_frame(mv_raw, bloom, darkness, blur_r)

        if self._base_bg is None:
            return None

        if style == "Spinning Vinyl":
            scene = self._base_bg.copy()
            if self._blob_1 is not None:
                scale_v = 1.05 + min(0.14, bloom * 0.14)
                bw0, bh0 = getattr(self, "_blob_1_sz", self._blob_1.size)
                b_spr = self._blob_1.resize((int(bw0 * scale_v), int(bh0 * scale_v)), Image.Resampling.BILINEAR)
                self._screen_patch(scene, b_spr, self.SRC_W // 2, self.SRC_H // 2)
            if self._vinyl_outer is not None:
                vw, vh = self._vinyl_outer.size
                vx0 = (self.SRC_W - vw) // 2 - int(parallax_x * parallax_depth * self.SRC_W * 0.012)
                vy0 = (self.SRC_H - vh) // 2 - int(parallax_y * parallax_depth * self.SRC_H * 0.012)
                rx0 = max(0, vx0 - 8)
                ry0 = max(0, vy0 - 8)
                rx1 = min(self.SRC_W, vx0 + vw + 24)
                ry1 = min(self.SRC_H, vy0 + vh + 24)
                if rx1 > rx0 and ry1 > ry0:
                    roi = scene.crop((rx0, ry0, rx1, ry1)).convert("RGBA")
                    ox = vx0 - rx0
                    oy = vy0 - ry0
                    roi.alpha_composite(self._vinyl_outer, (ox, oy))
                    if self._vinyl_label is not None:
                        deg = -math.degrees(self._vinyl_angle) % 360.0
                        rot_lbl = self._vinyl_label.rotate(deg, resample=Image.Resampling.BICUBIC)
                        lx = ox + (vw - rot_lbl.width) // 2
                        ly = oy + (vh - rot_lbl.height) // 2
                        roi.alpha_composite(rot_lbl, (lx, ly))
                    if self._vinyl_spindle is not None:
                        sx_p = ox + (vw - self._vinyl_spindle.width) // 2
                        sy_p = oy + (vh - self._vinyl_spindle.height) // 2
                        roi.alpha_composite(self._vinyl_spindle, (sx_p, sy_p))
                    if self._vinyl_sheen is not None:
                        roi.alpha_composite(self._vinyl_sheen_for(parallax_x * parallax_depth * 14.0), (ox, oy))
                    td = ImageDraw.Draw(roi)
                    piv_x = ox + vw - 20
                    piv_y = oy + 32
                    arm_h = self._tonearm_height()
                    arm_ang = math.radians(118.0 + 18.0 * self._tonearm_swing())
                    len_arm = 168.0 + 3.0 * arm_h
                    hx = piv_x + math.cos(arm_ang) * len_arm
                    hy = piv_y + math.sin(arm_ang) * len_arm
                    sh_dx = 3.0 + 9.0 * arm_h
                    sh_dy = 4.0 + 12.0 * arm_h
                    sh_a = int(110 - 55 * arm_h)
                    sx, sy = hx + sh_dx, hy + sh_dy
                    td.line([(piv_x + 2, piv_y + 3), (sx, sy)], fill=(0, 0, 0, sh_a), width=6)
                    td.rounded_rectangle([sx - 7, sy - 5, sx + 7, sy + 9], radius=3, fill=(0, 0, 0, sh_a))
                    td.ellipse([piv_x - 12, piv_y - 12, piv_x + 12, piv_y + 12], fill=(42, 46, 58, 240), outline=(215, 222, 238, 190), width=2)
                    td.line([(piv_x, piv_y), (hx, hy)], fill=(215, 222, 236, 230), width=4)
                    td.line([(piv_x, piv_y), (hx, hy)], fill=(255, 255, 255, int(200 + 40 * arm_h)), width=1)
                    hs = 6.0 + 1.2 * arm_h
                    td.rounded_rectangle([hx - hs, hy - 4 - arm_h, hx + hs, hy + 8 + arm_h], radius=2, fill=(32, 36, 46, 250), outline=(235, 240, 250, 220), width=1)
                    scene.paste(roi.convert("RGB"), (rx0, ry0))
            return self._apply_post_fx(scene)

        is_reel = (style in ("Lyrics Cutout", "Music Video"))
        need_cover_base = (is_reel or self._blob_base is None)

        # Animate the album cover with a slow pan and beat-reactive zoom (only when used).
        if need_cover_base and self._cover_src is not None:
            cw, ch = self._cover_src.size
            if is_reel:
                loop_u = 0.5 - 0.5 * math.cos(t_anim * 1.05)
                zoom_k = 0.93 - 0.11 * loop_u - min(0.05, bloom * 0.05)
                win_w = max(360, min(cw - 4, int(self.SRC_W * zoom_k)))
                win_h = max(204, min(ch - 4, int(self.SRC_H * zoom_k)))
                max_ox = max(1, cw - win_w)
                max_oy = max(1, ch - win_h)
                ox = int(max_ox * (0.5 + 0.48 * math.sin(t_anim * 0.52) + parallax_x * parallax_depth * 0.12))
                oy = int(max_oy * (0.5 + 0.46 * math.cos(t_anim * 0.39) + parallax_y * parallax_depth * 0.12))
                ox = max(0, min(max_ox, ox))
                oy = max(0, min(max_oy, oy))
                base = self._cover_src.crop((ox, oy, ox + win_w, oy + win_h)).resize(
                    (self.SRC_W, self.SRC_H), Image.Resampling.BILINEAR
                )
            else:
                zoom_k = 0.88 + 0.06 * math.sin(t_anim * 0.31) - min(0.06, bloom * 0.05)
                win_w = max(400, min(cw - 4, int(self.SRC_W * zoom_k)))
                win_h = max(224, min(ch - 4, int(self.SRC_H * zoom_k)))
                max_ox = max(1, cw - win_w)
                max_oy = max(1, ch - win_h)
                ox = int(max_ox * (0.5 + 0.45 * math.sin(t_anim * 0.22) + parallax_x * parallax_depth * 0.12))
                oy = int(max_oy * (0.5 + 0.45 * math.cos(t_anim * 0.17) + parallax_y * parallax_depth * 0.12))
                ox = max(0, min(max_ox, ox))
                oy = max(0, min(max_oy, oy))
                base = self._cover_src.crop((ox, oy, ox + win_w, oy + win_h)).resize(
                    (self.SRC_W, self.SRC_H), Image.Resampling.BILINEAR
                )
        else:
            base = self._base_bg

        if is_reel:
            scene = base.copy() if (base is self._base_bg) else base
            if self._reel_leak is not None:
                lx = int(self.SRC_W * (0.5 + 0.45 * math.sin(t_anim * 0.42)))
                ly = int(self.SRC_H * (0.18 + 0.64 * (0.5 + 0.5 * math.cos(t_anim * 0.31))))
                self._screen_patch(scene, self._reel_leak, lx, ly)
            return self._apply_post_fx(scene)

        if self._blob_1 is None or self._blob_2 is None:
            return self._apply_post_fx(base)

        blob_bg = self._blob_base if self._blob_base is not None else base
        scale1 = 0.96 + 0.12 * math.sin(t_anim * 0.55) + min(0.14, bloom * 0.14)
        scale2 = 0.96 + 0.12 * math.cos(t_anim * 0.47 + 1.1) + min(0.14, bloom * 0.14)

        b1w0, b1h0 = getattr(self, "_blob_1_sz", self._blob_1.size)
        b2w0, b2h0 = getattr(self, "_blob_2_sz", self._blob_2.size)
        b1_w = max(220, int(b1w0 * scale1))
        b1_h = max(200, int(b1h0 * scale1))
        b2_w = max(220, int(b2w0 * scale2))
        b2_h = max(200, int(b2h0 * scale2))

        b1 = self._blob_1.resize((b1_w, b1_h), Image.Resampling.BILINEAR)
        b2 = self._blob_2.resize((b2_w, b2_h), Image.Resampling.BILINEAR)

        par_dx = -parallax_x * parallax_depth * self.SRC_W * 0.016
        par_dy = -parallax_y * parallax_depth * self.SRC_H * 0.016
        cx1 = int(self.SRC_W * (0.24 + 0.14 * math.sin(t_anim * 0.42)) + par_dx)
        cy1 = int(self.SRC_H * (0.38 + 0.24 * math.cos(t_anim * 0.31)) + par_dy)
        cx2 = int(self.SRC_W * (0.76 - 0.14 * math.sin(t_anim * 0.42)) + par_dx)
        cy2 = int(self.SRC_H * (0.62 - 0.24 * math.cos(t_anim * 0.31)) + par_dy)

        scene = blob_bg.copy()
        self._screen_patch(scene, b1, cx1, cy1)
        self._screen_patch(scene, b2, cx2, cy2)
        return self._apply_post_fx(scene)

    def _run_loop(self):
        enable_high_res_timer()
        try:
            self._run_loop_impl()
        except Exception:
            try:
                log_p = os.path.join(get_app_data_dir(), "app.log")
                with open(log_p, "a", encoding="utf-8") as f:
                    f.write(f"[AlbumBackdropEngine ERROR]\n{traceback.format_exc()}\n")
            except Exception:
                pass
            self.running = False
        finally:
            disable_high_res_timer()

    def _run_loop_impl(self):
        _register_class()
        audio = SystemAudioMeter()
        audio.init_com()

        with self._lock:
            monitors = self._select_monitors()
            mode_str = self.mode
        overlays = self._create_windows(monitors, mode_str)
        if not overlays:
            audio.dispose()
            self.running = False
            return

        msg = wintypes.MSG() if IS_WIN else None
        last_t = time.perf_counter()
        anim_t = 0.0
        fade_alpha = 0.0
        last_z_sync = 0.0
        target_dt = 1.0 / 60.0
        next_frame = last_t + target_dt
        dark_bg = Image.new("RGB", (self.SRC_W, self.SRC_H), (0, 0, 0))
        was_covered = False

        try:
            while self.running:
                if IS_WIN:
                    for ov in overlays:
                        while user32.PeekMessageW(ctypes.byref(msg), ov["hwnd"], 0, 0, 1):
                            user32.TranslateMessage(ctypes.byref(msg))
                            user32.DispatchMessageW(ctypes.byref(msg))

                now = time.perf_counter()
                if getattr(self, "covered", False) and not self._dirty_monitors:
                    # Hide backdrop cleanly while opaque full-screen styles (Bloom, Karaoke) cover it
                    # so Alt+Tab / DWM invalidation never flashes a stale backdrop frame.
                    for ov in overlays:
                        if ov["visible"]:
                            ov["visible"] = False
                            if IS_WIN and ov.get("hwnd"):
                                user32.ShowWindow(ov["hwnd"], SW_HIDE)
                            elif ov.get("win"):
                                ov["win"].set_visible(False)
                    was_covered = True
                    last_t = now
                    time.sleep(0.08)
                    next_frame = time.perf_counter() + target_dt
                    continue
                if was_covered:
                    was_covered = False
                    mode_dirty = True

                dt = max(0.004, min(0.08, now - last_t))
                last_t = now

                with self._lock:
                    rebuild_mons = self._dirty_monitors
                    rebuild_art = self._dirty_art
                    mode_dirty = self._dirty_mode
                    self._dirty_monitors = False
                    self._dirty_art = False
                    self._dirty_mode = False

                    mode_str = self.mode
                    style_str = self.backdrop_style
                    darkness = self.darkness
                    blur_r = self.blur_radius
                    thumb = self._thumb_img
                    colors = list(self._colors)
                    has_media = self._has_media
                    is_playing = self._is_playing
                    audio_on = self.audio_reactive
                    e_boost = self.energy_boost if self.chorus_boost else 0.0
                    parallax_on = self.parallax_enabled
                    parallax_depth = self.parallax_depth
                    if rebuild_mons:
                        new_mons = self._select_monitors()

                if rebuild_mons:
                    self._destroy_windows(overlays)
                    overlays = self._create_windows(new_mons, mode_str)
                    mode_dirty = True

                if rebuild_art:
                    self._rebuild_blurred_art_canvases(thumb, colors, darkness, blur_r)

                want_visible = (mode_str != "Off")
                target_alpha = 255.0 if want_visible else 0.0
                fade_step = dt * (420.0 if target_alpha > fade_alpha else 480.0)
                if fade_alpha < target_alpha:
                    fade_alpha = min(target_alpha, fade_alpha + fade_step)
                else:
                    fade_alpha = max(target_alpha, fade_alpha - fade_step)

                if fade_alpha <= 2.0 and mode_str == "Off":
                    for ov in overlays:
                        if ov["visible"]:
                            ov["visible"] = False
                            if IS_WIN:
                                user32.ShowWindow(ov["hwnd"], SW_HIDE)
                            else:
                                ov["win"].set_visible(False)
                    time.sleep(0.06)
                    next_frame = time.perf_counter() + target_dt
                    continue

                if mode_dirty or (now - last_z_sync > 0.25):
                    last_z_sync = now
                    if IS_WIN:
                        z_anchor = HWND_TOP if mode_str == "Cinema Stage" else HWND_BOTTOM
                        for ov in overlays:
                            user32.SetWindowPos(ov["hwnd"], z_anchor, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                    elif mode_dirty:
                        role = "cinema" if mode_str == "Cinema Stage" else "desktop"
                        for ov in overlays:
                            ov["win"].set_role(role)

                peak, bloom = audio.sample() if (audio_on and is_playing) else (0.0, 0.0)
                if e_boost > 0.02 and is_playing:
                    bloom = min(1.0, bloom + e_boost * 0.36)
                anim_t += dt * ((1.0 + bloom * 0.9 + e_boost * 0.35) if is_playing else 0.25)

                if parallax_on and overlays:
                    cursor_x, cursor_y = get_cursor_pos()
                    pmon = overlays[0]["mon"]
                    half_w = max(1.0, pmon["w"] * 0.5)
                    half_h = max(1.0, pmon["h"] * 0.5)
                    target_px = max(-1.0, min(1.0, (cursor_x - (pmon["x"] + half_w)) / half_w))
                    target_py = max(-1.0, min(1.0, (cursor_y - (pmon["y"] + half_h)) / half_h))
                    target_px = max(-1.0, min(1.0, target_px * 0.82 + math.sin(anim_t * 0.42) * bloom * 0.18))
                    target_py = max(-1.0, min(1.0, target_py * 0.82 + math.cos(anim_t * 0.37) * bloom * 0.18))
                else:
                    target_px = target_py = 0.0
                self._parallax_x += (target_px - self._parallax_x) * min(1.0, dt * 3.2)
                self._parallax_y += (target_py - self._parallax_y) * min(1.0, dt * 3.2)

                self._step_vinyl(dt, is_playing and style_str == "Spinning Vinyl", bloom)

                if style_str == "Music Video":
                    mv_step_ok = (now - getattr(self, "_mv_last_step", 0.0)) >= 0.041
                    if mv_step_ok:
                        self._mv_last_step = now
                    with self._mv_frame_lock:
                        has_dec = self._mv_decoder is not None
                    if not mv_step_ok and has_dec and self._mv_frame is not None:
                        with self._mv_frame_lock:
                            mv_raw = self._mv_frame
                        frame_rgb = self._process_mv_frame(mv_raw, bloom, darkness, blur_r)
                    else:
                        frame_rgb = (self._render_anim_frame(anim_t, peak, bloom, style_str, darkness, blur_r, self._parallax_x, self._parallax_y, parallax_depth) or dark_bg) if has_media else dark_bg
                else:
                    frame_rgb = (self._render_anim_frame(anim_t, peak, bloom, style_str, darkness, blur_r, self._parallax_x, self._parallax_y, parallax_depth) or dark_bg) if has_media else dark_bg

                # Depth motes fade in/out with the parallax toggle so switching it never pops
                mote_target = 1.0 if (parallax_on and has_media and parallax_depth > 0.01) else 0.0
                self._mote_env += (mote_target - self._mote_env) * min(1.0, dt * 2.2)
                if self._mote_env > 0.01 and frame_rgb is not dark_bg:
                    frame_rgb = self._composite_depth_motes(
                        frame_rgb, anim_t, bloom, self._parallax_x, self._parallax_y,
                        max(0.15, parallax_depth), self._mote_env,
                    )

                if self._xfer_u < 1.0 and self._prev_frame is not None:
                    self._xfer_u = min(1.0, self._xfer_u + dt * 1.35)
                    su = self._xfer_u * self._xfer_u * (3.0 - 2.0 * self._xfer_u)
                    trans_blur = math.sin(self._xfer_u * math.pi) * 4.2
                    prev_im = self._prev_frame
                    cur_im = frame_rgb
                    if trans_blur > 0.65:
                        r_b = min(3.8, trans_blur)
                        prev_im = prev_im.filter(ImageFilter.GaussianBlur(radius=r_b))
                        cur_im = cur_im.filter(ImageFilter.GaussianBlur(radius=r_b * 0.65))
                    frame_rgb = Image.blend(prev_im, cur_im, su)
                    if self._xfer_u >= 0.999:
                        self._prev_frame = None
                self._last_rendered_frame = frame_rgb

                a_byte = max(0, min(255, int(round(fade_alpha))))
                for ov in overlays:
                    if IS_WIN:
                        if not ov["visible"]:
                            ov["visible"] = True
                            user32.ShowWindow(ov["hwnd"], SW_SHOWNOACTIVATE)
                            z_anchor = HWND_TOP if mode_str == "Cinema Stage" else HWND_BOTTOM
                            user32.SetWindowPos(ov["hwnd"], z_anchor, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                        ov["surf"].upload_rgb(frame_rgb)
                        user32.SetLayeredWindowAttributes(ov["hwnd"], 0, a_byte, LWA_ALPHA)
                        ov["surf"].present_stretched(ov["hwnd"], ov["mon"]["w"], ov["mon"]["h"])
                    else:
                        if not ov["visible"]:
                            ov["visible"] = True
                            ov["win"].set_visible(True)
                        ov["surf"].upload_rgb(frame_rgb)
                        ov["surf"].present_stretched(ov["win"], ov["mon"]["w"], ov["mon"]["h"], master_alpha=a_byte)

                now_end = time.perf_counter()
                rem_sleep = next_frame - now_end
                if rem_sleep > 0.001:
                    time.sleep(rem_sleep)
                    next_frame += target_dt
                else:
                    next_frame = now_end + target_dt
        finally:
            self._clear_mv_decoder()
            self._destroy_windows(overlays)
            audio.dispose()
