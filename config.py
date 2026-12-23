"""Umumiy sozlamalar va konstantalar."""
import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))  # PyInstaller bilan yig'ilgan .exe
APP_VERSION = "1.4.2"
UPDATE_MANIFEST_URL = os.environ.get(
    "YAV_UPDATE_MANIFEST_URL",
    "https://raw.githubusercontent.com/abdunnur5353-eng/YouTubeAutoVideo/main/update.json",
)
# faqat o'qiladigan resurslar (static/, assets/): .exe ichida vaqtinchalik papkada turadi
RES_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
# yoziladigan ma'lumotlar (sozlamalar, loyihalar): .exe uchun foydalanuvchi papkasi, aks holda loyiha papkasi
if os.environ.get("YAV_HOME"):
    BASE_DIR = Path(os.environ["YAV_HOME"])
elif FROZEN:
    BASE_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "YouTubeAutoVideo"
else:
    BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
PROJECTS_DIR = BASE_DIR / "projects"
for _d in (DATA_DIR, PROJECTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

SETTINGS_FILE = DATA_DIR / "settings.json"

# Video parametrlari (Core i5 / GPU'siz tizim uchun 720p, 25 fps)
VIDEO_W, VIDEO_H, FPS = 1280, 720, 25

STICKMAN_STYLE = (
    "2D minimalist stickman cartoon illustration, large round white head, "
    "simple black dot eyes, thin black stick limbs, no text, no numbers"
)

# Gemini ovozlari (Google AI): Gemini API kalit kerak, til matndan o'zi aniqlanadi
GEMINI_VOICES = [
    ("gemini:Kore", "Gemini Kore (AI, ishonchli)"),
    ("gemini:Puck", "Gemini Puck (AI, jonli)"),
    ("gemini:Charon", "Gemini Charon (AI, ma'lumotli)"),
    ("gemini:Aoede", "Gemini Aoede (AI, yengil)"),
    ("gemini:Sulafat", "Gemini Sulafat (AI, iliq)"),
    ("gemini:Orus", "Gemini Orus (AI, qat'iy)"),
]

VOICES = {
    "English": [
        ("en-US-GuyNeural", "Guy (erkak, AQSh)"),
        ("en-US-ChristopherNeural", "Christopher (erkak, AQSh)"),
        ("en-US-AriaNeural", "Aria (ayol, AQSh)"),
        ("en-US-JennyNeural", "Jenny (ayol, AQSh)"),
        ("en-GB-RyanNeural", "Ryan (erkak, Britaniya)"),
    ],
    "Spanish": [
        ("es-ES-AlvaroNeural", "Alvaro (erkak, Ispaniya)"),
        ("es-ES-ElviraNeural", "Elvira (ayol, Ispaniya)"),
        ("es-MX-JorgeNeural", "Jorge (erkak, Meksika)"),
        ("es-MX-DaliaNeural", "Dalia (ayol, Meksika)"),
    ],
    "Uzbek": [
        ("uz-UZ-SardorNeural", "Sardor (erkak, O'zbekiston)"),
        ("uz-UZ-MadinaNeural", "Madina (ayol, O'zbekiston)"),
    ],
}
for _lang in VOICES:
    VOICES[_lang] = VOICES[_lang] + GEMINI_VOICES

# ImageFX va Whisk 2026-04-30 da yopilgan: imkoniyatlari Flow ichiga ko'chirilgan
FLOW_TARGETS = {
    "flow": {"label": "Google Flow", "url": "https://labs.google/fx/tools/flow"},
}

DEFAULT_MODELS = {
    "gemini": "gemini-3.8-flash",
    "groq": "openai/gpt-oss-120b",
    "openrouter": "openrouter/free",
}

# asosiy model ishlamasa shu tartibda sinab ko'riladi
FALLBACK_MODELS = {
    "gemini": ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.5-flash-lite"],
    "groq": ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"],
    "openrouter": ["openrouter/free"],
}

# o'chirilgan modellar: eski sozlamalarda uchrasa avtomatik almashtiriladi
RETIRED_MODELS = {
    "llama-3.3-70b-versatile", "llama-3.1-8b-instant", "meta-llama/llama-3.3-70b-instruct:free",
    "gemini-1.5-flash", "gemini-1.5-pro", "gemini-2.0-flash", "gemini-2.0-flash-lite",
}
