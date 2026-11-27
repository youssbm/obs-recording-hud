"""
OBS Recording HUD  -  a notch-style "island" for OBS Studio (recording only).

A small black pill floats at the top-centre of the screen you are recording.
  * F9 shows / hides it with a spring animation (global hotkey, works inside games).
  * Left: status dot + recording timer.   Right: display switcher + round Record / Stop button.
  * Display switcher (only with 2+ screens): switch which screen OBS records, before or during a
    recording. The pill follows to the screen being recorded.
  * Hover it (or start/stop/switch) and it expands to show free disk space.
  * Never steals focus, never appears in your recordings (excluded from screen capture).
  * Drag to move (remembered per screen), double-click to snap back to the centre.
  * Starts with OBS (obs_hud.lua) and closes when OBS closes.

Talks to OBS through its built-in obs-websocket server (OBS 28+); port and password are
read from OBS's own config file.
"""
import ctypes
import json
import logging
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
if IS_WIN:
    import ctypes.wintypes as wt
else:
    wt = None          # only the Windows code paths below use it

import obsws_python as obs
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt, QRectF, QPointF

logging.disable(logging.CRITICAL)  # obsws-python logs every failed reconnect; keep it quiet

HOTKEY_VK = 0x78               # F9  (F8 = 0x77, F10 = 0x79, ...)
HOTKEY_LABEL = "F9"
START_VISIBLE = True
HIDE_FROM_CAPTURE = os.environ.get("OBS_HUD_CAPTURABLE") != "1"  # keep HUD out of recordings
QUIT_WHEN_OBS_CLOSES = True
FOLLOW_RECORDED_SCREEN = True  # the pill moves to whichever screen is being recorded
DEBUG = os.environ.get("OBS_HUD_DEBUG") == "1"

def obs_config_dir():
    """Where OBS keeps its configuration on this OS (override with OBS_HUD_OBS_DIR)."""
    env = os.environ.get("OBS_HUD_OBS_DIR")
    if env:
        return env
    if IS_WIN:
        return os.path.join(os.environ.get("APPDATA", ""), "obs-studio")
    home = os.path.expanduser("~")
    if IS_MAC:
        return os.path.join(home, "Library", "Application Support", "obs-studio")
    xdg = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "obs-studio")
    flatpak = os.path.join(home, ".var", "app", "com.obsproject.Studio", "config", "obs-studio")
    return flatpak if (os.path.isdir(flatpak) and not os.path.isdir(xdg)) else xdg


HERE = os.path.dirname(os.path.abspath(__file__))
OBS_CFG = os.path.join(obs_config_dir(), "plugin_config", "obs-websocket", "config.json")
POS_FILE = os.path.join(HERE, "obs_hud_pos.json")
DEBUG_FILE = os.path.join(os.environ.get("TEMP") or tempfile.gettempdir(), "obs_hud_debug.json")

if IS_WIN:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, wt.UINT]
    user32.SetWindowDisplayAffinity.argtypes = [wt.HWND, wt.DWORD]
    kernel32.CreateMutexW.restype = wt.HANDLE
else:
    user32 = kernel32 = None

state = {"connected": False, "recording": False, "paused": False,
         "time": "00:00:00", "free_gb": None, "error": "",
         "displays": [], "active": None, "plan": {}}
state_lock = threading.Lock()
cmds: "queue.Queue[tuple]" = queue.Queue()
ui_events: "queue.Queue[str]" = queue.Queue()
wake = threading.Event()
exiting = threading.Event()   # OBS announced it is shutting down


# --------------------------------------------------------------------- OBS side
def load_obs_cfg():
    port, password, enabled = 4455, "", None
    try:
        with open(OBS_CFG, encoding="utf-8") as f:
            cfg = json.load(f)
        port = int(cfg.get("server_port", port))
        password = cfg.get("server_password", "") if cfg.get("auth_required", True) else ""
        enabled = cfg.get("server_enabled", False)
    except Exception:
        pass
    return port, password, enabled


def obs_running():
    try:
        if IS_WIN:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/NH"],
                                 capture_output=True, text=True, timeout=5,
                                 creationflags=0x08000000).stdout
            return "obs64.exe" in out.lower()
        # macOS: process "OBS"; Linux: process "obs" (also matches the Flatpak/AppImage binary)
        return subprocess.run(["pgrep", "-x", "-i", "obs"], capture_output=True, timeout=5).returncode == 0
    except Exception:
        return True  # when unsure, don't quit


def fmt(secs):
    return f"{secs // 3600:02d}:{secs % 3600 // 60:02d}:{secs % 60:02d}"


def close_quietly(*clients):
    """Really close the sockets. A connection left open makes OBS hang on exit."""
    for c in clients:
        if c is None:
            continue
        try:
            if hasattr(c, "disconnect"):          # EventClient
                c.disconnect()
            else:                                  # ReqClient
                c.base_client.ws.close()
        except Exception:
            pass


# ---- displays ---------------------------------------------------------------
MON_RE = re.compile(r"(\d+)x(\d+) @ (-?\d+),(-?\d+)")


def mon_key(device_id):
    """Stable id of a monitor. OBS stores '...#4&1abeb5aa&2&UID12345#...' but lists the same
    monitor as '...&6&UID12345#...', so only the model and UID are comparable."""
    m = re.search(r"DISPLAY#([^#]+)#.*?(UID\d+)", device_id or "", re.I)
    return f"{m.group(1)}/{m.group(2)}".upper() if m else (device_id or "")


def parse_monitors(items):
    """OBS property list items -> [{key, value, x, y, w, h, primary}] sorted left-to-right."""
    out = []
    for it in items:
        m = MON_RE.search(it.get("itemName", ""))
        if not m:
            continue
        w, h, x, y = (int(v) for v in m.groups())
        out.append({"key": mon_key(it.get("itemValue", "")), "value": it.get("itemValue", ""),
                    "x": x, "y": y, "w": w, "h": h, "primary": "Primary" in it.get("itemName", "")})
    return sorted(out, key=lambda d: (d["x"], d["y"]))


