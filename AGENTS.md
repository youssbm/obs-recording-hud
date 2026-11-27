# AGENTS.md — OBS Recording HUD

Technical notes for contributors and coding agents. Read it before changing code or touching a real OBS setup.
Users: see [README.md](README.md) instead.

Repository: <https://github.com/youssbm/obs-recording-hud> · License: MIT · Current version: see [CHANGELOG.md](CHANGELOG.md).

## 1. What this is

A desktop overlay for **OBS Studio**, for people who only **record** (never stream): a small black "Dynamic Island" pill,
centred at the top of the screen being recorded, next to the webcam. It is **not** a compiled OBS plugin: an OBS Lua
script launches a Python (Qt) app that talks to OBS over its built-in WebSocket server.

| Feature | Notes |
|---|---|
| Status + timer + round **Record/Stop** button | states: `offline`, `idle` ("Ready"), `pending` ("Starting…"), `rec`, `paused` |
| **F9** global hotkey shows/hides it | spring-in animation, quick fade-out. Works inside games (borderless/windowed; *not* exclusive fullscreen) |
| **Display switcher** chip (Windows) | only with 2+ screens. Switches the recorded screen before/during recording; the pill follows |
| Hover/dwell expansion, auto-expansion on state change | free disk space (or a "Screen N" toast) + an `F9` chip |
| Drag to move | remembered per screen **until the pill is hidden and shown again (F9), which resets it to the default spot**. Double-click = recentre now |
| **Excluded from screen capture** | Windows: `WDA_EXCLUDEFROMCAPTURE`; macOS: `NSWindowSharingNone` (best effort); Linux: impossible |
| Never steals focus | Windows: `WS_EX_NOACTIVATE`; all: `Qt.WindowDoesNotAcceptFocus` |
| Starts with OBS, closes with OBS | OBS Lua script launches it; the HUD quits when OBS exits |

### Platform status (be honest in docs and issues)

| | Windows | macOS | Linux |
|---|---|---|---|
| Status | **Fully tested** (125 automated checks; 79 drive a real OBS with real mouse/keyboard on a mixed-DPI 2-screen setup) | **Experimental, untested** (no Mac available to the author) | **Experimental**: headless only (unit tests + app start + installer, via WSL Ubuntu 24.04) |
| Hotkey | `RegisterHotKey` | `pynput` (needs Accessibility permission) | `pynput` (X11/XWayland) |
| Display switcher | yes (`monitor_capture` inputs) | no (`display_capture` not implemented) | no (`xshm_input` / PipeWire not implemented) |

Anything platform specific lives behind `IS_WIN` / `IS_MAC` in `obs_hud.py` (`apply_native`, `reassert_topmost`,
`hotkey_thread`, `obs_running`, `single_instance`, `obs_config_dir`). **The Windows code paths must stay identical;
re-run the full Windows suites after touching them.**

## 2. Files

```
obs_hud.py             the whole HUD (backend threads + Qt UI). ~1100 lines, single file on purpose.
obs_hud.lua            OBS script that launches obs_hud.py. TEMPLATE: contains the __PYTHON__ placeholder
install.py             deploy to OBS, pip deps, --register / --check / --uninstall
install-windows.bat    double-click wrapper for Windows (CRLF!)       install.sh   wrapper for macOS/Linux (LF!)
requirements.txt       runtime deps (+ pynput on macOS/Linux, pyobjc-framework-Cocoa on macOS, via env markers)
requirements-dev.txt   + pillow, imageio-ffmpeg for the tests / screenshots
tests/                 unit tests, installer smoke test, Windows UI suites (see §8)
tools/                 render_screenshots.py (docs/*.png from the real widget), build_release.py (release zip)
docs/                  README images (generated)
.github/workflows/     CI (unit + installer tests on Windows/macOS/Linux)
```

**Deployed copy** (what actually runs) lives in the OBS config folder under `obs-hud/`: `obs_hud.py`, `obs_hud.lua`
(rendered with the absolute Python path) and `obs_hud_pos.json` (only while a dragged position is saved).

| OS | OBS config folder |
|---|---|
| Windows | `%APPDATA%\obs-studio` |
| macOS | `~/Library/Application Support/obs-studio` |
| Linux | `~/.config/obs-studio` (Flatpak: `~/.var/app/com.obsproject.Studio/config/obs-studio`) |

