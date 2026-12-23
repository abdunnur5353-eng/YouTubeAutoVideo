"""Batch-based detective, funny quiz, and story production projects."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from config import DATA_DIR, PROJECTS_DIR
from core.keys import ApiError, KeyManager
from core.script import parse_json

ROOT = PROJECTS_DIR / "_studio"
LANGUAGES = {
    "en-US": "English (US)",
    "uz": "Uzbek (Latin script)",
    "es": "Spanish",
    "hi": "Hindi",
    "tr": "Turkish",
}
TRACKS = {"detective", "funny", "story"}
STYLES = {"cinematic", "stickman", "horror"}
ASPECTS = {"16:9", "9:16", "1:1"}
DIFFICULTIES = {"easy", "medium", "hard"}
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_ACTIVE_PROJECTS: set[str] = set()
_PROCESS_TOKEN = uuid.uuid4().hex
_RATE_LIMITER: GeminiRateLimiter | None = None
_RATE_LIMITER_GUARD = threading.Lock()


def _lock(project_id: str) -> threading.RLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(project_id, threading.RLock())


def _project_path(project_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}", project_id):
        raise ValueError("Loyiha ID noto'g'ri")
    return ROOT / project_id / "project.json"


def _read(project_id: str) -> dict[str, Any]:
    path = _project_path(project_id)
    if not path.is_file():
        raise FileNotFoundError("Loyiha topilmadi")
    return json.loads(path.read_text(encoding="utf-8"))


def _save(state: dict[str, Any]) -> None:
    path = _project_path(state["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _clean(value: Any, limit: int = 3000) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _words(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text, flags=re.UNICODE))


def _voice_seconds(text: str) -> int:
    return max(3, math.ceil(_words(text) / 2.5))


def _visual_prompt(visual: Any, aspect: str, continuity: str = "") -> str:
    fields = (
        ("subject", "Main subject"),
        ("characterAppearance", "Character appearance"),
        ("clothing", "Clothing"),
        ("facialExpression", "Facial expression"),
        ("environment", "Environment"),
        ("cameraAngle", "Camera angle"),
        ("composition", "Composition"),
        ("lighting", "Lighting"),
        ("colorPalette", "Color palette"),
        ("artDirection", "Art direction"),
    )
    if not isinstance(visual, dict):
        raise ValueError("Sahna uchun vizual tavsif obyekt bo'lishi kerak")
    values = []
    for key, label in fields:
        value = _clean(visual.get(key), 450)
        if not value:
            raise ValueError(f"Rasm promptida {label.lower()} ko'rsatilmagan")
        values.append(f"{label}: {value}")
    if continuity:
        values.append(f"Character continuity across scenes: {continuity}")
    values.append(f"Aspect ratio {aspect}, polished cinematic composition, no text, no letters, no logos, no watermark.")
    return ". ".join(values)


def _voice_meta(kind: str, voice: dict[str, Any] | None = None) -> dict[str, Any]:
    voice = voice if isinstance(voice, dict) else {}
    emotion = _clean(voice.get("emotion"), 80) or {
        "hook": "intriguing",
        "question": "curious and suspenseful",
        "reveal": "confident and dramatic",
        "story": "expressive and natural",
        "outro": "warm and inviting",
    }.get(kind, "clear and engaging")
    style = _clean(voice.get("style"), 120) or "professional YouTube narrator, conversational, natural phrasing"
    speed = _clean(voice.get("speakingSpeed"), 30) or "1.0x"
    pauses = voice.get("pauses") if isinstance(voice.get("pauses"), list) else []
    emphasis = voice.get("emphasis") if isinstance(voice.get("emphasis"), list) else []
    return {
        "emotion": emotion,
        "style": style,
        "speakingSpeed": speed,
        "pauses": [_clean(item, 100) for item in pauses[:8] if _clean(item, 100)],
        "emphasis": [_clean(item, 100) for item in emphasis[:8] if _clean(item, 100)],
    }


def _validate_voice(voice: Any, label: str) -> dict[str, Any]:
    if not isinstance(voice, dict):
        raise ValueError(f"{label} uchun ovoz rejasi yo'q")
    emotion = _clean(voice.get("emotion"), 80)
    style = _clean(voice.get("style"), 120)
    speed = _clean(voice.get("speakingSpeed"), 30)
    pauses, emphasis = voice.get("pauses"), voice.get("emphasis")
    if not emotion or not style or not speed or not isinstance(pauses, list) or not isinstance(emphasis, list):
        raise ValueError(f"{label} uchun emotion/style/speed/pause/emphasis to'liq emas")
    return {
        "emotion": emotion,
        "style": style,
        "speakingSpeed": speed,
        "pauses": [_clean(item, 100) for item in pauses[:8] if _clean(item, 100)],
        "emphasis": [_clean(item, 100) for item in emphasis[:8] if _clean(item, 100)],
    }


def _tts_prompt(language: str, voice: dict[str, Any]) -> str:
    return (
        f"Read this narration in {LANGUAGES[language]}. Emotion: {voice['emotion']}. "
        f"Style: {voice['style']}. Speaking speed: {voice['speakingSpeed']}. "
        f"Pauses: {'; '.join(voice['pauses']) or 'use natural sentence pauses'}. "
        f"Emphasize: {', '.join(voice['emphasis']) or 'key names and discoveries'}. "
        "Keep pronunciation natural; do not read production directions aloud."
    )


def _sound(name: str, start: float, end: float, volume: int, note: str) -> dict[str, Any]:
    return {
        "name": name,
        "startSec": round(start, 2),
        "endSec": round(end, 2),
        "volumePercent": volume,
        "instruction": note,
    }


def _scene(
    index: int,
    start: float,
    duration: float,
    voiceover: str,
    image_prompt: str,
    overlay: str,
    kind: str,
    language: str,
    aspect: str,
    *,
    timer: int | None = None,
    question: dict[str, Any] | None = None,
    reveal: bool = False,
    voice_direction: dict[str, Any] | None = None,
    camera: str = "",
    transition: str = "",
    style: str = "",
) -> dict[str, Any]:
    duration = max(1, round(duration, 2))
    end = round(start + duration, 2)
    direction = _voice_meta(kind, voice_direction)
    effects = []
    if timer:
        speech_end = min(end, start + _voice_seconds(voiceover))
        effects.append(_sound("clock_ticking", speech_end, end, 28, "Sust, ravon tik-tak; ovozga xalaqit bermasin."))
        effects.append(_sound("suspense_bed", start, end, 14, "Past ovozli detektiv musiqasi; narration ostida."))
    elif reveal:
        effects.append(_sound("dramatic_reveal", start, min(end, start + 1.2), 42, "Javob ochilishida qisqa, aniq dramatik zarba."))
    else:
        effects.append(_sound("cinematic_ambience", start, end, 12, "Past fon, dialogdan kamida 12 dB past."))
    return {
        "index": index,
        "startSec": round(start, 2),
        "endSec": end,
        "durationSec": duration,
        "kind": kind,
        "voiceover": voiceover,
        "ttsPrompt": _tts_prompt(language, direction),
        "voiceEmotion": direction["emotion"],
        "voiceStyle": direction["style"],
        "speakingSpeed": direction["speakingSpeed"],
        "pauses": direction["pauses"],
        "emphasis": direction["emphasis"],
        "imagePrompt": image_prompt,
        "aspectRatio": aspect,
        "background": image_prompt,
        "audioAsset": None,
        "voiceStatus": "script_ready",
        "overlayText": overlay,
        "timerSec": timer,
        "soundEffects": effects,
        "transition": transition or "cross_dissolve",
        "cameraMovement": camera or "slow cinematic push-in",
        "visualAsset": None,
        "mediaStatus": "pending",
        "mediaError": "",
        "mediaJobStatus": "idle",
        "question": question,
        "style": style,
    }


class GeminiRateLimiter:
    """Persistent conservative per-key RPM/TPM/RPD guard; provider 429s remain authoritative."""

    def __init__(self, path: Path | None = None, rpm: int | None = None, tpm: int | None = None, rpd: int | None = None):
        self.path = path or DATA_DIR / "studio_rate_limits.json"
        self.rpm = rpm or self._env_limit("YAV_GEMINI_RPM", 5)
        self.tpm = tpm or self._env_limit("YAV_GEMINI_TPM", 20000)
        self.rpd = rpd or self._env_limit("YAV_GEMINI_RPD", 20)
        self.lock = threading.RLock()
        if self.path.is_file():
            self.usage = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(self.usage, dict):
                raise ValueError("Gemini limit fayli noto'g'ri formatda")
        else:
            self.usage = {}

    @staticmethod
    def _env_limit(name: str, default: int) -> int:
        try:
            return max(1, int(os.getenv(name, default)))
        except ValueError as exc:
            raise ValueError(f"{name} musbat butun son bo'lishi kerak") from exc

    def _persist(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.usage, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.path)

    def acquire(self, key: dict[str, Any], estimated_tokens: int, cancel: threading.Event) -> None:
        key_id = hashlib.sha256(key["key"].encode("utf-8")).hexdigest()
        while True:
            with self.lock:
                now = time.time()
                rows = self.usage.get(key_id, [])
                if not isinstance(rows, list):
                    raise ValueError("Gemini limit hisoblagichi buzilgan")
                rows = [
                    [float(row[0]), int(row[1])]
                    for row in rows
                    if isinstance(row, list) and len(row) == 2 and now - float(row[0]) < 86400
                ]
                minute = [row for row in rows if now - row[0] < 60]
                if len(rows) >= self.rpd:
                    raise ApiError("daily", "Mahalliy Gemini kunlik limitiga yetildi; keyingi kun yoki boshqa kalitni kuting.")
                if estimated_tokens > self.tpm:
                    raise ApiError("too_large", f"Bir blok taxminan {estimated_tokens} token; Gemini TPM sozlamasi {self.tpm}. Blok hajmini kamaytiring.")
                if len(minute) < self.rpm and sum(row[1] for row in minute) + estimated_tokens <= self.tpm:
                    rows.append([now, estimated_tokens])
                    self.usage[key_id] = rows
                    self._persist()
                    return
                waits = []
                if len(minute) >= self.rpm:
                    waits.append(60 - (now - minute[0][0]))
                if sum(row[1] for row in minute) + estimated_tokens > self.tpm:
                    tokens_to_free = sum(row[1] for row in minute) + estimated_tokens - self.tpm
                    freed = 0
                    for row in minute:
                        freed += row[1]
                        if freed >= tokens_to_free:
                            waits.append(60 - (now - row[0]))
                            break
                wait = max(0.1, min(waits or [1]))
            while wait > 0:
                if cancel.is_set():
                    raise RuntimeError("Generatsiya bekor qilindi")
                sleep_for = min(0.5, wait)
                time.sleep(sleep_for)
                wait -= sleep_for


def _shared_rate_limiter() -> GeminiRateLimiter:
    global _RATE_LIMITER
    with _RATE_LIMITER_GUARD:
        if _RATE_LIMITER is None:
            _RATE_LIMITER = GeminiRateLimiter()
        return _RATE_LIMITER


class StudioKeyManager(KeyManager):
    def __init__(self, store: Any, rate_limiter: GeminiRateLimiter | None = None, **kwargs: Any):
        super().__init__(store, **kwargs)
        self.rate_limiter = rate_limiter or _shared_rate_limiter()

    def _call(self, key, model, system, user, temperature, max_tokens, json_mode, extras):
        if key["provider"] == "gemini":
            estimated_tokens = max(1, math.ceil((len(system) + len(user)) / 4)) + max_tokens
            self.rate_limiter.acquire(key, estimated_tokens, self.cancel)
        return super()._call(key, model, system, user, temperature, max_tokens, json_mode, extras)


def _request_config(raw: dict[str, Any]) -> dict[str, Any]:
    track = raw.get("track")
    language = raw.get("language")
    style = raw.get("visualStyle", "cinematic")
    aspect = raw.get("aspectRatio", "16:9")
    difficulty = raw.get("difficulty", "medium")
    if track not in TRACKS or language not in LANGUAGES or style not in STYLES or aspect not in ASPECTS:
        raise ValueError("Yo'nalish, til yoki tasvir sozlamasi noto'g'ri")
    topic = _clean(raw.get("topic"), 300)
    if len(topic) < 3:
        raise ValueError("Mavzu kamida 3 ta belgidan iborat bo'lishi kerak")
    if difficulty not in DIFFICULTIES:
        raise ValueError("Qiyinlik darajasi noto'g'ri")
    transition = str(raw.get("transition") or "cross_dissolve")
    if transition not in {"cross_dissolve", "fade", "cut", "wipe", "slide", "mix"}:
        raise ValueError("O'tish turi noto'g'ri")
    if track in {"detective", "funny"}:
        count = int(raw.get("questionCount", 15))
        timer = int(raw.get("timerSec", 15))
        if not 1 <= count <= 30 or not 3 <= timer <= 60:
            raise ValueError("Savollar soni 1–30, taymer 3–60 soniya oralig'ida bo'lishi kerak")
        return {
            "track": track,
            "topic": topic,
            "questionCount": count,
            "difficulty": difficulty,
            "language": language,
            "timerSec": timer,
            "visualStyle": style,
            "aspectRatio": aspect,
            "transition": transition,
        }
    minutes = int(raw.get("durationMinutes", 5))
    frame_seconds = int(raw.get("frameSeconds", 5))
    if not 1 <= minutes <= 30 or not 3 <= frame_seconds <= 60:
        raise ValueError("Davomiylik 1–30 daqiqa, kadr vaqti 3–60 soniya bo'lishi kerak")
    expected_frames = math.ceil(minutes * 60 / frame_seconds)
    if expected_frames > 120:
        raise ValueError(f"Bu davomiylik uchun {expected_frames} kadr kerak. 120 kadrdan oshirmaslik uchun kadr vaqtini uzaytiring.")
    return {
        "track": track,
        "topic": topic,
        "durationMinutes": minutes,
        "frameSeconds": frame_seconds,
        "frameCount": expected_frames,
        "difficulty": difficulty,
        "language": language,
        "visualStyle": style,
        "aspectRatio": aspect,
        "transition": transition,
    }


def create_project(raw: dict[str, Any]) -> dict[str, Any]:
    settings = _request_config(raw)
    project_id = uuid.uuid4().hex
    now = time.time()
    state = {
        "id": project_id,
        "status": "queued",
        "error": "",
        "workerToken": None,
        "progress": {"completed": 0, "total": settings.get("questionCount", settings.get("frameCount", 0)), "block": 0},
        "settings": settings,
        "projectMeta": {
            "id": project_id,
            "title": settings["topic"],
            "topic": settings["topic"],
            "track": settings["track"],
            "language": settings["language"],
            "createdAt": now,
            "durationSec": 0,
            "aspectRatio": settings["aspectRatio"],
            "blockSize": 3 if settings["track"] != "story" else 10,
            "generationBatchSize": 3 if settings["track"] != "story" else 10,
            "promptExportBlockSize": 40 if settings["track"] == "story" else 10,
            "frameCount": settings.get("frameCount"),
            "continuityBible": "",
        },
        "questions": [],
        "scenes": [],
        "narrationFullText": "",
        "qualityChecks": [],
        "mediaProgress": {"completed": 0, "total": 0, "status": "idle"},
        "createdAt": now,
        "updatedAt": now,
    }
    _save(state)
    return state


def _system_prompt(track: str) -> str:
    base = (
        "You are a senior YouTube quiz writer, story editor, cinematic art director, and production sound designer. "
        "Return valid JSON only, without markdown. Never invent missing fields or output placeholder text. "
        "Write all spoken narration and overlay text in the requested language. Write image visual-description fields in English. "
        "Every image must be story-specific and physically depict the narrated moment. Keep the requested visual style, "
        "character identities, clothing and palette consistent. Avoid repeated hooks, stock phrases, vague imagery, text in images, logos and watermarks. "
        "Voice direction must include emotion, style, speakingSpeed, pauses (array) and emphasis (array). "
        "Every visual object must include subject, characterAppearance, clothing, facialExpression, environment, cameraAngle, "
        "composition, lighting, colorPalette and artDirection."
    )
    if track == "detective":
        return base + (
            " Create fair whodunit puzzles for a family-friendly detective quiz. Each question must have enough explicit evidence "
            "to identify exactly one culprit; no outside knowledge, contradictions, hidden assumptions, violence, or ambiguous clues. "
            "Every distractor must be disproved by a stated clue or be demonstrably innocent. Independently re-check the culprit and explanation before returning."
        )
    if track == "funny":
        return base + (
            " Create funny but objectively answerable quiz questions. Humor may appear in the scenario and phrasing, never in the correctness standard. "
            "Use verifiable facts or self-contained reasoning; avoid subjective questions, trick wording, misinformation, and culturally obscure assumptions. "
            "Exactly one option must be correct."
        )
    return base + (
        " Write one continuous, vivid, coherent story with a clear beginning, escalation, and satisfying ending. "
        "Each narration must fit its exact scene duration, advance the story, and maintain continuity with the provided story bible. "
        "Use the requested style (cinematic, stickman, or horror) without graphic violence."
    )


def _visual_instructions(aspect: str, style: str) -> str:
    return (
        f"Every visual is for {aspect}; use {style} art direction, no visible text. "
        "Fill every visual field with concrete details, not generic adjectives."
    )


def _question_batch_prompt(state: dict[str, Any], start: int, count: int, prior: list[dict[str, Any]], feedback: str = "") -> str:
    settings = state["settings"]
    language = LANGUAGES[settings["language"]]
    track = settings["track"]
    previous = [
        {"scenario": q["scenario"], "question": q["question"], "correctAnswer": q["correctAnswer"]}
        for q in prior[-8:]
    ]
    rules = (
        "For detective puzzles include a short scenario, at least two concrete clues, four suspect/solution options, one decisive explanation, "
        "and a correct answer provable only from the scenario. Options should identify suspects or deductions, not generic A/B/C/D."
        if track == "detective" else
        "Include a short playful context and a fact-grounded explanation. Ensure the correct option is unambiguously correct."
    )
    first = start == 0
    opening = (
        '"openingHook":"a distinctive 1-2 sentence hook", "outroCTA":"a natural short score/comment/subscribe challenge", '
        '"openingVisual":{...visual fields...}, "outroVisual":{...visual fields...}, '
        if first else ""
    )
    return f"""Create questions {start + 1} through {start + count} of exactly {settings['questionCount']} for a {track} YouTube quiz.
