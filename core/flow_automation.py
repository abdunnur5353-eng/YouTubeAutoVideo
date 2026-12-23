"""Rejim 2: Google Flow ni Playwright orqali boshqarish.

Muhim: Chrome 136+ versiyalaridan boshlab Chrome o'zining ASOSIY profil papkasida
(…\\Google\\Chrome\\User Data) masofaviy boshqaruvni bloklaydi. Shuning uchun dastur
alohida "avtomatlashtirish profili" ishlatadi (data/chrome_profile): Google'ga bir marta
kirasiz, keyingi ishga tushirishlarda login saqlanib qoladi. Ixtiyoriy: CDP ulanish.
"""
import base64
import io
import random
import re
import time
from pathlib import Path

from config import DATA_DIR

JS_LIST = """() => {
  const tok = (t) => (t.match(/(?<!\\d)\\d{3,4}(?!\\d)/g) || []);
  const big = (x) => x.complete && x.naturalWidth >= 256 && x.naturalHeight >= 144;
  return Array.from(document.images).filter(big).map(i => {
    const s = i.currentSrc || i.src; const r = i.getBoundingClientRect();
    let labels = tok((i.alt || '') + ' ' + (i.title || '') + ' ' + (i.getAttribute('aria-label') || ''));
    if (!labels.length) {
      let el = i.parentElement;
      for (let d = 0; d < 6 && el; d++, el = el.parentElement) {
        if (Array.from(el.querySelectorAll('img')).filter(big).length > 1) break;
        const t = tok(el.innerText || '');
        if (t.length) { labels = t; break; }
      }
    }
    return {sig: s.length + ':' + s.slice(0, 80) + ':' + s.slice(-80), w: i.naturalWidth, h: i.naturalHeight,
            vis: r.width > 60 && r.height > 60, labels: labels};
  });
}"""

JS_FETCH = """async (sig) => {
  const img = Array.from(document.images).find(i => { const s = i.currentSrc || i.src;
    return (s.length + ':' + s.slice(0, 80) + ':' + s.slice(-80)) === sig; });
  if (!img) return null;
  try {
    const r = await fetch(img.currentSrc || img.src);
    const b = await r.blob();
    return await new Promise((res, rej) => { const fr = new FileReader();
      fr.onload = () => res(fr.result); fr.onerror = rej; fr.readAsDataURL(b); });
  } catch (e) {
    try { const c = document.createElement('canvas'); c.width = img.naturalWidth; c.height = img.naturalHeight;
      c.getContext('2d').drawImage(img, 0, 0); return c.toDataURL('image/png'); } catch (e2) { return null; }
  }
}"""

JS_MARK = """(sig) => {
  document.querySelectorAll('[data-ai-pick]').forEach(e => e.removeAttribute('data-ai-pick'));
  const img = Array.from(document.images).find(i => { const s = i.currentSrc || i.src;
    return (s.length + ':' + s.slice(0, 80) + ':' + s.slice(-80)) === sig; });
  if (!img) return false; img.setAttribute('data-ai-pick', '1'); return true; }"""

ERR_RE = re.compile(
    r"something went wrong|couldn.?t generate|can.?t generate|unable to generate|try a different prompt|"
    r"try another prompt|violates|against our|no se pudo generar|algo sali[oó] mal",
    re.I,
)
LIMIT_RE = re.compile(r"daily limit|reached (your|the) (daily )?limit|too many requests|quota|l[ií]mite diario", re.I)
CLICK_RE = re.compile(
    r"^\s*(get started|try imagefx|try whisk|try flow|launch|create with flow|i agree|agree|accept all|accept|"
    r"got it|ok|continue|new project|\+?\s*new project)\s*$",
    re.I,
)
SIGNIN_RE = re.compile(r"^\s*(sign in|sign in with google|log in|iniciar sesi[oó]n)\s*$", re.I)
ANOTHER_RE = re.compile(r"use another account|usar otra cuenta|boshqa akkaunt|другой аккаунт", re.I)
CHALLENGE_RE = re.compile(
    r"2-step verification|verify it.?s you|check your phone|confirm you.?re not a robot|try again later|"
    r"couldn.?t sign you in|may not be secure|wrong password|couldn.?t find your google account|"
    r"enter a code|get a verification code|passkey",
    re.I,
)
SUBMIT_RE = re.compile(r"(^|\s)(generate|create|run|send|submit|generar|crear|enviar)\b|arrow_forward|arrow_upward", re.I)


