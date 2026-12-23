"""Rejim 1: Pillow yordamida lokal 2D stickman rasmlarini chizish (internet kerak emas)."""
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw

from config import VIDEO_H, VIDEO_W

SS = 2  # supersampling (silliq chiziqlar uchun)
W, H = VIDEO_W, VIDEO_H
GROUND_Y = 612

BG_NAMES = ["plain", "room", "office", "city", "nature", "space", "sea", "night", "mountain", "classroom"]
EMOTIONS = ["neutral", "happy", "sad", "shock", "angry", "thinking"]

POSES = {
    "stand": dict(la=(-10, -5), ra=(10, 5), ll=(-5, -3), rl=(5, 3)),
    "walk": dict(la=(-30, -10), ra=(30, 60), ll=(-25, -5), rl=(25, 10), lean=4),
    "run": dict(la=(-60, -150), ra=(60, 150), ll=(-45, -85), rl=(45, 5), lean=14),
    "point": dict(la=(-8, -4), ra=(90, 90), ll=(-5, -3), rl=(5, 3)),
    "wave": dict(la=(-8, -4), ra=(140, 172), ll=(-5, -3), rl=(5, 3)),
    "think": dict(la=(-8, -4), ra=(60, 200), ll=(-5, -3), rl=(5, 3)),
    "happy": dict(la=(-140, -165), ra=(140, 165), ll=(-12, -8), rl=(12, 8)),
    "jump": dict(la=(-150, -170), ra=(150, 170), ll=(-28, -10), rl=(28, 10), lift=34),
    "sad": dict(la=(-4, 0), ra=(4, 0), ll=(-4, -2), rl=(4, 2), lean=8),
    "shock": dict(la=(-70, -105), ra=(70, 105), ll=(-8, -5), rl=(8, 5)),
    "sit": dict(la=(-20, 10), ra=(20, -10), ll=(88, 2), rl=(95, 5), sit=True),
    "hold": dict(la=(-55, -95), ra=(55, 95), ll=(-5, -3), rl=(5, 3)),
    "explain": dict(la=(-45, -85), ra=(45, 85), ll=(-6, -4), rl=(6, 4)),
    "lift": dict(la=(-130, -175), ra=(130, 175), ll=(-8, -5), rl=(8, 5)),
    "fall": dict(la=(-110, -130), ra=(110, 130), ll=(-30, -50), rl=(35, 60), lean=-18, lift=20),
    "crouch": dict(la=(-30, -60), ra=(30, 60), ll=(-60, 5), rl=(60, -5), lean=10),
}
POSE_NAMES = sorted(POSES.keys())

SKY_PROPS = ["sun", "moon", "cloud", "star", "lightbulb", "heart", "rocket", "clock", "globe", "coin", "key", "shield", "phone"]
GROUND_PROPS = ["tree", "house", "book", "computer", "car", "gift", "chart", "flag"]
PROP_NAMES = sorted(SKY_PROPS + GROUND_PROPS)

LIMB = dict(head_r=40, neck=6, torso=105, ua=56, fa=50, th=68, sh=66)
INK = (22, 22, 24)


def normalize_scene(raw) -> dict:
    """LLM qaytargan sahnani xavfsiz ko'rinishga keltiradi."""
    raw = raw if isinstance(raw, dict) else {}
    bg = str(raw.get("bg", "plain")).lower()
    if bg not in BG_NAMES:
        bg = "plain"
    chars = []
    for c in (raw.get("characters") or [])[:2]:
        if isinstance(c, str):
            c = {"pose": c}
        if not isinstance(c, dict):
            continue
        pose = str(c.get("pose", "stand")).lower()
        emo = str(c.get("emotion", "neutral")).lower()
        chars.append(
            {"pose": pose if pose in POSES else "stand", "emotion": emo if emo in EMOTIONS else "neutral"}
        )
    if not chars:
        chars = [{"pose": "stand", "emotion": "neutral"}]
    props = []
    for p in (raw.get("props") or [])[:3]:
        p = str(p).lower()
        if p in PROP_NAMES and p not in props:
            props.append(p)
    return {"bg": bg, "characters": chars, "props": props}