def compute_plan(monitors, scene_caps, current, raw_ids=None):
    """How to make OBS record each monitor.
    scene_caps: {scene: [(display-capture input, monitor key), ...]} (visible captures only).
    raw_ids:    {input: monitor_id exactly as stored in the input's settings}.
    Prefer switching to a scene that shows exactly that monitor (seamless, even while recording).
    Only when the whole setup is a SINGLE scene is the display capture re-pointed instead; with
    several scenes that would silently rewrite a source the user set up on purpose, so the
    switcher stays disabled for that monitor.
    A capture whose stored monitor_id is not exactly what OBS lists any more (it happens when a
    screen is re-plugged) records a black screen; such inputs are repaired as part of switching."""
    plan = {}
    raw_ids = raw_ids or {}
    value_of = {m["key"]: m["value"] for m in monitors}
    cur_caps = scene_caps.get(current) or []
    for m in monitors:
        k = m["key"]
        cand = [s for s, caps in scene_caps.items() if caps and all(c[1] == k for c in caps)]
        if cand:
            fixes = [(n, value_of[key]) for n, key in scene_caps[cand[0]]
                     if n in raw_ids and raw_ids[n] != value_of.get(key)]
            plan[k] = ("scene", cand[0], fixes)
        elif cur_caps and len(scene_caps) == 1:
            plan[k] = ("source", cur_caps[0][0], m["value"])
    return plan


def scan_displays(client):
    scenes = [s["sceneName"] for s in client.get_scene_list().scenes]
    current = client.get_current_program_scene().current_program_scene_name
    scene_caps, input_key, raw_ids, first_input = {}, {}, {}, None
    for name in scenes:
        caps = []
        for it in client.get_scene_item_list(name).scene_items:
            if it.get("inputKind") == "monitor_capture" and it.get("sceneItemEnabled"):
                n = it["sourceName"]
                if n not in input_key:
                    raw_ids[n] = client.get_input_settings(n).input_settings.get("monitor_id")
                    input_key[n] = mon_key(raw_ids[n])
                caps.append((n, input_key[n]))
                first_input = first_input or n
        scene_caps[name] = caps
    if first_input is None:
        inputs = client.get_input_list("monitor_capture").inputs
        first_input = inputs[0]["inputName"] if inputs else None
    if first_input is None:
        return [], None, {}
    items = client.get_input_properties_list_property_items(first_input, "monitor_id").property_items
    monitors = parse_monitors(items)
    cur_caps = scene_caps.get(current) or []
    active = cur_caps[0][1] if cur_caps else None
    return monitors, active, compute_plan(monitors, scene_caps, current, raw_ids)


def do_switch(client, plan, key):
    p = plan.get(key)
    if not p:
        return
    if p[0] == "scene":
        for name, value in (p[2] if len(p) > 2 else []):   # repair a stale monitor selection first
            client.set_input_settings(name, {"monitor_id": value}, True)
        client.set_current_program_scene(p[1])
    else:
        client.set_input_settings(p[1], {"monitor_id": p[2]}, True)


def obs_worker():
    client = events = None
    ever_connected = False
    gone_since = None
    last_dir, last_disk_check, started_at = None, 0.0, None
    last_scan, last_scene, plan = 0.0, None, {}

    def on_exit_started(_data=None):
        exiting.set()
        close_quietly(client, events)
        ui_events.put("quit")

    while True:
        if exiting.is_set():
            return
        try:
            if client is None:
                port, password, _ = load_obs_cfg()
                client = obs.ReqClient(host="127.0.0.1", port=port, password=password, timeout=3)
                events = obs.EventClient(host="127.0.0.1", port=port, password=password)
                events.callback.register(on_exit_started)
                ever_connected = True
                last_scan = 0.0
            rescan = False
            while True:
                try:
                    cmd = cmds.get_nowait()
                except queue.Empty:
                    break
                if cmd[0] == "toggle":
                    client.toggle_record()
                elif cmd[0] == "switch":
                    try:
                        do_switch(client, plan, cmd[1])
                    except Exception:
                        pass
                    rescan = True
            st = client.get_record_status()
            now = time.time()
            scene_now = client.get_current_program_scene().current_program_scene_name
            if rescan or scene_now != last_scene or now - last_scan > 2.5:
                last_scene, last_scan = scene_now, now
                try:
                    monitors, active, plan = scan_displays(client)
                    with state_lock:
                        state.update(displays=monitors, active=active, plan=plan)
                except Exception:
                    pass
            if now - last_disk_check > 5:
                last_disk_check = now
                try:
                    last_dir = client.get_record_directory().record_directory
                except Exception:
                    pass
            free = None
            if last_dir and os.path.isdir(last_dir):
                free = shutil.disk_usage(last_dir).free / 1024 ** 3
            # OBS refreshes its reported duration only now and then, so keep our own clock
            dur = int((st.output_duration or 0) / 1000)
            if st.output_active and not st.output_paused:
                if started_at is None:
                    started_at = now - dur
                secs = max(int(now - started_at), dur)
            else:
                started_at = None
                secs = dur if st.output_active else 0
            gone_since = None
            with state_lock:
                state.update(connected=True, recording=bool(st.output_active),
                             paused=bool(st.output_paused), time=fmt(secs),
                             free_gb=free, error="")
        except Exception:
            close_quietly(client, events)
            client = events = started_at = None
            if exiting.is_set():
                return
            _, _, enabled = load_obs_cfg()
            running = obs_running()
            if QUIT_WHEN_OBS_CLOSES and ever_connected and not running:
                gone_since = gone_since or time.time()
                if time.time() - gone_since > 3:
                    ui_events.put("quit")
                    return
            if not running:
                msg = "Waiting for OBS"
            elif enabled is False:
                msg = "Enable WebSocket"
            else:
                msg = "Connecting…"
            with state_lock:
                state.update(connected=False, recording=False, paused=False,
                             time="00:00:00", error=msg)
            time.sleep(1.0)
        wake.wait(0.4)
        wake.clear()


