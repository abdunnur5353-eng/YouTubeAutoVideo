"""Bepul rasm API'lari: Cloudflare -> Pollinations -> AI Horde.

Birida limit tugasa yoki xato bo'lsa, shu rasmning o'zi darhol keyingisida so'raladi.
"""
import base64
import io
import threading
import time
from pathlib import Path
from urllib.parse import quote

import httpx
from PIL import Image, ImageFilter

from config import VIDEO_H, VIDEO_W
from core.keys import Cancelled

NAMES = {"cloudflare": "Cloudflare", "pollinations": "Pollinations", "horde": "AI Horde"}
CF_MODEL = "@cf/black-forest-labs/flux-1-schnell"
HORDE = "https://aihorde.net/api/v2"


class ImageError(Exception):
    """kind: rate (biroz dam) | limit | auth (shu ish davomida o'chiriladi) | transient | prompt"""

    def __init__(self, kind, msg, retry_after=20):
        super().__init__(msg)
        self.kind = kind
        self.retry_after = retry_after


def _check(r):
    if r.status_code < 300:
        return
    text = " ".join(r.text[:400].split())
    low = text.lower()
    msg = f"HTTP {r.status_code}: {text[:180]}"
    if "daily free allocation" in low or "4006" in low or r.status_code == 402 or "insufficient" in low:
        raise ImageError("limit", f"bepul limit tugagan. {msg}")
    if r.status_code == 429:
        ra = r.headers.get("retry-after", "")
        raise ImageError("rate", f"juda tez-tez so'rov. {msg}", int(ra) if ra.isdigit() else 20)
    if r.status_code in (401, 403) or (r.status_code == 404 and "route" in low):
        raise ImageError("auth", f"kalit yoki Account ID noto'g'ri. {msg}")
    if r.status_code == 400 and ("nsfw" in low or "flagged" in low):
        raise ImageError("prompt", f"prompt filtrga tushdi. {msg}")
    raise ImageError("transient", msg)