# ----------------------------------------------------------------------------
class Cv:
    def __init__(self, bg=(255, 255, 255)):
        self.im = Image.new("RGB", (W * SS, H * SS), bg)
        self.d = ImageDraw.Draw(self.im)
        self.sky = bg

    @staticmethod
    def _s(v):
        return int(round(v * SS))

    def pts(self, p):
        return [(x * SS, y * SS) for x, y in p]

    def rect(self, x0, y0, x1, y1, fill=None, outline=None, w=0, r=0):
        box = [self._s(x0), self._s(y0), self._s(x1), self._s(y1)]
        if r:
            self.d.rounded_rectangle(box, radius=self._s(r), fill=fill, outline=outline, width=self._s(w))
        else:
            self.d.rectangle(box, fill=fill, outline=outline, width=self._s(w))

    def ell(self, cx, cy, rx, ry=None, fill=None, outline=None, w=0):
        ry = rx if ry is None else ry
        self.d.ellipse(
            [self._s(cx - rx), self._s(cy - ry), self._s(cx + rx), self._s(cy + ry)],
            fill=fill, outline=outline, width=self._s(w),
        )

    def poly(self, p, fill=None, outline=None, w=0):
        self.d.polygon(self.pts(p), fill=fill)
        if outline and w:
            self.line(list(p) + [p[0]], outline, w)

    def line(self, p, fill=INK, w=6, caps=True):
        self.d.line(self.pts(p), fill=fill, width=self._s(w), joint="curve")
        if caps:
            for x, y in (p[0], p[-1]):
                self.ell(x, y, w / 2.0, fill=fill)

    def arc(self, cx, cy, rx, ry, a0, a1, fill=INK, w=5):
        self.d.arc(
            [self._s(cx - rx), self._s(cy - ry), self._s(cx + rx), self._s(cy + ry)],
            a0, a1, fill=fill, width=self._s(w),
        )

    def vgrad(self, y0, y1, c0, c1):
        n = max(1, int((y1 - y0) / 3))
        for i in range(n):
            t = i / max(1, n - 1)
            col = tuple(int(c0[k] + (c1[k] - c0[k]) * t) for k in range(3))
            self.rect(0, y0 + (y1 - y0) * i / n, W, y0 + (y1 - y0) * (i + 1) / n + 1, fill=col)


# ----------------------------------------------------------------------------
# Fonlar
def _clouds(cv, rng, n=3, y_range=(60, 200), col=(255, 255, 255)):
    for _ in range(n):
        x, y, s = rng.randint(80, W - 80), rng.randint(*y_range), rng.uniform(0.6, 1.1)
        for dx, dy, r in ((0, 0, 34), (34, 8, 28), (-34, 10, 26), (8, -16, 26)):
            cv.ell(x + dx * s, y + dy * s, r * s, fill=col)