# ---------------------------------------------------------------- global hotkey
def hotkey_thread():
    if not IS_WIN:
        # macOS / Linux: pynput (macOS asks for the Accessibility permission; Linux needs X11/XWayland)
        try:
            from pynput import keyboard
            with keyboard.GlobalHotKeys({f"<{HOTKEY_LABEL.lower()}>": lambda: ui_events.put("toggle")}) as h:
                h.join()
        except Exception:
            ui_events.put("hotkey_failed")
        return
    MOD_NOREPEAT, WM_HOTKEY = 0x4000, 0x0312
    if not user32.RegisterHotKey(None, 1, MOD_NOREPEAT, HOTKEY_VK):
        ui_events.put("hotkey_failed")
        return
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        if msg.message == WM_HOTKEY:
            ui_events.put("toggle")


# ------------------------------------------------------------------------- UI
WHITE = QtGui.QColor(255, 255, 255)
DIM = QtGui.QColor(255, 255, 255, 140)
FAINT = QtGui.QColor(255, 255, 255, 70)
RED = QtGui.QColor(255, 69, 58)        # iOS system red
AMBER = QtGui.QColor(255, 159, 10)     # iOS system orange
GREEN = QtGui.QColor(48, 209, 88)      # iOS system green
GREY = QtGui.QColor(142, 142, 147)


def with_alpha(c, a):
    c = QtGui.QColor(c)
    c.setAlpha(max(0, min(255, int(a))))
    return c


