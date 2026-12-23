"""Sozlamalar (API kalitlar, Flow sozlamalari) ni JSON faylda saqlash."""
import json
import re
import shutil
import threading
import uuid

from config import DEFAULT_MODELS, RETIRED_MODELS, SETTINGS_FILE, UPDATE_MANIFEST_URL

DEFAULT_FLOW = {
    "profile_dir": "",      # bo'sh bo'lsa data/chrome_profile ishlatiladi
    "cdp_url": "",          # masalan http://127.0.0.1:9222 (ixtiyoriy)
    "timeout": 180,         # bitta rasm uchun maksimal kutish (soniya)
    "retries": 2,           # xatolikda qayta urinishlar
    "prompt_selector": "",  # ixtiyoriy: prompt maydoni CSS selektori
    "submit_selector": "",  # ixtiyoriy: "Generate" tugmasi CSS selektori
    "batch_size": 20,       # bir partiyada Flow'ga beriladigan promptlar soni
    "per_prompt": 1,        # Flow har bir prompt uchun nechta rasm chiqaradi
    "newest_first": True,   # Flow'da eng yangi rasm tepada turadimi
    "google_email": "",     # Flow uchun Google akkaunt (bo'sh = qo'lda kirish)
    "google_password": "",  # parol data/settings.json da oddiy matn ko'rinishida saqlanadi
}

DEFAULT_UPDATE_URL = UPDATE_MANIFEST_URL


PREFIXES = (("gsk_", "groq"), ("sk-or-", "openrouter"), ("AIza", "gemini"), ("AQ.", "gemini"))


def clean_key(raw: str) -> str:
    """Nusxalashda qo'shilib qolgan bo'shliq, qo'shtirnoq va 'KEY=' qismlarini olib tashlaydi."""
    key = re.sub(r"[\s\u200b\ufeff]+", " ", raw or "").strip()
    key = re.sub(r"^(export )?[A-Z_]*API_KEY ?= ?|^Bearer ", "", key)
    return key.strip(" \"'`;,")


def clean_model(provider: str, model: str) -> str:
    """Bo'sh, noto'g'ri yoki o'chirilgan model nomini standart modelga almashtiradi."""
    model = (model or "").strip().removeprefix("models/")
    ok = bool(re.fullmatch(r"[\w.:/@-]+", model)) and model not in RETIRED_MODELS
    if provider == "gemini":
        ok = ok and model.startswith(("gemini-", "gemma-"))
    elif provider == "openrouter":
        ok = ok and "/" in model
    else:
        ok = ok and ("-" in model or "/" in model)
    return model if ok else DEFAULT_MODELS[provider]


IMAGE_FIELDS = ("cf_account", "cf_token", "pollinations_key", "horde_key")


