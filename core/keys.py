"""LLM API kalitlari: avtomatik almashtirish, zaxira modellar va aniq xato xabarlari.

Qoidalar:
- limit (429)        -> shu kalit+model dam oladi, keyingisiga o'tiladi
- model yo'q/o'chgan -> shu kalitning boshqa modeliga o'tiladi
- kalit yaroqsiz     -> butun kalit o'tkazib yuboriladi
- hech biri qolmasa  -> har bir kalit NIMA UCHUN ishlamagani ko'rsatiladi
"""
import json
import re
import threading
import time

import httpx

from config import FALLBACK_MODELS


class Cancelled(Exception):
    pass


class ApiError(Exception):
    """kind: rate | daily | bad_key | bad_model | bad_request | too_large | transient"""

    def __init__(self, kind, msg, retry_after=0):
        super().__init__(msg)
        self.kind = kind
        self.retry_after = retry_after


OPENAI_BASE = {
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


def _server_message(text):
    try:
        err = json.loads(text)
        if isinstance(err, list):
            err = err[0]
        err = err.get("error", err)
        msg = err.get("message") if isinstance(err, dict) else err
        return str(msg or text)
    except Exception:  # noqa: BLE001
        return text


def classify(status, text, headers=None):
    """HTTP xatosini turiga ajratadi va foydalanuvchiga tushunarli matn qaytaradi."""
    headers = headers or {}
    low = text.lower()
    msg = " ".join(_server_message(text).split())[:220]
    tail = f"HTTP {status}: {msg}"

    if status == 413 or "request too large" in low:
        return ApiError("too_large", f"so'rov juda katta. {tail}")
    if status == 429 or "resource_exhausted" in low:
        if re.search(r"limit:\s*0\b", low):
            return ApiError("bad_model", f"bu model sizning tarifingizda bepul emas. {tail}")
        retry = 65.0
        for pat, src in (
            (r'retrydelay"\s*:\s*"([\d.]+)s', low),
            (r"try again in ([\d.]+)s", low),
            (r"^([\d.]+)$", str(headers.get("retry-after", ""))),
        ):
            m = re.search(pat, src)
            if m:
                retry = float(m.group(1)) + 2
        daily = bool(re.search(r"per[ _-]?day|daily|\brpd\b|\btpd\b", low))
        return ApiError("daily" if daily else "rate", f"{'kunlik' if daily else 'daqiqalik'} limit. {tail}", retry)
    if "location is not supported" in low:
        return ApiError("bad_key", f"bu hududdan API ishlamaydi (VPN/boshqa provayder kerak). {tail}")
    if "access_token_type_unsupported" in low:
        return ApiError("bad_key", "Google bu 'AQ.' kalitni qabul qilmadi. AI Studio'da yangi loyihada yangi kalit "
                                   f"yarating. {tail}")
    if "api key not valid" in low or "api_key_invalid" in low or "invalid api key" in low or "invalid_api_key" in low:
        return ApiError("bad_key", f"API kalit noto'g'ri. {tail}")
    if "data policy" in low:
        return ApiError("bad_model", "OpenRouter maxfiylik sozlamasi bepul modellarni bloklayapti: "
                                     f"openrouter.ai/settings/privacy da ruxsat bering. {tail}")
    if status == 404 or re.search(r"model_not_found|decommissioned|no longer (available|supported)|"
                                  r"not a valid model|unexpected model|model_permission_blocked", low):
        return ApiError("bad_model", f"model topilmadi yoki o'chirilgan. {tail}")
    if status == 402:
        return ApiError("bad_model", f"bu model pullik (balans yetarli emas). {tail}")
    if status in (401, 403):
        return ApiError("bad_key", f"kalit rad etildi. {tail}")
    if "json_validate_failed" in low or "failed to generate json" in low:
        return ApiError("transient", "model noto'g'ri JSON yozdi")
    if status in (400, 422):
        return ApiError("bad_request", tail)
    if status in (500, 502, 503, 504) or re.search(r"\b(overloaded|high demand|temporarily unavailable|service unavailable)\b", low):
        if status == 503:
            msg = "model vaqtinchalik juda ko'p so'rovga ega (503). Zaxira modelga o'tilmoqda."
            return ApiError("transient", f"{msg} {tail}")
        return ApiError("transient", tail)
    return ApiError("transient", tail)


class KeyManager:
    def __init__(self, store, log=print, cancel: threading.Event | None = None, client=None):
        self.store = store
        self.log = log
        self.cancel = cancel or threading.Event()
        self.client = client or httpx.Client(timeout=httpx.Timeout(180.0, connect=20.0))
        self.dead_keys = {}    # key_id -> sabab
        self.dead_models = {}  # (key_id, model) -> sabab
        self.cooldown = {}     # (key_id, model) -> (vaqtgacha, sabab)
        self.token_cap = {}    # (key_id, model) -> max chiqish tokeni
        self.fails = {}        # (key_id, model) -> ketma-ket vaqtinchalik xatolar
        self.discovered = {}   # key_id -> provayderdan olingan modellar
        self.current = None

    def close(self):
        self.client.close()

    # ------------------------------------------------------------------
    def _sleep(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if self.cancel.is_set():
                raise Cancelled()
            time.sleep(max(0.0, min(1.0, end - time.time())))

    def _models(self, k):
        out = []
        for m in [k["model"], *FALLBACK_MODELS[k["provider"]], *self.discovered.get(k["id"], [])]:
            if m and m not in out:
                out.append(m)
        return out

    def _candidates(self, keys):
        """Avval barcha kalitlarning asosiy modeli, keyin zaxira modellar."""
        lists = [(k, self._models(k)) for k in keys if k["id"] not in self.dead_keys]
        out = []
        for depth in range(max((len(m) for _, m in lists), default=0)):
            for k, models in lists:
                if depth < len(models) and (k["id"], models[depth]) not in self.dead_models:
                    out.append((k, models[depth]))
        return out

    def _report(self, keys):
        lines = []
        for k in keys:
            reasons = []
            if k["id"] in self.dead_keys:
                reasons.append(self.dead_keys[k["id"]])
            else:
                for (kid, model), why in self.dead_models.items():
                    if kid == k["id"]:
                        reasons.append(f"{model}: {why}")
                for (kid, model), (_, why) in self.cooldown.items():
                    if kid == k["id"] and (kid, model) not in self.dead_models:
                        reasons.append(f"{model}: {why}")
            lines.append(f"• {k['label']} ({k['provider']}) — {'; '.join(reasons[:3]) or 'sabab nomaʼlum'}")
        return "Hech bir API kalit ishlamadi:\n" + "\n".join(lines)

    def complete(self, system, user, temperature=0.8, max_tokens=8192, json_mode=True):
        for _ in range(60):
            if self.cancel.is_set():
                raise Cancelled()
            keys = self.store.get_keys()  # ish paytida qo'shilgan kalit ham hisobga olinadi
            if not keys:
                raise RuntimeError("API kalit kiritilmagan. 'API kalitlar' bo'limidan kamida bitta kalit qo'shing.")
            cands = self._candidates(keys)
            if not cands:
                raise RuntimeError(self._report(keys))
            now = time.time()
            until = lambda c: self.cooldown.get((c[0]["id"], c[1]), (0, ""))[0]
            ready = [c for c in cands if until(c) <= now]
            if not ready:
                wait = min(until(c) for c in cands) - now
                if wait > 150:
                    raise RuntimeError(self._report(keys))
                self.log(f"Barcha kalitlar band. {int(wait) + 1} soniya kutaman...")
                self._sleep(wait + 1)
                continue
            key, model = next((c for c in ready if (c[0]["id"], c[1]) == self.current), ready[0])
            pair = (key["id"], model)
            name = f"{key['label']} / {model}"
            cap = min(max_tokens, self.token_cap.get(pair, max_tokens))
            try:
                text = self._call(key, model, system, user, temperature, cap, json_mode)
            except ApiError as e:
                self.current = None
                self.log(f"⚠ {name}: {e}")
                if e.kind in ("rate", "daily"):
                    secs = 3600 if e.kind == "daily" else max(3, min(e.retry_after, 120))
                    self.cooldown[pair] = (time.time() + secs, str(e))
                elif e.kind == "bad_key":
                    self.dead_keys[key["id"]] = str(e)
                elif e.kind == "too_large" and cap > 2000:
                    self.token_cap[pair] = max(2000, cap // 2)
                    self.current = pair
                elif e.kind in ("bad_model", "bad_request", "too_large"):
                    self.dead_models[pair] = str(e)
                    if e.kind == "bad_model":
                        self._discover(key)
                else:
                    n = self.fails[pair] = self.fails.get(pair, 0) + 1
                    if n >= 4:
                        self.dead_models[pair] = str(e)
                    self.cooldown[pair] = (time.time() + 8 * n, str(e))
                continue
            self.current = pair
            self.fails.pop(pair, None)
            if model != key["model"] and (key["id"], key["model"]) in self.dead_models:
                self.store.set_model(key["id"], model)
                self.log(f"✔ {key['label']}: model avtomatik '{model}' ga almashtirildi")
            return text
        raise RuntimeError(self._report(self.store.get_keys()))

    # ------------------------------------------------------------------
    def test(self, key):
        """Bitta kalitni haqiqiy so'rov bilan tekshiradi. Model o'chgan bo'lsa zaxirasini topadi."""
        errors = []
        models = self._models(key)
        i = 0
        while i < len(models) and i < 6:
            model = models[i]
            i += 1
            try:
                self._call(key, model, "Reply with JSON only.", 'Return {"ok": true}', 0.2, 2000, True)
            except ApiError as e:
                errors.append(f"{model}: {e}")
                if e.kind in ("rate", "daily"):
                    return {"ok": False, "status": "limit", "model": model, "message": f"Kalit to'g'ri, lekin {e}"}
                if e.kind == "bad_key":
                    return {"ok": False, "status": "error", "model": model, "message": str(e)}
                if e.kind == "transient":
                    continue
                if e.kind == "bad_model":
                    self._discover(key)
                    models = self._models(key)
                continue
            note = ""
            if model != key["model"]:
                self.store.set_model(key["id"], model)
                note = f" ('{key['model']}' ishlamadi, '{model}' tanlandi)"
            return {"ok": True, "status": "ok", "model": model, "message": f"Ishlayapti{note}"}
        return {"ok": False, "status": "error", "model": key["model"], "message": " | ".join(errors[:3])}

    def _discover(self, key):
        """Provayderdan hozir mavjud modellar ro'yxatini oladi (bir marta)."""
        if key["id"] in self.discovered:
            return
        self.discovered[key["id"]] = []
        provider = key["provider"]
        try:
            if provider == "gemini":
                r = self.client.get(f"{GEMINI_BASE}/models?pageSize=200", headers={"x-goog-api-key": key["key"]})
                names = [
                    m["name"].removeprefix("models/") for m in r.json().get("models", [])
                    if "generateContent" in m.get("supportedGenerationMethods", [])
                ]
                names = [n for n in names if "flash" in n and not re.search(r"tts|image|live|audio|embed|omni", n)]
                names = [n for n in names if not re.search(r"gemini-[3-9]\.|-exp\b|preview", n)]
                names.sort(reverse=True)
            elif provider == "groq":
                r = self.client.get(f"{OPENAI_BASE['groq']}/models", headers={"Authorization": f"Bearer {key['key']}"})
                names = [m["id"] for m in r.json().get("data", []) if re.search(r"gpt-oss|qwen|llama", m["id"])]
                names = [n for n in names if not re.search(r"guard|whisper|tts", n)]
            else:
                return
            self.discovered[key["id"]] = names[:3]
        except Exception:  # noqa: BLE001 - ro'yxat olinmasa statik zaxira yetarli
            pass

    # ------------------------------------------------------------------
    def _call(self, key, model, system, user, temperature, max_tokens, json_mode):
        fn = self._gemini if key["provider"] == "gemini" else self._openai_like
        try:
            try:
                return fn(key, model, system, user, temperature, max_tokens, json_mode, True)
            except ApiError as e:
                if e.kind != "bad_request":
                    raise
                # ba'zi modellar qo'shimcha parametrlarni qabul qilmaydi
                return fn(key, model, system, user, temperature, max_tokens, json_mode, False)
        except httpx.HTTPError as e:
            raise ApiError("transient", f"internet/ulanish xatosi ({type(e).__name__})")
        except UnicodeEncodeError:
            raise ApiError("bad_key", "kalit ichida noto'g'ri belgi bor, qaytadan nusxalab qo'ying")

    def _post(self, url, body, headers):
        r = self.client.post(url, json=body, headers=headers)
        if r.status_code != 200:
            raise classify(r.status_code, r.text[:1500], r.headers)
        try:
            return r.json()
        except ValueError:
            raise ApiError("transient", "server JSON bo'lmagan javob qaytardi")

    def _gemini(self, key, model, system, user, temperature, max_tokens, json_mode, extras):
        # "o'ylash" tokenlari ham chiqish limitiga kiradi, shuning uchun zaxira bilan
        cfg = {"maxOutputTokens": max(max_tokens * 2, 8192)}
        if json_mode:
            cfg["responseMimeType"] = "application/json"
        if extras:
            if re.match(r"gemini-[3-9]", model):
                cfg["thinkingConfig"] = {"thinkingLevel": "low"}
            else:
                cfg["temperature"] = temperature
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": cfg,
        }
        data = self._post(f"{GEMINI_BASE}/models/{model}:generateContent", body, {"x-goog-api-key": key["key"]})
        try:
            cand = data["candidates"][0]
            text = "".join(p.get("text", "") for p in cand["content"]["parts"] if not p.get("thought"))
        except (KeyError, IndexError, TypeError):
            raise ApiError("transient", "Gemini bo'sh javob qaytardi (mavzu filtrga tushgan bo'lishi mumkin)")
        if not text.strip():
            raise ApiError("transient", "Gemini bo'sh matn qaytardi")
        return text

    def _openai_like(self, key, model, system, user, temperature, max_tokens, json_mode, extras):
        provider = key["provider"]
        body = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            # Groq bepul tarifida daqiqasiga 8000 token: so'rov bundan kichik bo'lishi shart
            "max_tokens": min(max_tokens, 5000 if provider == "groq" else 8000),
        }
        if extras:
            body["temperature"] = temperature
            if provider == "groq":
                if json_mode:
                    body["response_format"] = {"type": "json_object"}
                if "gpt-oss" in model:
                    body["reasoning_effort"] = "low"
        headers = {"Authorization": f"Bearer {key['key']}"}
        if provider == "openrouter":
            headers["X-Title"] = "YouTube Auto Video"
        data = self._post(f"{OPENAI_BASE[provider]}/chat/completions", body, headers)
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            err = data.get("error") if isinstance(data, dict) else None
            if isinstance(err, dict):
                code = err.get("code")
                raise classify(code if isinstance(code, int) else 500, json.dumps(data))
            raise ApiError("transient", "bo'sh javob")
        if not text.strip():
            raise ApiError("transient", "bo'sh matn")
        return text