Topic: {settings['topic']}
Language: {language}. Difficulty: {settings['difficulty']}.
Visual style: {settings['visualStyle']}. {_visual_instructions(settings['aspectRatio'], settings['visualStyle'])}
Countdown: {settings['timerSec']} seconds.
{rules}
Avoid repeating these earlier ideas: {json.dumps(previous, ensure_ascii=False)}
{feedback}
Return exactly {count} new question objects in this JSON shape:
{{{opening}"questions":[{{
 "scenario":"specific context and clues, in the requested language",
 "clues":["explicit clue one","explicit clue two"],
 "question":"one clear question, in the requested language",
 "options":["four distinct answer choices in the requested language"],
 "correctIndex":0,
 "explanation":"why this answer is uniquely correct, in the requested language",
 "questionVoiceover":"natural narration including context, question, all four options, and pause instruction",
 "answerVoiceover":"spoken answer and satisfying explanation",
 "visual":{{"subject":"...","characterAppearance":"...","clothing":"...","facialExpression":"...","environment":"...","cameraAngle":"...","composition":"...","lighting":"...","colorPalette":"...","artDirection":"..."}},
 "revealVisual":{{same ten visual fields, composed as a distinct answer-reveal frame}},
 "questionOverlay":"short readable question and options",
 "answerOverlay":"correct answer and concise explanation",
 "questionVoice":{{"emotion":"...","style":"...","speakingSpeed":"...","pauses":["..."],"emphasis":["..."]}},
 "answerVoice":{{same five fields}},
 "cameraMovement":"specific short camera instruction",
 "transition":"short transition instruction"
}}]}}
The first batch must also include openingHook/outroCTA and complete openingVisual/outroVisual. Do not output keys not requested."""


def _normalize_question(item: Any, number: int, aspect: str, kind: str) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError(f"{number}-savol obyekt bo'lishi kerak")
    options = item.get("options")
    if not isinstance(options, list) or len(options) != 4:
        raise ValueError(f"{number}-savolda aynan 4 ta javob varianti kerak")
    options = [_clean(x, 300) for x in options]
    if any(not x for x in options) or len({x.casefold() for x in options}) != 4:
        raise ValueError(f"{number}-savol variantlari bo'sh yoki takrorlangan")
    try:
        answer_index = int(item.get("correctIndex"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{number}-savolning to'g'ri javob indeksi noto'g'ri") from exc
    if not 0 <= answer_index < 4:
        raise ValueError(f"{number}-savol uchun to'g'ri javob topilmadi")
    scenario = _clean(item.get("scenario"), 1600)
    clues = item.get("clues")
    clues = [_clean(clue, 500) for clue in clues[:6] if _clean(clue, 500)] if isinstance(clues, list) else []
    question = _clean(item.get("question"), 600)
    explanation = _clean(item.get("explanation"), 1600)
    question_voice = _clean(item.get("questionVoiceover"), 2000)
    answer_voice = _clean(item.get("answerVoiceover"), 2000)
    if not all((scenario, question, explanation, question_voice, answer_voice)):
        raise ValueError(f"{number}-savolda ssenariy, savol, izoh yoki ovoz matni yetishmaydi")
    if kind == "detective" and len(clues) < 2:
        raise ValueError(f"{number}-detektiv savolda kamida 2 ta aniq dalil bo'lishi kerak")
    visual = _visual_prompt(item.get("visual"), aspect)
    reveal_visual = _visual_prompt(item.get("revealVisual"), aspect)
    if _words(visual) < 35 or _words(reveal_visual) < 35:
        raise ValueError(f"{number}-savol rasm promptlari yetarlicha batafsil emas")
    correct_answer = options[answer_index]
    return {
        "number": number,
        "scenario": scenario,
        "clues": clues,
        "question": question,
        "options": options,
        "correctIndex": answer_index,
        "correctAnswer": correct_answer,
        "explanation": explanation,
        "questionVoiceover": question_voice,
        "answerVoiceover": answer_voice,
        "questionImagePrompt": visual,
        "answerImagePrompt": reveal_visual,
        "questionOverlay": _clean(item.get("questionOverlay"), 1000) or question + "\n" + "\n".join(f"{'ABCD'[i]}. {choice}" for i, choice in enumerate(options)),
        "answerOverlay": _clean(item.get("answerOverlay"), 1000) or f"Javob: {correct_answer}\n{explanation}",
        "questionVoice": _validate_voice(item.get("questionVoice"), f"{number}-savol"),
        "answerVoice": _validate_voice(item.get("answerVoice"), f"{number}-javob"),
        "cameraMovement": _clean(item.get("cameraMovement"), 160) or "slow push-in toward the key clue",
        "transition": _clean(item.get("transition"), 100) or "cross-dissolve",
    }


def _review_quiz(km: KeyManager, state: dict[str, Any], questions: list[dict[str, Any]]) -> list[str]:
    items = [
        {
            "number": q["number"],
            "kind": state["settings"]["track"],
            "scenario": q["scenario"],
            "clues": q["clues"],
            "question": q["question"],
            "options": q["options"],
            "proposedAnswer": q["correctAnswer"],
            "explanation": q["explanation"],
        }
        for q in questions
    ]
    raw = km.complete(
        "Independently audit quiz questions for logical validity and truth. Return JSON only.",
        f"""Check each question independently. Detective: verify the clues logically entail exactly one proposed answer and the explanation explicitly proves it. Funny: ensure a factual/self-contained question has exactly one objectively correct option, not merely a plausible one. Reject ambiguity, contradictions, missing evidence, unsupported facts, or subjective questions. Return {len(items)} results in input order: {{"reviews":[{{"valid":true,"reason":"short reason"}}]}}. Questions: {json.dumps(items, ensure_ascii=False)}""",
        temperature=0.1,
        max_tokens=2000,
        json_mode=True,
    )
    parsed = parse_json(raw)
    if not isinstance(parsed, dict):
        raise ValueError("Mantiqiy tekshiruv JSON obyekti qaytarmadi")
    reviews = parsed.get("reviews")
    if not isinstance(reviews, list) or len(reviews) != len(questions):
        raise ValueError("Savollar mantiqiy tekshiruvining javobi to'liq emas")
    failures = []
    for question, result in zip(questions, reviews):
        if not isinstance(result, dict) or result.get("valid") is not True:
            reason = _clean(result.get("reason"), 300) if isinstance(result, dict) else ""
            reason = reason or "mantiqiy tekshiruvdan o'tmadi"
            failures.append(f"{question['number']}-savol: {reason}")
    return failures


def _compile_quiz(state: dict[str, Any], questions: list[dict[str, Any]], extras: dict[str, Any]) -> list[dict[str, Any]]:
    settings = state["settings"]
    language = settings["language"]
    aspect = settings["aspectRatio"]
    scenes = []
    cursor = 0.0
    opening = _clean(extras.get("openingHook"), 500)
    outro = _clean(extras.get("outroCTA"), 500)
    if not opening or not outro:
        raise ValueError("Kirish hook yoki yakuniy CTA yetishmaydi")
    opening_image = _visual_prompt(extras.get("openingVisual"), aspect)
    outro_image = _visual_prompt(extras.get("outroVisual"), aspect)
    scenes.append(_scene(1, cursor, _voice_seconds(opening) + 1, opening, opening_image, "MYSTERY QUIZ", "hook", language, aspect))
    cursor = scenes[-1]["endSec"]
    for question in questions:
        q_duration = _voice_seconds(question["questionVoiceover"]) + settings["timerSec"]
        qscene = _scene(
            len(scenes) + 1, cursor, q_duration, question["questionVoiceover"], question["questionImagePrompt"],
            question["questionOverlay"], "question", language, aspect, timer=settings["timerSec"],
            question={key: question[key] for key in ("number", "question", "options", "correctAnswer", "correctIndex", "explanation", "clues")},
            voice_direction=question["questionVoice"], camera=question["cameraMovement"],
            transition=settings["transition"], style=settings["visualStyle"],
        )
        scenes.append(qscene)
        cursor = qscene["endSec"]
        answer_duration = _voice_seconds(question["answerVoiceover"]) + 1
        answer = _scene(
            len(scenes) + 1, cursor, answer_duration, question["answerVoiceover"], question["answerImagePrompt"],
            question["answerOverlay"], "reveal", language, aspect, reveal=True,
            question={key: question[key] for key in ("number", "correctAnswer", "explanation")},
            voice_direction=question["answerVoice"], camera="reveal the key evidence, then push toward the answer",
            transition=settings["transition"], style=settings["visualStyle"],
        )
        scenes.append(answer)
        cursor = answer["endSec"]
    scenes.append(_scene(len(scenes) + 1, cursor, _voice_seconds(outro) + 1, outro, outro_image, "YOUR SCORE?", "outro", language, aspect))
    return scenes


def _story_batch_prompt(
    state: dict[str, Any],
    start: int,
    count: int,
    previous: list[dict[str, Any]],
    bible: str,
    feedback: str = "",
) -> str:
    settings = state["settings"]
    end = start + count
    frame_duration = settings["frameSeconds"]
    previous_text = " ".join(scene["voiceover"] for scene in previous[-3:])
    first = start == 0
    bible_schema = '"continuityBible":"compact, exact recurring character/environment style bible",' if first else ""
    return f"""Write story scenes {start + 1} through {end} of exactly {settings['frameCount']} for a YouTube video.
