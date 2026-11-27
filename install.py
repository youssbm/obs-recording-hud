#!/usr/bin/env python3
"""
Install / update the OBS Recording HUD into OBS Studio (Windows, macOS, Linux).

    python install.py                 deploy the files + install Python packages
    python install.py --register      ... and register obs_hud.lua in OBS (OBS must be closed)
    python install.py --check         only report what is installed / registered (changes nothing)
    python install.py --no-pip        skip `pip install`
    (use `python3` on macOS / Linux)

What "install" means here
  1. pip-installs requirements.txt for THIS Python (the one running install.py).
  2. Copies obs_hud.py into  <OBS config folder>/obs-hud/  and writes obs_hud.lua next to it with the
     absolute path of THIS Python filled in (pythonw.exe on Windows, so no console window appears).
       Windows  %APPDATA%\\obs-studio
       macOS    ~/Library/Application Support/obs-studio
       Linux    ~/.config/obs-studio   (Flatpak: ~/.var/app/com.obsproject.Studio/config/obs-studio)
  3. (--register) adds obs_hud.lua to the "scripts-tool" list of the OBS scene collection(s), so OBS
     starts the HUD every time it starts. Without --register, do it once by hand in OBS:
     Tools > Scripts > "+" > pick  <OBS config folder>/obs-hud/obs_hud.lua
  4. Warns if the OBS WebSocket server is off (Tools > WebSocket Server Settings).

The repo is the source of truth; the OBS folder only holds the deployed copy. Re-run this after
every change to obs_hud.py or obs_hud.lua.
"""
import argparse
import configparser
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
FILES = ("obs_hud.py",)                     # copied as they are
LUA_TEMPLATE = HERE / "obs_hud.lua"         # contains the __PYTHON__ placeholder


def default_obs_dir():
    if IS_WIN:
        return Path(os.environ.get("APPDATA", "")) / "obs-studio"
    home = Path.home()
    if IS_MAC:
        return home / "Library" / "Application Support" / "obs-studio"
    xdg = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "obs-studio"
    flatpak = home / ".var" / "app" / "com.obsproject.Studio" / "config" / "obs-studio"
    return flatpak if (flatpak.exists() and not xdg.exists()) else xdg


DEFAULT_OBS_DIR = default_obs_dir()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).exists() else None


def hud_python():
    """Python that OBS will use to start the HUD: pythonw.exe on Windows (no console), else this Python."""
    exe = Path(sys.executable)
    if not IS_WIN:
        return exe
    cand = exe.with_name("pythonw.exe")
    if cand.exists():
        return cand
    found = shutil.which("pythonw")
    if found:
        return Path(found)
    raise SystemExit("pythonw.exe not found next to " + str(exe))


def obs_running():
    try:
        if IS_WIN:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/NH"], capture_output=True,
                                 text=True, timeout=10, creationflags=0x08000000).stdout
            return "obs64.exe" in out.lower()
        return subprocess.run(["pgrep", "-x", "-i", "obs"], capture_output=True, timeout=10).returncode == 0
    except Exception:
        return True


def render_lua():
    text = LUA_TEMPLATE.read_text(encoding="utf-8")
    return text.replace("__PYTHON__", hud_python().as_posix())


def scene_collections(obs_dir):
    """Scene collection files to register in: the active one, else every one."""
    scenes = obs_dir / "basic" / "scenes"
    files = {p.stem: p for p in scenes.glob("*.json")}
    for ini in ("user.ini", "global.ini"):
        p = obs_dir / ini
        if p.exists():
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(p, encoding="utf-8-sig")
            except configparser.Error:
                continue
            for sec in cp.sections():
                name = cp[sec].get("scenecollectionfile")
                if name and name in files:
                    return [files[name]]
    return list(files.values())


def norm(p):
    return os.path.normcase(os.path.normpath(str(p)))


def registered(json_path, lua_path):
    try:
        data = json.loads(Path(json_path).read_text(encoding="utf-8"))
        return any(norm(e.get("path", "")) == norm(lua_path) for e in data.get("modules", {}).get("scripts-tool", []))
    except Exception:
        return False


