import os as _os
_HERE = _os.path.dirname(_os.path.abspath(__file__))
_ROOT = _os.path.dirname(_HERE)
import sys
sys.path.insert(0, _ROOT)
import importlib.util, os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
spec = importlib.util.spec_from_file_location("hud", _os.path.join(_ROOT, "obs_hud.py"))
h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)
ok = []
def check(n, c, info=""): ok.append(c); print(("PASS " if c else "FAIL ") + n, "" if c else info)

# the exact values OBS returned on this machine
items = [
 {"itemEnabled": True, "itemName": ": 2880x1800 @ 0,0 (Primary Monitor)", "itemValue": "\\\\?\\DISPLAY#LAP0001#4&0a1b2c3d&6&UID1000001#{00000000-0000-0000-0000-000000000000}"},
 {"itemEnabled": True, "itemName": "Monitor B: 1920x1080 @ 2880,500", "itemValue": "\\\\?\\DISPLAY#EXT0002#4&0a1b2c3d&6&UID2000002#{00000000-0000-0000-0000-000000000000}"}]
mons = h.parse_monitors(items)
check("parse: 2 monitors", len(mons) == 2, mons)
check("parse: positions", (mons[0]["x"], mons[0]["y"], mons[1]["x"], mons[1]["y"]) == (0, 0, 2880, 500), mons)
check("parse: primary flag", mons[0]["primary"] and not mons[1]["primary"])
saved2 = "\\\\?\\DISPLAY#EXT0002#4&0a1b2c3d&2&UID2000002#{00000000-0000-0000-0000-000000000000}"   # as stored in the scene (&2& vs &6&!)
check("mon_key matches stored vs listed id", h.mon_key(saved2) == mons[1]["key"], (h.mon_key(saved2), mons[1]["key"]))
k1, k2 = mons[0]["key"], mons[1]["key"]

caps = {"main screen": [("Display Capture 1", k1)], "second screen": [("Display Capture 2", k2)]}
plan = h.compute_plan(mons, caps, "main screen")
check("two scenes -> switch by scene", plan[k1] == ("scene", "main screen", []) and plan[k2] == ("scene", "second screen", []), plan)

caps1 = {"Scene": [("Display Capture 1", k1)]}
plan1 = h.compute_plan(mons, caps1, "Scene")
check("one scene -> re-point the capture source", plan1[k2][0] == "source" and plan1[k2][1] == "Display Capture 1" and plan1[k2][2] == mons[1]["value"], plan1)

caps_both = {"Both": [("DC1", k1), ("DC2", k2)]}
plan_b = h.compute_plan(mons, caps_both, "Both")
check("scene capturing both screens is never chosen as a target", all(v[0] == "source" for v in plan_b.values()), plan_b)
check("no captures at all -> empty plan", h.compute_plan(mons, {"S": []}, "S") == {})
check("junk items ignored", h.parse_monitors([{"itemName": "nonsense", "itemValue": "x"}]) == [])
# stale monitor id (what made the second screen record black): stored '&2&' vs listed '&6&'
raw_stale = {"Display Capture 1": mons[0]["value"], "Display Capture 2": saved2}
plan_s = h.compute_plan(mons, caps, "main screen", raw_stale)
check("stale stored id is repaired when switching to that scene", plan_s[k2] == ("scene", "second screen", [("Display Capture 2", mons[1]["value"])]), plan_s[k2])
check("healthy scene has nothing to repair", plan_s[k1] == ("scene", "main screen", []), plan_s[k1])
raw_ok = {"Display Capture 1": mons[0]["value"], "Display Capture 2": mons[1]["value"]}
plan_o = h.compute_plan(mons, caps, "main screen", raw_ok)
check("exactly matching ids -> no repairs (no needless changes to your OBS)", plan_o[k1][2] == [] and plan_o[k2][2] == [], plan_o)
class Rec:
    def __init__(s): s.calls = []
    def set_input_settings(s, n, st, ov): s.calls.append(("fix", n, st["monitor_id"]))
    def set_current_program_scene(s, sc): s.calls.append(("scene", sc))
r = Rec(); h.do_switch(r, plan_s, k2)
check("do_switch repairs the capture BEFORE changing scene", r.calls == [("fix", "Display Capture 2", mons[1]["value"]), ("scene", "second screen")], r.calls)
# several scenes but none exclusively shows monitor 2 (e.g. both show the built-in): NEVER rewrite a source
caps_bad = {"main screen": [("Display Capture 1", k1)], "second screen": [("Display Capture 2", k1)]}
plan_bad = h.compute_plan(mons, caps_bad, "main screen")
check("multi-scene without a scene for the target -> no plan (source is left alone)", k2 not in plan_bad and k1 in plan_bad, plan_bad)
check("single-scene setup still gets the repoint fallback", h.compute_plan(mons, {"Only": [("DC", k1)]}, "Only")[k2][0] == "source")
print(f"{sum(ok)}/{len(ok)} passed")



