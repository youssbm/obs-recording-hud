"""QA for the display switcher, on the real two-screen setup."""
import os as _os
_HERE = _os.path.dirname(_os.path.abspath(__file__))
_ROOT = _os.path.dirname(_HERE)
import sys, time, json, os, subprocess
sys.path.insert(0, _HERE)
from qa_lib import *
from PIL import Image

SRC = _os.path.join(_ROOT, "obs_hud.py")
SRC = os.environ.get("HUD_SRC", SRC)
POSF = os.path.join(os.path.dirname(SRC), "obs_hud_pos.json")
DBG = os.path.expandvars(r"%TEMP%\obs_hud_debug.json")
VID = os.path.expandvars(r"%USERPROFILE%\Videos")
FF = __import__("imageio_ffmpeg").get_ffmpeg_exe()
res = []
def check(name, ok, info=""):
    res.append((name, ok)); print(("PASS " if ok else "FAIL ") + name, "" if ok else info)

def dbg():
    for _ in range(10):
        try: return json.load(open(DBG))
        except Exception: time.sleep(0.05)
def launch(capturable=True, wait=5.0):
    env = dict(os.environ); env["OBS_HUD_DEBUG"] = "1"
    if capturable: env["OBS_HUD_CAPTURABLE"] = "1"
    else: env.pop("OBS_HUD_CAPTURABLE", None)
    if os.path.exists(DBG): os.remove(DBG)
    subprocess.Popen([r"C:\Python313\pythonw.exe", SRC], env=env); time.sleep(wait)