def draw_bg(cv: Cv, name: str, rng: random.Random):
    ground_line = GROUND_Y
    if name == "room":
        cv.rect(0, 0, W, H, fill=(243, 233, 215))
        cv.rect(0, ground_line - 10, W, H, fill=(201, 166, 107))
        cv.rect(0, ground_line - 16, W, ground_line - 6, fill=(170, 140, 90))
        cv.rect(150, 110, 380, 330, fill=(190, 227, 245), outline=(120, 100, 70), w=8)
        cv.line([(265, 110), (265, 330)], (120, 100, 70), 6, caps=False)
        cv.line([(150, 220), (380, 220)], (120, 100, 70), 6, caps=False)
        cv.rect(900, 130, 1080, 260, fill=(250, 250, 250), outline=(120, 90, 60), w=8)
        cv.ell(990, 195, 40, 28, fill=(160, 200, 160))
        cv.sky = (243, 233, 215)
    elif name == "office":
        cv.rect(0, 0, W, H, fill=(232, 238, 244))
        cv.rect(0, ground_line - 10, W, H, fill=(176, 184, 197))
        cv.rect(120, 90, 520, 340, fill=(200, 226, 245), outline=(110, 120, 135), w=8)
        for i in range(1, 6):
            cv.line([(120, 90 + i * 42), (520, 90 + i * 42)], (110, 120, 135), 3, caps=False)
        cv.rect(1040, 480, 1120, ground_line - 10, fill=(150, 100, 70))
        cv.ell(1080, 450, 55, 45, fill=(90, 170, 100))
        cv.ell(1050, 430, 38, 34, fill=(70, 150, 90))
        cv.sky = (232, 238, 244)
    elif name == "classroom":
        cv.rect(0, 0, W, H, fill=(238, 233, 222))
        cv.rect(0, ground_line - 10, W, H, fill=(184, 140, 95))
        cv.rect(300, 80, 980, 360, fill=(48, 92, 70), outline=(139, 99, 60), w=14)
        cv.line([(380, 170), (520, 150), (640, 190), (780, 160)], (235, 235, 235), 4)
        cv.ell(860, 260, 40, fill=None, outline=(235, 235, 235), w=4)
        cv.sky = (238, 233, 222)
    elif name == "city":
        cv.vgrad(0, ground_line, (168, 216, 240), (234, 246, 253))
        cv.sky = (168, 216, 240)
        _clouds(cv, rng, 2)
        x = -20
        while x < W:
            bw, bh = rng.randint(90, 150), rng.randint(150, 340)
            shade = rng.randint(120, 170)
            col = (shade, shade + 10, shade + 25)
            cv.rect(x, ground_line - bh, x + bw, ground_line, fill=col)
            for wy in range(ground_line - bh + 20, ground_line - 30, 34):
                for wx in range(int(x) + 14, int(x + bw) - 18, 28):
                    cv.rect(wx, wy, wx + 12, wy + 16, fill=(235, 240, 250))
            x += bw + rng.randint(4, 18)
        cv.rect(0, ground_line, W, H, fill=(107, 114, 128))
        for dx in range(0, W, 120):
            cv.rect(dx + 20, ground_line + 62, dx + 80, ground_line + 70, fill=(240, 240, 240))
    elif name == "nature":
        cv.vgrad(0, ground_line, (140, 205, 245), (225, 244, 252))
        cv.sky = (140, 205, 245)
        _clouds(cv, rng, 3)
        cv.ell(250, ground_line + 40, 420, 190, fill=(130, 195, 115))
        cv.ell(980, ground_line + 60, 480, 220, fill=(112, 180, 100))
        cv.rect(0, ground_line, W, H, fill=(124, 195, 110))
    elif name == "space":
        cv.rect(0, 0, W, H, fill=(11, 16, 48))
        cv.sky = (11, 16, 48)
        for _ in range(130):
            cv.ell(rng.randint(0, W), rng.randint(0, ground_line - 40), rng.choice((1, 1.5, 2, 2.5)), fill=(240, 240, 255))
        cv.ell(1030, 170, 85, fill=(214, 120, 90))
        cv.ell(1030, 170, 140, 22, fill=None, outline=(235, 200, 170), w=5)
        cv.ell(640, ground_line + 230, 900, 230, fill=(156, 163, 175))
        for cx, cy, r in ((200, 680, 40), (520, 700, 26), (900, 670, 34)):
            cv.ell(cx, cy, r, r * 0.45, fill=(130, 136, 148))
    elif name == "sea":
        cv.vgrad(0, 400, (150, 210, 245), (225, 244, 252))
        cv.sky = (150, 210, 245)
        _clouds(cv, rng, 2)
        cv.rect(0, 400, W, 570, fill=(59, 163, 216))
        for yy in range(420, 560, 34):
            pts = [(x, yy + 7 * math.sin(x / 38.0 + yy)) for x in range(0, W + 20, 20)]
            cv.line(pts, (170, 220, 245), 4, caps=False)
        cv.rect(0, 565, W, H, fill=(242, 217, 160))
    elif name == "night":
        cv.vgrad(0, ground_line, (11, 29, 58), (29, 59, 107))
        cv.sky = (11, 29, 58)
        for _ in range(90):
            cv.ell(rng.randint(0, W), rng.randint(0, ground_line - 120), rng.choice((1, 1.5, 2)), fill=(250, 250, 230))
        cv.rect(0, ground_line, W, H, fill=(31, 41, 55))
    elif name == "mountain":
        cv.vgrad(0, ground_line, (150, 205, 240), (230, 245, 252))
        cv.sky = (150, 205, 240)
        for cx, top, bw in ((260, 200, 300), (620, 150, 360), (1000, 230, 300)):
            cv.poly([(cx - bw, ground_line), (cx, top), (cx + bw, ground_line)], fill=(120, 132, 150))
            cv.poly([(cx - 70, top + 100), (cx, top), (cx + 70, top + 100), (cx + 25, top + 80), (cx - 10, top + 110)], fill=(245, 248, 252))
        cv.rect(0, ground_line - 6, W, H, fill=(110, 160, 100))
    else:  # plain
        cv.rect(0, 0, W, H, fill=(250, 247, 240))
        cv.sky = (250, 247, 240)
        cv.rect(0, ground_line, W, H, fill=(233, 228, 216))
        cv.line([(0, ground_line), (W, ground_line)], (200, 195, 180), 4, caps=False)


