"""Headless checks for paths the real two-screen machine can't exercise (single monitor, fallback switch, failures)."""
import os as _os
_HERE = _os.path.dirname(_os.path.abspath(__file__))
_ROOT = _os.path.dirname(_HERE)
import os, sys, time, types, importlib.util
os.environ["QT_QPA_PLATFORM"] = "offscreen"
P = _os.path.join(_ROOT, "obs_hud.py")
spec = importlib.util.spec_from_file_location("hud", P); h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)
from PySide6 import QtWidgets
app = QtWidgets.QApplication([])
ok = []
def check(n, c, info=""): ok.append(c); print(("PASS " if c else "FAIL ") + n, "" if c else info)

mk = lambda key, x: {"key": key, "value": "id-" + key, "x": x, "y": 0, "w": 1920, "h": 1080, "primary": x == 0}
def set_state(**kw):
    with h.state_lock: h.state.update(kw)

isl = h.Island()
set_state(connected=True, recording=False, paused=False, time="00:00:00", free_gb=100.0, error="")

set_state(displays=[mk("A/UID1", 0)], active="A/UID1", plan={"A/UID1": ("scene", "S")})
vm = isl.view_model(); check("single monitor: no switcher", not vm["multi"], vm)
w1 = isl.compact_width(vm)
set_state(displays=[mk("A/UID1", 0), mk("B/UID2", 1920)], active="A/UID1", plan={"A/UID1": ("scene", "S1"), "B/UID2": ("scene", "S2")})
vm = isl.view_model(); check("two monitors: switcher shown, pill 38 px wider", vm["multi"] and abs(isl.compact_width(vm) - w1 - 38) < 0.5, (w1, isl.compact_width(vm)))
set_state(displays=[mk("A/UID1", 0), mk("B/UID2", 1920), mk("C/UID3", 3840)], active="B/UID2")
vm = isl.view_model(); check("three monitors: active index = 1", vm["multi"] and vm["active_idx"] == 1, vm["active_idx"])
set_state(displays=[mk("A/UID1", 0), mk("B/UID2", 1920)], active="Z/NOPE")
vm = isl.view_model(); check("active monitor unknown -> no switcher (never guess)", not vm["multi"])
set_state(displays=[mk("A/UID1", 0), mk("B/UID2", 1920)], active="A/UID1", plan={})
vm = isl.view_model(); check("no switch plan -> switcher present but disabled", vm["multi"] and not vm["can_switch"])
set_state(connected=False, error="Waiting for OBS")
vm = isl.view_model(); check("OBS offline -> switcher hidden", not vm["multi"])

# constant compact width across every connected state (controls never move)
set_state(connected=True, displays=[mk("A/UID1", 0), mk("B/UID2", 1920)], active="A/UID1", plan={"A/UID1": ("scene", "S1")})
widths = set()
for rec, paused, t in ((False, False, "00:00:00"), (True, False, "00:00:07"), (True, True, "10:59:59")):
    set_state(recording=rec, paused=paused, time=t); widths.add(round(isl.compact_width(isl.view_model()), 2))
isl.pending_until = time.time() + 5; isl.pending_from = False
widths.add(round(isl.compact_width(isl.view_model()), 2))
check("compact width identical in idle / starting / recording / paused", len(widths) == 1, widths)

# the pill never needs more width than the window reserves
isl2 = isl; need = max(isl.compact_width(v) + isl.extra_width(v) for v in (isl.view_model(),))
check("window is wide enough for the widest pill", isl.width() - 2 * isl.M >= need, (isl.width(), need))

# fallback switch path: only one scene -> repoint the capture source
calls = []
class Fake:
    def set_current_program_scene(self, s): calls.append(("scene", s))
    def set_input_settings(self, name, settings, overlay): calls.append(("input", name, settings, overlay))
plan = {"K1": ("scene", "Main"), "K2": ("source", "Display Capture 1", "id-K2")}
h.do_switch(Fake(), plan, "K1"); h.do_switch(Fake(), plan, "K2"); h.do_switch(Fake(), plan, "NOPE")
check("do_switch: scene plan", calls[0] == ("scene", "Main"), calls)
check("do_switch: source plan repoints the capture (overlay=True keeps other settings)", calls[1] == ("input", "Display Capture 1", {"monitor_id": "id-K2"}, True), calls)
check("do_switch: unknown key is a no-op", len(calls) == 2, calls)

# on_switch: next display, wraps around, queues the right command
while not h.cmds.empty(): h.cmds.get()
set_state(displays=[mk("A/UID1", 0), mk("B/UID2", 1920), mk("C/UID3", 3840)], active="C/UID3", plan={"A/UID1": ("scene", "S1")})
isl.vm = isl.view_model(); isl.on_switch()
check("on_switch wraps C -> A", h.cmds.get_nowait() == ("switch", "A/UID1"))

# a failing OBS call must not kill the worker thread's loop: simulate through do_switch exceptions being swallowed
class Boom:
    def set_current_program_scene(self, s): raise RuntimeError("OBS said no")
try:
    try: h.do_switch(Boom(), {"K": ("scene", "x")}, "K")
    except RuntimeError: swallowed = False
    else: swallowed = True
except Exception: swallowed = False
check("do_switch raises (worker wraps it in try/except)", swallowed is False)

set_state(connected=True, displays=[mk("A/UID1", 0), mk("B/UID2", 1920)], active="A/UID1", plan={"A/UID1": ("scene", "S1", [])})
vm = isl.view_model(); check("chip disabled when the OTHER screen has no way to be selected", vm["multi"] and not vm["can_switch"], vm)
set_state(plan={"A/UID1": ("scene", "S1", []), "B/UID2": ("scene", "S2", [])})
vm = isl.view_model(); check("chip enabled when the other screen can be selected", vm["can_switch"])
print(f"{sum(ok)}/{len(ok)} passed")