def kill_all():
    subprocess.run(["powershell", "-NoProfile", "-c", "Get-CimInstance Win32_Process | Where-Object {$_.Name -like 'python*' -and $_.CommandLine -like '*obs_hud.py*'} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], capture_output=True); time.sleep(0.6)
def scene(): return cl.get_current_program_scene().current_program_scene_name
def centered_on_screen(d):
    g, dpr = d["screen_geo"], d["screen_dpr"]
    want = g[0] + g[2] * dpr / 2
    return abs((d["win"][0] + d["win"][2]) / 2 - want) <= 3
def settled(): d = dbg(); return d["appear"] == 1.0 and d["visible"]
def vids(): return set(os.listdir(VID))

before_vids = vids()
cl = client()
if cl.get_record_status().output_active: cl.stop_record(); time.sleep(2)
cl.set_current_program_scene(SCENE1); time.sleep(0.6)
kill_all()
if os.path.exists(POSF): os.remove(POSF)
launch()

d = dbg()
check("M1 two displays detected, switcher shown", d["multi"] and d["n_displays"] == 2 and d["can_switch"], d)
check("M2 starts on the recorded (built-in) screen, centred", d["screen"] == r"\\.\DISPLAY1" and centered_on_screen(d), (d["screen"], d["win"]))
check("M2b switcher highlights display 1", d["active_idx"] == 0 and d["sw_pos"] == 0.0, (d["active_idx"], d["sw_pos"]))
check("M2c compact pill still small with the switcher (<200 logical px)", d["compact"] < 200, d["compact"])

# --- aiming at the switcher must not expand the pill (controls would run away)
u.SetCursorPos(10, 700); time.sleep(0.5)
move = lambda x, y: [u.SetCursorPos(int(x), int(y)), time.sleep(0.03), wiggle()]
sx, sy = d["sw"]
for i in range(1, 9):
    u.SetCursorPos(int(10 + (sx - 10) * i / 8), int(700 + (sy - 700) * i / 8)); time.sleep(0.03)
wiggle(); time.sleep(1.0); d = dbg()
check("M3 aiming at switcher: highlights, does not expand", d["sw_hover"] and not d["expand"] and abs(d["sw"][0] - sx) < 2, (d["sw_hover"], d["expand"]))

# --- real click on the switcher -> OBS switches scene, pill follows to the other screen
ok = click_until(lambda: dbg()["sw"], lambda: scene() == SCENE2)
check("M4a click on switcher switches OBS to the other display", bool(ok), scene())
ok = wait_for(lambda: dbg()["screen"] == SCREEN2 and settled(), 5)
d = dbg()
check("M4b pill followed to the other screen and finished animating", bool(ok), (d["screen"], d["appear"]))
check("M4c pill centred on the other screen", centered_on_screen(d), (d["win"], d["screen_geo"], d["screen_dpr"]))
check("M4d switcher now highlights display 2, 'Screen 2' toast", d["active_idx"] == 1 and d["toast"] == "Screen 2", (d["active_idx"], d["toast"]))
time.sleep(1.2); d = dbg()
check("M4e icon fill glided to the second monitor", abs(d["sw_pos"] - 1.0) < 0.05, d["sw_pos"])

# --- real click on the other screen (different DPI) switches back
u.SetCursorPos(2900, 600); time.sleep(0.4)
wait_for(lambda: (not dbg()["flash"]) and abs(dbg()["w"] - dbg()["compact"]) < 1, 6)   # wait until the pill rests
ok = click_until(lambda: dbg()["sw"], lambda: scene() == SCENE1)
check("M5a click on the 125%-scaled screen works and switches back", bool(ok), scene())
ok = wait_for(lambda: dbg()["screen"] == r"\\.\DISPLAY1" and settled(), 5)
check("M5b pill returned to the built-in screen, centred", bool(ok) and centered_on_screen(dbg()), dbg()["screen"])

# --- switching from OBS itself (hotkey / UI / API) is followed too
cl.set_current_program_scene(SCENE2)
check("M6a external scene change: pill follows to screen 2", bool(wait_for(lambda: dbg()["screen"] == SCREEN2 and settled() and dbg()["active_idx"] == 1, 6)), dbg()["screen"])
cl.set_current_program_scene(SCENE1)
check("M6b ... and back to screen 1", bool(wait_for(lambda: dbg()["screen"] == r"\\.\DISPLAY1" and settled() and dbg()["active_idx"] == 0, 6)), dbg()["screen"])

# --- F9 hidden: a switch must not pop it back up
key(0x78); time.sleep(1.0)
cl.set_current_program_scene(SCENE2); time.sleep(2.5); d = dbg()
check("M7a hidden pill stays hidden across a switch", (not d["visible"]) and d["want"] is False, d)
key(0x78); time.sleep(1.2); d = dbg()
check("M7b F9 shows it on the screen now being recorded", d["visible"] and d["screen"] == SCREEN2 and centered_on_screen(d), (d["screen"], d["visible"]))
cl.set_current_program_scene(SCENE1); wait_for(lambda: dbg()["screen"] == r"\\.\DISPLAY1" and settled(), 6)

# --- per-screen remembered position: drag on screen 2, switch away and back
cl.set_current_program_scene(SCENE2); wait_for(lambda: dbg()["screen"] == SCREEN2 and settled(), 6); time.sleep(0.8)
d = dbg(); pl, pt, pr, pb = d["pill"]; gx, gy = pl + 30, (pt + pb) / 2
u.SetCursorPos(int(gx), int(gy)); time.sleep(0.2); wiggle(); time.sleep(0.2)
u.mouse_event(2, 0, 0, 0, 0); time.sleep(0.1)
for i in range(1, 13):
    u.SetCursorPos(int(gx - 10 * i), int(gy + 8 * i)); time.sleep(0.03)
u.mouse_event(4, 0, 0, 0, 0); time.sleep(0.6)
moved = dbg()["win"]
check("M8a drag works on the second screen (mixed DPI)", moved[0] < d["win"][0] - 60 and moved[1] > d["win"][1] + 50, (d["win"], moved))
u.SetCursorPos(10, 700)
cl.set_current_program_scene(SCENE1); wait_for(lambda: dbg()["screen"] == r"\\.\DISPLAY1" and settled(), 6); time.sleep(0.5)
check("M8b built-in screen's pill unaffected (still centred)", centered_on_screen(dbg()), dbg()["win"])
cl.set_current_program_scene(SCENE2); wait_for(lambda: dbg()["screen"] == SCREEN2 and settled(), 6); time.sleep(0.5)
back = dbg()["win"]
check("M8c screen 2's custom position remembered after round trip", abs(back[0] - moved[0]) <= 3 and abs(back[1] - moved[1]) <= 3, (moved, back))
# double-click recentres it on that screen
d = dbg(); px, py = d["pill"][0] + 40, (d["pill"][1] + d["pill"][3]) / 2
u.SetCursorPos(int(px), int(py)); time.sleep(0.3); wiggle(); time.sleep(0.3)
u.mouse_event(2, 0, 0, 0, 0); u.mouse_event(4, 0, 0, 0, 0); time.sleep(0.08); u.mouse_event(2, 0, 0, 0, 0); u.mouse_event(4, 0, 0, 0, 0)
time.sleep(0.8)
check("M8d double-click recentres on screen 2", centered_on_screen(dbg()) and not os.path.exists(POSF), (dbg()["win"], os.path.exists(POSF)))
u.SetCursorPos(10, 700)

# --- auto-expansion never moves the controls out from under the cursor
cl.set_current_program_scene(SCENE1); wait_for(lambda: dbg()["screen"] == r"\\.\DISPLAY1" and settled(), 6)
wait_for(lambda: (not dbg()["flash"]) and abs(dbg()["w"] - dbg()["compact"]) < 1, 6)
u.SetCursorPos(10, 700); time.sleep(0.4)
cl.start_record(); wait_for(lambda: cl.get_record_status().output_active, 8)
check("F1 state change with cursor away: pill auto-expands", bool(wait_for(lambda: dbg()["flash"] and dbg()["w"] > dbg()["compact"] + 40, 3)), dbg()["w"])
# park the cursor on the expanded pill, let the flash run out: it must stay open
d = dbg(); pl, pt, pr, pb = d["pill"]
for i in range(1, 9):
    u.SetCursorPos(int(10 + ((pl + 40) - 10) * i / 8), int(700 + (((pt + pb) / 2) - 700) * i / 8)); time.sleep(0.03)
wiggle(); time.sleep(3.2); d = dbg()
check("F2 flash ends while cursor is on the pill -> stays expanded (buttons don't slide away)", d["hover"] and d["w"] > d["compact"] + 40 and not d["flash"], (d["w"], d["compact"], d["hover"], d["flash"]))
move_away = lambda: [u.SetCursorPos(10, 700), time.sleep(0.2), wiggle()]
move_away(); time.sleep(1.0); d = dbg()
check("F3 leaving collapses it", abs(d["w"] - d["compact"]) < 2, (d["w"], d["compact"]))
# a state change caused by clicking (cursor on the button) must not expand under the cursor
d = dbg(); bx, by = d["btn"]
u.SetCursorPos(int(bx), int(by)); time.sleep(0.3); wiggle(); time.sleep(0.3)
click(bx, by)
wait_for(lambda: not cl.get_record_status().output_active, 8); time.sleep(1.2); d = dbg()
check("F4 click on Stop with cursor on it: pill stays compact, button stays under cursor", abs(d["w"] - d["compact"]) < 2 and abs(d["btn"][0] - bx) < 2, (d["w"], d["compact"], d["btn"][0], bx))
move_away(); time.sleep(3.0)

# --- restart while recording screen 2: pill must open on screen 2 (not flash on screen 1)
kill_all(); cl.set_current_program_scene(SCENE2); time.sleep(0.6); launch(wait=5.0); d = dbg()
check("M9 HUD started while screen 2 is recorded opens there", d["screen"] == SCREEN2 and centered_on_screen(d) and d["active_idx"] == 1, (d["screen"], d["active_idx"]))

# --- switching DURING a recording (default mode: pill excluded from the recording)
kill_all(); cl.set_current_program_scene(SCENE1); time.sleep(0.6)
mid_before = vids()
launch(capturable=False, wait=5.0)
d = dbg(); bx, by = d["btn"]
click(bx, by)
check("M10a recording started from the pill", bool(wait_for(lambda: cl.get_record_status().output_active, 8)))
time.sleep(4.5)
d = dbg(); sx, sy = d["sw"]
u.SetCursorPos(10, 700); time.sleep(0.3)
check("M10b mid-recording switch changes scene", click_until(lambda: dbg()["sw"], lambda: scene() == SCENE2), scene())
check("M10c recording kept going (no stop/restart)", cl.get_record_status().output_active)
ok = wait_for(lambda: dbg()["screen"] == SCREEN2 and settled(), 5)
check("M10d pill followed to screen 2 mid-recording", bool(ok), dbg()["screen"])
check("M10e still shows RECORDING with timer on screen 2", dbg()["kind"] == "rec", dbg()["kind"])
time.sleep(4.5)
# switch back mid-recording using the pill on screen 2
u.SetCursorPos(2900, 600); time.sleep(0.2)
check("M10f switch back mid-recording", click_until(lambda: dbg()["sw"], lambda: scene() == SCENE1), scene())
ok = wait_for(lambda: dbg()["screen"] == r"\\.\DISPLAY1" and settled(), 5)
check("M10g pill back on screen 1", bool(ok), dbg()["screen"])
time.sleep(3.5)
path = cl.stop_record().output_path.replace("/", "\\")
check("M10h stop -> exactly one new recording file", len([f for f in vids() - mid_before if f.endswith(".mkv")]) == 1, vids() - mid_before)
time.sleep(2)
out = []
for tag, ts in (("a_screen1", 2.0), ("b_screen2", 7.5), ("c_screen1", 12.5)):
    png = os.path.join(OUT, f"mid_{tag}.png")
    subprocess.run([FF, "-y", "-loglevel", "error", "-ss", str(ts), "-i", path, "-frames:v", "1", png])
    out.append(png)
print("frames:", out)
kill_all()
cl.set_current_program_scene(SCENE1)
for f in vids() - before_vids:
    if f.endswith(".mkv"): os.remove(os.path.join(VID, f))
import qa_lib
print("cursor interference events:", len(qa_lib.INTERFERED), qa_lib.INTERFERED[:5], "| click retries needed:", qa_lib.RETRIES)
print(f"\n{sum(ok for _, ok in res)}/{len(res)} passed")