# ----------------------------------------------------------------------------
# Rekvizitlar. Osmon rekvizitlari markazdan, yer rekvizitlari pastki markazdan chiziladi.
def prop_sun(cv, x, y, s):
    for i in range(12):
        a = i * math.pi / 6
        cv.line([(x + math.cos(a) * 58 * s, y + math.sin(a) * 58 * s), (x + math.cos(a) * 78 * s, y + math.sin(a) * 78 * s)], (250, 190, 40), 6 * s)
    cv.ell(x, y, 45 * s, fill=(255, 214, 64), outline=(240, 170, 30), w=4)


def prop_moon(cv, x, y, s):
    cv.ell(x, y, 46 * s, fill=(252, 240, 180))
    cv.ell(x + 20 * s, y - 8 * s, 40 * s, fill=cv.sky)


def prop_cloud(cv, x, y, s):
    for dx, dy, r in ((0, 0, 36), (38, 8, 30), (-38, 10, 28), (10, -18, 28)):
        cv.ell(x + dx * s, y + dy * s, r * s, fill=(255, 255, 255), outline=(200, 210, 225), w=2)
    for dx, dy, r in ((0, 0, 34), (38, 8, 28), (-38, 10, 26), (10, -18, 26)):
        cv.ell(x + dx * s, y + dy * s, r * s, fill=(255, 255, 255))


def prop_star(cv, x, y, s):
    p = []
    for i in range(10):
        r = (50 if i % 2 == 0 else 22) * s
        a = -math.pi / 2 + i * math.pi / 5
        p.append((x + r * math.cos(a), y + r * math.sin(a)))
    cv.poly(p, fill=(255, 205, 50), outline=(220, 150, 20), w=4 * s)


def prop_lightbulb(cv, x, y, s):
    for i in range(7):
        a = -math.pi + i * math.pi / 6
        cv.line([(x + math.cos(a) * 62 * s, y + math.sin(a) * 62 * s), (x + math.cos(a) * 82 * s, y + math.sin(a) * 82 * s)], (250, 200, 50), 5 * s)
    cv.ell(x, y, 44 * s, fill=(255, 232, 100), outline=(220, 170, 30), w=4)
    cv.rect(x - 20 * s, y + 38 * s, x + 20 * s, y + 66 * s, fill=(150, 156, 168), r=6)
    cv.line([(x - 18 * s, y + 52 * s), (x + 18 * s, y + 52 * s)], (110, 116, 128), 3 * s, caps=False)


def prop_heart(cv, x, y, s):
    p = []
    for i in range(90):
        t = i / 90 * 2 * math.pi
        hx = 16 * math.sin(t) ** 3
        hy = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        p.append((x + hx * 3.4 * s, y + hy * 3.4 * s))
    cv.poly(p, fill=(232, 64, 90))


def prop_coin(cv, x, y, s):
    cv.ell(x, y, 46 * s, fill=(250, 200, 50), outline=(200, 140, 20), w=5)
    cv.ell(x, y, 30 * s, fill=None, outline=(215, 160, 30), w=4)


