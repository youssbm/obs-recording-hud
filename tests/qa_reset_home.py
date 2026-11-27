"""Dragged position must reset to the default spot after F9 hide -> show."""
import os as _os
_HERE = _os.path.dirname(_os.path.abspath(__file__))
_ROOT = _os.path.dirname(_HERE)
import sys, time, json, os, subprocess
sys.path.insert(0, _HERE)
import qa_lib
from qa_lib import *
SRC = os.environ.get("HUD_SRC", _os.path.join(_ROOT, "obs_hud.py"))
POSF = os.path.join(os.path.dirname(SRC), "obs_hud_pos.json")
DBG = os.path.expandvars(r"%TEMP%\obs_hud_debug.json")
res = []
def check(name, ok, info=""):
    res.append((name, ok)); print(("PASS " if ok else "FAIL ") + name, "" if ok else info)
def dbg():
    for _ in range(10):
        try: return json.load(open(DBG))
        except Exception: time.sleep(0.05)
def kill_all():
    subprocess.run(["powershell", "-NoProfile", "-c", "Get-CimInstance Win32_Process | Where-Object {$_.Name -like 'python*' -and $_.CommandLine -like '*obs_hud.py*'} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], capture_output=True); time.sleep(0.6)
def launch():
    env = dict(os.environ); env["OBS_HUD_DEBUG"] = "1"; env["OBS_HUD_CAPTURABLE"] = "1"
    if os.path.exists(DBG): os.remove(DBG)
    subprocess.Popen([r"C:\Python313\pythonw.exe", SRC], env=env); time.sleep(5)
def centered(d):
    g, dpr = d["screen_geo"], d["screen_dpr"]
    return abs((d["win"][0] + d["win"][2]) / 2 - (g[0] + g[2] * dpr / 2)) <= 3 and abs(d["win"][1] - (g[1] * 1 + (7 - 20) * dpr)) <= 3 + abs(g[1]) * 0
DRAG_RETRIES = []
def drag(dx, dy, steps=14, _try=1):
    d = dbg(); pl, pt, pr, pb = d["pill"]; gx, gy = pl + 30, (pt + pb) / 2; before = d["win"]
    u.SetCursorPos(int(gx), int(gy)); time.sleep(0.2); wiggle(); time.sleep(0.2)
    u.mouse_event(2, 0, 0, 0, 0); time.sleep(0.1)
    for i in range(1, steps + 1):
        u.SetCursorPos(int(gx + dx * i / steps), int(gy + dy * i / steps)); time.sleep(0.03)
    u.mouse_event(4, 0, 0, 0, 0); time.sleep(0.6)
    u.SetCursorPos(10, 700); time.sleep(0.3); wiggle()
    if dbg()["win"] == before and _try < 3:
        DRAG_RETRIES.append(_try); drag(dx, dy, steps, _try + 1)
def hide_show():
    key(0x78); time.sleep(1.0); hidden = not dbg()["visible"]
    key(0x78); time.sleep(1.3); return hidden

cl = client()
if cl.get_record_status().output_active: cl.stop_record(); time.sleep(2)
cl.set_current_program_scene(SCENE1); time.sleep(0.6)
kill_all()
if os.path.exists(POSF): os.remove(POSF)
launch()
home = dbg()["win"]
check("start: pill at default spot (centred, top)", centered(dbg()), dbg()["win"])

# 1) drag, hide, show -> home (primary)
drag(-420, 260); moved = dbg()["win"]
check("1a drag moved the pill away from home", abs(moved[0] - home[0]) > 300 and abs(moved[1] - home[1]) > 150, (home, moved))
check("1b drag was saved", os.path.exists(POSF))
hidden = hide_show(); d = dbg()
check("1c F9 hide worked", hidden)
check("1d after F9 show: back at the default spot", d["visible"] and d["win"] == home, (home, d["win"]))
check("1e saved drag position forgotten", not os.path.exists(POSF))

# 2) several hide/show cycles stay at home
for i in range(3): hide_show()
check("2 stays home after repeated hide/show", dbg()["win"] == home, dbg()["win"])

# 3) dragging does NOT reset by itself (only hide/show does)
drag(-200, 120); m2 = dbg()["win"]; time.sleep(2.5)
check("3 dragged position is kept while the pill stays visible", dbg()["win"] == m2 and m2 != home, (m2, dbg()["win"]))

# 4) pill dragged onto the OTHER screen -> show returns it to the screen being recorded
d = dbg(); pl, pt, pr, pb = d["pill"]; gx, gy = pl + 30, (pt + pb) / 2
u.SetCursorPos(int(gx), int(gy)); time.sleep(0.2); wiggle(); time.sleep(0.2)
u.mouse_event(2, 0, 0, 0, 0); time.sleep(0.1)
tx, ty = 3700, 700
for i in range(1, 25):
    u.SetCursorPos(int(gx + (tx - gx) * i / 24), int(gy + (ty - gy) * i / 24)); time.sleep(0.03)
u.mouse_event(4, 0, 0, 0, 0); time.sleep(0.7)
u.SetCursorPos(10, 700); time.sleep(0.3); wiggle()
d = dbg()
check("4a pill dragged to the second screen", d["screen"] == SCREEN2, d["screen"])
hide_show(); d = dbg()
check("4b hide/show returns it to the recorded (built-in) screen, at the default spot", d["screen"] == r"\\.\DISPLAY1" and d["win"] == home, (d["screen"], d["win"]))

# 5) same on the second screen while it is the recorded one
cl.set_current_program_scene(SCENE2)
wait_for(lambda: dbg()["screen"] == SCREEN2 and dbg()["appear"] == 1.0 and dbg()["visible"], 6); time.sleep(1.0)
home2 = dbg()["win"]
check("5a on screen 2 the default spot is centred there", centered(dbg()), dbg()["win"])
drag(-250, 120); m3 = dbg()["win"]
check("5b dragged on screen 2", abs(m3[0] - home2[0]) > 150, (home2, m3))
hide_show(); d = dbg()
check("5c hide/show on screen 2 returns to its default spot", d["screen"] == SCREEN2 and d["win"] == home2, (home2, d["win"]))

# 6) hidden -> switch screens -> show lands at the new screen's default spot
drag(-250, 120)
key(0x78); time.sleep(1.0)
cl.set_current_program_scene(SCENE1); time.sleep(2.5)
key(0x78); time.sleep(1.4); d = dbg()
check("6 hide, switch screen, show -> default spot on the new screen", d["screen"] == r"\\.\DISPLAY1" and d["win"] == home, (d["screen"], d["win"]))

kill_all()
cl.set_current_program_scene(SCENE1)
if os.path.exists(POSF): os.remove(POSF)
print("interference:", len(qa_lib.INTERFERED), "| drag retries needed:", DRAG_RETRIES)
print(f"\n{sum(ok for _, ok in res)}/{len(res)} passed")