class FlowError(Exception):
    pass


class FlowLimit(FlowError):
    pass


class FlowAutomation:
    def __init__(self, cfg: dict, target_url: str, log, cancel, progress, debug_dir: Path):
        self.cfg = cfg
        self.url = target_url
        self.log = log
        self.cancel = cancel
        self.progress = progress
        self.debug_dir = debug_dir
        self.page = None
        self.ctx = None
        self.pw = None
        self.owned = True

    # ------------------------------------------------------------------
    def _check_cancel(self):
        if self.cancel.is_set():
            from core.keys import Cancelled

            raise Cancelled()

    def _sleep(self, sec):
        end = time.time() + sec
        while time.time() < end:
            self._check_cancel()
            time.sleep(min(0.5, max(0.0, end - time.time())))

    # ------------------------------------------------------------------
    def _launch(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            raise FlowError("Playwright o'rnatilmagan: `pip install playwright`") from e
        self.pw = sync_playwright().start()
        cdp = (self.cfg.get("cdp_url") or "").strip()
        if cdp:
            self.log(f"Ishlab turgan Chrome'ga CDP orqali ulanilmoqda: {cdp}")
            try:
                browser = self.pw.chromium.connect_over_cdp(cdp)
            except Exception as e:  # noqa: BLE001
                raise FlowError(
                    f"CDP ulanish xatosi ({e}). Chrome'ni `chrome.exe --remote-debugging-port=9222 "
                    f'--user-data-dir="C:\\chrome-auto"` bilan ishga tushiring.'
                ) from e
            self.owned = False
            self.ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            return

        profile = (self.cfg.get("profile_dir") or "").strip()
        default_profile = str(DATA_DIR / "chrome_profile")
        email = (self.cfg.get("google_email") or "").strip().lower()
        if email and not profile:
            # har bir Google akkaunt uchun alohida profil: akkauntni almashtirsangiz, eskisiga o'tib ketmaydi
            slug = re.sub(r"[^a-z0-9]+", "_", email).strip("_")[:40]
            default_profile = str(DATA_DIR / "chrome_profiles" / slug)
        if not profile or re.search(r"google[\\/]+chrome[\\/]+user data/?$", profile.replace("\\", "/"), re.I):
            if profile:
                self.log(
                    "⚠ Chrome'ning asosiy profili (User Data) Chrome 136+ da avtomatlashtirish uchun bloklangan. "
                    "Alohida avtomatlashtirish profili ishlatiladi."
                )
            profile = default_profile
        Path(profile).mkdir(parents=True, exist_ok=True)
        kwargs = dict(
            user_data_dir=profile,
            headless=False,
            viewport=None,
            accept_downloads=True,
            args=["--disable-blink-features=AutomationControlled", "--start-maximized", "--no-first-run"],
            ignore_default_args=["--enable-automation"],
        )
        self.log(f"Chrome ochilmoqda (profil: {profile})")
        try:
            self.ctx = self.pw.chromium.launch_persistent_context(channel="chrome", **kwargs)
        except Exception as e1:  # noqa: BLE001
            self.log(f"Chrome (channel=chrome) ochilmadi: {str(e1).splitlines()[0][:160]}. Chromium sinab ko'riladi...")
            try:
                self.ctx = self.pw.chromium.launch_persistent_context(**kwargs)
            except Exception as e2:  # noqa: BLE001
                raise FlowError(
                    "Brauzerni ochib bo'lmadi. Shu profil bilan ochiq turgan Chrome oynalarini yoping, "
                    "yoki `playwright install chromium` ni ishga tushiring. "
                    f"Tafsilot: {str(e2).splitlines()[0][:200]}"
                ) from e2

    def close(self):
        try:
            if self.ctx and self.owned:
                self.ctx.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self.pw:
                self.pw.stop()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    def _find_box(self):
        sel = (self.cfg.get("prompt_selector") or "").strip()
        cands = [sel] if sel else ["textarea", "div[role='textbox']", "[contenteditable='true']", "input[type='text']"]
        for s in cands:
            try:
                loc = self.page.locator(s)
                n = loc.count()
            except Exception:  # noqa: BLE001
                continue
            for i in range(min(n, 8)):
                el = loc.nth(i)
                try:
                    if not el.is_visible():
                        continue
                    bb = el.bounding_box()
                    if bb and bb["width"] >= 180 and bb["height"] >= 20:
                        return el
                except Exception:  # noqa: BLE001
                    continue
        return None

    # ------------------------------------------------------------------
    def _creds(self):
        return (self.cfg.get("google_email") or "").strip(), self.cfg.get("google_password") or ""

    def _visible(self, sel):
        try:
            loc = self.page.locator(sel)
            for i in range(min(loc.count(), 4)):
                el = loc.nth(i)
                if el.is_visible():
                    return el
        except Exception:  # noqa: BLE001
            pass
        return None

    def _click_text(self, pattern):
        try:
            loc = self.page.get_by_text(pattern)
            for i in range(min(loc.count(), 4)):
                el = loc.nth(i)
                if el.is_visible():
                    el.click(timeout=3000)
                    return True
        except Exception:  # noqa: BLE001
            pass
        return False

    def _google_login(self, st):
        """Google kirish sahifasida email va parolni avtomatik kiritadi. True - biror harakat qilindi."""
        email, pw = self._creds()
        try:
            el = self._visible("input[type='password']")
            if el is not None:
                if st["pw"] >= 2:
                    return False
                st["pw"] += 1
                el.click()
                el.fill(pw)
                self._sleep(0.5)
                el.press("Enter")
                self.log("🔐 Parol kiritildi")
                return True
            el = self._visible("input[type='email'], input#identifierId")
            if el is not None:
                if st["email"] >= 3:
                    return False
                st["email"] += 1
                el.click()
                el.fill(email)
                self._sleep(0.5)
                el.press("Enter")
                self.log(f"🔐 Google akkaunt kiritildi: {email}")
                return True
            # akkauntni tanlash sahifasi: shu email yoki "boshqa akkaunt"
            if st["pick"] < 3:
                st["pick"] += 1
                if self._click_text(email) or self._click_text(ANOTHER_RE):
                    return True
        except Exception as e:  # noqa: BLE001
            self.log(f"⚠ Avtomatik kirishda xato: {str(e).splitlines()[0][:120]}")
        return False

    def _wait_ready(self, timeout=300):
        """Sahifa yuklanishi, login va kirish oynalarini aqlli kutadi."""
        t0 = time.time()
        warned_login = False
        clicks = 0
        st = {"email": 0, "pw": 0, "pick": 0, "signin": 0, "warned": set()}
        have_creds = all(self._creds())
        while time.time() - t0 < timeout:
            self._check_cancel()
            box = self._find_box()
            if box is not None:
                return box
            url = self.page.url
            if "accounts.google.com" in url or "signin" in url:
                if have_creds:
                    if self._google_login(st):
                        self._sleep(2.5)
                        continue
                    msg = self._page_text_match(CHALLENGE_RE)
                    if msg and msg not in st["warned"]:
                        st["warned"].add(msg)
                        self.log(f"⚠ Google: «{msg}». Ochilgan Chrome oynasida o'zingiz tasdiqlang "
                                 "(telefonda yoki kod bilan), dastur 5 daqiqagacha kutadi.")
                elif not warned_login:
                    self.log("🔐 Ochilgan Chrome oynasida Google akkauntingizga kiring (5 daqiqagacha kutaman). "
                             "Keyingi safar login saqlanib qoladi.")
                    warned_login = True
            elif have_creds and st["signin"] < 3 and self._click_text(SIGNIN_RE):
                st["signin"] += 1
                self.log("Tugma bosildi: 'Sign in'")
                self._sleep(2)
                continue
            elif clicks < 8:
                try:
                    btns = self.page.get_by_role("button", name=CLICK_RE)
                    for i in range(min(btns.count(), 3)):
                        b = btns.nth(i)
                        if b.is_visible() and b.is_enabled():
                            self.log(f"Tugma bosildi: {b.inner_text()[:30].strip()!r}")
                            b.click(timeout=3000)
                            clicks += 1
                            self._sleep(1.5)
                            break
                except Exception:  # noqa: BLE001
                    pass
            self._sleep(1.5)
        self._debug_shot("not_ready")
        raise FlowError("Prompt kiritish maydoni topilmadi (login qilinmagan yoki sahifa tuzilishi o'zgargan). "
                        "Sozlamalarda 'prompt selektori'ni ko'rsating.")

    def _debug_shot(self, name):
        try:
            self.debug_dir.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(self.debug_dir / f"flow_{name}.png"))
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    def _set_prompt(self, box, text):
        box.click()
        tag = box.evaluate("e => e.tagName.toLowerCase()")
        if tag in ("textarea", "input"):
            box.fill(text)
        else:
            self.page.keyboard.press("Control+A")
            self.page.keyboard.press("Backspace")
            self.page.keyboard.insert_text(text)

    def _submit(self, box):
        sel = (self.cfg.get("submit_selector") or "").strip()
        if sel:
            self.page.locator(sel).first.click()
            return
        bb = box.bounding_box() or {"x": 0, "y": 0, "width": 0, "height": 0}
        cx, cy = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
        best, best_d = None, 1e12
        btns = self.page.get_by_role("button", name=SUBMIT_RE)
        for i in range(min(btns.count(), 10)):
            b = btns.nth(i)
            try:
                if not (b.is_visible() and b.is_enabled()):
                    continue
                r = b.bounding_box()
                if not r:
                    continue
                d = (r["x"] + r["width"] / 2 - cx) ** 2 + (r["y"] + r["height"] / 2 - cy) ** 2
                if d < best_d:
                    best, best_d = b, d
            except Exception:  # noqa: BLE001
                continue
        if best is not None:
            best.click()
        else:
            box.press("Enter")

    def _list_images(self):
        try:
            return self.page.evaluate(JS_LIST)
        except Exception:  # noqa: BLE001
            return []

    def _page_text_match(self, regex):
        try:
            loc = self.page.get_by_text(regex)
            for i in range(min(loc.count(), 4)):
                if loc.nth(i).is_visible():
                    return loc.nth(i).inner_text()[:120]
        except Exception:  # noqa: BLE001
            pass
        return None

    def _wait_new_images(self, baseline, timeout):
        t0 = time.time()
        last_n, stable_since, new = -1, time.time(), []
        while time.time() - t0 < timeout:
            self._check_cancel()
            imgs = self._list_images()
            new = [i for i in imgs if i["sig"] not in baseline and i["vis"]]
            if not new:
                lim = self._page_text_match(LIMIT_RE)
                if lim:
                    raise FlowLimit(f"Limit: {lim}")
                err = self._page_text_match(ERR_RE)
                if err:
                    raise FlowError(f"Generatsiya xatosi: {err}")
            else:
                if len(new) != last_n:
                    last_n, stable_since = len(new), time.time()
                elif time.time() - stable_since >= 5:
                    return new
            self._sleep(1.5)
        if new:
            return new
        raise FlowError("Vaqt tugadi: yangi rasm paydo bo'lmadi")

    def _download(self, sig, out_path: Path):
        data_url = None
        try:
            data_url = self.page.evaluate(JS_FETCH, sig)
        except Exception:  # noqa: BLE001
            data_url = None
        raw = None
        if data_url and "," in data_url:
            raw = base64.b64decode(data_url.split(",", 1)[1])
        else:
            try:
                if self.page.evaluate(JS_MARK, sig):
                    raw = self.page.locator("[data-ai-pick='1']").first.screenshot(type="png")
            except Exception:  # noqa: BLE001
                raw = None
        if not raw:
            raise FlowError("Rasmni yuklab bo'lmadi")
        from PIL import Image

        im = Image.open(io.BytesIO(raw)).convert("RGB")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        im.save(out_path, "PNG")

    # ------------------------------------------------------------------
    def _one(self, idx, prompt, out_dir: Path, timeout, retries):
        """Bitta rasm (eski ketma-ket usul). True/False qaytaradi."""
        for attempt in range(retries + 1):
            try:
                box = self._find_box() or self._wait_ready(60)
                baseline = {i["sig"] for i in self._list_images()}
                self._set_prompt(box, prompt)
                self._sleep(0.6)
                self._submit(box)
                new = self._wait_new_images(baseline, timeout)
                self._download(new[0]["sig"], out_dir / f"{idx + 1:04d}.png")
                return True
            except FlowLimit:
                self._debug_shot(f"limit_{idx + 1}")
                raise
            except FlowError as e:
                self.log(f"⚠ Rasm {idx + 1}: {e} (urinish {attempt + 1}/{retries + 1})")
                self._debug_shot(f"error_{idx + 1}")
                self._sleep(4 + 3 * attempt)
        return False

    def _wait_batch(self, baseline, expected, timeout):
        """Partiya: kamida `expected` ta yangi rasm paydo bo'lib, to'xtaguncha kutadi."""
        t0 = time.time()
        last_n, changed_at, last_log, new = -1, time.time(), 0, []
        while time.time() - t0 < timeout:
            self._check_cancel()
            imgs = self._list_images()
            new = [i for i in imgs if i["sig"] not in baseline and i["vis"]]
            if not new:
                lim = self._page_text_match(LIMIT_RE)
                if lim:
                    raise FlowLimit(f"Limit: {lim}")
            if len(new) != last_n:
                last_n, changed_at = len(new), time.time()
            else:
                idle = time.time() - changed_at
                if new and len(new) >= expected and idle >= 10:
                    return new
                if new and idle >= 90:  # yangi rasm kelmay qoldi
                    return new
            if time.time() - last_log > 20:
                last_log = time.time()
                self.log(f"… Flow: {len(new)}/{expected} ta rasm tayyor")
            self._sleep(2)
        return new

    def _box_text(self, box):
        try:
            tag = box.evaluate("e => e.tagName.toLowerCase()")
            return box.input_value() if tag in ("textarea", "input") else box.inner_text()
        except Exception:  # noqa: BLE001
            return ""

    def _activity(self):
        """Sahifadagi rasm/video/progress elementlari soni: yangi generatsiya boshlansa o'zgaradi."""
        try:
            return self.page.evaluate("() => document.querySelectorAll('img,video,canvas,[role=progressbar]').length")
        except Exception:  # noqa: BLE001
            return -1

    def _submit_confirmed(self, prompt):
        """Promptni yuboradi va Flow uni QABUL QILGANINI tekshiradi (maydon tozalandi yoki sahifa o'zgardi).
        Qabul qilinmasa (masalan, bir vaqtdagi generatsiyalar limiti), False qaytaradi."""
        box = self._find_box() or self._wait_ready(60)
        self._set_prompt(box, prompt)
        self._sleep(0.6)
        before = self._activity()
        for attempt in (1, 2):
            self._submit(box)
            t_end = time.time() + 15
            while time.time() < t_end:
                self._sleep(1)
                cur = self._find_box()
                if (cur is not None and not self._box_text(cur).strip()) or self._activity() != before:
                    return True
            box = self._find_box() or box
            if attempt == 1:
                self.log("… Flow yangi promptni qabul qilmadi, yana bir bor urinaman")
        return False

    @staticmethod
    def _batch_message(batch):
        """Hamma promptlar BITTA xabarda: Flow'dan rasmlarni 001, 002, ... deb raqamlashni so'raydi."""
        first, last = batch[0][0] + 1, batch[-1][0] + 1
        head = (
            f"Create exactly {len(batch)} separate images, ONE image per numbered prompt below, in this exact order. "
            f"Number the images {first:03d} to {last:03d}: each image must carry the number of its prompt "
            "(use it as the image name or caption; do NOT draw the number inside the picture). "
            "Do not merge, skip or repeat prompts.\n\n"
        )
        return head + "\n".join(f"{idx + 1:03d}. {prompt}" for idx, prompt in batch)

    def _run_batch(self, batch, out_dir: Path, timeout, per_prompt, newest_first):
        """batch: [(idx, prompt)]. Hamma promptlar Flow'ga BIR MARTA beriladi (xabarda 001...020 raqamlash
        so'raladi). Tayyor rasmlar raqami bo'yicha (raqam topilmasa, tartibi bo'yicha) 0001, 0002, ...
        deb saqlanadi. Qaytaradi: (results, consumed): consumed = 0 bo'lsa Flow xabarni qabul qilmagan."""
        from core.keys import Cancelled

        n = len(batch)
        baseline = {i["sig"] for i in self._list_images()}
        try:
            ok = self._submit_confirmed(self._batch_message(batch))
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001
            self.log(f"⚠ Partiya yuborilmadi: {str(e).splitlines()[0][:120]}")
            self._debug_shot("batch_submit")
            ok = False
        if not ok:
            return {}, 0
        first, last = batch[0][0] + 1, batch[-1][0] + 1
        self.log(f"📤 {n} ta prompt bitta xabarda yuborildi ({first:03d}–{last:03d}), natija kutilmoqda...")
        new = self._wait_batch(baseline, n * per_prompt, max(timeout, 30 * n))

        # 1) Flow rasmlarni raqamlagan bo'lsa, raqam bo'yicha moslaymiz (eng ishonchli)
        expected = {f"{idx + 1:03d}": idx for idx, _ in batch}
        by_label = {}
        for img in new:
            labs = {l for l in (img.get("labels") or []) if l in expected}
            if len(labs) == 1:
                by_label.setdefault(labs.pop(), img)
        pairs = None
        if len(by_label) >= max(1, int(0.8 * n)):
            pairs = [(expected[l], img) for l, img in by_label.items()]
            self.log(f"🔢 Flow raqamlagan rasmlar topildi: {len(by_label)}/{n}, raqam bo'yicha saqlanadi")
        else:
            # 2) Raqam yo'q: tartibi bo'yicha (faqat soni mos kelsa)
            k = per_prompt
            if len(new) > n and len(new) % n == 0:
                k = len(new) // n
                if k != per_prompt:
                    self.log(f"ℹ Har prompt uchun {k} ta rasm chiqdi; har guruhning birinchisi olinadi")
            if len(new) != n * k:
                self.log(f"⚠ Rasmlar soni mos kelmadi (kutilgan {n * k}, topilgan {len(new)}) va raqamlar topilmadi. "
                         "Tartibni buzmaslik uchun bu promptlar bittalab yaratiladi.")
                self._debug_shot("batch_mismatch")
                return {}, n
            groups = [new[i:i + k] for i in range(0, len(new), k)]
            if newest_first:
                groups.reverse()
            pairs = [(idx, grp[0]) for (idx, _), grp in zip(batch, groups)]
            self.log("↕ Raqam topilmadi: rasmlar sahifadagi tartibi bo'yicha saqlanadi")
        results = {}
        for idx, img in sorted(pairs):
            out = out_dir / f"{idx + 1:04d}.png"
            try:
                self._download(img["sig"], out)
                results[idx] = out
            except FlowError as e:
                self.log(f"⚠ Rasm {idx + 1} yuklanmadi: {e}")
        self.log(f"💾 Partiya saqlandi: {len(results)}/{n} ({first:03d}…{last:03d})")
        return results, n

    # ------------------------------------------------------------------
    def generate_all(self, items, out_dir: Path):
        """items: [(index, prompt)] xronologik tartibda. Qaytaradi: {index: Path}.

        Promptlar `batch_size` (standart 20, Flow chegarasi 24) tadan partiyalarga bo'linadi. Har
        partiyaning hamma promptlari Flow'ga BITTA xabarda beriladi va rasmlarni 001, 002, ... deb
        raqamlash so'raladi. Tayyor rasmlar 0001, 0002, ... deb saqlanadi, keyin keyingi partiya
        (021–040 va hokazo) davom etadi."""
        results = {}
        out_dir.mkdir(parents=True, exist_ok=True)
        pending = [(i, p) for i, p in items if not (out_dir / f"{i + 1:04d}.png").exists()]
        for i, _ in items:
            f = out_dir / f"{i + 1:04d}.png"
            if f.exists():
                results[i] = f
        if not pending:
            return results
        timeout = int(self.cfg.get("timeout") or 180)
        retries = int(self.cfg.get("retries") or 2)
        bsize = max(1, min(24, int(self.cfg.get("batch_size") or 20)))
        per_prompt = max(1, min(4, int(self.cfg.get("per_prompt") or 1)))
        newest_first = bool(self.cfg.get("newest_first", True))
        queue = list(pending)
        total, done, bn, cur = len(pending), 0, 0, bsize
        try:
            self._launch()
            self.page = self.ctx.new_page()
            self.log(f"Google Labs ochilmoqda: {self.url}")
            self.page.goto(self.url, wait_until="domcontentloaded", timeout=90000)
            self._wait_ready()
            self.log(f"✅ Sahifa tayyor. {total} ta rasm, partiya hajmi ≤{bsize}.")
            while queue:
                self._check_cancel()
                batch = queue[:cur]
                bn += 1
                consumed, got = 0, {}
                if cur > 1 and len(batch) > 1:
                    self.log(f"▶ Partiya {bn}: {len(batch)} ta prompt")
                    got, consumed = self._run_batch(batch, out_dir, timeout, per_prompt, newest_first)
                    results.update(got)
                    if consumed == 0:
                        cur = max(1, cur // 2)
                        self.log(f"⚠ Flow {len(batch)} ta promptni qabul qilmadi: partiya hajmi {cur} ga kamaytirildi")
                        self._sleep(10)
                        if cur > 1:
                            continue
                if consumed == 0:
                    consumed = 1  # bitta prompt bittalab usulda
                handled = batch[:consumed]
                for idx, prompt in handled:
                    if idx in got:
                        continue
                    if self._one(idx, prompt, out_dir, timeout, retries):
                        results[idx] = out_dir / f"{idx + 1:04d}.png"
                        self.log(f"🖼 Rasm {idx + 1} saqlandi")
                    else:
                        self.log(f"✖ Rasm {idx + 1} yaratilmadi — zaxira stickman ishlatiladi")
                    self._sleep(random.uniform(2.0, 4.0))
                queue = queue[consumed:]
                done += len(handled)
                self.progress(min(1.0, done / total))
        except FlowLimit as e:
            self.log(f"⛔ Google Labs limiti: {e}. Qolgan rasmlar zaxira stickman bilan to'ldiriladi.")
        finally:
            self.close()
        return results
