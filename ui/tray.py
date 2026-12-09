import io
import os
import threading
from PIL import Image, ImageDraw

from core.platform_utils import IS_MAC, get_resource_path

_MAC_MENU_CLS = None


def _get_mac_menu_cls(Foundation, objc):
    global _MAC_MENU_CLS
    if _MAC_MENU_CLS is not None:
        return _MAC_MENU_CLS
    try:
        existing = objc.lookUpClass("SoulsLightsMenuTarget")
        if existing is not None:
            _MAC_MENU_CLS = existing
            return _MAC_MENU_CLS
    except Exception:
        pass

    class SoulsLightsMenuTarget(Foundation.NSObject):
        def init(self):
            self = objc.super(SoulsLightsMenuTarget, self).init()
            if self is not None:
                self._mgr = None
            return self

        def onShow_(self, _sender):
            if self._mgr:
                self._mgr.on_show_dashboard()

        def onToggleMaster_(self, _sender):
            if self._mgr:
                self._mgr.on_toggle_master()

        def onToggleAmbient_(self, _sender):
            if self._mgr:
                self._mgr.on_toggle_ambient()

        def onToggleLyrics_(self, _sender):
            if self._mgr:
                self._mgr.on_toggle_lyrics()

        def onToggleBackdrop_(self, _sender):
            if self._mgr and self._mgr.on_toggle_backdrop:
                self._mgr.on_toggle_backdrop()

        def onToggleLock_(self, _sender):
            if self._mgr:
                self._mgr.on_toggle_lock_lyrics()

        def onCycleStyle_(self, _sender):
            if self._mgr:
                self._mgr._call("on_cycle_style")

        def onCycleBackdropStyle_(self, _sender):
            if self._mgr:
                self._mgr._call("on_cycle_backdrop_style")

        def onOpacityUp_(self, _sender):
            if self._mgr:
                self._mgr._call("on_opacity_up")

        def onOpacityDown_(self, _sender):
            if self._mgr:
                self._mgr._call("on_opacity_down")

        def onMiniOpacity_(self, _sender):
            if self._mgr:
                self._mgr._call("on_toggle_mini_opacity")

        def onPreset_(self, sender):
            if self._mgr:
                key = str(sender.representedObject() or "studio")
                self._mgr.on_select_preset(key)

        def onRestart_(self, _sender):
            if self._mgr:
                self._mgr.on_restart_engines()

        def onQuit_(self, _sender):
            if self._mgr:
                self._mgr.on_exit_all()

    _MAC_MENU_CLS = SoulsLightsMenuTarget
    return _MAC_MENU_CLS


def create_tray_icon_image(size=64):
    if IS_MAC:
        png = get_resource_path(os.path.join("assets", "app_icon.png"))
        if png:
            try:
                return Image.open(png).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
            except Exception:
                pass
    ico = get_resource_path("app_icon.ico")
    if ico:
        try:
            return Image.open(ico).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
        except Exception:
            pass
    img = Image.new("RGBA", (size, size), (18, 18, 20, 255))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([4, 4, size - 5, size - 5], radius=12, outline=(212, 226, 238, 230), width=3)
    cx, cy = size // 2, size // 2
    d.polygon(
        [(cx, 12), (cx + 7, cy - 7), (size - 12, cy), (cx + 7, cy + 7), (cx, size - 12), (cx - 7, cy + 7), (12, cy), (cx - 7, cy - 7)],
        fill=(212, 226, 238, 255),
    )
    return img