`OBS_HUD_OBS_DIR` overrides it (HUD) and `install.py --obs-dir` overrides it (installer).

**The repo is the source of truth. After EVERY change to `obs_hud.py` / `obs_hud.lua` run `python install.py`**
(then `python install.py --check`). Editing the deployed copy directly is a mistake: it gets overwritten.

## 3. How it works

```
OBS starts ─► loads scene collection ─► Lua script obs_hud.lua (script_load) ─► launches  <python> obs_hud.py  (detached)
                                                                                    │
   obs_hud.py ◄─────────────────────────────────────────────────────────────────────┘
     ├─ single instance  (Windows named mutex · elsewhere QLockFile in the temp dir) – a 2nd launch exits silently
     ├─ thread obs_worker     – obs-websocket: poll record status, scenes, displays; run commands
     ├─ thread hotkey_thread  – RegisterHotKey(F9) / pynput → ui_events queue
     └─ Qt main thread: class Island(QWidget) – paints the pill, animations, mouse, timers
```

Threads communicate through the `state` dict (+ `state_lock`), the `cmds` queue (UI → worker: `("toggle",)`,
`("switch", monitor_key)`), the `ui_events` queue (worker/hotkey → UI: `"toggle"`, `"quit"`, `"hotkey_failed"`) and the
`wake` event. The Qt side polls `ui_events` every 40 ms and `state` every 250 ms.

### OBS connection
- Uses OBS's **built-in obs-websocket** (OBS 28+). The HUD reads port/password straight from
  `<OBS config folder>/plugin_config/obs-websocket/config.json` — never ask users for them, never print or log them.
- Needs **Tools → WebSocket Server Settings → Enable WebSocket server**. If off, the pill shows "Enable WebSocket".
- Two connections: a `ReqClient` (requests, polled every ~0.4 s) and an `EventClient` used only to hear `ExitStarted`.

### Display switching (Windows; subtle)
- Designed for **one scene per screen**. The switcher **changes the current scene** to the one that shows the other
  monitor. Doing it mid-recording is seamless (same file, no restart).
- `scan_displays()` → monitors (from the `monitor_id` property list of a display-capture input; item names look like
  `"Monitor: 1920x1080 @ 2880,500"` — the `@ x,y` equals the Qt `QScreen.geometry().topLeft()`), the scenes' enabled
  display captures, and `compute_plan()` → per monitor `("scene", name, fixes)` or `("source", input, value)`.
- **Monitor ids must be compared with `mon_key()` (model + `UIDnnnn`), never as raw strings.** OBS can store
  `…#4&1abeb5aa&2&UID12345#…` while listing the same monitor as `…&6&UID12345#…`. A stale stored id makes the capture
  **record pure black**. When switching to a scene whose capture has a stale id, `do_switch` first re-selects the exact
  listed id (`fixes`) — the same as picking the monitor again in the source's Properties.
