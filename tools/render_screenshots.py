"""
Render the README images in docs/ from the REAL HUD widget (obs_hud.Island), headless.

    python tools/render_screenshots.py

The pill pixels are produced by the actual paint code (not redrawn); only the wallpaper / window
mock-ups behind it are illustrations. Needs: pip install -r requirements-dev.txt
"""
import importlib.util
import math
import os
import sys
import types

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # (offscreen has no fonts on Windows, so only elsewhere)
os.environ["QT_SCALE_FACTOR"] = "3"                      # render the pill at 3x for crisp images
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs")
os.makedirs(OUT, exist_ok=True)

from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402
from PySide6 import QtGui, QtWidgets  # noqa: E402

spec = importlib.util.spec_from_file_location("hud", os.path.join(ROOT, "obs_hud.py"))
hud = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hud)
app = QtWidgets.QApplication([])

# deterministic animation phase (the glow / dot "breathe" with the clock): freeze the clock at a peak
FAKE_NOW = 1000.0 + 0.35
hud.time = types.SimpleNamespace(time=lambda: FAKE_NOW, sleep=lambda s: None)

mk = lambda key, x, w, h, prim=False: {"key": key, "value": "id-" + key, "x": x, "y": 0, "w": w, "h": h, "primary": prim}
TWO = [mk("A/UID1", 0, 2880, 1800, True), mk("B/UID2", 2880, 1920, 1080)]


def set_state(**kw):
    with hud.state_lock:
        hud.state.update(kw)


def render(kind, active="A/UID1", expanded=False, toast="", displays=TWO, free=341.0, t="00:12:34",
           multi=True, pending_start=False):
    """-> RGBA PIL image of the pill (transparent background), tightly cropped."""
    base = dict(connected=True, recording=False, paused=False, time=t, free_gb=free, error="",
                displays=displays if multi else [], active=active,
                plan={d["key"]: ("scene", "S") for d in displays})
    if kind == "rec":
        base.update(recording=True)
    elif kind == "paused":
        base.update(recording=True, paused=True)
    elif kind == "offline":
        base.update(connected=False, error="Waiting for OBS", time="00:00:00")
    isl = hud.Island()
    isl.pending_until = 0.0
    if kind == "pending":
        isl.pending_until = FAKE_NOW + 5
        isl.pending_from = False
    set_state(**base)
    isl.vm = isl.view_model()
    isl.expand_hover = expanded
    if toast:
        isl.toast = (toast, FAKE_NOW + 5)
    idx = isl.vm["active_idx"]
    isl.sw_pos = float(idx or 0)
    isl.appear = 1.0
    isl.hiding = False
    isl.w_cur = isl._w_target = isl.target_width()
    pm = isl.grab()
    qi = pm.toImage().convertToFormat(QtGui.QImage.Format_RGBA8888)
    im = Image.frombuffer("RGBA", (qi.width(), qi.height()), bytes(qi.constBits()), "raw", "RGBA", 0, 1).copy()
    bbox = im.getchannel("A").point(lambda a: 255 if a > 3 else 0).getbbox()
    return im.crop(bbox) if bbox else im