Topic: {settings['topic']}. Spoken language: {LANGUAGES[settings['language']]}.
Visual style: {settings['visualStyle']}; aspect ratio {settings['aspectRatio']}.
Each scene lasts exactly {frame_duration} seconds. Write narration that fits this duration at normal speech speed, advances a coherent story, and avoids repeated phrasing.
Maintain continuity. Established visual bible: {bible or 'Create it in this first batch.'}
Previous narration context: {previous_text or 'This is the opening block.'}
Each scene needs non-generic visuals, useful overlay text, camera movement, transition and voice direction.
{feedback}
Return JSON only:
{{{bible_schema}"scenes":[{{
 "voiceover":"spoken narration in the requested language",
 "overlayText":"short title/caption or empty string",
 "visual":{{"subject":"...","characterAppearance":"...","clothing":"...","facialExpression":"...","environment":"...","cameraAngle":"...","composition":"...","lighting":"...","colorPalette":"...","artDirection":"..."}},
 "voice":{{"emotion":"...","style":"...","speakingSpeed":"...","pauses":["..."],"emphasis":["..."]}},
 "cameraMovement":"specific movement",
 "transition":"specific transition",
 "soundDesign":"one sound effect and its cue"
}}]}}
The first batch must include continuityBible. Generate exactly {count} scenes, with enough distinct details for an image model."""


def _normalize_story_scene(item: Any, index: int, state: dict[str, Any], bible: str) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError(f"{index}-kadr obyekt emas")
    voiceover = _clean(item.get("voiceover"), 2200)
    if not voiceover:
        raise ValueError(f"{index}-kadrda ovoz matni yo'q")
    voice = _validate_voice(item.get("voice"), f"{index}-kadr")
    aspect = state["settings"]["aspectRatio"]
    image = _visual_prompt(item.get("visual"), aspect, bible)
    if _words(image) < 35:
        raise ValueError(f"{index}-kadr rasm prompti yetarlicha batafsil emas")
    setting = state["settings"]
    duration = setting["frameSeconds"]
    if _voice_seconds(voiceover) > duration:
        raise ValueError(f"{index}-kadr ovozi {duration} soniyaga sig'maydi")
    start = (index - 1) * duration
    scene = _scene(
        index, start, duration, voiceover, image, _clean(item.get("overlayText"), 240),
        "story", setting["language"], aspect, voice_direction=voice,
        camera=_clean(item.get("cameraMovement"), 180), transition=setting["transition"],
        style=setting["visualStyle"],
    )
    sound_note = _clean(item.get("soundDesign"), 240)
    if sound_note:
        scene["soundEffects"].append(_sound("story_cue", start, min(scene["endSec"], start + 2), 18, sound_note))
    return scene


def _friendly_error(exc: Exception) -> str:
    text = str(exc)
    low = text.lower()
    if "api kalit kiritilmagan" in low or "kalit qo'shing" in low:
        return "Gemini/Groq/OpenRouter API kaliti topilmadi. Sozlamalar bo'limida kalit qo'shib, tekshiring."
    if "kunlik" in low or "rpd" in low or "daily" in low:
        return f"Bepul tarifning kunlik chegarasiga yetildi. Qisman natija saqlandi; boshqa kalit qo'shing yoki limit yangilang. Tafsilot: {text}"
    if "429" in low or "daqiqalik" in low or "rate" in low:
        return f"AI so'rov limiti vaqtincha to'ldi. Qisman natija saqlandi; boshqa kalit avtomatik sinaladi yoki birozdan keyin davom eting. Tafsilot: {text}"
    if "503" in low or "high demand" in low or "temporarily" in low or "vaqtinchalik" in low:
        return f"AI modeli vaqtincha band. Zaxira model/kalit sinaldi; davom ettirish mumkin. Tafsilot: {text}"
    return f"Generatsiyada xato. Tayyor bloklar saqlandi va davom ettirish mumkin. Sabab: {text}"


def _update_project(state: dict[str, Any]) -> None:
    cursor = 0.0
    for scene in state["scenes"]:
        if scene["kind"] == "question":
            duration = _voice_seconds(scene["voiceover"]) + int(scene.get("timerSec") or 0)
        elif scene["kind"] == "story":
            duration = max(int(state["settings"]["frameSeconds"]), _voice_seconds(scene["voiceover"]))
        else:
            duration = _voice_seconds(scene["voiceover"]) + 1
        scene["startSec"] = round(cursor, 2)
        scene["durationSec"] = round(duration, 2)
        scene["endSec"] = round(cursor + duration, 2)
        for effect in scene["soundEffects"]:
            if effect["name"] == "clock_ticking":
                effect["startSec"] = round(cursor + _voice_seconds(scene["voiceover"]), 2)
                effect["endSec"] = scene["endSec"]
            elif effect["name"] in {"suspense_bed", "cinematic_ambience"}:
                effect["startSec"], effect["endSec"] = scene["startSec"], scene["endSec"]
            elif effect["name"] == "dramatic_reveal":
                effect["startSec"], effect["endSec"] = scene["startSec"], min(scene["endSec"], scene["startSec"] + 1.2)
            else:
                effect["startSec"], effect["endSec"] = scene["startSec"], min(scene["endSec"], scene["startSec"] + 2)
        cursor = scene["endSec"]
    state["updatedAt"] = time.time()
    state["narrationFullText"] = "\n\n".join(scene["voiceover"] for scene in state["scenes"] if scene["voiceover"])
    state["projectMeta"]["durationSec"] = max((scene["endSec"] for scene in state["scenes"]), default=0)
    _save(state)


def _preserve_scene_edits(new_scenes: list[dict[str, Any]], old_scenes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    previous = {scene["index"]: scene for scene in old_scenes}
    keep = (
        "voiceover", "ttsPrompt", "voiceEmotion", "voiceStyle", "speakingSpeed", "pauses", "emphasis",
        "imagePrompt", "background", "overlayText", "visualAsset", "mediaStatus", "mediaError",
    )
    for scene in new_scenes:
        old = previous.get(scene["index"])
        if old:
            for field in keep:
                scene[field] = old[field]
    return new_scenes


def generate_project(project_id: str, settings_store: Any) -> None:
    lock = _lock(project_id)
    with lock:
        state = _read(project_id)
        if state["status"] == "completed" or project_id in _ACTIVE_PROJECTS:
            return
        _ACTIVE_PROJECTS.add(project_id)
        state["status"], state["error"] = "generating", ""
        state["workerToken"] = _PROCESS_TOKEN
        _update_project(state)
    km = None
    try:
        rate_limiter = _shared_rate_limiter()
        km = StudioKeyManager(settings_store, rate_limiter=rate_limiter)
        settings = state["settings"]
        if settings["track"] == "story":
            total = settings["frameCount"]
            chunk_size = 10
            existing = len(state["scenes"])
            while existing < total:
                count = min(chunk_size, total - existing)
                previous_bible = state["projectMeta"].get("continuityBible", "")
                last_issue = ""
                new_scenes = None
                bible = previous_bible
                for _ in range(2):
                    prompt = _story_batch_prompt(state, existing, count, state["scenes"], previous_bible, last_issue)
                    raw = km.complete(_system_prompt("story"), prompt, temperature=0.75, max_tokens=12000, json_mode=True)
                    try:
                        parsed = parse_json(raw)
                        if not isinstance(parsed, dict):
                            raise ValueError("Blok javobi JSON obyekti emas")
                        raw_scenes = parsed.get("scenes")
                        if not isinstance(raw_scenes, list) or len(raw_scenes) != count:
                            raise ValueError(f"Aynan {count} ta kadr qaytarilmadi")
                        bible = _clean(parsed.get("continuityBible"), 1600) or previous_bible
                        if existing == 0 and not bible:
                            raise ValueError("Continuity bible berilmadi")
                        new_scenes = [_normalize_story_scene(item, existing + i + 1, state, bible) for i, item in enumerate(raw_scenes)]
                    except (TypeError, ValueError) as exc:
                        last_issue = str(exc)
                        new_scenes = None
                        continue
                    break
                if new_scenes is None:
                    raise ValueError(f"{existing + 1}–{existing + count}-blok yaroqsiz: {last_issue}")
                with lock:
                    state = _read(project_id)
                    state["scenes"].extend(new_scenes)
                    state["projectMeta"]["continuityBible"] = bible
                    state["progress"] = {"completed": len(state["scenes"]), "total": total, "block": math.ceil(len(state["scenes"]) / chunk_size)}
                    state["qualityChecks"].append({"block": state["progress"]["block"], "status": "passed", "checks": ["scene count", "visual detail", "character continuity", "fixed scene duration"]})
                    _update_project(state)
                existing = len(state["scenes"])
        else:
            total = settings["questionCount"]
            chunk_size = 3
            existing = len(state["questions"])
            extras = state.get("quizExtras", {})
            while existing < total:
                count = min(chunk_size, total - existing)
                feedback = ""
                accepted = None
                last_issue = ""
                for _ in range(2):
                    prompt = _question_batch_prompt(state, existing, count, state["questions"], feedback)
                    raw = km.complete(_system_prompt(settings["track"]), prompt, temperature=0.65, max_tokens=10000, json_mode=True)
                    try:
                        parsed = parse_json(raw)
                        if not isinstance(parsed, dict):
                            raise ValueError("Quiz javobi JSON obyekti emas")
                        raw_questions = parsed.get("questions")
                        if not isinstance(raw_questions, list) or len(raw_questions) != count:
                            raise ValueError(f"Aynan {count} ta savol qaytarilmadi")
                        candidate = [_normalize_question(item, existing + i + 1, settings["aspectRatio"], settings["track"]) for i, item in enumerate(raw_questions)]
                        fingerprints = {re.sub(r"\s+", " ", q["question"]).casefold() for q in state["questions"]}
                        candidates = [re.sub(r"\s+", " ", q["question"]).casefold() for q in candidate]
                        if len(set(candidates)) != len(candidates) or any(value in fingerprints for value in candidates):
                            raise ValueError("Takrorlangan savol bor; mazmunan yangi savollar yozing")
                        trial_extras = extras
                        if existing == 0:
                            trial_extras = {
                                "openingHook": parsed.get("openingHook"),
                                "outroCTA": parsed.get("outroCTA"),
                                "openingVisual": parsed.get("openingVisual"),
                                "outroVisual": parsed.get("outroVisual"),
                            }
                        failures = _review_quiz(km, state, candidate)
                        if failures:
                            raise ValueError("Mustaqil mantiq/fakt tekshiruvi: " + "; ".join(failures))
                    except (TypeError, ValueError) as exc:
                        last_issue = str(exc)
                        feedback = "Correct the validation issue and regenerate this block: " + last_issue
                        continue
                    accepted, extras = candidate, trial_extras
                    break
                if accepted is None:
                    raise ValueError(f"{existing + 1}-savollar bloki tekshiruvdan o'tmadi: {last_issue}")
                with lock:
                    state = _read(project_id)
                    old_scenes = state["scenes"]
                    state["questions"].extend(accepted)
                    state["quizExtras"] = extras
                    state["scenes"] = _preserve_scene_edits(_compile_quiz(state, state["questions"], extras), old_scenes)
                    state["progress"] = {"completed": len(state["questions"]), "total": total, "block": math.ceil(len(state["questions"]) / chunk_size)}
                    state["qualityChecks"].append({"block": state["progress"]["block"], "status": "passed", "checks": ["four unique options", "one correct answer", "independent logic/fact review", "scene prompt completeness"]})
                    _update_project(state)
                existing = len(state["questions"])
        with lock:
            state = _read(project_id)
            state["status"], state["error"] = "completed", ""
            _update_project(state)
    except Exception as exc:
        with lock:
            state = _read(project_id)
            state["status"] = "partial" if state["scenes"] or state["questions"] else "failed"
            state["error"] = _friendly_error(exc)
            _update_project(state)
    finally:
        try:
            if km is not None:
                km.close()
        finally:
            with lock:
                _ACTIVE_PROJECTS.discard(project_id)


def list_projects() -> list[dict[str, Any]]:
    ROOT.mkdir(parents=True, exist_ok=True)
    projects = []
    for path in ROOT.glob("*/project.json"):
        project_id = path.parent.name
        with _lock(project_id):
            state = _read(project_id)
            stale_worker = state.get("workerToken") and state["workerToken"] != _PROCESS_TOKEN
            stale_legacy = not state.get("workerToken") and state["updatedAt"] < time.time() - 120
            if state["status"] in {"queued", "generating"} and project_id not in _ACTIVE_PROJECTS and (stale_worker or stale_legacy):
                state["status"] = "partial" if state["scenes"] or state["questions"] else "failed"
                state["error"] = "Ilova generatsiya paytida yopilgan. Saqlangan bloklar tiklandi; Davom ettirishni bosing."
                _update_project(state)
        projects.append({
            "id": state["id"],
            "title": state["projectMeta"]["title"],
            "track": state["settings"]["track"],
            "status": state["status"],
            "updatedAt": state["updatedAt"],
            "progress": state["progress"],
        })
    return sorted(projects, key=lambda project: project["updatedAt"], reverse=True)


def get_project(project_id: str) -> dict[str, Any]:
    with _lock(project_id):
        return _read(project_id)


def queue_project(project_id: str) -> dict[str, Any]:
    with _lock(project_id):
        if project_id in _ACTIVE_PROJECTS:
            raise ValueError("Loyiha generatsiyasi allaqachon ishlayapti")
        state = _read(project_id)
        state["status"], state["error"] = "queued", ""
        state["workerToken"] = None
        _update_project(state)
        return state


def update_scene(project_id: str, index: int, changes: dict[str, Any]) -> dict[str, Any]:
    lock = _lock(project_id)
    with lock:
        state = _read(project_id)
        scene = next((scene for scene in state["scenes"] if scene["index"] == index), None)
        if scene is None:
            raise ValueError("Sahna topilmadi")
        for field in ("voiceover", "imagePrompt", "overlayText"):
            if field in changes:
                value = _clean(changes[field], 5000 if field != "overlayText" else 1000)
                if field in ("voiceover", "imagePrompt") and not value:
                    raise ValueError(f"{field} bo'sh bo'lishi mumkin emas")
                scene[field] = value
                if field == "imagePrompt":
                    scene["background"] = value
                    scene["mediaStatus"] = "pending"
                    scene["visualAsset"] = None
        scene["ttsPrompt"] = _tts_prompt(state["settings"]["language"], {
            "emotion": scene["voiceEmotion"],
            "style": scene["voiceStyle"],
            "speakingSpeed": scene["speakingSpeed"],
            "pauses": scene["pauses"],
            "emphasis": scene["emphasis"],
        })
        _update_project(state)
        return state


def update_settings(project_id: str, changes: dict[str, Any]) -> dict[str, Any]:
    lock = _lock(project_id)
    with lock:
        state = _read(project_id)
        transition = _clean(changes.get("transition", state["settings"].get("transition", "cross_dissolve")), 100)
        if transition not in {"cross_dissolve", "fade", "cut", "wipe", "slide", "mix"}:
            raise ValueError("O'tish turi noto'g'ri")
        state["settings"]["transition"] = transition
        state["settings"]["music"] = bool(changes.get("music", state["settings"].get("music", True)))
        state["settings"]["musicVolume"] = max(0, min(60, int(changes.get("musicVolume", state["settings"].get("musicVolume", 18)))))
        for scene in state["scenes"]:
            scene["transition"] = transition
        _update_project(state)
        return state


def set_media(
    project_id: str,
    index: int,
    *,
    status: str | None = None,
    asset: str | None = None,
    error: str = "",
    job_status: str | None = None,
) -> dict[str, Any]:
    if status is not None and status not in {"pending", "generated", "uploaded", "failed"}:
        raise ValueError("Media holati noto'g'ri")
    lock = _lock(project_id)
    with lock:
        state = _read(project_id)
        scene = next((scene for scene in state["scenes"] if scene["index"] == index), None)
        if scene is None:
            raise ValueError("Sahna topilmadi")
        if status is not None:
            scene["mediaStatus"] = status
        if asset is not None:
            scene["visualAsset"] = asset
        scene["mediaError"] = _clean(error, 600)
        if job_status is not None:
            scene["mediaJobStatus"] = job_status
        completed = sum(scene["mediaStatus"] in {"generated", "uploaded"} for scene in state["scenes"])
        generating = any(scene["mediaJobStatus"] in {"queued", "generating"} for scene in state["scenes"])
        state["mediaProgress"] = {
            "completed": completed,
            "total": len(state["scenes"]),
            "status": "generating" if generating else "idle",
        }
        _update_project(state)
        return state


def mark_images_queued(project_id: str) -> dict[str, Any]:
    lock = _lock(project_id)
    with lock:
        state = _read(project_id)
        if state["status"] not in {"completed", "partial"}:
            raise ValueError("Avval promptlar generatsiyasi tugashi kerak")
        if state["mediaProgress"].get("status") == "generating":
            raise ValueError("Rasm generatsiyasi allaqachon ishlayapti")
        for scene in state["scenes"]:
            if scene["mediaStatus"] == "failed":
                scene["mediaStatus"] = "pending"
                scene["mediaError"] = ""
            if scene["mediaStatus"] == "pending":
                scene["mediaJobStatus"] = "queued"
        state["mediaProgress"] = {
            "completed": sum(scene["mediaStatus"] in {"generated", "uploaded"} for scene in state["scenes"]),
            "total": len(state["scenes"]),
            "status": "generating",
        }
        _update_project(state)
        return state


def generate_images(project_id: str, settings_store: Any) -> None:
    from core.images import ImagePool

    pool = ImagePool(settings_store.get_images())
    try:
        state = _read(project_id)
        for scene in state["scenes"]:
            current_state = _read(project_id)
            current_scene = next((item for item in current_state["scenes"] if item["index"] == scene["index"]), None)
            if not current_scene or current_scene["mediaStatus"] != "pending":
                continue
            scene_index = scene["index"]
            set_media(project_id, scene_index, job_status="generating")
            output = ROOT / project_id / "media" / f"scene-{scene_index:04d}.png"
            try:
                provider = pool.generate(current_scene["imagePrompt"], scene_index, output)
            except Exception as exc:
                set_media(project_id, scene_index, status="failed", error=f"Rasm generatsiyasi xatosi: {exc}", job_status="failed")
                continue
            if provider:
                relative = output.relative_to(PROJECTS_DIR).as_posix()
                set_media(project_id, scene_index, status="generated", asset=f"/projects/{relative}", error="", job_status="done")
            else:
                reasons = "; ".join(f"{name}: {reason}" for name, reason in pool.disabled.items())
                set_media(project_id, scene_index, status="failed", error=reasons or "Rasm API javob bermadi", job_status="failed")
    finally:
        pool.close()
        lock = _lock(project_id)
        with lock:
            state = _read(project_id)
            states = [scene["mediaStatus"] for scene in state["scenes"]]
            if any(status == "pending" for status in states):
                media_status = "idle"
            elif any(status == "failed" for status in states):
                media_status = "failed"
            else:
                media_status = "completed"
            state["mediaProgress"]["status"] = media_status
            _update_project(state)


def save_uploaded_media(project_id: str, index: int, filename: str, content: bytes) -> dict[str, Any]:
    extension = Path(filename).suffix.lower()
    if extension not in {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".mov", ".m4v"}:
        raise ValueError("Faqat PNG/JPG/WebP yoki MP4/WebM/MOV media yuklash mumkin")
    if not content or len(content) > 80 * 1024 * 1024:
        raise ValueError("Media bo'sh yoki 80 MB dan katta")
    path = _project_path(project_id)
    state = _read(project_id)
    scene = next((scene for scene in state["scenes"] if scene["index"] == index), None)
    if scene is None:
        raise ValueError("Sahna topilmadi")
    if scene["mediaJobStatus"] in {"queued", "generating"}:
        raise ValueError("Sahna uchun AI rasm generatsiyasi tugagach media yuklang")
    destination = path.parent / "media" / f"scene-{index:04d}{extension}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(destination)
    relative = destination.relative_to(PROJECTS_DIR).as_posix()
    return set_media(project_id, index, status="uploaded", asset=f"/projects/{relative}", error="", job_status="done")


def export_content(state: dict[str, Any], kind: str) -> tuple[str, str, str]:
    scenes = state["scenes"]
    if kind == "json":
        body = json.dumps(state, ensure_ascii=False, indent=2)
        return body, "application/json; charset=utf-8", "production-package.json"
    if kind == "timeline":
        body = json.dumps({
            "projectMeta": state["projectMeta"],
            "settings": state["settings"],
            "scenes": [
                {key: scene[key] for key in ("index", "startSec", "endSec", "durationSec", "voiceover", "ttsPrompt", "voiceEmotion", "voiceStyle", "speakingSpeed", "audioAsset", "voiceStatus", "visualAsset", "mediaStatus", "mediaError", "background", "imagePrompt", "overlayText", "soundEffects", "transition", "cameraMovement", "timerSec", "question")}
                for scene in scenes
            ],
        }, ensure_ascii=False, indent=2)
        return body, "application/json; charset=utf-8", "timeline-manifest.json"
    if kind == "script":
        body = state["narrationFullText"]
        return body, "text/plain; charset=utf-8", "narration-script.txt"
    if kind == "image-prompts":
        block_size = state["projectMeta"].get("promptExportBlockSize", 10)
        blocks = []
        for offset in range(0, len(scenes), block_size):
            batch = scenes[offset:offset + block_size]
            blocks.append(
                f"BLOCK {batch[0]['index']:03d}–{batch[-1]['index']:03d}\n"
                + "\n\n".join(f"{scene['index']:03d} | {scene['startSec']}–{scene['endSec']} sec\n{scene['imagePrompt']}" for scene in batch)
            )
        body = "\n\n".join(blocks)
        return body, "text/plain; charset=utf-8", "image-prompts.txt"
    if kind == "voiceover":
        body = "\n\n".join(
            f"SCENE {scene['index']:03d} | {scene['startSec']}–{scene['endSec']} sec | {scene['voiceEmotion']} | {scene['speakingSpeed']}\n"
            f"TTS: {scene['ttsPrompt']}\n{scene['voiceover']}"
            for scene in scenes
        )
        return body, "text/plain; charset=utf-8", "voiceover-script.txt"
    if kind == "txt":
        body = "\n".join([
            f"DETECTIVE QUIZ STUDIO — {state['projectMeta']['title']}",
            f"Status: {state['status']} | Scenes: {len(scenes)} | Duration: {state['projectMeta']['durationSec']} sec",
            "",
            "NARRATION",
            state["narrationFullText"],
            "",
            "IMAGE PROMPTS",
            "\n\n".join(f"{scene['index']:03d}. {scene['imagePrompt']}" for scene in scenes),
            "",
            "TIMELINE",
            "\n".join(f"{scene['index']:03d} | {scene['startSec']}–{scene['endSec']}s | {scene['kind']} | {scene['overlayText']}" for scene in scenes),
        ])
        return body, "text/plain; charset=utf-8", "production-package.txt"
    raise ValueError("Eksport formati noto'g'ri")
