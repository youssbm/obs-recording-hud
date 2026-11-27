"""Live test: stale monitor id -> black screen; switching through the pill repairs it.

SPECIAL PRECONDITION - do not run casually. Display Capture 2 must have been LOADED by OBS with a stale
monitor id (the stored `...&6&UID<n>` replaced by `...&2&UID<n>`). Setting it through the websocket API does
NOT work (OBS rewrites it to the primary monitor). To prepare: close OBS completely (WM_CLOSE), back up
%APPDATA%\\obs-studio\\basic\\scenes\\Untitled.json, replace the id in the file, start OBS. The test then records,
does a control switch inside OBS (expects a pure black frame), switches with the pill (expects repair + real
content) and restores both display captures to the exact listed monitor ids in `finally`.
Needs OBS + 2 screens + scenes `main screen` / `second screen`. Deletes only recordings it created."""
import os as _os
_HERE = _os.path.dirname(_os.path.abspath(__file__))
_ROOT = _os.path.dirname(_HERE)
import sys, time, json, os, subprocess
sys.path.insert(0, _HERE)
from qa_lib import *
from PIL import Image, ImageStat
SRC = os.environ.get("HUD_SRC", _os.path.join(_ROOT, "obs_hud.py"))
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
def kill_all():
    subprocess.run(["powershell", "-NoProfile", "-c", "Get-CimInstance Win32_Process | Where-Object {$_.Name -like 'python*' -and $_.CommandLine -like '*obs_hud.py*'} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], capture_output=True); time.sleep(0.6)

cl = client()
before = set(os.listdir(VID))
items = cl.get_input_properties_list_property_items("Display Capture 1", "monitor_id").property_items
good = [i["itemValue"] for i in items if SCREEN2 in i["itemName"]][0]
good1 = [i["itemValue"] for i in items if "Primary" in i["itemName"]][0]
stale = cl.get_input_settings("Display Capture 2").input_settings["monitor_id"]
assert stale != good, "precondition: Display Capture 2 must be stale"
try:
    if cl.get_record_status().output_active: cl.stop_record(); time.sleep(2)
    cl.set_current_program_scene(SCENE1); time.sleep(0.5)
    check("setup: OBS loaded Display Capture 2 with the stale id", cl.get_input_settings("Display Capture 2").input_settings["monitor_id"] == stale)
    kill_all()
    env = dict(os.environ); env["OBS_HUD_DEBUG"] = "1"
    if os.path.exists(DBG): os.remove(DBG)
    subprocess.Popen([r"C:\Python313\pythonw.exe", SRC], env=env); time.sleep(5)
    check("HUD still detects both screens with the stale id", dbg()["multi"] and dbg()["can_switch"], dbg())

    cl.start_record(); wait_for(lambda: cl.get_record_status().output_active, 8)
    t0 = time.time(); time.sleep(3.5)
    cl.set_current_program_scene(SCENE2)            # control: switching in OBS directly
    t_ctrl = time.time() - t0; time.sleep(3.5)
    check("control: stored id is still stale after a plain OBS scene switch", cl.get_input_settings("Display Capture 2").input_settings["monitor_id"] == stale)
    cl.set_current_program_scene(SCENE1); time.sleep(3.0)
    wait_for(lambda: dbg()["screen"] == r"\\.\DISPLAY1" and dbg()["appear"] == 1.0, 6)
    d = dbg(); t_pill = time.time() - t0
    click(*d["sw"])                                             # the real test: switch via the pill
    check("pill click switched to the second screen", bool(wait_for(lambda: cl.get_current_program_scene().current_program_scene_name == SCENE2, 5)))
    check("pill repaired the stale monitor id", cl.get_input_settings("Display Capture 2").input_settings["monitor_id"] == good,
          cl.get_input_settings("Display Capture 2").input_settings["monitor_id"])
    time.sleep(6.0)
    t_end = time.time() - t0
    path = cl.stop_record().output_path.replace("/", "\\")
    wait_for(lambda: not cl.get_record_status().output_active, 8); time.sleep(2)
    def frame(tag, ts):
        png = os.path.join(OUT, f"fix_{tag}.png")
        subprocess.run([FF, "-y", "-loglevel", "error", "-ss", f"{ts:.2f}", "-i", path, "-frames:v", "1", png])
        im = Image.open(png).convert("L"); return png, ImageStat.Stat(im).stddev[0], ImageStat.Stat(im).mean[0]
    # the recording starts ~2 s after start_record, so shift timestamps a little
    p_ctrl = frame("control_black", t_ctrl + 1.8)
    p_fix = frame("after_pill", t_end - 3.0)
    print("control frame (stale id, plain OBS switch): stddev=%.1f mean=%.1f" % p_ctrl[1:], "| after pill switch: stddev=%.1f mean=%.1f" % p_fix[1:])
    check("control frame is black (this is the bug you hit)", p_ctrl[1] < 3 and p_ctrl[2] < 5, p_ctrl)
    check("frame after switching with the pill shows real content", p_fix[1] > 10, p_fix)
finally:
    kill_all()
    for nm, gid in (("Display Capture 1", good1), ("Display Capture 2", good)):
        if cl.get_input_settings(nm).input_settings["monitor_id"] != gid:
            cl.set_input_settings(nm, {"monitor_id": gid}, True); print("(restored", nm, "manually)")
    cl.set_current_program_scene(SCENE1)
    for f in set(os.listdir(VID)) - before:
        if f.endswith(".mkv"): os.remove(os.path.join(VID, f))
print(f"\n{sum(ok for _, ok in res)}/{len(res)} passed")