class SystemTrayManager:
    """Windows system tray (pystray) & native macOS menu bar extra (NSStatusBar)."""

    def __init__(
        self,
        on_show_dashboard,
        on_toggle_master,
        on_toggle_ambient,
        on_toggle_lyrics,
        on_toggle_lock_lyrics,
        on_select_preset,
        on_restart_engines,
        on_exit_all,
        on_toggle_backdrop=None,
        on_cycle_style=None,
        on_cycle_backdrop_style=None,
        on_opacity_up=None,
        on_opacity_down=None,
        on_toggle_mini_opacity=None,
    ):
        self.on_show_dashboard = on_show_dashboard
        self.on_toggle_master = on_toggle_master
        self.on_toggle_ambient = on_toggle_ambient
        self.on_toggle_lyrics = on_toggle_lyrics
        self.on_toggle_lock_lyrics = on_toggle_lock_lyrics
        self.on_select_preset = on_select_preset
        self.on_restart_engines = on_restart_engines
        self.on_exit_all = on_exit_all
        self.on_toggle_backdrop = on_toggle_backdrop
        self.on_cycle_style = on_cycle_style
        self.on_cycle_backdrop_style = on_cycle_backdrop_style
        self.on_opacity_up = on_opacity_up
        self.on_opacity_down = on_opacity_down
        self.on_toggle_mini_opacity = on_toggle_mini_opacity

        self.icon = None
        self.thread = None
        self._mac_status_item = None
        self._mac_delegate = None

    def start(self):
        if IS_MAC:
            self._start_mac()
            return
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._run_win, daemon=True)
        self.thread.start()

    def _call(self, name):
        cb = getattr(self, name, None)
        if cb:
            cb()

    @staticmethod
    def _label(text, combo=None):
        # Win32 menus right-align text after a tab, like an accelerator hint.
        return f"{text}\t{combo}" if combo and not IS_MAC else text

    def _quick_items(self, pystray):
        """Quick toggles that mirror the global keyboard shortcuts."""
        L = self._label
        items = [
            pystray.MenuItem(L("Toggle Synced Lyrics", "Ctrl+Shift+V"), lambda: self.on_toggle_lyrics()),
            pystray.MenuItem(L("Toggle Click-Through", "Ctrl+Shift+K"), lambda: self.on_toggle_lock_lyrics()),
        ]
        if self.on_cycle_style:
            items.append(pystray.MenuItem(L("Next Lyric Style", "Ctrl+Shift+Y"), lambda: self._call("on_cycle_style")))
        if self.on_cycle_backdrop_style:
            items.append(pystray.MenuItem("Next Backdrop Style", lambda: self._call("on_cycle_backdrop_style")))
        if self.on_opacity_up or self.on_opacity_down:
            items.append(pystray.MenuItem("Lyrics Opacity", pystray.Menu(
                pystray.MenuItem(L("Increase +10%", "Ctrl+Shift+]"), lambda: self._call("on_opacity_up")),
                pystray.MenuItem(L("Decrease -10%", "Ctrl+Shift+["), lambda: self._call("on_opacity_down")),
            )))
        if self.on_toggle_mini_opacity:
            items.append(pystray.MenuItem("Toggle Mini Player Opacity", lambda: self._call("on_toggle_mini_opacity")))
        return items

    def _run_win(self):
        import pystray
        img = create_tray_icon_image()
        L = self._label
        items = [
            pystray.MenuItem(L("Open SoulsLights", "Ctrl+Shift+U"), lambda: self.on_show_dashboard(), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Toggle Live Stage", lambda: self.on_toggle_master()),
            pystray.MenuItem(L("Toggle Edge Light", "Ctrl+Shift+L"), lambda: self.on_toggle_ambient()),
        ]
        if self.on_toggle_backdrop:
            items.append(pystray.MenuItem(L("Cycle Backdrop Mode", "Ctrl+Shift+B"), lambda: self.on_toggle_backdrop()))
        items.append(pystray.Menu.SEPARATOR)
        items.extend(self._quick_items(pystray))
        items.extend([
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Focus Scenes", pystray.Menu(
                pystray.MenuItem("Cinema Immersion", lambda: self.on_select_preset("studio")),
                pystray.MenuItem("Edge Glow Only", lambda: self.on_select_preset("ambient_only")),
                pystray.MenuItem("Karaoke Stage", lambda: self.on_select_preset("karaoke")),
                pystray.MenuItem("Night Dim", lambda: self.on_select_preset("night_mode")),
            )),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Restart Stage", lambda: self.on_restart_engines()),
            pystray.MenuItem("Quit SoulsLights", lambda: self.on_exit_all()),
        ])
        menu = pystray.Menu(*items)
        self.icon = pystray.Icon("SoulsLights", img, "SoulsLights", menu)
        self.icon.run()

    def _start_mac(self):
        """Creates a native macOS menu bar NSStatusItem safely on the AppKit main thread."""
        try:
            from core.mac_utils import run_on_main
            run_on_main(self._setup_mac_menu_on_main, wait=False)
        except Exception:
            pass

    def _setup_mac_menu_on_main(self):
        try:
            import objc
            import Foundation
            import AppKit

            target_cls = _get_mac_menu_cls(Foundation, objc)
            delegate = target_cls.alloc().init()
            delegate._mgr = self
            self._mac_delegate = delegate

            status_bar = AppKit.NSStatusBar.systemStatusBar()
            item = status_bar.statusItemWithLength_(AppKit.NSVariableStatusItemLength)
            self._mac_status_item = item

            pil_img = create_tray_icon_image(size=36)
            buf = io.BytesIO()
            pil_img.save(buf, format="PNG")
            raw = buf.getvalue()
            ns_data = Foundation.NSData.dataWithBytes_length_(raw, len(raw))
            ns_img = AppKit.NSImage.alloc().initWithData_(ns_data)
            if ns_img is not None:
                ns_img.setSize_(AppKit.NSMakeSize(18.0, 18.0))
                item.button().setImage_(ns_img)
            else:
                item.button().setTitle_("✦")
            item.button().setToolTip_("SoulsLights")

            menu = AppKit.NSMenu.alloc().init()

            def _add(title, sel, obj=None):
                mi = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, sel, "")
                mi.setTarget_(delegate)
                if obj is not None:
                    mi.setRepresentedObject_(obj)
                menu.addItem_(mi)
                return mi

            _add("Open SoulsLights", "onShow:")
            menu.addItem_(AppKit.NSMenuItem.separatorItem())
            _add("Toggle Live Stage", "onToggleMaster:")
            _add("Toggle Edge Light  (⌃⇧L)", "onToggleAmbient:")
            if self.on_toggle_backdrop:
                _add("Cycle Backdrop Mode  (⌃⇧B)", "onToggleBackdrop:")
            menu.addItem_(AppKit.NSMenuItem.separatorItem())
            _add("Toggle Synced Lyrics  (⌃⇧V)", "onToggleLyrics:")
            _add("Toggle Click-Through  (⌃⇧K)", "onToggleLock:")
            if self.on_cycle_style:
                _add("Next Lyric Style  (⌃⇧Y)", "onCycleStyle:")
            if self.on_cycle_backdrop_style:
                _add("Next Backdrop Style", "onCycleBackdropStyle:")
            if self.on_opacity_up or self.on_opacity_down:
                _add("Lyrics Opacity +10%  (⌃⇧])", "onOpacityUp:")
                _add("Lyrics Opacity -10%  (⌃⇧[)", "onOpacityDown:")
            if self.on_toggle_mini_opacity:
                _add("Toggle Mini Player Opacity", "onMiniOpacity:")
            menu.addItem_(AppKit.NSMenuItem.separatorItem())

            sub_parent = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Focus Scenes", None, "")
            sub = AppKit.NSMenu.alloc().init()
            for title, pkey in (
                ("Cinema Immersion", "studio"),
                ("Edge Glow Only", "ambient_only"),
                ("Karaoke Stage", "karaoke"),
                ("Night Dim", "night_mode"),
            ):
                si = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "onPreset:", "")
                si.setTarget_(delegate)
                si.setRepresentedObject_(pkey)
                sub.addItem_(si)
            menu.addItem_(sub_parent)
            menu.setSubmenu_forItem_(sub, sub_parent)

            menu.addItem_(AppKit.NSMenuItem.separatorItem())
            _add("Restart Stage", "onRestart:")
            _add("Quit SoulsLights", "onQuit:")
            item.setMenu_(menu)
        except Exception:
            pass

    def stop(self):
        if IS_MAC:
            if self._mac_delegate is not None:
                self._mac_delegate._mgr = None
            if self._mac_status_item is not None:
                item = self._mac_status_item
                self._mac_status_item = None
                try:
                    from core.mac_utils import run_on_main
                    run_on_main(lambda: __import__("AppKit").NSStatusBar.systemStatusBar().removeStatusItem_(item), wait=False)
                except Exception:
                    pass
            return
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass
            self.icon = None