def prop_clock(cv, x, y, s):
    cv.ell(x, y, 50 * s, fill=(255, 255, 255), outline=(40, 40, 50), w=6)
    cv.line([(x, y), (x, y - 32 * s)], (40, 40, 50), 5 * s)
    cv.line([(x, y), (x + 24 * s, y + 8 * s)], (40, 40, 50), 5 * s)
    cv.ell(x, y, 4 * s, fill=(40, 40, 50))


def prop_globe(cv, x, y, s):
    cv.ell(x, y, 52 * s, fill=(70, 150, 220), outline=(30, 90, 150), w=4)
    cv.ell(x - 14 * s, y - 10 * s, 18 * s, 14 * s, fill=(100, 190, 110))
    cv.ell(x + 18 * s, y + 16 * s, 14 * s, 18 * s, fill=(100, 190, 110))


def prop_key(cv, x, y, s):
    cv.ell(x - 30 * s, y, 24 * s, fill=None, outline=(230, 180, 40), w=8 * s)
    cv.line([(x - 6 * s, y), (x + 54 * s, y)], (230, 180, 40), 8 * s)
    cv.line([(x + 36 * s, y), (x + 36 * s, y + 18 * s)], (230, 180, 40), 7 * s)
    cv.line([(x + 52 * s, y), (x + 52 * s, y + 14 * s)], (230, 180, 40), 7 * s)


def prop_shield(cv, x, y, s):
    p = [(x - 44 * s, y - 50 * s), (x + 44 * s, y - 50 * s), (x + 44 * s, y + 5 * s), (x, y + 56 * s), (x - 44 * s, y + 5 * s)]
    cv.poly(p, fill=(70, 120, 200), outline=(30, 60, 120), w=5)
    cv.line([(x, y - 40 * s), (x, y + 40 * s)], (200, 220, 250), 5 * s, caps=False)


def prop_phone(cv, x, y, s):
    cv.rect(x - 28 * s, y - 52 * s, x + 28 * s, y + 52 * s, fill=(40, 44, 56), r=9)
    cv.rect(x - 22 * s, y - 42 * s, x + 22 * s, y + 38 * s, fill=(120, 190, 240), r=4)


def prop_rocket(cv, x, y, s):
    cv.poly([(x - 14 * s, y + 40 * s), (x, y + 90 * s), (x + 14 * s, y + 40 * s)], fill=(250, 150, 40))
    cv.poly([(x - 26 * s, y + 20 * s), (x - 50 * s, y + 56 * s), (x - 20 * s, y + 44 * s)], fill=(220, 60, 60))
    cv.poly([(x + 26 * s, y + 20 * s), (x + 50 * s, y + 56 * s), (x + 20 * s, y + 44 * s)], fill=(220, 60, 60))
    cv.ell(x, y, 28 * s, 56 * s, fill=(245, 245, 250), outline=(120, 125, 140), w=4)
    cv.poly([(x - 24 * s, y - 36 * s), (x, y - 80 * s), (x + 24 * s, y - 36 * s)], fill=(220, 60, 60))
    cv.ell(x, y - 6 * s, 12 * s, fill=(120, 190, 240), outline=(80, 90, 110), w=3)


def prop_tree(cv, x, y, s):
    cv.rect(x - 11 * s, y - 100 * s, x + 11 * s, y, fill=(130, 90, 55))
    cv.ell(x, y - 150 * s, 62 * s, fill=(70, 160, 90))
    cv.ell(x - 28 * s, y - 120 * s, 40 * s, fill=(80, 175, 100))
    cv.ell(x + 30 * s, y - 126 * s, 38 * s, fill=(60, 150, 85))


