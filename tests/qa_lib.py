import os as _os
_HERE = _os.path.dirname(_os.path.abspath(__file__))
_ROOT = _os.path.dirname(_HERE)
import ctypes, ctypes.wintypes as wt, json, os, subprocess, time
u = ctypes.windll.user32
u.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # per-monitor v2: coordinates are real pixels on every screen
from PIL import ImageGrab
import obsws_python as obs

HUD = os.environ.get("HUD_SRC", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "obs_hud.py"))
OUT = os.path.expandvars(r"%TEMP%")

def cfg():
    return json.load(open(os.path.expandvars(r"%APPDATA%\obs-studio\plugin_config\obs-websocket\config.json")))

def client():
    c = cfg()
    return obs.ReqClient(host="127.0.0.1", port=c["server_port"], password=c["server_password"], timeout=3)

def hud_windows():
    found = []
    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(h, l):
        b = ctypes.create_unicode_buffer(64); u.GetWindowTextW(h, b, 64)
        if b.value == "OBS HUD":
            r = wt.RECT(); u.GetWindowRect(h, ctypes.byref(r))
            found.append((h, bool(u.IsWindowVisible(h)), (r.left, r.top, r.right, r.bottom)))
        return True
    u.EnumWindows(cb, 0)
    return found

def fg():
    h = u.GetForegroundWindow(); b = ctypes.create_unicode_buffer(128); u.GetWindowTextW(h, b, 128)
    return h, b.value

def start_hud(capturable=True, wait=3.0):
    env = dict(os.environ)
    if capturable: env["OBS_HUD_CAPTURABLE"] = "1"
    else: env.pop("OBS_HUD_CAPTURABLE", None)
    p = subprocess.Popen([r"C:\Python313\pythonw.exe", HUD], env=env)
    time.sleep(wait)
    return p

def hud_pids():
    out = subprocess.run(["powershell", "-NoProfile", "-c",
        "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object {$_.CommandLine -like '*obs_hud.py*'} | Select-Object -ExpandProperty ProcessId"],
        capture_output=True, text=True).stdout.split()
    return [int(x) for x in out]

def kill_huds():
    for pid in hud_pids():
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    time.sleep(0.5)

def shot(name, rect=None, pad=0):
    if rect is None:
        w = hud_windows()[0]; rect = w[2]
    l, t, r, b = rect
    im = ImageGrab.grab(bbox=(l - pad, t - pad, r + pad, b + pad), all_screens=True)
    path = os.path.join(OUT, name + ".png"); im.save(path); return im, path

def key(vk):
    u.keybd_event(vk, 0, 0, 0); time.sleep(0.05); u.keybd_event(vk, 0, 2, 0)

def wiggle():
    """a tiny *relative* move, so Windows delivers a real WM_MOUSEMOVE (SetCursorPos alone doesn't)"""
    for dx in (3, 3, -3, -3):                 # a few small relative steps, like a real hand
        u.mouse_event(1, dx, 0, 0, 0); time.sleep(0.04)

# Machine-specific names used by the UI tests. Override with environment variables for another setup.
SCENE1 = os.environ.get("HUD_TEST_SCENE1", "main screen")      # OBS scene that captures screen 1 (the primary)
SCENE2 = os.environ.get("HUD_TEST_SCENE2", "second screen")    # OBS scene that captures screen 2
def _detect_screen2():
    """Qt name of the first non-primary screen (QScreen.name()); '' if there is only one screen."""
    try:
        from PySide6 import QtGui
        QtGui.QGuiApplication.instance() or QtGui.QGuiApplication([])
        prim = QtGui.QGuiApplication.primaryScreen()
        others = [s.name() for s in QtGui.QGuiApplication.screens() if s != prim]
        return others[0] if others else ""
    except Exception:
        return ""


SCREEN2 = os.environ.get("HUD_TEST_SCREEN2") or _detect_screen2()   # Qt name of screen 2

INTERFERED = []      # times the cursor was NOT where the harness put it (someone else moved the mouse)
RETRIES = []

def cursor():
    p = wt.POINT(); u.GetCursorPos(ctypes.byref(p)); return p.x, p.y

def click_until(getpos, cond, timeout=3.0, tries=3):
    """click at getpos() and wait for cond(); retry (re-reading the position) if nothing happened."""
    for attempt in range(1, tries + 1):
        x, y = getpos(); click(x, y)
        t0 = time.time()
        while time.time() - t0 < timeout:
            if cond():
                if attempt > 1: RETRIES.append(attempt)
                return True
            time.sleep(0.1)
    RETRIES.append(-tries)
    return False

def click(x, y):
    u.SetCursorPos(int(x), int(y)); time.sleep(0.1); wiggle(); time.sleep(0.1)
    cx, cy = cursor()
    if abs(cx - int(x)) > 5 or abs(cy - int(y)) > 5:
        INTERFERED.append(((int(x), int(y)), (cx, cy)))
        u.SetCursorPos(int(x), int(y)); time.sleep(0.1)
    u.mouse_event(2, 0, 0, 0, 0); time.sleep(0.06); u.mouse_event(4, 0, 0, 0, 0)

def find_color(im, rgb, tol=40, min_px=300):
    """centroid (in image coords) of pixels near rgb, or None"""
    px = im.convert("RGB").load(); w, h = im.size
    xs = ys = n = 0
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if abs(r - rgb[0]) < tol and abs(g - rgb[1]) < tol and abs(b - rgb[2]) < tol:
                xs += x; ys += y; n += 1
    return (xs // n, ys // n, n) if n >= min_px else None

def wait_for(fn, timeout=8, step=0.25):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v: return v
        time.sleep(step)
    return None