def register(json_path, lua_path):
    """Add the script to one scene collection (backup first, idempotent)."""
    path = Path(json_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    mods = data.setdefault("modules", {})
    lst = mods.setdefault("scripts-tool", [])
    if any(norm(e.get("path", "")) == norm(lua_path) for e in lst):
        return "already registered"
    backup = path.with_name(path.name + ".bak-hud-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    shutil.copy2(path, backup)
    lst.append({"path": Path(lua_path).as_posix(), "settings": {}})
    path.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")
    return f"registered (backup: {backup.name})"


def unregister(json_path, lua_path):
    """Remove the script from one scene collection (backup first, idempotent)."""
    path = Path(json_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    lst = data.get("modules", {}).get("scripts-tool", [])
    keep = [e for e in lst if norm(e.get("path", "")) != norm(lua_path)]
    if len(keep) == len(lst):
        return "was not registered"
    backup = path.with_name(path.name + ".bak-hud-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    shutil.copy2(path, backup)
    data["modules"]["scripts-tool"] = keep
    path.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")
    return f"removed (backup: {backup.name})"


def websocket_status(obs_dir):
    cfg = obs_dir / "plugin_config" / "obs-websocket" / "config.json"
    try:
        c = json.loads(cfg.read_text(encoding="utf-8"))
        return bool(c.get("server_enabled")), c.get("server_port", 4455)
    except Exception:
        return None, None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--obs-dir", help="OBS config folder (default: auto-detected for your OS)")
    ap.add_argument("--register", action="store_true", help="register obs_hud.lua in the scene collection(s)")
    ap.add_argument("--check", action="store_true", help="report status only, change nothing")
    ap.add_argument("--no-pip", action="store_true", help="skip pip install")
    ap.add_argument("--uninstall", action="store_true",
                    help="unregister the script from OBS and delete the deployed obs-hud folder")
    a = ap.parse_args()

    custom = a.obs_dir is not None
    obs_dir = Path(a.obs_dir) if custom else DEFAULT_OBS_DIR
    dest = obs_dir / "obs-hud"
    lua_dest = dest / "obs_hud.lua"
    ok = True

    print(f"OBS folder : {obs_dir}")
    print(f"Python     : {sys.executable}")
    if not obs_dir.exists():
        raise SystemExit("OBS folder not found. Start OBS once first (it creates the folder), or pass "
                         "--obs-dir <folder>.")
    if "com.obsproject.Studio" in str(obs_dir):
        print("NOTE: this is the Flatpak version of OBS. Its sandbox cannot start Python from your system, so the\n"
              "      auto-start script will not launch the HUD. Use the native package / AppImage, or start the HUD\n"
              "      yourself:  python3 obs_hud.py")

    if a.uninstall:
        if not custom and obs_running():
            raise SystemExit("OBS is running: close it completely first, then run --uninstall again.")
        for sc in scene_collections(obs_dir):
            print(f"Scene collection '{sc.stem}': {unregister(sc, lua_dest)}")
        if dest.exists():
            shutil.rmtree(dest)
            print(f"Deleted {dest}")
        print("Uninstalled. (The Python packages were left in place; remove them with pip if you want.)")
        return

    if a.check:
        for f in FILES:
            same = sha(HERE / f) == sha(dest / f)
            print(f"{f:14}: " + ("up to date" if same else "DIFFERS from the repo (run install.py)" if (dest / f).exists() else "not installed"))
        want = render_lua()
        have = lua_dest.read_text(encoding="utf-8") if lua_dest.exists() else None
        print(f"obs_hud.lua   : " + ("up to date" if have == want else "DIFFERS / missing (run install.py)"))
        for sc in scene_collections(obs_dir):
            print(f"registered in '{sc.stem}': {registered(sc, lua_dest)}")
        en, port = websocket_status(obs_dir)
        print(f"WebSocket     : " + ("enabled, port %s" % port if en else "DISABLED or unreadable (Tools > WebSocket Server Settings)"))
        print("OBS running   :", obs_running() if not custom else "n/a")
        return

    if not a.no_pip:
        req = HERE / "requirements.txt"
        print("Installing Python packages...")
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "-r", str(req)])
        if r.returncode:
            raise SystemExit("pip install failed")

    dest.mkdir(parents=True, exist_ok=True)
    for f in FILES:
        shutil.copy2(HERE / f, dest / f)
        print(f"Copied {f} -> {dest}")
    lua_dest.write_text(render_lua(), encoding="utf-8")
    print(f"Wrote  obs_hud.lua (python = {hud_python()})")

    if a.register:
        if not custom and obs_running():
            raise SystemExit("OBS is running: close it completely first (OBS rewrites its scene files "
                             "on exit and would undo the registration), then run again with --register.")
        for sc in scene_collections(obs_dir):
            print(f"Scene collection '{sc.stem}': {register(sc, lua_dest)}")
    else:
        regs = [registered(sc, lua_dest) for sc in scene_collections(obs_dir)]
        if not regs or not all(regs):
            print("\nNot registered in OBS yet. Either run `python install.py --register` with OBS closed,\n"
                  f"or in OBS: Tools > Scripts > + > {lua_dest}")

    en, port = websocket_status(obs_dir)
    if not en:
        ok = False
        print("\nWARNING: the OBS WebSocket server is off. Enable it: Tools > WebSocket Server Settings >\n"
              "         'Enable WebSocket server' (the HUD reads port and password from OBS itself).")
    print("\nDone. The HUD starts the next time OBS starts." if ok else "\nDone (see warning above).")


if __name__ == "__main__":
    main()