- The `("source", …)` fallback (re-point the capture's monitor) is used **only if the whole OBS setup is a single scene**.
  With several scenes it would silently rewrite a source the user set up on purpose, so the chip is disabled instead.
- The pill follows the recorded display: `refresh()` sees `active` change → `migrate(screen)` = shrink away, `place()`
  on the new screen, spring in. It also follows scene changes made inside OBS.

### Exiting cleanly (a real bug that was found and fixed — do not regress)
OBS **hangs on exit** if a websocket client is still connected and does not answer the close handshake. In place:
(1) `close_quietly()` really closes sockets on every error path; (2) on the `ExitStarted` event the HUD disconnects and
quits; (3) if the OBS process disappears (crash) the HUD quits after ~3–5 s. Measured: OBS exits in ~1 s with the HUD
connected. **Re-verify OBS exit time after touching connection code.**

## 4. UI design decisions (and why)

- Qt (PySide6), because tkinter cannot draw antialiased rounded shapes or smooth animation. The pill is **painted by
  hand** in `Island.paintEvent` (translucent top-level window; fixed-size window = widest pill + margin, so it never has
  to be resized; the pill is drawn centred inside it).
- Geometry (logical px): `H=38`, button `BTN=26`, switcher chip `SW_W=32`, window margin `M=20`, gap to the screen's top
  edge `TOP_GAP=7`. Colours are iOS system colours.
- **Controls must never move under the cursor** (three separate bugs came from this):
  1. hover expansion is delayed (dwell 380 ms) and never starts while the cursor is over the compact controls zone
     (`over_compact_controls`);
  2. auto-expansion after a state change (`start_flash`) is skipped when the cursor is on the pill, and if the cursor
     arrives while expanded it stays expanded until it leaves (`_flash_was_active` logic in `refresh`);
  3. compact width is **constant** across idle/starting/recording/paused (`text_width` = max of timer / "Starting…" /
     "Ready"), so the buttons don't shift when the text changes.
- Timer digits are drawn one per fixed-width cell, centred in the cell, so the timer never jitters.
- Hide 190 ms, show 460 ms (OutBack spring). A 30 fps repaint timer runs **only** while something animates/pulses, so
  CPU stays near zero during games.
- Startup: the pill waits up to 2.5 s for OBS to report the recorded display, so it opens on the right screen.
- Positions: `obs_hud_pos.json` = `{"pos": {"<screenX>,<screenY>": [winX, winY]}}`. `reset_home()` (hidden → shown)
  clears **all** saved positions. Saved positions are validated to lie on a real screen.

## 5. Debug / test switches (environment variables)

| Variable | Effect |
|---|---|
| `OBS_HUD_DEBUG=1` | every 250 ms writes `<temp>/obs_hud_debug.json` (state, geometry in **physical** px, button/chip centres, screen info) — the UI tests read it |
| `OBS_HUD_CAPTURABLE=1` | disables the capture exclusion so screenshots/recordings *can* see the pill |
| `OBS_HUD_OBS_DIR=<path>` | use another OBS config folder |
| `HUD_SRC=<path>` | tests only: run the tests against another copy of `obs_hud.py` (e.g. the deployed one) |
| `HUD_TEST_SCENE1/2`, `HUD_TEST_SCREEN2` | tests only: names of your two OBS scenes and of the second screen (`QScreen.name()`; auto-detected) |

Constants at the top of `obs_hud.py`: `HOTKEY_VK` (F9 = 0x78) and `HOTKEY_LABEL` (used on macOS/Linux), `START_VISIBLE`,
`HIDE_FROM_CAPTURE`, `QUIT_WHEN_OBS_CLOSES`, `FOLLOW_RECORDED_SCREEN`.

## 6. Day-to-day commands

```bash
python install.py --check      # what is deployed / registered; is the WebSocket on
python install.py              # deploy after editing obs_hud.py (restart the HUD or OBS to load it)
python install.py --register   # also register the script in OBS (OBS must be CLOSED)
python install.py --uninstall  # unregister + delete the deployed folder
pip install -r requirements-dev.txt
python tools/render_screenshots.py     # regenerate docs/*.png from the real widget
python tools/build_release.py 1.0.0    # -> dist/obs-recording-hud-1.0.0.zip
```

To reload the HUD after deploying: stop the process whose command line contains `obs_hud.py` (**never** kill all
`python` processes) and start it again, or restart OBS.

## 7. Releasing

1. Update `CHANGELOG.md`; run the unit tests, the installer test, and (Windows, real OBS) the UI suites.
2. `python tools/render_screenshots.py` if the look changed; `python tools/build_release.py <version>`.
3. `git tag v<version>`, push, then `gh release create v<version> dist/obs-recording-hud-<version>.zip --notes-file …`.
4. Check CI is green and the README renders on GitHub.

## 8. Testing

Run from the repo root. Tests use the repo's `obs_hud.py` by default (`HUD_SRC` to test another copy).

| Script | What | Needs |
|---|---|---|
| `unit_plan.py` | monitor parsing, `mon_key`, `compute_plan`, stale-id repair, fallback rules | nothing (headless, any OS; CI) |
| `unit_ui.py` | view-model logic headless (single monitor, constant width, `do_switch`, chip enablement) | nothing (offscreen Qt; CI) |
| `installer_smoke.py` | install / register / check / uninstall on a fake OBS config, idempotency | nothing (any OS; CI) |
| `qa_core.py` | 32 checks: placement, F9, hover, real mouse Record/Stop, timer, external control, drag/persist, off-screen fix, topmost, **recording exclusion (real OBS recording → ffmpeg frame)** | Windows + OBS running + WebSocket on |
| `qa_switcher.py` | 33 checks, 2 screens: detection, chip clicks on both screens/DPIs, follow, toast, hidden stays hidden, per-screen positions, startup on screen 2, **switch mid-recording (+ video frames)** | Windows + OBS + 2 screens + 2 scenes |
| `qa_reset_home.py` | 14 checks: drag → F9 hide → show returns to the default spot, both screens | same |
| `qa_stale_id.py` | live proof of the black-screen / stale-monitor-id repair | **special precondition**, see its docstring; don't run casually |

The Windows UI suites assume the maintainer's layout (two screens, scenes `main screen` / `second screen`, sources named
`Display Capture 1/2`, secondary screen to the right). Adjust via the `HUD_TEST_*` variables and the coordinates in the scripts.

