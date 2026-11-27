# Changelog

## 1.0.0 — first public release

- Notch-style recording pill for OBS Studio: status dot, timer, round Record / Stop button.
- **F9** global hotkey shows / hides it with a spring animation; hide → show resets it to the default spot.
- **Display switcher** (Windows): change the recorded screen before or during a recording; the pill follows
  to the recorded screen. Repairs a stale monitor selection that would otherwise record a black screen.
- Hover / state-change expansion shows free disk space; drag to move, double-click to recentre.
- Never steals focus; hidden from screen capture on Windows (and best-effort on macOS).
- Starts with OBS through a tiny OBS script and quits with OBS (no OBS hang on exit).
- Installer for Windows / macOS / Linux: `install.py` (`--register`, `--check`, `--uninstall`).
- Windows is fully tested (125 automated checks; 79 of them drive a real OBS); macOS and Linux are **experimental**.

