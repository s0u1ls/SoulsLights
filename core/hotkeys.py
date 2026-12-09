"""Cross-platform global hotkeys for Windows (RegisterHotKey) and macOS (Carbon/AppKit)."""
import sys
import threading


# Global shortcut table: (hotkey id, callback attribute, Windows VK, macOS Carbon keycode, AppKit char).
# Every combo is Ctrl+Shift+<key>.
HOTKEY_TABLE = (
    (101, "on_toggle_edge", 0x4C, 37, "l"),           # L  edge light
    (102, "on_toggle_lyrics", 0x56, 9, "v"),          # V  lyrics overlay on/off
    (103, "on_show_window", 0x55, 32, "u"),           # U  show dashboard
    (104, "on_toggle_backdrop", 0x42, 11, "b"),       # B  backdrop mode
    (105, "on_toggle_click_through", 0x4B, 40, "k"),  # K  click-through
    (106, "on_cycle_style", 0x59, 16, "y"),           # Y  next lyric style
    (107, "on_opacity_up", 0xDD, 30, "]"),            # ]  lyrics opacity +10%
    (108, "on_opacity_down", 0xDB, 33, "["),          # [  lyrics opacity -10%
    (109, "on_toggle_mini_opacity", 0x4F, 31, "o"),   # O  mini player opacity
    (110, "on_toggle_click_through", 0x50, 35, "p"),  # P  lock / click-through (older combo)
)

# Human-readable list (tray "Keyboard Shortcuts" submenu, docs).
SHORTCUT_HELP = (
    ("Ctrl+Shift+V", "Toggle lyrics overlay"),
    ("Ctrl+Shift+K / P", "Toggle click-through"),
    ("Ctrl+Shift+O", "Toggle mini player opacity"),
    ("Ctrl+Shift+Y", "Next lyric style"),
    ("Ctrl+Shift+]", "Lyrics opacity +10%"),
    ("Ctrl+Shift+[", "Lyrics opacity -10%"),
    ("Ctrl+Shift+L", "Toggle edge light"),
    ("Ctrl+Shift+B", "Cycle backdrop mode"),
    ("Ctrl+Shift+U", "Show dashboard"),
)


class GlobalHotkeys:
    def __new__(cls, *args, **kwargs):
        if sys.platform == "darwin":
            return _MacGlobalHotkeys(*args, **kwargs)
        if sys.platform == "win32":
            return _WinGlobalHotkeys(*args, **kwargs)
        return _NoopGlobalHotkeys(*args, **kwargs)


class _HotkeyCallbacks:
    def __init__(
        self,
        on_toggle_edge=None,
        on_toggle_lyrics=None,
        on_show_window=None,
        on_toggle_backdrop=None,
        on_toggle_click_through=None,
        on_cycle_style=None,
        on_opacity_up=None,
        on_opacity_down=None,
        on_toggle_mini_opacity=None,
        **legacy,
    ):
        self.on_toggle_edge = on_toggle_edge
        self.on_toggle_lyrics = on_toggle_lyrics
        self.on_show_window = on_show_window
        self.on_toggle_backdrop = on_toggle_backdrop
        # `on_toggle_lock` is the older name for the click-through toggle.
        self.on_toggle_click_through = on_toggle_click_through or legacy.get("on_toggle_lock")
        self.on_cycle_style = on_cycle_style
        self.on_opacity_up = on_opacity_up
        self.on_opacity_down = on_opacity_down
        self.on_toggle_mini_opacity = on_toggle_mini_opacity

    def _fire_id(self, hk_id: int):
        for hid, attr, _vk, _mk, _ch in HOTKEY_TABLE:
            if hid == hk_id:
                cb = getattr(self, attr, None)
                if cb:
                    try:
                        cb()
                    except Exception:
                        pass
                return


class _NoopGlobalHotkeys(_HotkeyCallbacks):
    def start(self):
        pass

    def stop(self):
        pass


class _WinGlobalHotkeys(_HotkeyCallbacks):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.running = False
        self.thread = None
        self.thread_id = None

    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._msg_loop, daemon=True)
        self.thread.start()

    def stop(self):
        import ctypes
        self.running = False
        if self.thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self.thread_id, 0x0012, 0, 0)
            except Exception:
                pass

    def _msg_loop(self):
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostThreadMessageW.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = wintypes.BOOL
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]

        MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x0002, 0x0004, 0x4000
        WM_HOTKEY = 0x0312

        self.thread_id = kernel32.GetCurrentThreadId()
        registered = []
        for hid, _attr, vk, _mk, _ch in HOTKEY_TABLE:
            # A combo already owned by another app fails here; the dashboard's
            # window bindings still cover it while the dashboard has focus.
            if user32.RegisterHotKey(None, hid, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, vk):
                registered.append(hid)

        msg = wintypes.MSG()
        while self.running:
            b_ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if b_ret <= 0:
                break
            if msg.message == WM_HOTKEY:
                self._fire_id(int(msg.wParam))

            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        for hid in registered:
            user32.UnregisterHotKey(None, hid)


