"""QA for the Qt island HUD. Drives it with real mouse/keyboard input; reads state from the debug dump."""
import os as _os
_HERE = _os.path.dirname(_os.path.abspath(__file__))
_ROOT = _os.path.dirname(_HERE)
import sys, time, json, os, subprocess
sys.path.insert(0, _HERE)
import qa_lib
from qa_lib import *

DEV = _os.path.join(_ROOT, "obs_hud.py")
SRC = os.environ.get("HUD_SRC", DEV)
POSF = os.path.join(os.path.dirname(SRC), "obs_hud_pos.json")
DBG = os.path.expandvars(r"%TEMP%\obs_hud_debug.json")
VID = os.path.expandvars(r"%USERPROFILE%\Videos")
FF = __import__("imageio_ffmpeg").get_ffmpeg_exe()
res = []
def check(name, ok, info=""):
    res.append((name, ok)); print(("PASS " if ok else "FAIL ") + name, info if not ok else "")

def dbg():
    for _ in range(10):
        try: return json.load(open(DBG))
        except Exception: time.sleep(0.05)
def launch(capturable=True, wait=4.0):
    env = dict(os.environ); env["OBS_HUD_DEBUG"] = "1"
    if capturable: env["OBS_HUD_CAPTURABLE"] = "1"
    else: env.pop("OBS_HUD_CAPTURABLE", None)
    if os.path.exists(DBG): os.remove(DBG)
    p = subprocess.Popen([r"C:\Python313\pythonw.exe", SRC], env=env); time.sleep(wait); return p