class Island(QtWidgets.QWidget):
    M = 20          # transparent margin around the pill (room for the glow + overshoot)
    H = 38          # pill height
    PAD = 15        # left padding
    BTN = 26        # round button diameter
    SW_W = 32       # display-switcher chip width
    SW_H = 22
    TOP_GAP = 7     # gap between the screen's top edge and the pill

    def __init__(self):
        super().__init__()
        self.setWindowTitle("OBS HUD")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                            | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        if IS_MAC:
            try:                                   # keep the tool window visible while OBS isn't frontmost
                self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
            except Exception:
                pass

        self.font_main = QtGui.QFont()
        self.font_main.setFamilies(["Segoe UI Variable Display", "Segoe UI", "SF Pro Display", "Helvetica Neue",
                                    "Ubuntu", "Cantarell", "Noto Sans", "DejaVu Sans", "Arial"])
        self.font_main.setPixelSize(15)
        self.font_main.setWeight(QtGui.QFont.Weight.DemiBold)
        self.font_small = QtGui.QFont(self.font_main)
        self.font_small.setPixelSize(12)
        self.font_small.setWeight(QtGui.QFont.Weight.Medium)
        self.fm = QtGui.QFontMetricsF(self.font_main)
        self.fms = QtGui.QFontMetricsF(self.font_small)
        self.digit_w = self.fm.horizontalAdvance("0")
        self.colon_w = self.fm.horizontalAdvance(":")

        self.want_visible = START_VISIBLE
        self.placed = False             # waits briefly for OBS so it opens on the right screen
        self.start_deadline = time.time() + 2.5
        self.cur_screen = None
        self.appear = 0.0               # 0 = gone, 1 = fully shown
        self.hiding = False
        self._after_hide = None
        self.hover = False
        self.expand_hover = False       # cursor rested on the pill -> show the extras
        self.btn_hover = False
        self.btn_down = False
        self.sw_hover = False
        self.sw_down = False
        self.sw_pos = 0.0               # animated index of the recorded display in the icon
        self.last_active = None
        self.sw_hold = (None, 0.0)
        self.toast = ("", 0.0)
        self.dwell = QtCore.QTimer(self)
        self.dwell.setSingleShot(True)
        self.dwell.setInterval(380)
        self.dwell.timeout.connect(self._dwell_expand)
        self.flash_until = 0.0          # auto-expand after a state change
        self._flash_was_active = False
        self.last_kind = None
        self.pending_until = 0.0
        self.pending_from = None
        self.hotkey_ok = True
        self.vm = self.view_model()
        self.w_cur = self.target_width()
        self._w_target = self.w_cur
        self._press = None
        self._dragging = False

        self.resize(self.widest() + 2 * self.M, self.H + 2 * self.M)

        self.appear_anim = QtCore.QVariantAnimation(self)
        self.appear_anim.valueChanged.connect(self._on_appear)
        self.appear_anim.finished.connect(self._on_appear_done)
        self.width_anim = QtCore.QVariantAnimation(self)
        self.width_anim.setEasingCurve(QtCore.QEasingCurve(QtCore.QEasingCurve.OutCubic))
        self.width_anim.valueChanged.connect(self._on_width)
        self.sw_anim = QtCore.QVariantAnimation(self)
        self.sw_anim.setEasingCurve(QtCore.QEasingCurve(QtCore.QEasingCurve.OutBack))
        self.sw_anim.valueChanged.connect(self._on_sw)

        self.fx = QtCore.QTimer(self)               # ~30 fps, only while something pulses
        self.fx.setInterval(33)
        self.fx.timeout.connect(self.update)
        self.ev = QtCore.QTimer(self)               # hotkey / quit events
        self.ev.setInterval(40)
        self.ev.timeout.connect(self.pump_events)
        self.ev.start()
        self.slow = QtCore.QTimer(self)             # state refresh
        self.slow.setInterval(250)
        self.slow.timeout.connect(self.refresh)
        self.slow.start()
        self.raise_timer = QtCore.QTimer(self)
        self.raise_timer.setInterval(2000)
        self.raise_timer.timeout.connect(self.reassert_topmost)
        self.raise_timer.start()

    # ---------------------------------------------------------------- placement
    def skey(self, scr):
        g = scr.geometry()
        return f"{g.x()},{g.y()}"

    def home_pos(self, scr=None):
        scr = scr or self.cur_screen or QtGui.QGuiApplication.primaryScreen()
        g = scr.geometry()
        return QtCore.QPoint(g.x() + (g.width() - self.width()) // 2, g.y() + self.TOP_GAP - self.M)

    def load_positions(self):
        try:
            with open(POS_FILE) as f:
                return json.load(f).get("pos", {})
        except Exception:
            return {}

    def place(self, scr):
        """Put the pill on `scr`: at its remembered spot if it has one, else top-centre."""
        self.cur_screen = scr
        pos = self.home_pos(scr)
        saved = self.load_positions().get(self.skey(scr))
        if saved:
            cand = QtCore.QPoint(int(saved[0]), int(saved[1]))
            if scr.geometry().contains(cand + QtCore.QPoint(self.width() // 2, self.M + self.H // 2)):
                pos = cand
        self.move(pos)

    def save_pos(self):
        try:
            center = self.pos() + QtCore.QPoint(self.width() // 2, self.M + self.H // 2)
            scr = QtGui.QGuiApplication.screenAt(center) or self.cur_screen
            if scr is None:
                return
            self.cur_screen = scr
            pos = self.load_positions()
            if self.pos() == self.home_pos(scr):
                pos.pop(self.skey(scr), None)
            else:
                pos[self.skey(scr)] = [self.x(), self.y()]
            self.write_positions(pos)
        except Exception:
            pass

    def write_positions(self, pos):
        try:
            if pos:
                with open(POS_FILE, "w") as f:
                    json.dump({"pos": pos}, f)
            elif os.path.exists(POS_FILE):
                os.remove(POS_FILE)
        except Exception:
            pass

    def reset_home(self):
        """Back to the default spot (top-centre of the screen being recorded), forgetting any drag."""
        scr = (self.screen_for_display(self.active_display()) if FOLLOW_RECORDED_SCREEN else None) \
            or self.cur_screen or QtGui.QGuiApplication.primaryScreen()
        self.cur_screen = scr
        self.write_positions({})                 # forget every dragged position, on every screen
        self.move(self.home_pos(scr))

    def screen_for_display(self, disp):
        """Qt screen that matches an OBS monitor (OBS reports the monitor's top-left position)."""
        if not disp:
            return None
        best, best_d = None, 1e9
        for scr in QtGui.QGuiApplication.screens():
            g = scr.geometry()
            dist = abs(g.x() - disp["x"]) + abs(g.y() - disp["y"])
            if dist < best_d:
                best, best_d = scr, dist
        return best if best_d <= 8 else None

    def active_display(self, vm=None):
        vm = vm or self.vm
        for d in vm["displays"]:
            if d["key"] == vm["active"]:
                return d
        return None

    def ensure_placed(self):
        if self.placed:
            return
        self.placed = True
        scr = self.screen_for_display(self.active_display()) if FOLLOW_RECORDED_SCREEN else None
        self.place(scr or QtGui.QGuiApplication.primaryScreen())
        if self.want_visible:
            self.present(True)

    def start_flash(self, seconds, force=False):
        """Briefly expand the pill. Not while the cursor is on it: the controls would move."""
        if self.hover and not force:
            return
        self.flash_until = max(self.flash_until, time.time() + seconds)

    def migrate(self, scr):
        """Slide the pill to another screen: shrink away here, spring in there.
        Returns True if the pill is (or will be) on `scr`."""
        if scr is None:
            return False
        if self.cur_screen is not None and self.skey(scr) == self.skey(self.cur_screen):
            return False
        if not (self.want_visible and self.isVisible()):
            self.place(scr)
            return True

        def go():
            self.place(scr)
            self.hover = self.btn_hover = self.sw_hover = self.expand_hover = False
            self.present(True)
            if self.toast[1] > time.time():
                self.start_flash(2.2, force=True)          # the cursor is still on the other screen
        self.present(False)
        self._after_hide = go
        return True

    # ------------------------------------------------------------ win32 plumbing
    def hwnd(self):
        return int(self.winId())

    def apply_native(self):
        """Click without taking focus, stay out of Alt-Tab, stay out of recordings."""
        if IS_WIN:
            h = self.hwnd()
            GWL_EXSTYLE, NOACTIVATE, TOOLWINDOW = -20, 0x08000000, 0x00000080
            style = user32.GetWindowLongPtrW(h, GWL_EXSTYLE)
            user32.SetWindowLongPtrW(h, GWL_EXSTYLE, style | NOACTIVATE | TOOLWINDOW)
            if HIDE_FROM_CAPTURE:
                user32.SetWindowDisplayAffinity(h, 0x11)  # WDA_EXCLUDEFROMCAPTURE
        elif IS_MAC:
            # best effort via PyObjC (EXPERIMENTAL, untested by the author): no Dock icon, float above
            # full-screen apps on every Space, and (optionally) hide from screen capture
            try:
                import objc
                from AppKit import NSApplication
                NSApplication.sharedApplication().setActivationPolicy_(1)     # accessory app
                win = objc.objc_object(c_void_p=ctypes.c_void_p(int(self.winId()))).window()
                win.setLevel_(25)                                               # status-window level
                win.setCollectionBehavior_((1 << 0) | (1 << 4) | (1 << 8))      # all Spaces | stationary | full-screen aux
                if HIDE_FROM_CAPTURE:
                    win.setSharingType_(0)                                      # NSWindowSharingNone
            except Exception:
                pass
        # Linux: no API exists to hide a window from screen capture; the pill may appear in recordings.

    def reassert_topmost(self):
        if not self.isVisible():
            return
        if IS_WIN:
            user32.SetWindowPos(self.hwnd(), wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        elif QtGui.QGuiApplication.platformName() != "offscreen":
            self.raise_()

    # ----------------------------------------------------------- show/hide anim
    def present(self, show):
        self.want_visible = show
        self.hiding = not show
        self._after_hide = None
        if show:
            if not self.isVisible():
                self.show()
                self.apply_native()
                self.reassert_topmost()
        self.appear_anim.stop()
        self.appear_anim.setStartValue(float(self.appear))
        self.appear_anim.setEndValue(1.0 if show else 0.0)
        self.appear_anim.setDuration(460 if show else 190)
        self.appear_anim.start()
        self._sync_fx()

    def _on_appear(self, v):
        self.appear = float(v)
        self.update()

    def _on_appear_done(self):
        if self.appear <= 0.001 and not self.want_visible:
            cb, self._after_hide = self._after_hide, None
            if cb:
                cb()
            else:
                self.hide()
        self._sync_fx()

    # ---------------------------------------------------------------- view model
    def view_model(self):
        with state_lock:
            s = dict(state)
        now = time.time()
        pending = now < self.pending_until
        if pending and s["recording"] != self.pending_from:
            pending = False
            self.pending_until = 0.0
        displays = list(s["displays"])
        active = s["active"]
        idx = next((i for i, d in enumerate(displays) if d["key"] == active), None)
        nxt = displays[(idx + 1) % len(displays)]["key"] if idx is not None else None
        vm = {"free": f"{s['free_gb']:.0f} GB free" if s["free_gb"] is not None else "",
              "displays": displays, "active": active, "active_idx": idx,
              "multi": len(displays) >= 2 and idx is not None and s["connected"],
              "can_switch": nxt in s["plan"]}
        if not s["connected"]:
            vm.update(kind="offline", text=s["error"] or "Connecting…", timer=False,
                      dot=GREY, btn="rec", enabled=False)
        elif pending:
            starting = not self.pending_from
            vm.update(kind="pending", text=s["time"] if not starting else "Starting…",
                      timer=not starting, dot=AMBER, btn="spin", enabled=False)
        elif s["recording"] and s["paused"]:
            vm.update(kind="paused", text=s["time"], timer=True, dot=AMBER, btn="stop", enabled=True)
        elif s["recording"]:
            vm.update(kind="rec", text=s["time"], timer=True, dot=RED, btn="stop", enabled=True)
        else:
            vm.update(kind="idle", text="Ready", timer=False, dot=GREEN, btn="rec", enabled=True)
        return vm

    def timer_width(self):
        return self.digit_w * 6 + self.colon_w * 2

    def text_width(self, vm=None):
        vm = vm or self.vm
        if vm.get("kind") in ("idle", "pending", "rec", "paused"):
            # one constant width for every connected state, so the buttons never move when the
            # text changes between "Ready", "Starting…" and the timer
            return max(self.timer_width(), self.fm.horizontalAdvance("Starting…"),
                       self.fm.horizontalAdvance("Ready"))
        if vm["timer"]:
            return self.timer_width()
        return self.fm.horizontalAdvance(vm["text"])

    def compact_width(self, vm=None):
        vm = vm or self.vm
        # pad + dot(10) + gap + text + gap + [switcher + gap] + button + right pad (concentric)
        sw = (self.SW_W + 6) if vm.get("multi") else 0
        return max(118.0, self.PAD + 10 + 11 + self.text_width(vm) + 18 + sw + self.BTN + 6)

    def widest(self):
        """Widest the pill can ever be, so the window never has to resize."""
        samples = [{"timer": True, "text": "00:00:00", "free": "999 GB free", "multi": True}]
        samples += [{"timer": False, "text": t, "free": "999 GB free", "multi": True}
                    for t in ("Enable WebSocket", "Waiting for OBS", "Connecting…", "Starting…", "Ready")]
        return int(math.ceil(max(self.compact_width(v) + self.extra_width(v) for v in samples))) + 8

    def extra_width(self, vm=None):
        vm = vm or self.vm
        w = 8 + 26 + 10                                   # gap + key chip + gap
        w += max(self.fms.horizontalAdvance(vm.get("free", "")),
                 self.fms.horizontalAdvance("Screen 9")) + 4
        return w

    def target_width(self):
        w = self.compact_width()
        if self.expand_hover or time.time() < self.flash_until:
            w += self.extra_width()
        return w

    def _on_width(self, v):
        self.w_cur = float(v)
        self.update()

    def _on_sw(self, v):
        self.sw_pos = float(v)
        self.update()

    def retarget(self):
        t = self.target_width()
        if abs(t - self._w_target) > 0.5:
            self._w_target = t
            self.width_anim.stop()
            self.width_anim.setStartValue(float(self.w_cur))
            self.width_anim.setEndValue(float(t))
            self.width_anim.setDuration(320)
            self.width_anim.start()

    def set_sw_target(self, idx, animate=True):
        if idx is None:
            return
        if not animate:
            self.sw_pos = float(idx)
            return
        if abs(self.sw_anim.endValue() - idx) > 1e-6 if self.sw_anim.endValue() is not None else True:
            self.sw_anim.stop()
            self.sw_anim.setStartValue(float(self.sw_pos))
            self.sw_anim.setEndValue(float(idx))
            self.sw_anim.setDuration(360)
            self.sw_anim.start()

    # ------------------------------------------------------------------ refresh
    def refresh(self):
        prev = self.last_kind
        self.vm = self.view_model()
        vm = self.vm
        kind = vm["kind"]
        if prev is not None and kind != prev and kind in ("idle", "rec", "paused") and prev != "offline":
            self.start_flash(2.4)                          # expand briefly on state change
        self.last_kind = kind

        # the recorded display changed (button, OBS scene hotkey, anything): follow it
        toast_new = False
        if vm["multi"]:
            hold_idx, hold_until = self.sw_hold
            holding = time.time() < hold_until and vm["active_idx"] != hold_idx
            if self.last_active is None:
                self.set_sw_target(vm["active_idx"], animate=False)
            elif vm["active"] != self.last_active:
                self.sw_hold = (None, 0.0)
                self.set_sw_target(vm["active_idx"])
                self.toast = (f"Screen {vm['active_idx'] + 1}", time.time() + 2.2)
                toast_new = True
            elif not holding:
                self.set_sw_target(vm["active_idx"])
        if vm["active"] and vm["active"] != self.last_active:
            self.last_active = vm["active"]
            moved = False
            if self.placed and FOLLOW_RECORDED_SCREEN:
                moved = self.migrate(self.screen_for_display(self.active_display()))
            if toast_new and not moved:
                self.start_flash(2.2)

        # an auto-expansion must never collapse under the cursor (the buttons would slide away)
        active_flash = time.time() < self.flash_until
        if self._flash_was_active and not active_flash and self.hover and not self.expand_hover \
                and self.w_cur > self.compact_width() + 10:
            self.expand_hover = True                       # stay open until the cursor leaves
        self._flash_was_active = active_flash

        if not self.placed and (vm["kind"] != "offline" and vm["active"] or time.time() > self.start_deadline):
            self.ensure_placed()
        self.retarget()
        self._sync_fx()
        self.update()
        if DEBUG:
            self.dump_debug()

    def _sync_fx(self):
        need = self.isVisible() and (self.vm["kind"] in ("rec", "pending", "paused")
                                     or self.appear_anim.state() == QtCore.QAbstractAnimation.Running
                                     or self.sw_anim.state() == QtCore.QAbstractAnimation.Running)
        if need and not self.fx.isActive():
            self.fx.start()
        elif not need and self.fx.isActive():
            self.fx.stop()
            self.update()

    def pump_events(self):
        try:
            while True:
                ev = ui_events.get_nowait()
                if ev == "toggle":
                    if not self.placed:                  # pressed before the pill ever appeared
                        self.placed = True
                        self.place(QtGui.QGuiApplication.primaryScreen())
                        self.want_visible = False        # -> stays hidden
                    else:
                        if not self.want_visible:        # hidden -> shown: always back at the default spot
                            self.reset_home()
                        self.present(not self.want_visible)
                elif ev == "hotkey_failed":
                    self.hotkey_ok = False
                elif ev == "quit":
                    QtWidgets.QApplication.quit()
                    return
        except queue.Empty:
            pass

    def on_button(self):
        if not self.vm["enabled"]:
            return
        with state_lock:
            if not state["connected"]:
                return
            self.pending_from = state["recording"]
        self.pending_until = time.time() + 6
        cmds.put(("toggle",))
        wake.set()
        self.refresh()

    def on_switch(self):
        vm = self.vm
        if not (vm["multi"] and vm["can_switch"]):
            return
        n = len(vm["displays"])
        nxt = (vm["active_idx"] + 1) % n
        self.set_sw_target(nxt)                       # instant feedback; reverts if OBS refuses
        self.sw_hold = (nxt, time.time() + 1.8)       # don't let a stale refresh undo it meanwhile
        cmds.put(("switch", vm["displays"][nxt]["key"]))
        wake.set()

    # ----------------------------------------------------------------- geometry
    def pill_rect(self):
        w = self.w_cur
        return QRectF((self.width() - w) / 2, self.M, w, self.H)

    def btn_center(self):
        r = self.pill_rect()
        return QPointF(r.right() - 6 - self.BTN / 2, r.center().y())

    def sw_rect(self):
        c = self.btn_center()
        left = c.x() - self.BTN / 2 - 6 - self.SW_W
        return QRectF(left, c.y() - self.SW_H / 2, self.SW_W, self.SW_H)

    def over_btn(self, pos):
        c = self.btn_center()
        return math.hypot(pos.x() - c.x(), pos.y() - c.y()) <= self.BTN / 2 + 3

    def over_sw(self, pos):
        return self.vm["multi"] and self.sw_rect().adjusted(-2, -4, 2, 4).contains(pos)

    def over_compact_controls(self, pos):
        """Where the controls sit when the pill is NOT expanded (+ a generous margin)."""
        right = (self.width() + self.compact_width()) / 2
        left = right - 6 - self.BTN - ((6 + self.SW_W) if self.vm["multi"] else 0) - 12
        return left <= pos.x() <= right + 6 and abs(pos.y() - (self.M + self.H / 2)) <= self.H / 2 + 4

    def dump_debug(self):
        try:
            d = self.devicePixelRatioF()
            if IS_WIN:
                rc = wt.RECT()
                user32.GetWindowRect(self.hwnd(), ctypes.byref(rc))
            else:
                g = self.frameGeometry()
                rc = type("R", (), {"left": g.left() * d, "top": g.top() * d,
                                    "right": g.right() * d, "bottom": g.bottom() * d})()
            r, c, sw = self.pill_rect(), self.btn_center(), self.sw_rect()
            scr = self.cur_screen
            json.dump({"kind": self.vm["kind"], "text": self.vm["text"], "free": self.vm["free"],
                       "visible": self.isVisible(), "want": self.want_visible,
                       "appear": round(self.appear, 3), "w": round(self.w_cur, 1),
                       "compact": round(self.compact_width(), 1), "hover": self.hover,
                       "expand": self.expand_hover, "btn_hover": self.btn_hover,
                       "sw_hover": self.sw_hover, "flash": self.flash_until > time.time(),
                       "toast": self.toast[0] if self.toast[1] > time.time() else "",
                       "multi": self.vm["multi"], "can_switch": self.vm["can_switch"],
                       "active_idx": self.vm["active_idx"], "n_displays": len(self.vm["displays"]),
                       "sw_pos": round(self.sw_pos, 2), "placed": self.placed,
                       "screen": scr.name() if scr else None,
                       "screen_geo": ([scr.geometry().x(), scr.geometry().y(),
                                       scr.geometry().width(), scr.geometry().height()] if scr else None),
                       "screen_dpr": scr.devicePixelRatio() if scr else None,
                       "screen_center_x": (scr.geometry().x() + scr.geometry().width()
                                           * scr.devicePixelRatio() / 2) if scr else None,
                       "dpr": d,
                       "btn": [rc.left + c.x() * d, rc.top + c.y() * d],
                       "sw": [rc.left + sw.center().x() * d, rc.top + sw.center().y() * d],
                       "pill": [rc.left + r.left() * d, rc.top + r.top() * d,
                                rc.left + r.right() * d, rc.top + r.bottom() * d],
                       "win": [rc.left, rc.top, rc.right, rc.bottom]},
                      open(DEBUG_FILE, "w"))
        except Exception:
            pass

    # -------------------------------------------------------------------- mouse
    def _dwell_expand(self):
        self.expand_hover = True
        self.retarget()

    def mouseMoveEvent(self, e):
        pos = e.position()
        hover = self.pill_rect().adjusted(-4, -4, 4, 4).contains(pos)
        bh = self.over_btn(pos) and self.vm["enabled"]
        sh = bool(self.over_sw(pos) and self.vm["can_switch"])
        if hover != self.hover or bh != self.btn_hover or sh != self.sw_hover:
            self.hover, self.btn_hover, self.sw_hover = hover, bh, sh
            self.setCursor(Qt.PointingHandCursor if (bh or sh) else Qt.ArrowCursor)
            self.update()
        # Expanding moves the controls, so never do it while the cursor is aiming at them,
        # and only after the cursor has rested on the pill for a moment.
        if not hover:
            self.dwell.stop()
            if self.expand_hover:
                self.expand_hover = False
                self.retarget()
        elif not self.expand_hover:
            if self.over_compact_controls(pos) or self._press is not None:
                self.dwell.stop()
            elif not self.dwell.isActive():
                self.dwell.start()
        if self._press is not None and not self.btn_down and not self.sw_down:
            d = e.globalPosition() - self._press[0]
            if self._dragging or math.hypot(d.x(), d.y()) > 4:
                self._dragging = True
                self.move(self._press[1] + d.toPoint())

    def leaveEvent(self, _e):
        self.hover = self.btn_hover = self.sw_hover = self.expand_hover = False
        self.dwell.stop()
        self.retarget()
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        pos = e.position()
        if self.over_btn(pos) and self.vm["enabled"]:
            self.btn_down = True
        elif self.over_sw(pos) and self.vm["can_switch"]:
            self.sw_down = True
        elif self.pill_rect().contains(pos):
            self._press = (e.globalPosition(), self.pos())
            self._dragging = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        pos = e.position()
        if self.btn_down:
            self.btn_down = False
            if self.over_btn(pos):
                self.on_button()
        elif self.sw_down:
            self.sw_down = False
            if self.over_sw(pos):
                self.on_switch()
        elif self._press is not None:
            if self._dragging:
                self.save_pos()
            self._press, self._dragging = None, False
        self.update()

    def mouseDoubleClickEvent(self, e):
        pos = e.position()
        if self.pill_rect().contains(pos) and not self.over_btn(pos) and not self.over_sw(pos):
            self._press, self._dragging = None, False
            scr = QtGui.QGuiApplication.screenAt(self.pos() + QtCore.QPoint(self.width() // 2, self.M)) \
                or self.cur_screen
            self.cur_screen = scr
            self.move(self.home_pos(scr))
            self.save_pos()

    # -------------------------------------------------------------------- paint
    def draw_switch(self, p, now):
        """Tiny row of monitors; a filled one marks the screen being recorded and slides on switch."""
        vm = self.vm
        rect = self.sw_rect()
        n = max(2, min(4, len(vm["displays"])))
        active = vm["can_switch"]
        bg = 60 if self.sw_down else (34 if self.sw_hover else 16)
        p.setPen(Qt.NoPen)
        p.setBrush(QtGui.QColor(255, 255, 255, bg if active else 8))
        p.drawRoundedRect(rect, 8, 8)
        mw, mh, gap = 9.0, 6.6, 3.4
        total = n * mw + (n - 1) * gap
        x0 = rect.center().x() - total / 2
        y0 = rect.center().y() - mh / 2 - 1.2
        base = 235 if active else 90
        # outlines of every monitor, each with a little stand
        p.setBrush(Qt.NoBrush)
        for i in range(n):
            x = x0 + i * (mw + gap)
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, int(base * 0.62)), 1.2))
            p.drawRoundedRect(QRectF(x, y0, mw, mh), 1.8, 1.8)
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, int(base * 0.62)), 1.2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x + mw / 2 - 2, y0 + mh + 2.2), QPointF(x + mw / 2 + 2, y0 + mh + 2.2))
        # the recorded one: a filled monitor that glides to the new position
        pos = max(-0.25, min(n - 0.75, self.sw_pos))
        fx = x0 + pos * (mw + gap)
        p.setPen(Qt.NoPen)
        p.setBrush(QtGui.QColor(255, 255, 255, base))
        p.drawRoundedRect(QRectF(fx, y0, mw, mh), 1.8, 1.8)

    def paintEvent(self, _e):
        prog = max(0.0, min(1.0, self.appear))
        if prog <= 0.0:
            return
        p = QtGui.QPainter(self)
        p.setRenderHints(QtGui.QPainter.Antialiasing | QtGui.QPainter.TextAntialiasing
                         | QtGui.QPainter.SmoothPixmapTransform)
        now = time.time()
        vm = self.vm
        kind = vm["kind"]
        pulse = 0.5 + 0.5 * math.sin(now * 2 * math.pi / 1.4)          # 1.4 s breathing

        # --- spring in / ease out
        if self.hiding:
            scale = 0.80 + 0.20 * prog
        else:
            scale = 0.55 + 0.45 * QtCore.QEasingCurve(QtCore.QEasingCurve.OutBack).valueForProgress(prog)
        r = self.pill_rect()
        p.translate(r.center().x(), r.center().y() + (1 - prog) * -14)
        p.scale(scale, scale)
        p.translate(-r.center().x(), -r.center().y())
        p.setOpacity(min(1.0, prog * 1.6))

        # --- glow while recording
        if kind in ("rec", "pending"):
            base = 26 + 30 * pulse
            col = RED if kind == "rec" else AMBER
            for i in range(1, 6):
                p.setPen(Qt.NoPen)
                p.setBrush(with_alpha(col, base / (i * 1.5)))
                p.drawRoundedRect(r.adjusted(-i * 2.2, -i * 2.2, i * 2.2, i * 2.2),
                                  self.H / 2 + i * 2.2, self.H / 2 + i * 2.2)

        # --- body
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 34), 1))
        p.setBrush(QtGui.QColor(0, 0, 0, 252))
        p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), self.H / 2, self.H / 2)
        # soft top highlight
        grad = QtGui.QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + self.H * 0.6))
        grad.setColorAt(0, QtGui.QColor(255, 255, 255, 20))
        grad.setColorAt(1, QtGui.QColor(255, 255, 255, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawRoundedRect(r.adjusted(1, 1, -1, -1), self.H / 2, self.H / 2)

        cy = r.center().y()
        x = r.left() + self.PAD

        # --- status dot
        dot = vm["dot"]
        dc = QPointF(x + 5, cy)
        if kind == "rec":
            p.setBrush(with_alpha(dot, 70 * pulse))
            p.drawEllipse(dc, 5 + 3.5 * pulse, 5 + 3.5 * pulse)
        elif kind in ("pending", "paused"):
            p.setBrush(with_alpha(dot, 60 + 50 * pulse))
            p.drawEllipse(dc, 8, 8)
        p.setBrush(dot if kind != "rec" else with_alpha(dot, 215 + 40 * pulse))
        p.drawEllipse(dc, 5, 5)
        x += 10 + 11

        # --- main text (timer uses fixed-width digits so it never jitters)
        p.setFont(self.font_main)
        text_col = {"offline": DIM, "idle": WHITE, "paused": AMBER}.get(kind, WHITE)
        p.setPen(text_col)
        if vm["timer"]:
            tx = x
            for ch in vm["text"]:
                w = self.colon_w if ch == ":" else self.digit_w
                p.drawText(QRectF(tx, cy - 12, w, 24), Qt.AlignVCenter | Qt.AlignHCenter, ch)   # centred in its cell
                tx += w
        else:
            p.drawText(QRectF(x, cy - 12, self.text_width() + 6, 24), Qt.AlignVCenter | Qt.AlignLeft,
                       vm["text"])

        # --- expanded content: free space (or the "Screen N" toast) + hotkey chip
        cw = self.compact_width()
        ex = self.extra_width()
        e = max(0.0, min(1.0, (self.w_cur - cw) / max(1.0, ex - 8)))
        if e > 0.02:
            p.setOpacity(min(1.0, prog * 1.6) * e)
            edge = self.sw_rect().left() if vm["multi"] else self.btn_center().x() - self.BTN / 2
            chip = QRectF(edge - 10 - 26, cy - 9, 26, 18)
            p.setPen(QtGui.QPen(FAINT, 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(chip, 5, 5)
            p.setFont(self.font_small)
            p.setPen(DIM if self.hotkey_ok else AMBER)
            p.drawText(chip, Qt.AlignCenter, HOTKEY_LABEL)
            toast = self.toast[0] if self.toast[1] > now else ""
            label = toast or vm["free"]
            if label:
                p.setPen(WHITE if toast else DIM)
                lw = self.fms.horizontalAdvance(label)
                p.drawText(QRectF(chip.left() - 8 - lw - 4, cy - 10, lw + 6, 20),
                           Qt.AlignVCenter | Qt.AlignRight, label)
            p.setOpacity(min(1.0, prog * 1.6))

        # --- display switcher
        if vm["multi"]:
            self.draw_switch(p, now)

        # --- round record / stop button
        c = self.btn_center()
        enabled = vm["enabled"]
        press = self.btn_down
        k = 0.92 if press else (1.06 if self.btn_hover else 1.0)
        p.save()
        p.translate(c)
        p.scale(k, k)
        ring = QtGui.QColor(255, 255, 255, 230 if enabled and self.btn_hover else (170 if enabled else 60))
        p.setBrush(Qt.NoBrush)
        p.setPen(QtGui.QPen(ring, 2))
        p.drawEllipse(QPointF(0, 0), self.BTN / 2 - 1, self.BTN / 2 - 1)
        p.setPen(Qt.NoPen)
        if vm["btn"] == "stop":
            p.setBrush(RED)
            p.drawRoundedRect(QRectF(-5.5, -5.5, 11, 11), 3, 3)
        elif vm["btn"] == "spin":
            pen = QtGui.QPen(AMBER, 2.4)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawArc(QRectF(-6.5, -6.5, 13, 13), int(-now * 360 * 1.1 * 16) % (360 * 16), 110 * 16)
        else:
            p.setBrush(RED if enabled else QtGui.QColor(90, 90, 94))
            p.drawEllipse(QPointF(0, 0), 8.2, 8.2)
        p.restore()
        p.end()


def single_instance():
    """Return a handle that must stay referenced, or None if another HUD is already running."""
    if IS_WIN:
        handle = kernel32.CreateMutexW(None, False, "Local\\OBS_Recording_HUD_singleton")
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return handle
    lock = QtCore.QLockFile(os.path.join(tempfile.gettempdir(), "obs_recording_hud.lock"))
    return lock if lock.tryLock(0) else None


if __name__ == "__main__":
    if sys.platform.startswith("linux") and "QT_QPA_PLATFORM" not in os.environ and os.environ.get("DISPLAY"):
        os.environ["QT_QPA_PLATFORM"] = "xcb"   # XWayland: a Wayland-native window can't be positioned or kept on top
    _mutex = single_instance()
    if _mutex is None:
        sys.exit(0)
    app = QtWidgets.QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)        # hiding the pill must not end the app
    threading.Thread(target=obs_worker, daemon=True).start()
    threading.Thread(target=hotkey_thread, daemon=True).start()
    island = Island()
    sys.exit(app.exec())