class _MacGlobalHotkeys(_HotkeyCallbacks):
    """macOS Carbon HIToolbox + AppKit hotkey listener for the Ctrl+Shift combos in HOTKEY_TABLE."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._running = False
        self._hotkey_refs = []
        self._handler_ref = None
        self._handler_cb = None
        self._local_mon = None

    def start(self):
        if self._running:
            return
        self._running = True
        try:
            from core.mac_utils import run_on_main
            run_on_main(self._install_on_main, wait=False)
        except Exception:
            pass

    def _install_on_main(self):
        if not self._running:
            return
        carbon_ok = False
        try:
            import ctypes
            carbon = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Carbon.framework/Carbon")

            class EventHotKeyID(ctypes.Structure):
                _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]

            class EventTypeSpec(ctypes.Structure):
                _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]

            kEventClassKeyboard = 0x6B657962  # 'keyb'
            kEventHotKeyPressed = 6
            kEventParamDirectObject = 0x2D2D2D2D  # '----'
            typeEventHotKeyID = 0x686B6964  # 'hkid'

            carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
            carbon.InstallEventHandler.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                ctypes.POINTER(EventTypeSpec), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
            ]
            carbon.InstallEventHandler.restype = ctypes.c_int32
            carbon.GetEventParameter.argtypes = [
                ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p,
            ]
            carbon.GetEventParameter.restype = ctypes.c_int32
            carbon.RegisterEventHotKey.argtypes = [
                ctypes.c_uint32, ctypes.c_uint32, EventHotKeyID,
                ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p),
            ]
            carbon.RegisterEventHotKey.restype = ctypes.c_int32

            HANDLER_PROC = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

            def _on_carbon_event(next_handler, event_ref, user_data):
                hk = EventHotKeyID()
                st = carbon.GetEventParameter(
                    event_ref, kEventParamDirectObject, typeEventHotKeyID,
                    None, ctypes.sizeof(hk), None, ctypes.byref(hk),
                )
                if st == 0:
                    self._fire_id(int(hk.id))
                return 0

            self._handler_cb = HANDLER_PROC(_on_carbon_event)
            spec = EventTypeSpec(kEventClassKeyboard, kEventHotKeyPressed)
            handler_out = ctypes.c_void_p()
            target = carbon.GetApplicationEventTarget()
            if carbon.InstallEventHandler(target, self._handler_cb, 1, ctypes.byref(spec), None, ctypes.byref(handler_out)) == 0:
                self._handler_ref = (carbon, handler_out)
                mods = 0x1000 | 0x0200  # controlKey | shiftKey
                for hid, _attr, _vk, mac_key, _ch in HOTKEY_TABLE:
                    href = ctypes.c_void_p()
                    hk_id = EventHotKeyID(0x534C484B, hid)  # 'SLHK'
                    if carbon.RegisterEventHotKey(mac_key, mods, hk_id, target, 0, ctypes.byref(href)) == 0 and href.value:
                        self._hotkey_refs.append((carbon, href))
                carbon_ok = len(self._hotkey_refs) > 0
        except Exception:
            carbon_ok = False

        if not carbon_ok:
            try:
                import AppKit
                mask = AppKit.NSEventMaskKeyDown
                ctrl_shift = AppKit.NSEventModifierFlagControl | AppKit.NSEventModifierFlagShift
                char_map = {}
                for hid, _attr, _vk, _mk, ch in HOTKEY_TABLE:
                    char_map[ch] = hid
                # Shift turns [ and ] into { and } on US layouts.
                char_map.setdefault("{", 108)
                char_map.setdefault("}", 107)

                def _local_handler(event):
                    try:
                        flags = event.modifierFlags()
                        if (flags & ctrl_shift) == ctrl_shift:
                            ch = str(event.charactersIgnoringModifiers() or "").lower()
                            if ch in char_map:
                                self._fire_id(char_map[ch])
                                return None  # swallow so Tk window bindings don't fire twice
                    except Exception:
                        pass
                    return event

                self._local_mon = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(mask, _local_handler)
            except Exception:
                pass

    def stop(self):
        self._running = False
        try:
            from core.mac_utils import run_on_main
            def _cleanup():
                for carbon, href in self._hotkey_refs:
                    try:
                        carbon.UnregisterEventHotKey(href)
                    except Exception:
                        pass
                self._hotkey_refs.clear()
                if self._handler_ref:
                    carbon, h = self._handler_ref
                    try:
                        carbon.RemoveEventHandler(h)
                    except Exception:
                        pass
                    self._handler_ref = None
                if self._local_mon:
                    try:
                        import AppKit
                        AppKit.NSEvent.removeMonitor_(self._local_mon)
                    except Exception:
                        pass
                    self._local_mon = None
            run_on_main(_cleanup, wait=False)
        except Exception:
            pass
