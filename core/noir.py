"""Detektiv viktorina uchun lokal "noir" kartalar (Pillow, internet kerak emas).

Kartalar: intro, title (keys), scene (voqea joyi), suspects (gumondorlar saf), suspect (bitta gumondor),
clue (dalil), timer (taymer), reveal (aybdor), reasoning (isbot), score (yakun).
"""
import math
import random
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from config import VIDEO_H, VIDEO_W

W, H = VIDEO_W, VIDEO_H

GOLD = (224, 178, 82)
RED = (196, 48, 43)
PAPER = (228, 216, 188)
INK = (24, 22, 26)
WHITE = (240, 238, 232)
GRAY = (150, 156, 172)
ACCENTS = [(224, 178, 82), (72, 190, 190), (214, 72, 82), (160, 110, 220)]  # A, B, C, D
LETTERS = "ABCD"

TRAITS = ["fedora", "cap", "glasses", "mustache", "beard", "long_hair", "bald", "bowtie", "scarf", "tie", "earrings"]

LABELS = {
    "English": dict(quiz="DETECTIVE QUIZ", case="CASE", suspects="SUSPECTS", who="WHO DID IT?", guilty="GUILTY",
                    evidence="EVIDENCE", scene="CRIME SCENE", reasoning="THE REASONING", solved="CASE SOLVED",
                    culprit="THE CULPRIT", score_q="HOW MANY DID YOU SOLVE?", confidential="CONFIDENTIAL"),
    "Spanish": dict(quiz="QUIZ DE DETECTIVES", case="CASO", suspects="SOSPECHOSOS", who="¿QUIÉN FUE?",
                    guilty="CULPABLE", evidence="PRUEBA", scene="ESCENA DEL CRIMEN", reasoning="LA DEDUCCIÓN",
                    solved="CASO RESUELTO", culprit="EL CULPABLE", score_q="¿CUÁNTOS RESOLVISTE?",
                    confidential="CONFIDENCIAL"),
    "Uzbek": dict(quiz="DETEKTIV VIKTORINA", case="KEYS", suspects="GUMONDORLAR", who="KIM QILDI?", guilty="AYBDOR",
                  evidence="DALIL", scene="VOQEA JOYI", reasoning="ISBOT", solved="KEYS YECHILDI",
                  culprit="AYBDOR SHU", score_q="NECHTASINI TOPDINGIZ?", confidential="MAXFIY"),
}


def labels(lang):
    return LABELS.get(lang, LABELS["English"])


# ---------------------------------------------------------------- shriftlar
_FONTS = {
    "serif_b": ["georgiab.ttf", "Georgia Bold.ttf", "DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf"],
    "serif": ["georgia.ttf", "Georgia.ttf", "DejaVuSerif.ttf", "LiberationSerif-Regular.ttf"],
    "serif_i": ["georgiai.ttf", "Georgia Italic.ttf", "DejaVuSerif-Italic.ttf", "LiberationSerif-Italic.ttf"],
    "sans_b": ["arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"],
    "sans": ["arial.ttf", "Arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"],
    "impact": ["impact.ttf", "Impact.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"],
}


@lru_cache(maxsize=256)
def font(kind, size):
    for name in _FONTS[kind]:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def text_w(d, text, fnt):
    return d.textlength(text, font=fnt)


def wrap(d, text, fnt, max_w):
    words, lines, cur = str(text).split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if text_w(d, t, fnt) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit(d, text, kind, max_w, max_h, start, minimum=22, gap=1.22):
    """matn berilgan qutiga sig'guncha shriftni kichraytiradi. (font, lines, line_h) qaytaradi."""
    size = start
    while True:
        f = font(kind, size)
        lines = wrap(d, text, f, max_w)
        lh = int(size * gap)
        if len(lines) * lh <= max_h or size <= minimum:
            return f, lines, lh
        size -= 2


def draw_lines(d, x, y, lines, fnt, fill, lh, align="left", cx=None):
    for ln in lines:
        if align == "center":
            d.text((cx - text_w(d, ln, fnt) / 2, y), ln, font=fnt, fill=fill)
        else:
            d.text((x, y), ln, font=fnt, fill=fill)
        y += lh
    return y


