<div align="center">

# OBS Recording HUD

**A tiny Dynamic-Island-style pill for OBS Studio that shows you when you are recording, and lets you start, stop and switch screens, without ever opening OBS.**

[![CI](https://github.com/youssbm/obs-recording-hud/actions/workflows/ci.yml/badge.svg)](https://github.com/youssbm/obs-recording-hud/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Platforms](https://img.shields.io/badge/Windows-supported-brightgreen)
![Platforms](https://img.shields.io/badge/macOS%20%7C%20Linux-experimental-orange)
![OBS](https://img.shields.io/badge/OBS%20Studio-28%2B-302E31)

<img src="docs/hero.png" alt="The recording pill floating at the top of a screen" width="860">

</div>

If you use OBS only to **record** (gameplay, tutorials, meetings), the OBS window is always in the way. This puts a small
always-on-top pill at the top-centre of your screen, right by the webcam, like the HUD of a game recorder:

- 🔴 **See at a glance** whether you are recording, and for how long.
- ⏺ **One round button** to start / stop the recording. It never steals focus from your game or app.
- ⌨️ **F9** shows or hides it (a global hotkey that works while a game has focus).
- 🖥 **Two screens?** Tap the little display switcher to change which screen is recorded, even **mid-recording**. The pill follows to that screen.
- 🙈 **Not in your video:** on Windows the pill is excluded from screen capture, so it never appears in your recordings.
- 🚀 **Zero daily effort:** it starts with OBS and closes with OBS.

<img src="docs/states.png" alt="All states of the pill: ready, starting, recording, paused, hover" width="860">

## Install (about 2 minutes)

You need **OBS Studio 28 or newer** (it has the WebSocket server built in) and **Python 3.10+** (tested on 3.12 and 3.13)
([download](https://www.python.org/downloads/); on Windows tick *"Add python.exe to PATH"* in the installer).

### Windows

1. **Download** the latest zip from the [Releases page](https://github.com/youssbm/obs-recording-hud/releases/latest) and unzip it.
2. **Close OBS** completely (right-click its tray icon → Exit).
3. **Double-click `install-windows.bat`.** It installs the Python packages, copies the files into OBS and registers the script.
4. In OBS: **Tools → WebSocket Server Settings → tick "Enable WebSocket server" → OK.**
5. **Start OBS.** The pill appears at the top of your screen. Press **F9** to hide / show it.

### macOS *(experimental)*

```bash
git clone https://github.com/youssbm/obs-recording-hud.git && cd obs-recording-hud
# quit OBS first, then:
sh install.sh
```

Then enable the WebSocket server in OBS (step 4 above) and start OBS. macOS will ask to let **Python** control
the keyboard (System Settings → Privacy & Security → **Accessibility**); allow it so the F9 hotkey works.

### Linux *(experimental)*

```bash
git clone https://github.com/youssbm/obs-recording-hud.git && cd obs-recording-hud
# quit OBS first, then:
sh install.sh
```

Enable the WebSocket server in OBS and start OBS. Needs an **X11 session or XWayland** (a pure Wayland window cannot be
positioned or kept on top). On Debian/Ubuntu you may also need `sudo apt install libxcb-cursor0 libxkbcommon-x11-0`.
The **Flatpak** version of OBS is sandboxed and cannot start Python from your system: use the native package or AppImage,
or run `python3 obs_hud.py` yourself.

<details>
<summary><b>What does the installer do? / install by hand</b></summary>

`python install.py --register` (use `python3` on macOS / Linux):

1. `pip install`s [`requirements.txt`](requirements.txt) for the Python that runs it.
2. Copies `obs_hud.py` into OBS's config folder under `obs-hud/` and writes `obs_hud.lua` next to it with your Python's path:

   | OS | OBS config folder |
   |---|---|
   | Windows | `%APPDATA%\obs-studio` |
   | macOS | `~/Library/Application Support/obs-studio` |
   | Linux | `~/.config/obs-studio` (Flatpak: `~/.var/app/com.obsproject.Studio/config/obs-studio`) |

3. Registers `obs_hud.lua` in your OBS scene collection (this is why OBS must be closed: it rewrites its files on exit).
   You can do this by hand instead: run `python install.py` (without `--register`), then in OBS choose
   **Tools → Scripts → "+"** and pick `<OBS config folder>/obs-hud/obs_hud.lua`.
   *Scripts are stored per scene collection; repeat it for each collection you want the HUD in.*
4. Warns you if the WebSocket server is still off.

Useful commands: `python install.py --check` (shows what is installed, changes nothing),
`python install.py --uninstall` (removes the script registration and the deployed folder).
</details>

## Using it

| You want to… | Do this |
|---|---|
| Start / stop recording | Click the round button (red dot = start, red square = stop) |
| Hide / show the pill | Press **F9**. Showing it again always puts it back at its default spot |
| Move it | Drag it. **Double-click** it to snap back to the centre |
| See free disk space | Rest the cursor on the pill (it also opens briefly when recording starts or stops) |
| Switch the recorded screen | Tap the two-monitor icon (needs 2+ screens, see below) |

### Recording two screens: set up the display switcher once (Windows)

The switcher changes the *OBS scene*, so give each screen its own scene. In OBS:

1. Make a scene called e.g. **Screen 1** with a **Display Capture** of your first monitor.
2. Make a second scene, **Screen 2**, with a **Display Capture** of your second monitor.
3. That's it. The pill shows the switcher whenever it finds scenes that capture different monitors, and
   switching mid-recording keeps writing the **same file**.

> If a screen ever records **black**, OBS has a stale monitor id for that capture. The pill repairs it for you the next time you
> switch to that screen. (By hand: open the source's Properties and pick the monitor again.)

<img src="docs/switcher.png" alt="Switching the recorded screen; the pill follows" width="860">

## Configure

Open `obs_hud.py` (in the OBS config folder, or the repo, then re-run `install.py`) and edit the constants at the top:

| Setting | Default | What it does |
|---|---|---|
| `HOTKEY_LABEL` / `HOTKEY_VK` | `F9` / `0x78` | The show / hide key (Windows virtual-key code; on macOS / Linux only `HOTKEY_LABEL`, e.g. `"F8"`) |
| `START_VISIBLE` | `True` | Show the pill when OBS starts |
| `HIDE_FROM_CAPTURE` | `True` | Keep the pill out of screen recordings (Windows / macOS) |
| `FOLLOW_RECORDED_SCREEN` | `True` | Move the pill to whichever screen is being recorded |
| `QUIT_WHEN_OBS_CLOSES` | `True` | Close the pill when OBS exits |

OBS's WebSocket **port and password are read automatically** from OBS's own settings: there is nothing to type in.

## What works where

| | Windows | macOS | Linux |
|---|:--:|:--:|:--:|
| Pill, timer, Record / Stop | ✅ tested | 🧪 experimental | 🧪 experimental |
| F9 global hotkey | ✅ | 🧪 needs Accessibility permission | 🧪 X11 / XWayland only |
| Hidden from your recordings | ✅ | 🧪 best effort | ❌ not possible |
| Display switcher | ✅ | ❌ not yet | ❌ not yet |
| Starts / closes with OBS | ✅ | 🧪 | 🧪 (not Flatpak) |

**Windows** is where it is developed and tested (125 automated checks, 79 of which drive a real OBS with real mouse input, recordings
and a mixed-DPI two-monitor setup). **macOS and Linux** run the same code, but the author has no Mac and only tested Linux
headlessly, so treat them as experimental, and please [open an issue](https://github.com/youssbm/obs-recording-hud/issues)
with what you see: that is how they become supported. Exclusive-fullscreen games hide every overlay on every OS; use
borderless / windowed mode.

## Troubleshooting

<details><summary><b>The pill says “Enable WebSocket”</b></summary>
In OBS: <b>Tools → WebSocket Server Settings → Enable WebSocket server</b>. Leave the password as it is.
</details>

<details><summary><b>The pill never appears</b></summary>

1. `python install.py --check` must say *up to date* and *registered*. If not, close OBS and run `python install.py --register`.
2. In OBS, open **Tools → Scripts → Script Log**. You should see `Recording HUD launched`. If you see *not found*, re-run the installer.
3. Run the HUD by hand to see errors: `python obs_hud.py` (Windows: use `python`, not `pythonw`, to see messages).
4. After upgrading or moving Python, re-run `python install.py` so OBS knows the new Python path.
</details>

<details><summary><b>“No module named PySide6 / obsws_python”</b></summary>
The packages were installed for a different Python than the one OBS starts. Run <code>python install.py</code> again with the Python you want to use.
</details>

<details><summary><b>The F9 key does nothing</b></summary>
Another program may already own F9 (the pill then shows an amber <code>F9</code> chip). Change <code>HOTKEY_LABEL</code> / <code>HOTKEY_VK</code>.
macOS: allow Python under Accessibility. Linux: global hotkeys need X11 / XWayland.
</details>

<details><summary><b>I see the pill in my recording</b></summary>
Hiding it from capture needs Windows 10 (2004+) or macOS. It cannot be done on Linux. Also check <code>HIDE_FROM_CAPTURE = True</code>.
</details>

<details><summary><b>OBS takes a long time to close</b></summary>
It should close in about a second. If not, make sure you run the current version (<code>python install.py --check</code>); older builds kept a WebSocket connection open.
</details>

## Privacy and safety

The pill only talks to OBS on **`localhost`**. It reads OBS's own WebSocket settings from its config file, sends nothing anywhere else, has no
telemetry and no account. The code is one readable file ([`obs_hud.py`](obs_hud.py)).

## How it works

An OBS script (`obs_hud.lua`) starts a small Python app (`obs_hud.py`) whenever OBS starts. The app draws the pill with Qt (PySide6) and
controls OBS over its built-in WebSocket (obs-websocket). It is *not* a compiled OBS plugin, which is why it is easy to install and to change.
See [AGENTS.md](AGENTS.md) for the full technical notes.

## Contributing

Issues and pull requests are welcome, especially **macOS and Linux reports**. To work on it:

```bash
pip install -r requirements-dev.txt
python tests/unit_plan.py && python tests/unit_ui.py      # headless, run anywhere
python tools/render_screenshots.py                         # regenerates the images in docs/
```

The UI tests (`tests/qa_*.py`) drive a real OBS with real mouse input and are Windows-only; see [AGENTS.md](AGENTS.md).

## Credits & license

Inspired by the on-screen HUD of game recorders such as Action!. Built with [PySide6](https://doc.qt.io/qtforpython/) and
[obsws-python](https://github.com/aatikturk/obsws-python). Not affiliated with or endorsed by the OBS Project.
[MIT licensed](LICENSE).

