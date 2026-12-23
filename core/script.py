"""Ssenariy yozish va 3-5 sekundlik segmentlarga bo'lish (LLM orqali)."""
import json
import re

from config import STICKMAN_STYLE
from core.stickman import BG_NAMES, EMOTIONS, POSE_NAMES, PROP_NAMES, normalize_scene

LANG_NAMES = {"Uzbek": "Uzbek (O'zbek tili, Latin alphabet, never Cyrillic)"}
WORDS_MIN, WORDS_MAX = 7, 15  # ~3-5 sekund (taxminan 2.6-3 so'z/s)


def _clean(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)


def _salvage(text: str):
    """Javob o'rtasida uzilib qolsa, to'liq yozilgan segmentlarni qutqaradi."""
    m = re.search(r'"segments"\s*:\s*\[', text)
    if not m:
        return None
    dec, pos, items = json.JSONDecoder(), m.end(), []
    while True:
        start = text.find("{", pos)
        if start == -1:
            break
        try:
            obj, pos = dec.raw_decode(text, start)
        except ValueError:
            break
        items.append(obj)
    return {"segments": items} if items else None


def parse_json(text: str):
    text = _clean(text)
    a, b = text.find("{"), text.rfind("}")
    if a != -1 and b > a:
        body = text[a : b + 1]
        for candidate in (body, re.sub(r",\s*([}\]])", r"\1", body)):
            try:
                return json.loads(candidate, strict=False)
            except ValueError:
                pass
    saved = _salvage(text)
    if saved:
        return saved
    raise ValueError("JSON topilmadi yoki buzilgan")


def ask_json(km, system, user, log, need, tries=4, **kw):
    """need - javobda bo'lishi shart bo'lgan ro'yxat kaliti."""
    last = None
    for i in range(tries):
        raw = km.complete(system, user, **kw)
        try:
            data = parse_json(raw)
            items = [x for x in data.get(need) or [] if isinstance(x, dict)]
            if not items:
                raise ValueError(f"'{need}' bo'sh")
            data[need] = items
            return data
        except Exception as e:  # noqa: BLE001
            last = e
            log(f"Javobni o'qib bo'lmadi ({e}); qayta so'rayman ({i + 1}/{tries})")
    raise RuntimeError(f"LLM to'g'ri JSON qaytarmadi: {last}")


SYSTEM = "You are an expert YouTube scriptwriter and storyboard artist. Reply with valid JSON only, no markdown."


def generate_outline(km, topic, language, minutes, mode, log):
    chapters = max(1, min(30, minutes))
    user = f"""Create an outline for a {minutes}-minute YouTube video about: "{topic}".
Narration language: {language}.
Number of chapters: exactly {chapters}. The first chapter is a strong hook, the last one a conclusion with a short call to action.
Return JSON:
{{"title": "catchy YouTube title in {language}",
 "description": "YouTube description in {language} (2-3 sentences)",
 "tags": ["8-12 tags"],
 "character_bible": "ONE short English sentence describing the recurring main character(s) and the visual world so that all images stay consistent",
 "chapters": [{{"title": "...", "summary": "2 sentences in {language}"}}]}}"""
    return ask_json(km, SYSTEM, user, log, "chapters", temperature=0.9, max_tokens=4096)


def generate_chapter(km, outline, idx, language, mode, seg_target, prev_tail, log):
    chs = outline["chapters"]
    ch = chs[idx]
    scene_rule = (
        f'"scene": {{"bg": one of {BG_NAMES}, "characters": [1-2 items {{"pose": one of {POSE_NAMES}, '
        f'"emotion": one of {EMOTIONS}}}], "props": [0-3 items from {PROP_NAMES}]}}'
    )
    if mode == "stickman":
        img_rule = '"prompt": short English phrase (max 20 words) saying what the stickman does,\n  ' + scene_rule
    else:
        img_rule = (
            '"prompt": English image prompt (max 45 words: concrete subject, setting, lighting, mood) '
            "that matches the sentence exactly; no text, letters or numbers in the image,\n  " + scene_rule
        )
    user = f"""Video topic: "{outline.get('title')}".
Character bible: {outline.get('character_bible', '')}
Chapter {idx + 1} of {len(chs)}: "{ch.get('title')}" - {ch.get('summary')}
{('Previous narration ended with: ' + prev_tail) if prev_tail else 'This is the very beginning of the video.'}

Write the narration for THIS chapter only as about {seg_target} consecutive short segments.
Rules:
- Narration language: {language}. Natural, engaging spoken style, one idea per segment, flowing continuously from segment to segment.
- Each segment is ONE sentence (or clause) of {WORDS_MIN}-{WORDS_MAX} words, so that it is spoken in 3-5 seconds.
- No stage directions, no emojis, no hashtags, no numbering.
- Each segment gets its own image description that clearly illustrates exactly what that sentence says.
Return JSON: {{"segments": [{{"text": "...", {img_rule}}}]}}"""
    return ask_json(km, SYSTEM, user, log, "segments", temperature=0.85, max_tokens=6000)["segments"]