def spaced(d, x, y, text, fnt, fill, spacing=6, center=False):
    total = sum(text_w(d, c, fnt) + spacing for c in text) - spacing
    if center:
        x = x - total / 2
    for c in text:
        d.text((x, y), c, font=fnt, fill=fill)
        x += text_w(d, c, fnt) + spacing
    return total


# ---------------------------------------------------------------- fon
def background(seed, tone=(15, 21, 36), spot=(0.5, 0.35)):
    rng = random.Random(seed)
    base = Image.new("RGB", (W, H), tone)
    grad = Image.linear_gradient("L").resize((W, H))
    base = Image.composite(Image.new("RGB", (W, H), (5, 7, 13)), base, grad.point(lambda v: int(v * 0.85)))

    # jalyuzi nuri (noir klassikasi)
    blinds = Image.new("L", (W, H), 0)
    bd = ImageDraw.Draw(blinds)
    off = rng.randint(0, 60)
    for x in range(-H, W + H, 78):
        bd.polygon([(x + off, 0), (x + off + 30, 0), (x + off + 30 - H // 2, H), (x + off - H // 2, H)], fill=255)
    blinds = blinds.filter(ImageFilter.GaussianBlur(9))
    glow = Image.radial_gradient("L").resize((W, H))
    glow = ImageChops.invert(glow)
    mask = ImageChops.multiply(blinds, glow).point(lambda v: int(v * 0.16))
    cx, cy = int(spot[0] * W) - W // 2, int(spot[1] * H) - H // 2
    mask = ImageChops.offset(mask, cx, cy)
    base = ImageChops.add(base, Image.merge("RGB", [mask.point(lambda v: int(v * 0.95)), mask.point(lambda v: int(v * 0.9)),
                                                      mask.point(lambda v: int(v * 0.75))]))
    # vignette
    vig = Image.radial_gradient("L").resize((W, H)).point(lambda v: int(max(0, v - 90) * 1.2))
    base = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), base, vig)
    # kino doni
    grain = Image.effect_noise((W, H), 26).convert("RGB")
    return Image.blend(base, grain, 0.05)


def frame(img, tag=None):
    d = ImageDraw.Draw(img)
    d.rectangle([34, 34, W - 34, H - 34], outline=(224, 178, 82), width=2)
    d.rectangle([42, 42, W - 42, H - 42], outline=(90, 74, 40), width=1)
    if tag:
        spaced(d, 70, 56, tag, font("sans_b", 18), (130, 120, 90), 4)
    return img


def shadow(base, layer, pos, blur=14, opacity=150, offset=(10, 14)):
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sh.putalpha(layer.getchannel("A").point(lambda v: min(255, int(v * opacity / 255))))
    sh_full = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh_full.paste(sh, (pos[0] + offset[0], pos[1] + offset[1]), sh)
    sh_full = sh_full.filter(ImageFilter.GaussianBlur(blur))
    base.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), sh_full.getchannel("A"))