def prop_house(cv, x, y, s):
    cv.rect(x - 80 * s, y - 120 * s, x + 80 * s, y, fill=(240, 210, 160), outline=(120, 90, 60), w=4)
    cv.poly([(x - 100 * s, y - 120 * s), (x, y - 200 * s), (x + 100 * s, y - 120 * s)], fill=(200, 80, 70))
    cv.rect(x - 18 * s, y - 70 * s, x + 18 * s, y, fill=(130, 90, 55))
    cv.rect(x + 36 * s, y - 94 * s, x + 66 * s, y - 62 * s, fill=(190, 227, 245), outline=(120, 90, 60), w=3)
    cv.rect(x - 66 * s, y - 94 * s, x - 36 * s, y - 62 * s, fill=(190, 227, 245), outline=(120, 90, 60), w=3)


def prop_book(cv, x, y, s):
    cv.rect(x - 50 * s, y - 20 * s, x + 50 * s, y, fill=(70, 110, 190), r=3)
    cv.rect(x - 46 * s, y - 40 * s, x + 46 * s, y - 20 * s, fill=(210, 80, 80), r=3)
    cv.rect(x - 52 * s, y - 56 * s, x + 44 * s, y - 40 * s, fill=(240, 190, 60), r=3)


def prop_computer(cv, x, y, s):
    cv.rect(x - 70 * s, y - 130 * s, x + 70 * s, y - 40 * s, fill=(45, 50, 62), r=8)
    cv.rect(x - 60 * s, y - 121 * s, x + 60 * s, y - 49 * s, fill=(120, 190, 240), r=4)
    cv.rect(x - 8 * s, y - 40 * s, x + 8 * s, y - 14 * s, fill=(90, 96, 110))
    cv.rect(x - 52 * s, y - 14 * s, x + 52 * s, y, fill=(170, 176, 188), r=5)


def prop_car(cv, x, y, s):
    cv.rect(x - 100 * s, y - 56 * s, x + 100 * s, y - 14 * s, fill=(220, 70, 70), r=14)
    cv.poly([(x - 56 * s, y - 56 * s), (x - 34 * s, y - 96 * s), (x + 40 * s, y - 96 * s), (x + 70 * s, y - 56 * s)], fill=(200, 60, 60))
    cv.poly([(x - 42 * s, y - 58 * s), (x - 28 * s, y - 88 * s), (x + 34 * s, y - 88 * s), (x + 56 * s, y - 58 * s)], fill=(190, 227, 245))
    for dx in (-58, 58):
        cv.ell(x + dx * s, y - 12 * s, 24 * s, fill=(35, 35, 40))
        cv.ell(x + dx * s, y - 12 * s, 10 * s, fill=(170, 170, 180))


def prop_gift(cv, x, y, s):
    cv.rect(x - 50 * s, y - 80 * s, x + 50 * s, y, fill=(230, 90, 110), r=4)
    cv.rect(x - 56 * s, y - 100 * s, x + 56 * s, y - 78 * s, fill=(240, 110, 130), r=4)
    cv.rect(x - 7 * s, y - 100 * s, x + 7 * s, y, fill=(250, 220, 90))
    cv.ell(x - 18 * s, y - 112 * s, 18 * s, 12 * s, fill=None, outline=(250, 220, 90), w=6 * s)
    cv.ell(x + 18 * s, y - 112 * s, 18 * s, 12 * s, fill=None, outline=(250, 220, 90), w=6 * s)


def prop_chart(cv, x, y, s):
    cv.line([(x - 80 * s, y - 130 * s), (x - 80 * s, y), (x + 80 * s, y)], (60, 64, 76), 5 * s)
    for i, (h, col) in enumerate(((40, (110, 170, 230)), (70, (110, 170, 230)), (100, (90, 190, 130)), (128, (90, 190, 130)))):
        bx = x - 62 * s + i * 38 * s
        cv.rect(bx, y - h * s, bx + 26 * s, y - 3, fill=col)


def prop_flag(cv, x, y, s):
    cv.line([(x, y), (x, y - 170 * s)], (110, 80, 50), 7 * s)
    cv.poly([(x, y - 170 * s), (x + 90 * s, y - 145 * s), (x, y - 110 * s)], fill=(225, 70, 70))