def kill_all():
    out = subprocess.run(["powershell", "-NoProfile", "-c",
        "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object {$_.CommandLine -like '*obs_hud.py*'} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], capture_output=True)
    time.sleep(0.6)
def kind(): return dbg()["kind"]
def move_smooth(x, y, steps=8):
    cx, cy = ctypes.wintypes.POINT(), None
    pt = wt.POINT(); u.GetCursorPos(ctypes.byref(pt))
    for i in range(1, steps + 1):
        u.SetCursorPos(int(pt.x + (x - pt.x) * i / steps), int(pt.y + (y - pt.y) * i / steps)); time.sleep(0.03)
    wiggle()
def vids(): return set(os.listdir(VID))

before_vids = vids()
kill_all()
cl = client()
if cl.get_record_status().output_active: cl.stop_record(); time.sleep(2)
if os.path.exists(POSF): os.remove(POSF)

# ---------- launch / placement / single instance
p = launch()
d = dbg()
check("T1 HUD visible, animation finished (appear=1)", d["visible"] and d["appear"] == 1.0, d)
win_cx = (d["win"][0] + d["win"][2]) / 2
check("T2 horizontally centred on primary screen (webcam side)", abs(win_cx - d["screen_center_x"]) <= 2, (win_cx, d["screen_center_x"]))
check("T3 pill hugs the top edge (gap 5-20 px)", 5 <= d["pill"][1] <= 20, d["pill"])
p2 = launch(wait=2)
check("T4 single instance", len(hud_pids()) == 1, hud_pids())
check("T5 idle state when OBS idle", kind() == "idle", dbg()["text"])
check("T5b compact width small (<200 logical px, incl. switcher)", dbg()["w"] < 200, dbg()["w"])

# ---------- F9
key(0x78); time.sleep(0.9); d = dbg()
check("T6a F9 hides (animated, then window hidden)", (not d["visible"]) and d["appear"] == 0.0, d)
key(0x78); time.sleep(1.0); d = dbg()
check("T6b F9 shows (spring finished)", d["visible"] and d["appear"] == 1.0, d)
for _ in range(3): key(0x78); time.sleep(0.12)
time.sleep(1.0)
check("T6c rapid F9 x3 ends hidden, no stuck half-state", (not dbg()["visible"]) and dbg()["appear"] == 0.0, dbg())
key(0x78); time.sleep(1.0)
check("T6d visible again", dbg()["visible"] and dbg()["appear"] == 1.0)

# ---------- hover expansion
u.SetCursorPos(10, 700); time.sleep(0.8)
d = dbg(); pl, pt, pr, pb = d["pill"]
move_smooth(pl + 40, (pt + pb) / 2); time.sleep(1.0); d = dbg()
class _P(ctypes.Structure): _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
_c = _P(); u.GetCursorPos(ctypes.byref(_c)); _w = u.WindowFromPoint(_c)
_b = ctypes.create_unicode_buffer(100); u.GetWindowTextW(_w, _b, 100); _cl = ctypes.create_unicode_buffer(100); u.GetClassNameW(_w, _cl, 100)
print("   [diag] cursor", (_c.x, _c.y), "window under cursor:", _w, repr(_b.value), _cl.value, "| hud hwnd", hud_windows()[0][0] if hud_windows() else None, "| pill", [round(v) for v in d["pill"]])
check("T7a resting on the pill expands it", d["expand"] and d["w"] > d["compact"] + 40, (d["w"], d["compact"], d["expand"]))
check("T7b expanded pill shows free space", d["free"].endswith("GB free"), d["free"])
move_smooth(10, 700); time.sleep(1.0); d = dbg()
check("T7c leaving collapses it again", (not d["hover"]) and abs(d["w"] - d["compact"]) < 2, (d["w"], d["compact"]))

# ---------- real click: record -> pending -> recording
d = dbg(); bx, by = d["btn"]
move_smooth(bx, by); time.sleep(1.0)
check("T8a aiming at the button highlights it and does NOT expand (button must not run away)", dbg()["btn_hover"] and not dbg()["expand"] and abs(dbg()["btn"][0] - bx) < 2, dbg())
fg_before = fg()
click(bx, by)
t0 = time.time(); seen_pending = False
while time.time() - t0 < 1.5:
    if kind() == "pending": seen_pending = True; break
    time.sleep(0.05)
check("T8b click shows 'Starting…' pending state", seen_pending, kind())
started = wait_for(lambda: cl.get_record_status().output_active, 8)
check("T8c click started a real OBS recording", bool(started))
check("T8d focus not stolen by the click", fg()[0] == fg_before[0], (fg_before, fg()))
check("T8e HUD switches to recording state", bool(wait_for(lambda: kind() == "rec", 4)), kind())
time.sleep(3.2)
t1 = dbg()["text"]; time.sleep(1.3); t2 = dbg()["text"]
check("T8f timer is counting", t1 != t2 and t2 > t1, (t1, t2))
move_smooth(10, 700); time.sleep(1.0)
check("T8g flash-expanded on arrival, collapses after ~2.4s", (not dbg()["flash"]) and abs(dbg()["w"] - dbg()["compact"]) < 2, (dbg()["w"], dbg()["compact"]))

# ---------- click Stop
move_smooth(10, 700); time.sleep(0.3)
d = dbg(); click(d["btn"][0], d["btn"][1])
check("T9a click on Stop stops OBS", bool(wait_for(lambda: not cl.get_record_status().output_active, 8)))
check("T9b HUD returns to idle", bool(wait_for(lambda: kind() == "idle", 4)), kind())

# ---------- external control reflected
cl.start_record(); wait_for(lambda: cl.get_record_status().output_active, 8)
check("T10a external start reflected", bool(wait_for(lambda: kind() == "rec", 4)), kind())
try:
    cl.pause_record(); ok = wait_for(lambda: kind() == "paused", 4)
    check("T10b external pause reflected", bool(ok), kind())
    cl.resume_record(); wait_for(lambda: kind() == "rec", 4)
except Exception as ex:
    check("T10b external pause reflected", False, str(ex))
path = cl.stop_record().output_path.replace("/", "\\")
check("T10c external stop reflected", bool(wait_for(lambda: kind() == "idle", 4)), kind())

# ---------- drag / persistence / recenter
time.sleep(3)
d = dbg(); pl, pt, pr, pb = d["pill"]; gx, gy = pl + 30, (pt + pb) / 2
u.SetCursorPos(int(gx), int(gy)); time.sleep(0.2); wiggle(); time.sleep(0.2)
u.mouse_event(2, 0, 0, 0, 0); time.sleep(0.1)
for i in range(1, 13):
    u.SetCursorPos(int(gx - 30 * i), int(gy + 15 * i)); time.sleep(0.03)
u.mouse_event(4, 0, 0, 0, 0); time.sleep(0.6)
d2 = dbg()
check("T11a drag moved the window by the mouse delta", abs((d["win"][0] - d2["win"][0]) - 360) < 12 and abs((d2["win"][1] - d["win"][1]) - 180) < 12, (d["win"], d2["win"]))
check("T11b position saved", os.path.exists(POSF), "")
kill_all(); p = launch()
check("T11c position restored after restart", abs(dbg()["win"][0] - d2["win"][0]) <= 2 and abs(dbg()["win"][1] - d2["win"][1]) <= 2, (dbg()["win"], d2["win"]))
d = dbg(); px, py = (d["pill"][0] + 40, (d["pill"][1] + d["pill"][3]) / 2)
u.SetCursorPos(int(px), int(py)); time.sleep(0.3); wiggle(); time.sleep(0.3)
u.mouse_event(2, 0, 0, 0, 0); u.mouse_event(4, 0, 0, 0, 0); time.sleep(0.08); u.mouse_event(2, 0, 0, 0, 0); u.mouse_event(4, 0, 0, 0, 0)
time.sleep(0.8); d = dbg(); wc = (d["win"][0] + d["win"][2]) / 2
check("T11d double-click recentres on screen", abs(wc - d["screen_center_x"]) <= 2 and not os.path.exists(POSF), (wc, d["screen_center_x"]))

# ---------- off-screen saved position
kill_all(); json.dump({"pos": {"0,0": [99999, -9999]}}, open(POSF, "w")); p = launch()
d = dbg(); wc = (d["win"][0] + d["win"][2]) / 2
check("T12 off-screen saved position falls back to centre", abs(wc - d["screen_center_x"]) <= 2, (wc, d["screen_center_x"]))
kill_all(); os.remove(POSF); p = launch()

# ---------- topmost
class PT(ctypes.Structure): _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
d = dbg(); cx, cy = int((d["pill"][0] + d["pill"][2]) / 2), int((d["pill"][1] + d["pill"][3]) / 2)
hw = hud_windows()[0][0]
u.SetWindowPos(hw, ctypes.c_void_p(1), 0, 0, 0, 0, 0x13); time.sleep(2.8)
top = u.WindowFromPoint(PT(cx, cy)); root = u.GetAncestor(top, 2)
check("T13 HUD re-raises itself after being pushed to bottom", hw in (top, root), (hw, top, root))

# ---------- recording exclusion (real OBS recording, frame extracted)
def rec_frame(tag):
    cl.start_record(); wait_for(lambda: cl.get_record_status().output_active, 8); time.sleep(4)
    pth = cl.stop_record().output_path.replace("/", "\\")
    wait_for(lambda: not cl.get_record_status().output_active, 8); time.sleep(1.5)
    png = os.path.join(OUT, f"cap_{tag}.png")
    subprocess.run([FF, "-y", "-loglevel", "error", "-sseof", "-1", "-i", pth, "-frames:v", "1", png])
    return png
kill_all(); p = launch(capturable=True); png_a = rec_frame("capturable")
kill_all(); p = launch(capturable=False)
check("T14 pre: default-mode HUD is on screen", dbg()["visible"])
png_b = rec_frame("default")
kill_all()
print("frames:", png_a, png_b)

# ---------- cleanup: only delete what this run created
for f in vids() - before_vids:
    if f.endswith(".mkv"): os.remove(os.path.join(VID, f))
print(f"\n{sum(ok for _, ok in res)}/{len(res)} passed")