def font(size, bold=False):
    for name in (("segoeuib.ttf" if bold else "segoeui.ttf"), "SegoeUI.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def gradient(size, stops, angle_deg=35):
    w, h = size
    img = Image.new("RGB", size)
    px = img.load()
    a = math.radians(angle_deg)
    dx, dy = math.cos(a), math.sin(a)
    span = abs(w * dx) + abs(h * dy)
    for y in range(h):
        for x in range(w):
            t = max(0.0, min(1.0, ((x * dx + y * dy) / span)))
            for i in range(len(stops) - 1):
                t0, c0 = stops[i]
                t1, c1 = stops[i + 1]
                if t0 <= t <= t1:
                    u = (t - t0) / (t1 - t0)
                    px[x, y] = tuple(int(c0[k] + (c1[k] - c0[k]) * u) for k in range(3))
                    break
    return img


def wallpaper(size, hue="blue"):
    pal = {"blue": [(0, (16, 24, 64)), (0.5, (52, 45, 120)), (1, (170, 80, 150))],
           "teal": [(0, (8, 40, 56)), (0.55, (20, 92, 110)), (1, (96, 170, 150))]}[hue]
    img = gradient((size[0] // 4, size[1] // 4), pal).resize(size, Image.BICUBIC)
    glow = Image.new("RGB", size, (0, 0, 0))
    d = ImageDraw.Draw(glow)
    d.ellipse((size[0] * .55, size[1] * .05, size[0] * 1.0, size[1] * .7), fill=(80, 60, 160))
    d.ellipse((-size[0] * .1, size[1] * .5, size[0] * .45, size[1] * 1.1), fill=(40, 90, 160))
    glow = glow.filter(ImageFilter.GaussianBlur(size[0] // 8))
    return Image.blend(img, Image.eval(Image.composite(glow, img, Image.new("L", size, 255)), lambda v: v), 0.45)


def window_mock(img, box, title="Game"):
    """A dark app-window illustration."""
    x0, y0, x1, y1 = box
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 14, x1, y1 + 14), 22, fill=(0, 0, 0, 120))
    sh = sh.filter(ImageFilter.GaussianBlur(26))
    img.alpha_composite(sh)
    d.rounded_rectangle(box, 22, fill=(24, 26, 34, 238), outline=(255, 255, 255, 38), width=2)
    d.rounded_rectangle((x0, y0, x1, y0 + 56), 22, fill=(34, 37, 48, 255))
    d.rectangle((x0, y0 + 30, x1, y0 + 56), fill=(34, 37, 48, 255))
    for i, c in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
        d.ellipse((x0 + 24 + i * 26, y0 + 20, x0 + 40 + i * 26, y0 + 36), fill=c + (255,))
    d.text(((x0 + x1) // 2 - 40, y0 + 14), title, font=font(26), fill=(210, 214, 226, 255))
    # fake content: scene blocks + lines
    cw = x1 - x0
    d.rounded_rectangle((x0 + 28, y0 + 84, x0 + cw * 0.62, y1 - 28), 14, fill=(46, 64, 110, 255))
    d.polygon([(x0 + 28, y1 - 28), (x0 + cw * 0.22, y0 + (y1 - y0) * 0.55), (x0 + cw * 0.38, y1 - 28)], fill=(70, 100, 160, 255))
    d.polygon([(x0 + cw * 0.28, y1 - 28), (x0 + cw * 0.5, y0 + (y1 - y0) * 0.42), (x0 + cw * 0.62, y1 - 28)], fill=(90, 120, 190, 255))
    rows = max(1, int((y1 - y0 - 120) // 46))
    for i in range(rows):
        d.rounded_rectangle((x0 + cw * 0.66, y0 + 90 + i * 46, x0 + cw * (0.66 + (0.3 if i % 2 else 0.22)), y0 + 108 + i * 46),
                            9, fill=(58, 62, 78, 255))
    img.alpha_composite(layer)


def paste_pill(img, pill, cx, top, scale):
    p = pill.resize((int(pill.width * scale), int(pill.height * scale)), Image.LANCZOS)
    img.alpha_composite(p, (int(cx - p.width / 2), int(top)))
    return p


def caption(d, xy, text, size=30, fill=(235, 238, 248), bold=False, anchor="ma"):
    d.text(xy, text, font=font(size, bold), fill=fill, anchor=anchor)


# ----------------------------------------------------------------------------- hero
def make_hero():
    W, H = 1800, 1000
    img = wallpaper((W, H)).convert("RGBA")
    window_mock(img, (170, 215, W - 170, H - 120), "My game")
    rec = render("rec", expanded=True)
    paste_pill(img, rec, W / 2, 46, 0.58)
    d = ImageDraw.Draw(img)
    caption(d, (W / 2, H - 92), "Press F9 to show or hide it. It is never captured in your recording.", 30, (225, 230, 245))
    img.convert("RGB").save(os.path.join(OUT, "hero.png"), optimize=True)


# ----------------------------------------------------------------------------- states
def make_states():
    rows = [("Ready", render("idle")), ("Starting…", render("pending")), ("Recording", render("rec")),
            ("Paused", render("paused")), ("Hover: free disk space", render("rec", expanded=True)),
            ("OBS not running yet", render("offline", multi=False))]
    pw = max(p.width for _, p in rows)
    cols, rpad = 2, 40
    cellw, cellh = pw * 0.62 + 120, 200
    W = int(cols * cellw + 2 * rpad)
    H = int(3 * cellh + 2 * rpad + 40)
    img = gradient((W // 4, H // 4), [(0, (22, 24, 34)), (1, (36, 30, 58))], 70).resize((W, H), Image.BICUBIC).convert("RGBA")
    d = ImageDraw.Draw(img)
    caption(d, (W / 2, 28), "Every state of the pill", 38, (245, 247, 255), True)
    for i, (label, pill) in enumerate(rows):
        c, r = i % cols, i // cols
        cx = rpad + c * cellw + cellw / 2
        cy = 110 + r * cellh
        paste_pill(img, pill, cx, cy + 40 - pill.height * 0.62 / 2, 0.62)
        caption(d, (cx, cy + 112), label, 26, (170, 178, 200))
    img.convert("RGB").save(os.path.join(OUT, "states.png"), optimize=True)


# ----------------------------------------------------------------------------- switcher
def make_switcher():
    W, H = 2000, 900
    img = Image.new("RGBA", (W, H), (14, 15, 22, 255))
    d = ImageDraw.Draw(img)
    caption(d, (W / 2, 26), "Switch the recorded screen, before or during a recording", 40, (245, 247, 255), True)

    def screen(x0, y0, w, h, hue, label, pill, scale):
        wp = wallpaper((w, h), hue).convert("RGBA")
        window_mock(wp, (int(w * .14), int(h * .30), int(w * .86), int(h * .92)), "")
        paste_pill(wp, pill, w / 2, 12, scale)
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w, h), 26, fill=255)
        frame = Image.new("RGBA", (w + 24, h + 24), (60, 62, 76, 255))
        fm = Image.new("L", frame.size, 0)
        ImageDraw.Draw(fm).rounded_rectangle((0, 0, frame.width, frame.height), 34, fill=255)
        frame.putalpha(fm)
        img.alpha_composite(frame, (x0 - 12, y0 - 12))
        img.paste(wp, (x0, y0), mask)
        caption(ImageDraw.Draw(img), (x0 + w / 2, y0 + h + 34), label, 28, (190, 196, 215))

    left = render("rec", active="A/UID1", expanded=False)
    right = render("rec", active="B/UID2", expanded=True, toast="Screen 2")
    screen(70, 150, 880, 550, "blue", "Built-in screen is being recorded", left, 0.42)
    screen(1050, 150, 880, 495, "teal", "Tap the switcher: the pill follows to the new screen", right, 0.42)
    # arrow between the screens
    d = ImageDraw.Draw(img)
    d.line([(958, 410), (1042, 410)], fill=(150, 160, 255, 255), width=8)
    d.polygon([(1042, 392), (1070, 410), (1042, 428)], fill=(150, 160, 255, 255))
    img.convert("RGB").save(os.path.join(OUT, "switcher.png"), optimize=True)


if __name__ == "__main__":
    make_hero()
    make_states()
    make_switcher()
    for f in ("hero.png", "states.png", "switcher.png"):
        im = Image.open(os.path.join(OUT, f))
        print(f, im.size, os.path.getsize(os.path.join(OUT, f)) // 1024, "KB")