### Test-harness lessons (each cost real debugging time)
- **Synthetic mouse:** `SetCursorPos` alone does **not** produce a `WM_MOUSEMOVE` for a non-activating window, so hover
  never triggers. `qa_lib.wiggle()` adds small *relative* `mouse_event` moves; `qa_lib.click()` uses it.
- **DPI:** the test process must be per-monitor-aware v2 (`SetProcessDpiAwarenessContext(-4)`), or coordinates on a screen
  with a different scale are wrong. The HUD's debug JSON is in physical pixels.
- Don't compare the pill's *left edge* across hover changes (the pill is centred in its window, so expansion moves both
  edges). Compare the **window** rect.
- Pixel checks need the pill visible: launch with `OBS_HUD_CAPTURABLE=1`. Exclusion tests do both modes and compare frames.
- Use Pillow `ImageGrab.grab(all_screens=True)` for screenshots.
- Cursor interference: if someone moves the mouse during a run, clicks miss. `qa_lib.INTERFERED` / `click_until` detect and
  retry. Don't touch the mouse during UI tests.
- **Tests that record must delete only files they created**: snapshot the recordings folder before and delete the difference.
  Never delete by a filename pattern or size.
- The headless Qt platform on Windows (`offscreen`) has **no fonts** (text renders as boxes). Use the normal platform for
  screenshots (`tools/render_screenshots.py` does).

## 9. Operating on a real OBS safely

- Close OBS with `PostMessage(WM_CLOSE)` to its (possibly hidden) main window, not by killing it (an unclean exit makes OBS
  offer safe mode next start). Start it with its install folder as the working directory. Don't launch a second OBS while one
  runs (you only get an "already running" dialog).
- Edit scene JSON **only while OBS is closed** (OBS rewrites it on exit) and back it up first (`install.py` does).
- Setting a stale `monitor_id` through the websocket API does **not** reproduce the black screen — OBS rewrites it to the
  primary monitor. Only a stale id loaded from the file on start does.
- Always restore the original scene and both display-capture monitor ids after any test.
- Frames extracted from test recordings show real screen content: delete them.

## 10. Mistakes made on this project (don't repeat)

1. A cleanup script deleted recordings **by filename pattern and size**, which can remove real user files. Delete only files the
   script itself created (snapshot diff).
2. A test setup tricked the "re-point the capture source" fallback into rewriting a user's display capture. It is now
   single-scene only.
3. OBS hung on exit because the HUD left a websocket open (see §3).
4. Hover expansion, flash collapse and text-width changes moved buttons under the cursor (see §4).
5. The first display-switch test recorded black because OBS had a stale monitor id (the HUD now repairs it).
6. Documentation claimed "tested" for things that were not: macOS/Linux are experimental. Keep the status table honest.

## 11. Known limits / ideas

- Exclusive-fullscreen games hide every overlay (borderless/windowed work).
- Display switcher on macOS (`display_capture`) and Linux (`xshm_input`, PipeWire) is not implemented.
- `WDA_EXCLUDEFROMCAPTURE` needs Windows 10 2004+. Linux cannot hide a window from capture.
- Flatpak OBS cannot launch the system Python (sandbox).
- Ideas: pause/resume button, configurable hotkey from OBS's script settings, a native OBS plugin (C++) variant.