# ---------------------------------------------------------------- yordamchi shakllar
def magnifier(img, cx, cy, r, color=GOLD, width=None):
    width = width or max(6, r // 7)
    lay = Image.new("RGBA", (r * 4, r * 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    c = r * 2
    d.line([(c + r * 0.72, c + r * 0.72), (c + r * 1.75, c + r * 1.75)], fill=color + (255,), width=int(width * 1.9))
    d.ellipse([c - r, c - r, c + r, c + r], fill=(60, 110, 150, 70), outline=color + (255,), width=width)
    d.arc([c - r * 0.72, c - r * 0.72, c + r * 0.72, c + r * 0.72], 200, 260, fill=(255, 255, 255, 170), width=max(3, width // 2))
    img.paste(lay, (int(cx - c), int(cy - c)), lay)


def stamp(img, text, center, angle, color=RED, size=64, pad=16):
    f = font("impact", size)
    d0 = ImageDraw.Draw(img)
    tw = int(text_w(d0, text, f))
    th = int(size * 1.15)
    lay = Image.new("RGBA", (tw + pad * 2 + 16, th + pad * 2 + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    d.rounded_rectangle([4, 4, lay.width - 5, lay.height - 5], radius=12, outline=color + (235,), width=7)
    d.text((pad + 8, pad - 2), text, font=f, fill=color + (235,))
    lay = lay.rotate(angle, expand=True, resample=Image.BICUBIC)
    img.paste(lay, (int(center[0] - lay.width / 2), int(center[1] - lay.height / 2)), lay)


def paper(w, h, seed, tape=True):
    rng = random.Random(seed)
    lay = Image.new("RGBA", (w, h), PAPER + (255,))
    d = ImageDraw.Draw(lay)
    for y in range(0, h, 3):
        shade = rng.randint(-6, 6)
        d.line([(0, y), (w, y)], fill=(PAPER[0] + shade, PAPER[1] + shade, PAPER[2] + shade, 255))
    d.rectangle([0, 0, w - 1, h - 1], outline=(170, 150, 112, 255), width=3)
    if tape:
        for tx in (int(w * 0.12), int(w * 0.78)):
            t = Image.new("RGBA", (120, 38), (230, 210, 150, 170))
            t = t.rotate(rng.choice([-14, 12]), expand=True)
            lay.paste(t, (tx, -14), t)
    return lay


def place_rotated(img, lay, center, angle):
    r = lay.rotate(angle, expand=True, resample=Image.BICUBIC)
    pos = (int(center[0] - r.width / 2), int(center[1] - r.height / 2))
    shadow(img, r, pos)
    img.paste(r, pos, r)


# ---------------------------------------------------------------- gumondor siluetlari
def silhouette(pw, ph, traits, accent, seed):
    """pw x ph RGBA yarim-figura (pastki qismi kesilgan)."""
    S = 2
    w, h = pw * S, ph * S
    traits = set(traits or [])
    rng = random.Random(seed)
    if not traits & {"fedora", "cap", "bald", "long_hair"}:
        traits.add(rng.choice(["fedora", "cap", "bald", "long_hair"]))
    if not traits & {"tie", "bowtie", "scarf"}:
        traits.add(rng.choice(["tie", "bowtie", "scarf"]))
    lay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    cx = w // 2
    r = int(w * 0.165)
    hy = int(h * 0.40)
    SUIT, HAIR, FACE, RIM, SHIRT, HAT = (28, 32, 48, 255), (12, 13, 18, 255), (72, 76, 96, 255), (150, 162, 196, 255), \
        (206, 206, 212, 255), (20, 20, 27, 255)
    acc = accent + (255,)

    def body(ox, oy, suit, face, hair, hat, with_extras):
        def E(x0, y0, x1, y1, fill):
            d.ellipse([cx + x0 * r + ox, hy + y0 * r + oy, cx + x1 * r + ox, hy + y1 * r + oy], fill=fill)

        def R(x0, y0, x1, y1, fill, rad=0):
            d.rounded_rectangle([cx + x0 * r + ox, hy + y0 * r + oy, cx + x1 * r + ox, hy + y1 * r + oy], radius=int(rad * r), fill=fill)

        def P(pts, fill):
            d.polygon([(cx + x * r + ox, hy + y * r + oy) for x, y in pts], fill=fill)

        if "long_hair" in traits:
            E(-1.15, -1.25, 1.15, 2.4, hair)
        E(-3.0, 1.65, 3.0, 6.3, suit)                      # yelka
        R(-0.5, 0.7, 0.5, 2.0, face)                       # bo'yin
        E(-0.9, -1.1, 0.9, 1.1, face)                      # bosh
        if "bald" not in traits and "long_hair" not in traits and "fedora" not in traits and "cap" not in traits:
            d.pieslice([cx - 0.95 * r + ox, hy - 1.2 * r + oy, cx + 0.95 * r + ox, hy + 0.95 * r + oy], 180, 360, fill=hair)
        if "long_hair" in traits:
            d.pieslice([cx - 1.0 * r + ox, hy - 1.25 * r + oy, cx + 1.0 * r + ox, hy + 0.7 * r + oy], 180, 360, fill=hair)
        if "beard" in traits:
            P([(-0.88, 0.1), (0.88, 0.1), (0.62, 1.2), (0, 1.5), (-0.62, 1.2)], hair)
        if "fedora" in traits:
            E(-1.75, -1.05, 1.75, -0.4, hat)
            R(-1.0, -2.05, 1.0, -0.7, hat, 0.45)
        if "cap" in traits:
            d.pieslice([cx - 1.0 * r + ox, hy - 1.45 * r + oy, cx + 1.0 * r + ox, hy + 0.35 * r + oy], 180, 360, fill=hat)
            E(-0.1, -0.78, 1.5, -0.42, hat)
        if not with_extras:
            return
        P([(-0.95, 1.7), (0, 3.1), (0.95, 1.7)], SHIRT)    # yoqa
        if "tie" in traits:
            P([(-0.2, 1.95), (0.2, 1.95), (0.3, 3.5), (0, 3.9), (-0.3, 3.5)], acc)
        if "bowtie" in traits:
            P([(0, 1.9), (-0.75, 1.55), (-0.75, 2.25)], acc)
            P([(0, 1.9), (0.75, 1.55), (0.75, 2.25)], acc)
        if "scarf" in traits:
            R(-1.15, 1.5, 1.15, 2.05, acc, 0.25)
            R(0.2, 1.9, 0.85, 3.3, acc, 0.2)
        if "fedora" in traits:
            R(-1.0, -1.2, 1.0, -0.92, acc)
        if "mustache" in traits:
            E(-0.52, 0.34, 0.02, 0.62, HAIR)
            E(-0.02, 0.34, 0.52, 0.62, HAIR)
        if "glasses" in traits:
            lw = max(3, int(r * 0.08))
            for sx in (-0.42, 0.42):
                d.ellipse([cx + (sx - 0.3) * r, hy - 0.45 * r, cx + (sx + 0.3) * r, hy + 0.15 * r], outline=(235, 235, 240, 255), width=lw)
            d.line([(cx - 0.12 * r, hy - 0.2 * r), (cx + 0.12 * r, hy - 0.2 * r)], fill=(235, 235, 240, 255), width=lw)
        if "earrings" in traits:
            E(-1.0, 0.3, -0.8, 0.5, GOLD + (255,))
            E(0.8, 0.3, 1.0, 0.5, GOLD + (255,))

    body(-4, -4, RIM, RIM, RIM, RIM, False)
    body(0, 0, SUIT, FACE, HAIR, HAT, True)
    return lay.resize((pw, ph), Image.LANCZOS)


def panel(pw, ph, traits, idx, seed, dim=0.0, border=3):
    acc = ACCENTS[idx % 4]
    bg = Image.new("RGB", (pw, ph), (20, 24, 38))
    glow = Image.radial_gradient("L").resize((pw, ph))
    glow = ImageChops.invert(glow).point(lambda v: int(v * 0.55))
    tint = Image.merge("RGB", [glow.point(lambda v, c=c: int(v * c / 255)) for c in acc])
    bg = ImageChops.add(bg, tint)
    sil = silhouette(pw, int(ph * 0.92), traits, acc, seed)
    bg.paste(sil, (0, ph - sil.height), sil)
    if dim:
        bg = Image.blend(bg, Image.new("RGB", (pw, ph), (6, 7, 11)), dim)
    d = ImageDraw.Draw(bg)
    d.rectangle([0, 0, pw - 1, ph - 1], outline=tuple(int(c * (1 - dim * 0.6)) for c in acc), width=border)
    m = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=14, fill=255)
    out = bg.convert("RGBA")
    out.putalpha(m)
    return out


def badge(img, cx, cy, r, idx, size=None):
    d = ImageDraw.Draw(img)
    acc = ACCENTS[idx % 4]
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=acc, outline=(10, 10, 14), width=3)
    f = font("impact", size or int(r * 1.35))
    ch = LETTERS[idx % 4]
    tw = text_w(d, ch, f)
    d.text((cx - tw / 2, cy - (size or int(r * 1.35)) * 0.62), ch, font=f, fill=(14, 14, 20))


def _safe_suspects(sus):
    return (list(sus or []) + [{"name": "?", "role": "", "traits": []}] * 4)[:4]


# ---------------------------------------------------------------- kartalar
def card_intro(c, seed):
    L = labels(c.get("lang"))
    img = background(seed, spot=(0.5, 0.3))
    sus = _safe_suspects(c.get("suspects"))
    pw, ph, gap = 230, 300, 34
    x0 = (W - (4 * pw + 3 * gap)) // 2
    for i, s in enumerate(sus):
        p = panel(pw, ph, s.get("traits"), i, seed + i, dim=0.45)
        img.paste(p, (x0 + i * (pw + gap), 350), p)
    d = ImageDraw.Draw(img)
    size = 78
    while size > 40 and sum(text_w(d, ch, font("serif_b", size)) + 7 for ch in L["quiz"]) > 800:
        size -= 4
    tw = spaced(d, W / 2, 118, L["quiz"], font("serif_b", size), GOLD, 7, center=True)
    d.line([(W / 2 - tw / 2, 214), (W / 2 + tw / 2, 214)], fill=GOLD, width=2)
    f, lines, lh = fit(d, c.get("title", ""), "serif_b", 940, 110, 44, 26)
    draw_lines(d, 0, 236, lines, f, WHITE, lh, "center", W / 2)
    magnifier(img, min(W - 120, int(W / 2 + tw / 2 + 80)), 150, 38)
    return frame(img, L["quiz"])


def card_title(c, seed):
    L = labels(c.get("lang"))
    img = background(seed, spot=(0.32, 0.4))
    d = ImageDraw.Draw(img)
    spaced(d, 130, 150, f"{L['case']} №{int(c.get('n', 1)):02d}", font("sans_b", 38), GOLD, 9)
    d.line([(130, 206), (470, 206)], fill=GOLD, width=3)
    f, lines, lh = fit(d, c.get("title", ""), "serif_b", 740, 250, 86, 38)
    y = draw_lines(d, 130, 240, lines, f, WHITE, lh)
    if c.get("subtitle"):
        f2, l2, lh2 = fit(d, c["subtitle"], "serif_i", 620, 120, 32, 20)
        draw_lines(d, 130, y + 26, l2, f2, GRAY, lh2)
    magnifier(img, 1030, 330, 118)
    stamp(img, L["confidential"], (1010, 590), -12, RED, 46)
    return frame(img, L["quiz"])


def card_scene(c, seed):
    L = labels(c.get("lang"))
    img = background(seed, tone=(18, 20, 30), spot=(0.5, 0.5))
    # sariq-qora lenta
    band = Image.new("RGBA", (1800, 78), (240, 196, 36, 255))
    bd = ImageDraw.Draw(band)
    for x in range(-100, 1900, 96):
        bd.polygon([(x, 0), (x + 48, 0), (x + 48 - 78, 78), (x - 78, 78)], fill=(14, 14, 16, 255))
    for cy, ang in ((150, -5), (H - 140, 4)):
        place_rotated(img, band, (W // 2, cy), ang)
    d = ImageDraw.Draw(img)
    spaced(d, W / 2, 246, L["scene"], font("impact", 92), (240, 196, 36), 8, center=True)
    f, lines, lh = fit(d, c.get("text", ""), "serif", 880, 170, 38, 24)
    draw_lines(d, 0, 372, lines, f, WHITE, lh, "center", W / 2)
    return frame(img, L["quiz"])


def card_suspects(c, seed, reveal=False):
    L = labels(c.get("lang"))
    sus = _safe_suspects(c.get("suspects"))
    culprit = c.get("culprit", -1) if reveal else -1
    img = background(seed, spot=(0.5, 0.45))
    d = ImageDraw.Draw(img)
    head = L["culprit"] if reveal else L["suspects"]
    spaced(d, W / 2, 62, head, font("serif_b", 50), GOLD, 8, center=True)
    pw, ph, gap = 240, 330, 36
    x0 = (W - (4 * pw + 3 * gap)) // 2
    y0 = 128
    for i, s in enumerate(sus):
        dim = 0.62 if (reveal and i != culprit) else 0.0
        p = panel(pw, ph, s.get("traits"), i, seed + i, dim=dim, border=7 if (reveal and i == culprit) else 3)
        x = x0 + i * (pw + gap)
        if reveal and i == culprit:
            glow = Image.new("RGBA", (pw + 160, ph + 160), GOLD + (0,))
            ImageDraw.Draw(glow).rounded_rectangle([70, 70, pw + 90, ph + 90], radius=24, fill=GOLD + (150,))
            glow = glow.filter(ImageFilter.GaussianBlur(22))
            img.paste(glow, (x - 80, y0 - 80), glow)
        img.paste(p, (x, y0), p)
        badge(img, x + 34, y0 + 34, 26, i)
        col = GOLD if (reveal and i == culprit) else (WHITE if not reveal or i == culprit else (110, 112, 124))
        f, lines, lh = fit(d, s.get("name", ""), "sans_b", pw + 20, 70, 30, 20, 1.1)
        yy = draw_lines(d, 0, y0 + ph + 16, lines, f, col, lh, "center", x + pw / 2)
        if s.get("role"):
            f2, l2, lh2 = fit(d, s["role"], "sans", pw + 20, 50, 22, 16, 1.1)
            draw_lines(d, 0, yy + 2, l2, f2, GRAY if not reveal or i == culprit else (90, 92, 104), lh2, "center", x + pw / 2)
        if reveal and i == culprit:
            stamp(img, L["guilty"], (x + pw / 2, y0 + ph * 0.56), -14, RED, 62)
    return frame(img, L["quiz"])


def card_suspect(c, seed):
    L = labels(c.get("lang"))
    idx = int(c.get("idx", 0))
    s = c.get("suspect") or {}
    img = background(seed, spot=(0.3, 0.45))
    pw, ph = 360, 460
    p = panel(pw, ph, s.get("traits"), idx, seed, border=4)
    img.paste(p, (110, 110), p)
    badge(img, 110 + 46, 110 + 46, 34, idx)
    d = ImageDraw.Draw(img)
    x = 560
    f, lines, lh = fit(d, s.get("name", ""), "serif_b", 640, 130, 64, 34, 1.1)
    y = draw_lines(d, x, 120, lines, f, WHITE, lh)
    if s.get("role"):
        spaced(d, x, y + 6, str(s["role"]).upper(), font("sans_b", 26), GOLD, 4)
    d.line([(x, y + 52), (x + 560, y + 52)], fill=(90, 74, 40), width=2)
    d.text((x - 4, y + 56), "“", font=font("serif_b", 120), fill=GOLD)
    f2, l2, lh2 = fit(d, c.get("quote", ""), "serif_i", 600, 560 - (y + 130), 38, 22, 1.28)
    draw_lines(d, x + 10, y + 130, l2, f2, WHITE, lh2)
    return frame(img, L["quiz"])


def card_clue(c, seed):
    L = labels(c.get("lang"))
    img = background(seed, spot=(0.5, 0.5))
    pw, ph = 880, 430
    pp = paper(pw, ph, seed)
    d = ImageDraw.Draw(pp)
    spaced(d, 52, 44, f"{L['evidence']} #{int(c.get('k', 1))}", font("sans_b", 34), RED, 7)
    d.line([(52, 96), (pw - 52, 96)], fill=(160, 140, 104), width=2)
    f, lines, lh = fit(d, c.get("text", ""), "serif_b", pw - 130, ph - 160, 44, 24, 1.25)
    draw_lines(d, 52, 120, lines, f, INK, lh)
    place_rotated(img, pp, (W // 2, H // 2 + 8), -2.4)
    magnifier(img, W - 175, 125, 40)
    return frame(img, L["quiz"])


def card_reasoning(c, seed):
    L = labels(c.get("lang"))
    img = background(seed, spot=(0.5, 0.5))
    pw, ph = 920, 440
    pp = paper(pw, ph, seed + 3)
    d = ImageDraw.Draw(pp)
    spaced(d, 52, 44, L["reasoning"], font("sans_b", 34), (40, 110, 60), 7)
    d.line([(52, 96), (pw - 52, 96)], fill=(160, 140, 104), width=2)
    f, lines, lh = fit(d, c.get("text", ""), "serif_b", pw - 130, ph - 170, 42, 24, 1.25)
    draw_lines(d, 52, 122, lines, f, INK, lh)
    place_rotated(img, pp, (W // 2, H // 2 + 8), 1.8)
    magnifier(img, 175, 125, 40)
    return frame(img, L["quiz"])


def card_timer(c, seed):
    L = labels(c.get("lang"))
    n, total = int(c.get("n", 1)), max(1, int(c.get("total", 8)))
    img = background(seed, spot=(0.5, 0.3))
    d = ImageDraw.Draw(img)
    spaced(d, W / 2, 62, L["who"], font("serif_b", 64), WHITE, 6, center=True)
    cx, cy, r = W // 2, 250, 100
    urgent = n <= 3
    col = RED if urgent else GOLD
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(12, 14, 22), outline=(54, 58, 74), width=16)
    d.arc([cx - r, cy - r, cx + r, cy + r], -90, -90 + 360 * n / total, fill=col, width=16)
    f = font("impact", 128)
    t = str(n)
    d.text((cx - text_w(d, t, f) / 2, cy - 80), t, font=f, fill=col if urgent else WHITE)
    sus = _safe_suspects(c.get("suspects"))
    cw, ch, gap = 244, 152, 30
    x0 = (W - (4 * cw + 3 * gap)) // 2
    y0 = 400
    for i, s in enumerate(sus):
        x = x0 + i * (cw + gap)
        d.rounded_rectangle([x, y0, x + cw, y0 + ch], radius=14, fill=(20, 24, 38), outline=ACCENTS[i], width=3)
        badge(img, x + 40, y0 + 40, 26, i)
        f1, l1, lh1 = fit(d, s.get("name", ""), "sans_b", cw - 24, 52, 25, 17, 1.1)
        draw_lines(d, 0, y0 + 76, l1, f1, WHITE, lh1, "center", x + cw / 2 + 4)
        if s.get("role"):
            f2, l2, lh2 = fit(d, s["role"], "sans", cw - 24, 34, 19, 14, 1.1)
            draw_lines(d, 0, y0 + 76 + len(l1) * lh1, l2, f2, GRAY, lh2, "center", x + cw / 2 + 4)
    return frame(img, L["quiz"])


def card_score(c, seed):
    L = labels(c.get("lang"))
    img = background(seed, spot=(0.5, 0.4))
    d = ImageDraw.Draw(img)
    spaced(d, W / 2, 110, L["solved"], font("serif_b", 66), GOLD, 7, center=True)
    f, lines, lh = fit(d, L["score_q"], "serif_b", 900, 100, 54, 30)
    draw_lines(d, 0, 230, lines, f, WHITE, lh, "center", W / 2)
    n = max(1, min(8, int(c.get("cases", 3))))
    rr, gp = 46, 36
    total = n * 2 * rr + (n - 1) * gp
    x = (W - total) // 2 + rr
    for i in range(n):
        d.ellipse([x - rr, 420 - rr, x + rr, 420 + rr], fill=(20, 24, 38), outline=GOLD, width=4)
        fnt = font("impact", 52)
        t = str(i + 1)
        d.text((x - text_w(d, t, fnt) / 2, 420 - 36), t, font=fnt, fill=GOLD)
        x += 2 * rr + gp
    magnifier(img, W // 2 + 360, 560, 36)
    return frame(img, L["quiz"])


CARDS = {
    "intro": card_intro, "title": card_title, "scene": card_scene, "suspects": card_suspects,
    "suspect": card_suspect, "clue": card_clue, "timer": card_timer, "reasoning": card_reasoning,
    "score": card_score,
    "reveal": lambda c, seed: card_suspects(c, seed, reveal=True),
}


def render_card(card: dict, seed: int, out_path: Path) -> Path:
    fn = CARDS.get(card.get("type"), card_scene)
    img = fn(card, seed + 1000)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out_path, "PNG")
    return out_path