PROP_FUNCS = {
    "sun": prop_sun, "moon": prop_moon, "cloud": prop_cloud, "star": prop_star, "lightbulb": prop_lightbulb,
    "heart": prop_heart, "coin": prop_coin, "clock": prop_clock, "globe": prop_globe, "key": prop_key,
    "shield": prop_shield, "phone": prop_phone, "rocket": prop_rocket, "tree": prop_tree, "house": prop_house,
    "book": prop_book, "computer": prop_computer, "car": prop_car, "gift": prop_gift, "chart": prop_chart,
    "flag": prop_flag,
}


# ----------------------------------------------------------------------------
def _vec(angle, facing):
    r = math.radians(angle)
    return math.sin(r) * facing, math.cos(r)


def _limb(origin, angles, l1, l2, facing):
    v1, v2 = _vec(angles[0], facing), _vec(angles[1], facing)
    mid = (origin[0] + v1[0] * l1, origin[1] + v1[1] * l1)
    end = (mid[0] + v2[0] * l2, mid[1] + v2[1] * l2)
    return mid, end


def draw_stickman(cv: Cv, x, ground_y, pose_name, emotion, facing=1, scale=1.0, color=INK):
    p = POSES.get(pose_name, POSES["stand"])
    L = {k: v * scale for k, v in LIMB.items()}
    lw = 7.0 * scale
    lift = p.get("lift", 0) * scale
    lean = math.radians(p.get("lean", 0))

    rel_l = _limb((0, 0), p["ll"], L["th"], L["sh"], facing)
    rel_r = _limb((0, 0), p["rl"], L["th"], L["sh"], facing)
    max_y = max(rel_l[1][1], rel_r[1][1])
    hip = (x, ground_y - lift - max_y)

    # stul (o'tirish pozasi uchun)
    if p.get("sit"):
        sx = hip[0]
        cv.line([(sx - 42 * facing * scale, hip[1] + 9 * scale), (sx + 30 * facing * scale, hip[1] + 9 * scale)], (140, 100, 62), 9 * scale)
        cv.line([(sx - 42 * facing * scale, hip[1] + 9 * scale), (sx - 42 * facing * scale, hip[1] - 100 * scale)], (140, 100, 62), 9 * scale)
        cv.line([(sx - 38 * facing * scale, hip[1] + 9 * scale), (sx - 38 * facing * scale, ground_y)], (140, 100, 62), 8 * scale)
        cv.line([(sx + 28 * facing * scale, hip[1] + 9 * scale), (sx + 28 * facing * scale, ground_y)], (140, 100, 62), 8 * scale)

    tv = (math.sin(lean) * facing, -math.cos(lean))
    top = (hip[0] + tv[0] * L["torso"], hip[1] + tv[1] * L["torso"])
    shoulder = (hip[0] + tv[0] * L["torso"] * 0.93, hip[1] + tv[1] * L["torso"] * 0.93)
    r = L["head_r"]
    hc = (top[0] + tv[0] * (r + L["neck"]), top[1] + tv[1] * (r + L["neck"]))
    if emotion == "sad":
        hc = (hc[0] + 3 * facing * scale, hc[1] + 7 * scale)

    # oyoqlar
    for ang in (p["ll"], p["rl"]):
        mid, end = _limb(hip, ang, L["th"], L["sh"], facing)
        cv.line([hip, mid, end], color, lw)
    # tana
    cv.line([hip, top], color, lw)
    # qo'llar
    for ang in (p["la"], p["ra"]):
        mid, end = _limb(shoulder, ang, L["ua"], L["fa"], facing)
        cv.line([shoulder, mid, end], color, lw)

    # bosh
    cv.ell(hc[0], hc[1], r, fill=(255, 255, 255), outline=color, w=lw * 0.9)
    ex = facing * 0.16 * r
    eyes = [(hc[0] + ex - 0.34 * r, hc[1] - 0.1 * r), (hc[0] + ex + 0.34 * r, hc[1] - 0.1 * r)]
    er = max(3.0, 0.13 * r)
    if emotion == "shock":
        er *= 1.25
    for ex_, ey_ in eyes:
        cv.ell(ex_, ey_, er, fill=color)
    mx, my = hc[0] + ex, hc[1] + 0.42 * r
    if emotion == "happy":
        cv.arc(mx, my - 0.18 * r, 0.34 * r, 0.26 * r, 15, 165, color, 4.5 * scale)
    elif emotion == "sad":
        cv.arc(mx, my + 0.16 * r, 0.3 * r, 0.22 * r, 200, 340, color, 4.5 * scale)
        cv.line([(eyes[0][0] - 0.2 * r, eyes[0][1] - 0.3 * r), (eyes[0][0] + 0.16 * r, eyes[0][1] - 0.42 * r)], color, 3.5 * scale)
        cv.line([(eyes[1][0] + 0.2 * r, eyes[1][1] - 0.3 * r), (eyes[1][0] - 0.16 * r, eyes[1][1] - 0.42 * r)], color, 3.5 * scale)
    elif emotion == "shock":
        cv.ell(mx, my + 0.02 * r, 0.14 * r, 0.2 * r, fill=None, outline=color, w=4 * scale)
    elif emotion == "angry":
        cv.line([(eyes[0][0] - 0.2 * r, eyes[0][1] - 0.42 * r), (eyes[0][0] + 0.2 * r, eyes[0][1] - 0.2 * r)], color, 4.5 * scale)
        cv.line([(eyes[1][0] + 0.2 * r, eyes[1][1] - 0.42 * r), (eyes[1][0] - 0.2 * r, eyes[1][1] - 0.2 * r)], color, 4.5 * scale)
        cv.line([(mx - 0.22 * r, my + 0.05 * r), (mx + 0.22 * r, my + 0.05 * r)], color, 4.5 * scale)
    elif emotion == "thinking":
        cv.line([(mx - 0.1 * r, my), (mx + 0.24 * r, my - 0.05 * r)], color, 4 * scale)
        for i, rr in enumerate((6, 10, 18)):
            cv.ell(hc[0] + (r * 0.9 + i * 22 * scale) * facing, hc[1] - r * 1.0 - i * 20 * scale, rr * scale, fill=(255, 255, 255), outline=color, w=2.5 * scale)
    else:
        cv.line([(mx - 0.2 * r, my), (mx + 0.2 * r, my)], color, 4 * scale)
    if emotion == "shock":
        for a in (-35, 0, 35):
            ar = math.radians(a - 90)
            cv.line(
                [(hc[0] + math.cos(ar) * (r + 14 * scale), hc[1] + math.sin(ar) * (r + 14 * scale)),
                 (hc[0] + math.cos(ar) * (r + 36 * scale), hc[1] + math.sin(ar) * (r + 36 * scale))],
                color, 4 * scale,
            )
    return hc