def save_16x9(raw: bytes, out: Path):
    """Rasmni 16:9 kadrga joylaydi. Kvadrat rasm kesilmaydi: yon tomonlar xira fon bilan to'ldiriladi."""
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:  # noqa: BLE001
        raise ImageError("transient", "javob rasm emas")
    if im.width < 256 or im.height < 256:
        raise ImageError("transient", "rasm juda kichik")
    ratio, target = im.width / im.height, VIDEO_W / VIDEO_H
    cover = max(VIDEO_W / im.width, VIDEO_H / im.height)
    canvas = im.resize((round(im.width * cover), round(im.height * cover)), Image.LANCZOS)
    left, top = (canvas.width - VIDEO_W) // 2, (canvas.height - VIDEO_H) // 2
    canvas = canvas.crop((left, top, left + VIDEO_W, top + VIDEO_H))
    if ratio < target * 0.85:
        canvas = canvas.filter(ImageFilter.GaussianBlur(28))
        front = im.resize((round(VIDEO_H * ratio), VIDEO_H), Image.LANCZOS)
        canvas.paste(front, ((VIDEO_W - front.width) // 2, 0))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, "PNG")


class ImagePool:
    def __init__(self, cfg: dict, log=print, cancel: threading.Event | None = None, client=None):
        self.cfg = cfg
        self.log = log
        self.cancel = cancel or threading.Event()
        self.client = client or httpx.Client(timeout=httpx.Timeout(120.0, connect=20.0), follow_redirects=True)
        self.disabled = {}   # nom -> sabab
        self.cooldown = {}   # nom -> vaqtgacha
        self.fails = {}
        self.last_call = {}
        self.order = ["pollinations", "horde"]
        if cfg.get("cf_account") and cfg.get("cf_token"):
            self.order.insert(0, "cloudflare")

    def close(self):
        self.client.close()

    def _sleep(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if self.cancel.is_set():
                raise Cancelled()
            time.sleep(max(0.0, min(0.5, end - time.time())))

    # ------------------------------------------------------------------
    def cloudflare(self, prompt, seed):
        url = f"https://api.cloudflare.com/client/v4/accounts/{self.cfg['cf_account']}/ai/run/{CF_MODEL}"
        r = self.client.post(url, headers={"Authorization": f"Bearer {self.cfg['cf_token']}"},
                             json={"prompt": prompt[:2048], "steps": 4})
        _check(r)
        try:
            return base64.b64decode(r.json()["result"]["image"])
        except (KeyError, TypeError, ValueError):
            raise ImageError("transient", "javobda rasm yo'q")

    def pollinations(self, prompt, seed):
        key = self.cfg.get("pollinations_key")
        query = f"?width={VIDEO_W}&height={VIDEO_H}&seed={seed}"
        text = quote(prompt[:900], safe="")
        if key:
            r = self.client.get(f"https://gen.pollinations.ai/image/{text}{query}",
                                headers={"Authorization": f"Bearer {key}"})
        else:
            # kalitsiz so'rovlar orasida kamida 5 soniya
            self._sleep(self.last_call.get("pollinations", 0) + 5 - time.time())
            self.last_call["pollinations"] = time.time()
            r = self.client.get(f"https://image.pollinations.ai/prompt/{text}{query}&nologo=true")
        _check(r)
        return r.content

    def horde(self, prompt, seed):
        headers = {"apikey": self.cfg.get("horde_key") or "0000000000", "Client-Agent": "youtube_auto:2.0:local"}
        body = {
            "prompt": prompt[:1000],
            # kalitsiz foydalanuvchiga katta o'lcham berilmaydi
            "params": {"width": 704, "height": 384, "steps": 20, "n": 1, "seed": str(seed)},
            "nsfw": False, "censor_nsfw": True, "r2": True,
        }
        r = self.client.post(f"{HORDE}/generate/async", json=body, headers=headers)
        _check(r)
        rid = r.json().get("id")
        if not rid:
            raise ImageError("transient", "navbatga qo'shilmadi")
        finished = False
        try:
            end = time.time() + 240
            while time.time() < end:
                self._sleep(4)
                c = self.client.get(f"{HORDE}/generate/check/{rid}", headers=headers)
                _check(c)
                state = c.json()
                if state.get("faulted") or state.get("is_possible") is False:
                    raise ImageError("transient", "so'rovni bajaradigan server yo'q")
                if state.get("done"):
                    break
            else:
                raise ImageError("transient", "navbat juda uzun (240 soniyadan oshdi)")
            s = self.client.get(f"{HORDE}/generate/status/{rid}", headers=headers)
            _check(s)
            gens = s.json().get("generations") or []
            if not gens or gens[0].get("censored"):
                raise ImageError("prompt", "rasm filtrga tushdi yoki bo'sh")
            finished = True
            img = self.client.get(gens[0]["img"])
            _check(img)
            return img.content
        finally:
            if not finished:
                try:
                    self.client.delete(f"{HORDE}/generate/status/{rid}", headers=headers)
                except httpx.HTTPError:
                    pass

    # ------------------------------------------------------------------
    def attempt(self, name, prompt, seed, out: Path):
        try:
            save_16x9(getattr(self, name)(prompt, seed), out)
        except httpx.HTTPError as e:
            raise ImageError("transient", f"internet/ulanish xatosi ({type(e).__name__})")
        except (ValueError, UnicodeError) as e:
            raise ImageError("transient", f"javob yoki kalit noto'g'ri ({type(e).__name__})")

    def generate(self, prompt, seed, out: Path):
        """Muvaffaqiyatli bo'lsa provayder nomini, aks holda None qaytaradi."""
        for round_ in range(3):
            for name in self.order:
                if self.cancel.is_set():
                    raise Cancelled()
                if name in self.disabled or self.cooldown.get(name, 0) > time.time():
                    continue
                try:
                    self.attempt(name, prompt, seed, out)
                    self.fails[name] = 0
                    return name
                except ImageError as e:
                    self.log(f"⚠ {NAMES[name]}: {e} -> keyingisiga o'taman")
                    if e.kind in ("limit", "auth"):
                        self.disabled[name] = str(e)
                    elif e.kind == "rate":
                        self.cooldown[name] = time.time() + min(e.retry_after, 60)
                    elif e.kind == "transient":
                        self.fails[name] = self.fails.get(name, 0) + 1
                        if self.fails[name] >= 3:
                            self.disabled[name] = str(e)
                            self.log(f"✖ {NAMES[name]} 3 marta ketma-ket ishlamadi, bu ishda o'chirildi")
            waits = [self.cooldown.get(n, 0) - time.time() for n in self.order if n not in self.disabled]
            if not waits or round_ == 2:
                break
            self._sleep(max(0.0, min(waits)))
        return None
