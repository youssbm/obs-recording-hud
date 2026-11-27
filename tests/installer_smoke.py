"""
Installer smoke test (runs anywhere, touches nothing real): builds a fake OBS config folder in a temp dir and
checks install.py's deploy / register / check / uninstall behaviour, idempotency and that other settings survive.

    python tests/installer_smoke.py
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL = os.path.join(ROOT, "install.py")
res = []


def check(name, ok, info=""):
    res.append(ok)
    print(("PASS " if ok else "FAIL ") + name, "" if ok else info)


def run(obs, *args):
    p = subprocess.run([sys.executable, INSTALL, "--obs-dir", obs, "--no-pip", *args],
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


with tempfile.TemporaryDirectory() as obs:
    os.makedirs(os.path.join(obs, "basic", "scenes"))
    os.makedirs(os.path.join(obs, "plugin_config", "obs-websocket"))
    scene = os.path.join(obs, "basic", "scenes", "Main.json")
    other = os.path.join(obs, "basic", "scenes", "Other.json")
    json.dump({"name": "Main", "sources": [{"id": "x"}],
               "modules": {"scripts-tool": [{"path": "/somewhere/else.lua", "settings": {}}], "output-timer": {"a": 1}}},
              open(scene, "w"))
    json.dump({"name": "Other", "sources": []}, open(other, "w"))
    open(os.path.join(obs, "user.ini"), "w").write("[Basic]\nSceneCollectionFile=Main\n")
    json.dump({"server_enabled": False, "server_port": 4455}, open(os.path.join(obs, "plugin_config", "obs-websocket", "config.json"), "w"))
    lua = os.path.join(obs, "obs-hud", "obs_hud.lua")

    rc, out = run(obs)
    check("deploy exits 0", rc == 0, out)
    check("files copied", os.path.exists(os.path.join(obs, "obs-hud", "obs_hud.py")) and os.path.exists(lua))
    text = open(lua, encoding="utf-8").read()
    check("python path filled into the launcher", "__PYTHON__" not in text and "local PYTHON =" in text, text[:300])
    check("warns that the WebSocket server is off", "WebSocket server is off" in out, out)
    check("not registered without --register", "Not registered in OBS yet" in out, out)

    rc, out = run(obs, "--register")
    check("register exits 0", rc == 0, out)
    d = json.load(open(scene, encoding="utf-8"))
    paths = [e["path"] for e in d["modules"]["scripts-tool"]]
    check("script registered, existing script + other settings kept",
          any(p.endswith("obs_hud.lua") for p in paths) and "/somewhere/else.lua" in paths
          and d["modules"]["output-timer"] == {"a": 1} and d["sources"] == [{"id": "x"}], d)
    check("inactive scene collection left untouched", json.load(open(other)) == {"name": "Other", "sources": []})
    check("backup written", any(".bak-hud-" in f for f in os.listdir(os.path.join(obs, "basic", "scenes"))))
    n = len(paths)
    run(obs, "--register")
    d = json.load(open(scene, encoding="utf-8"))
    check("register is idempotent", len(d["modules"]["scripts-tool"]) == n)

    rc, out = run(obs, "--check")
    check("--check reports up to date + registered", "up to date" in out and "True" in out and rc == 0, out)
    open(os.path.join(obs, "obs-hud", "obs_hud.py"), "a").write("# drift\n")
    rc, out = run(obs, "--check")
    check("--check notices a drifted copy", "DIFFERS" in out, out)

    rc, out = run(obs, "--uninstall")
    check("uninstall exits 0", rc == 0, out)
    d = json.load(open(scene, encoding="utf-8"))
    check("uninstall removes only our script", [e["path"] for e in d["modules"]["scripts-tool"]] == ["/somewhere/else.lua"], d)
    check("deployed folder deleted", not os.path.exists(os.path.join(obs, "obs-hud")))
    rc, out = run(obs, "--uninstall")
    check("uninstall is idempotent", rc == 0 and "was not registered" in out, out)

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