def render_scene(scene: dict, seed: int, out_path: Path):
    scene = normalize_scene(scene)
    rng = random.Random(seed * 7919 + 13)
    cv = Cv()
    draw_bg(cv, scene["bg"], rng)

    chars, props = scene["characters"], scene["props"]
    ground_props = [p for p in props if p in GROUND_PROPS]
    sky_props = [p for p in props if p in SKY_PROPS]

    if len(chars) == 1:
        positions = [0.32 if ground_props else 0.5]
        scale = 1.12
    else:
        positions = [0.27, 0.52]
        scale = 1.0
    facings = [1, -1] if len(chars) == 2 else [1]
    if len(chars) == 1 and ground_props:
        facings = [1]

    gx_slots = [0.78, 0.92, 0.66] if len(chars) == 1 else [0.83, 0.94, 0.9]
    for i, pr in enumerate(ground_props[:2]):
        PROP_FUNCS[pr](cv, gx_slots[i] * W, GROUND_Y + 4, 0.95 if i == 0 else 0.7)
    sky_slots = [(0.8, 130), (0.18, 150), (0.5, 100)]
    for i, pr in enumerate(sky_props[:3]):
        sx, sy = sky_slots[i]
        PROP_FUNCS[pr](cv, sx * W, sy, 1.0)

    for c, px, fc in zip(chars, positions, facings):
        draw_stickman(cv, px * W, GROUND_Y, c["pose"], c["emotion"], facing=fc, scale=scale)

    img = cv.im.resize((W, H), Image.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG", optimize=False)
    return out_path