def split_long(text, limit=WORDS_MAX + 3):
    """Juda uzun gapni ma'no bo'yicha (tinish belgisida) ikkiga bo'ladi."""
    words = text.split()
    if len(words) <= limit:
        return [text.strip()]
    mid = len(words) // 2
    best, best_d = None, 10**9
    for i, w in enumerate(words[:-1]):
        if re.search(r"[,;:.!?…—–-]$", w) and 3 <= i + 1 <= len(words) - 3:
            d = abs(i + 1 - mid)
            if d < best_d:
                best, best_d = i + 1, d
    cut = best if best else mid
    left, right = " ".join(words[:cut]), " ".join(words[cut:])
    return split_long(left, limit) + split_long(right, limit)


def build_segments(raw_segments, mode, style_hint, bible):
    out = []
    for s in raw_segments:
        text = re.sub(r"\s+", " ", str(s.get("text", "")).strip())
        if not text:
            continue
        prompt = str(s.get("prompt", "")).strip()
        scene = s.get("scene")
        for part in split_long(text):
            seg = {"text": part}
            if mode == "stickman":
                p = prompt or "a stickman standing and talking"
                if not p.lower().startswith(STICKMAN_STYLE[:30].lower()):
                    p = f"{STICKMAN_STYLE}, {p}"
                seg["prompt"] = p
                seg["scene"] = normalize_scene(scene)
            else:
                p = prompt or part
                extra = ", ".join(x for x in (bible, style_hint) if x)
                seg["prompt"] = f"{p}. {extra}. No text, no letters, no numbers." if extra else p
                seg["scene"] = normalize_scene(scene)  # Flow rasm bermasa zaxira uchun
            out.append(seg)
    return out


def generate_script(km, topic, language, minutes, mode, style_hint, log, progress, cancel, state, save):
    """state - saqlangan oraliq natija; ish uzilsa tayyor boblar qayta so'ralmaydi."""
    language = LANG_NAMES.get(language, language)
    outline = state.get("outline")
    if not outline:
        outline = state["outline"] = generate_outline(km, topic, language, minutes, mode, log)
        save()
    log(f"Sarlavha: {outline.get('title')}")
    chs = outline["chapters"]
    done = state.setdefault("chapters", [])
    if done:
        log(f"Saqlangan {len(done)} ta bob qayta ishlatiladi")
    seg_target = max(6, round(minutes * 60 / 4.0 / len(chs)))
    prev_tail = done[-1][-1]["text"] if done and done[-1] else ""
    for i in range(len(done), len(chs)):
        if cancel.is_set():
            from core.keys import Cancelled

            raise Cancelled()
        log(f"Ssenariy: {i + 1}/{len(chs)}-bob yozilmoqda: {chs[i].get('title')}")
        raw = generate_chapter(km, outline, i, language, mode, seg_target, prev_tail, log)
        segs = build_segments(raw, mode, style_hint, outline.get("character_bible", ""))
        if not segs:
            raise RuntimeError(f"{i + 1}-bob bo'sh chiqdi, 'Davom ettirish' tugmasini bosing")
        prev_tail = segs[-1]["text"]
        done.append(segs)
        save()
        progress((i + 1) / len(chs))
    return outline, [dict(s) for ch in done for s in ch]