class SettingsStore:
    def __init__(self, path=SETTINGS_FILE):
        self.path = path
        self.lock = threading.RLock()
        self.data = {"keys": [], "flow": dict(DEFAULT_FLOW), "images": {}, "update_url": DEFAULT_UPDATE_URL}
        self._load()

    def _load(self):
        with self.lock:
            if not self.path.exists():
                return
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8-sig"))
                self.data["keys"] = loaded.get("keys", [])
                self.data["images"] = loaded.get("images", {})
                self.data["flow"] = {**DEFAULT_FLOW, **loaded.get("flow", {})}
                self.data["update_url"] = (loaded.get("update_url") or DEFAULT_UPDATE_URL).strip()
            except Exception:  # noqa: BLE001 - buzilgan faylni yo'qotmaymiz
                shutil.copy(self.path, self.path.with_suffix(".broken.json"))
                return
            changed = False
            for k in self.data["keys"]:
                model = k.get("model")
                if k["provider"] == "gemini" and model == "gemini-2.5-flash":
                    model = DEFAULT_MODELS["gemini"]
                model = clean_model(k["provider"], model)
                if model != k.get("model"):
                    k["model"], changed = model, True
            if changed:
                self._save()

    def _save(self):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)

    # ---- API kalitlar ----
    def get_keys(self):
        with self.lock:
            return [dict(k) for k in self.data["keys"]]

    def add_key(self, provider, key, label="", model=""):
        provider = provider.lower().strip()
        key = clean_key(key)
        # kalit boshlanishiga qarab provayderni o'zi to'g'rilaydi
        provider = next((p for pre, p in PREFIXES if key.startswith(pre)), provider)
        if provider not in DEFAULT_MODELS:
            raise ValueError("Noma'lum provayder")
        if len(key) < 8 or " " in key or not key.isascii():
            raise ValueError("Kalit noto'g'ri nusxalangan (juda qisqa yoki ortiqcha belgilar bor)")
        with self.lock:
            if any(k["key"] == key for k in self.data["keys"]):
                raise ValueError("Bu kalit allaqachon qo'shilgan")
            item = {
                "id": uuid.uuid4().hex[:10],
                "provider": provider,
                "key": key,
                "label": label.strip() or f"{provider} #{len(self.data['keys']) + 1}",
                "model": clean_model(provider, model),
            }
            self.data["keys"].append(item)
            self._save()
        return item

    def set_model(self, key_id, model):
        with self.lock:
            for k in self.data["keys"]:
                if k["id"] == key_id:
                    k["model"] = clean_model(k["provider"], model)
                    self._save()
                    return True
        return False

    def remove_key(self, key_id):
        with self.lock:
            before = len(self.data["keys"])
            self.data["keys"] = [k for k in self.data["keys"] if k["id"] != key_id]
            self._save()
            return len(self.data["keys"]) != before

    def public_keys(self):
        out = []
        for k in self.get_keys():
            raw = k["key"]
            masked = raw[:4] + "…" + raw[-4:] if len(raw) > 10 else "••••"
            out.append(
                {
                    "id": k["id"],
                    "provider": k["provider"],
                    "label": k["label"],
                    "model": k["model"],
                    "masked": masked,
                }
            )
        return out

    # ---- Rasm API'lari ----
    def get_images(self):
        with self.lock:
            return dict(self.data["images"])

    def set_images(self, values: dict):
        """Bo'sh maydon eski qiymatni o'zgartirmaydi."""
        with self.lock:
            for k in IMAGE_FIELDS:
                v = clean_key(values.get(k, ""))
                if v:
                    self.data["images"][k] = v
            self._save()

    def clear_images(self):
        with self.lock:
            self.data["images"] = {}
            self._save()

    def public_images(self):
        return {k: (v[:4] + "…" + v[-4:] if len(v) > 10 else "••••") for k, v in self.get_images().items()}

    # ---- Flow ----
    def get_flow(self):
        with self.lock:
            return dict(self.data["flow"])

    def set_flow(self, values: dict):
        with self.lock:
            flow = dict(self.data["flow"])
            for k in DEFAULT_FLOW:
                if k == "google_password" and not values.get(k):
                    continue  # bo'sh maydon eski parolni o'zgartirmaydi
                if k in values and values[k] is not None:
                    flow[k] = values[k]
            flow["google_email"] = (flow.get("google_email") or "").strip()
            if not flow["google_email"]:
                flow["google_password"] = ""
            flow["timeout"] = max(30, min(900, int(flow.get("timeout") or 180)))
            flow["retries"] = max(0, min(5, int(2 if flow.get("retries") is None else flow["retries"])))
            flow["batch_size"] = max(1, min(24, int(flow.get("batch_size") or 20)))
            flow["per_prompt"] = max(1, min(4, int(flow.get("per_prompt") or 1)))
            flow["newest_first"] = bool(flow.get("newest_first", True))
            self.data["flow"] = flow
            self._save()
            return dict(flow)

    # ---- Ilova yangilanishi ----
    def get_update_url(self):
        with self.lock:
            return str(self.data.get("update_url") or "")

    def set_update_url(self, url: str):
        url = (url or "").strip()
        with self.lock:
            self.data["update_url"] = url
            self._save()
        return url


store = SettingsStore()
