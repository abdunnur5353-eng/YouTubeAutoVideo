"""Detektiv viktorina: keys yozish (LLM), yechilishini tekshirish va video segmentlariga bo'lish.

Har bir keys: voqea joyi -> 4 gumondor (har biri o'z so'zi bilan) -> 3 dalil -> "o'ylash" taymeri ->
aybdor oshkor bo'ladi -> mantiqiy isbot. Hammasi script.generate_script bilan bir xil shartnoma bo'yicha
(outline, segments) qaytaradi, shuning uchun TTS va montaj o'zgarishsiz ishlaydi.
"""
import re

from core import noir
from core.keys import Cancelled
from core.script import LANG_NAMES, parse_json, split_long

SYSTEM = (
    "You are an award-winning mystery writer who designs fair, logically airtight whodunit puzzles for quiz videos. "
    "Reply with valid JSON only, no markdown."
)
NOIR_STYLE = "film noir, dramatic low-key lighting, moody, cinematic, 16:9 landscape, no text, no letters, no numbers"

DIFFICULTY = {
    "easy": "EASY: one clue directly proves the culprit's statement false. No red herrings.",
    "medium": "MEDIUM: one innocent suspect looks suspicious (red herring) but is cleared by a clue; the culprit is exposed by one clue.",
    "hard": "HARD: two innocent suspects look suspicious; exposing the culprit needs COMBINING two clues (for example a time and a place).",
}

# qat'iy iboralar (3 til); {s} - o'ylash soniyalari
I18N = {
    "English": dict(
        rules="In every case there are four suspects and three clues. Find the culprit before the timer runs out!",
        case_no="Case number {n}. {title}.",
        suspects_intro="Meet the four suspects.",
        suspect="Suspect {letter}: {name}, the {role}. {statement}",
        clue="Clue number {k}. {text}",
        think="Who did it? Pause the video and think. You have {s} seconds.",
        reveal="The culprit is... {name}!",
    ),
    "Spanish": dict(
        rules="En cada caso hay cuatro sospechosos y tres pistas. ¡Encuentra al culpable antes de que se acabe el tiempo!",
        case_no="Caso número {n}. {title}.",
        suspects_intro="Estos son los cuatro sospechosos.",
        suspect="Sospechoso {letter}: {name}, {role}. {statement}",
        clue="Pista número {k}. {text}",
        think="¿Quién fue? Pausa el video y piensa. Tienes {s} segundos.",
        reveal="El culpable es... ¡{name}!",
    ),
    "Uzbek": dict(
        rules="Har bir keysda to'rtta gumondor va uchta dalil bor. Vaqt tugamasdan aybdorni toping!",
        case_no="{n}-keys. {title}.",
        suspects_intro="To'rtta gumondor bilan tanishing.",
        suspect="{letter} gumondor: {name}, {role}. {statement}",
        clue="{k}-dalil. {text}",
        think="Kim qildi? Videoni to'xtating va o'ylang. {s} soniyangiz bor.",
        reveal="Aybdor... {name}!",
    ),
}


def _clamp(v, lo, hi, default):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


def _clean(text):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    return t.replace("’", "'").replace("‘", "'").replace("ʻ", "'").replace("ʼ", "'").replace("“", '"').replace("”", '"')


# ---------------------------------------------------------------- LLM
def _ask(km, user, log, check, tries=4, **kw):
    last = None
    for i in range(tries):
        raw = km.complete(SYSTEM, user, **kw)
        try:
            return check(parse_json(raw))
        except Exception as e:  # noqa: BLE001
            last = e
            log(f"Javobni o'qib bo'lmadi ({e}); qayta so'rayman ({i + 1}/{tries})")
    raise RuntimeError(f"LLM to'g'ri javob bermadi: {last}")


def _norm_outline(d):
    if not isinstance(d, dict) or not d.get("title"):
        raise ValueError("sarlavha yo'q")
    tags = d.get("tags") if isinstance(d.get("tags"), list) else []
    return {
        "title": _clean(d["title"]),
        "description": _clean(d.get("description", "")),
        "tags": [_clean(t) for t in tags][:12],
        "hook": _clean(d.get("hook", "")),
        "outro": _clean(d.get("outro", "")),
    }


def generate_outline(km, language, cases, theme, log):
    user = f"""Create the packaging for a YouTube detective quiz video with {cases} short mystery cases.
Theme: {theme}.
Language of all texts: {language}.
Return JSON:
{{"title": "catchy YouTube title in {language} (max 70 chars)",
 "description": "YouTube description in {language} (2-3 sentences)",
 "tags": ["8-12 tags"],
 "hook": "2 short sentences in {language} that open the video with intrigue and challenge the viewer to solve the cases; NO made-up statistics",
 "outro": "2 short sentences in {language}: ask viewers to write how many cases they solved in the comments, then like and subscribe"}}"""
    return _ask(km, user, log, _norm_outline, temperature=0.9, max_tokens=2048)


def _norm_case(d):
    if not isinstance(d, dict):
        raise ValueError("keys obyekt emas")
    sus = []
    for s in (d.get("suspects") or [])[:4]:
        if not isinstance(s, dict):
            continue
        tr = [t for t in (s.get("traits") or []) if t in noir.TRAITS][:3]
        sus.append({"name": _clean(s.get("name", "?")), "role": _clean(s.get("role", "")),
                    "statement": _clean(s.get("statement", "")), "traits": tr})
    if len(sus) != 4 or any(not x["statement"] for x in sus):
        raise ValueError("aniq 4 ta gumondor va ularning so'zlari kerak")
    clues = []
    for c in (d.get("clues") or [])[:3]:
        if isinstance(c, str):
            c = {"text": c}
        if isinstance(c, dict) and c.get("text"):
            clues.append({"text": _clean(c["text"]), "prompt": _clean(c.get("prompt", ""))})
    if len(clues) < 2:
        raise ValueError("kamida 2 ta dalil kerak")
    cul = d.get("culprit")
    if isinstance(cul, str):
        m = cul.strip()
        if m[:1].upper() in "ABCD" and len(m) <= 2:
            cul = "ABCD".index(m[:1].upper())
        else:
            cul = next((i for i, s in enumerate(sus) if s["name"].lower() == m.lower()), None)
    try:
        cul = int(cul)
    except (TypeError, ValueError):
        raise ValueError("aybdor aniq emas")
    if not 0 <= cul <= 3:
        raise ValueError("aybdor indeksi 0-3 bo'lishi kerak")
    sol = _clean(d.get("solution", ""))
    if not sol or not d.get("title"):
        raise ValueError("sarlavha yoki isbot yo'q")
    return {
        "title": _clean(d["title"]), "setting": _clean(d.get("setting", "")), "crime": _clean(d.get("crime", "")),
        "scene_prompt": _clean(d.get("scene_prompt", "")), "suspects": sus, "clues": clues, "culprit": cul,
        "solution": sol, "key_clue": _clean(d.get("key_clue", "")) or sol.split(". ")[0],
    }


def generate_case(km, language, theme, difficulty, prev_titles, log):
    used = "; ".join(prev_titles) if prev_titles else "none"
    user = f"""Create ONE self-contained detective puzzle (whodunit) for a quiz video.
All player-facing text must be in {language}. Theme: {theme}. Cases already used (do NOT repeat them, use a different setting): {used}.
Difficulty: {DIFFICULTY.get(difficulty, DIFFICULTY['medium'])}

LOGIC RULES (viewers must be able to solve it by reasoning alone):
1. Exactly 4 suspects (A, B, C, D) and exactly 1 culprit.
2. Each suspect gives a short first-person statement (max 28 words) about where they were or what they saw.
3. Exactly 3 clues: objective facts the detective found (max 22 words each).
4. The culprit's statement contains a lie or an impossibility that the clue(s) clearly expose.
5. Every innocent suspect's statement must be fully consistent with ALL clues.
6. No supernatural elements, no outside knowledge, no twins or disguises. "solution" must name the decisive clue and the statement it contradicts.
7. Family friendly and non-graphic: theft, forgery, sabotage, a disappearance; never describe violence or injuries.
8. Use only the plain ASCII apostrophe ' (never typographic quotes).
9. Keep every text short and easy to say aloud.

Return JSON:
{{"title": "case title, max 7 words",
 "setting": "one sentence: place and time",
 "crime": "one or two sentences: what happened",
 "scene_prompt": "English image prompt of the crime scene (max 40 words)",
 "suspects": [{{"name": "...", "role": "2-3 words", "statement": "...", "traits": ["2-3 items from {noir.TRAITS}"]}}],
 "clues": [{{"text": "...", "prompt": "English image prompt of this evidence (max 30 words)"}}],
 "culprit": 0,
 "solution": "2-3 sentences explaining the logic",
 "key_clue": "one sentence: the decisive deduction"}}
"culprit" is the 0-based index of the guilty suspect (0=A ... 3=D). Place the culprit at a random position."""
    return _ask(km, user, log, _norm_case, temperature=0.9, max_tokens=4096)


def solves(km, case, language, log):
    """Ikkinchi, mustaqil so'rov: keysni javobsiz yechishga urinadi. Aybdor mos kelsa True."""
    lines = "\n".join(f"{'ABCD'[i]}. {s['name']} ({s['role']}): \"{s['statement']}\"" for i, s in enumerate(case["suspects"]))
    clues = "\n".join(f"{k + 1}. {c['text']}" for k, c in enumerate(case["clues"]))
    user = f"""Solve this detective puzzle using logic only.
Setting: {case['setting']}
Crime: {case['crime']}
Suspects:
{lines}
Clues:
{clues}
Exactly one suspect is guilty: their statement is contradicted by the clues. Reply JSON: {{"culprit": "A|B|C|D", "reason": "one sentence"}}"""

    def check(d):
        v = str(d.get("culprit", "")).strip()[:1].upper()
        if v not in "ABCD" or not v:
            raise ValueError("harf yo'q")
        return "ABCD".index(v)

    try:
        return _ask(km, user, log, check, tries=2, temperature=0.2, max_tokens=800) == case["culprit"]
    except RuntimeError:
        return True  # tekshirib bo'lmadi: keysni rad etmaymiz


# ---------------------------------------------------------------- segmentlar
def _split(text, limit=34):
    return split_long(text, limit)


def build_segments(outline, cases, opts, mode, style_hint, language):
    T = I18N.get(language, I18N["English"])
    think = _clamp(opts.get("think_seconds"), 3, 30, 8)
    style = ", ".join(x for x in (NOIR_STYLE, style_hint) if x)
    segs = []

    def add(text, card, ai=False, prompt="", kind=""):
        for i, part in enumerate(_split(text) if text else [""]):
            segs.append({"text": part, "card": card, "prompt": prompt if (ai and i == 0) else "", "ai": bool(ai and i == 0),
                         "kind": kind, "scene": {}})

    all_sus = [c["suspects"] for c in cases]
    first_sus = all_sus[0] if all_sus else []
    intro_card = {"type": "intro", "lang": language, "title": outline["title"], "suspects": first_sus}
    if outline.get("hook"):
        add(outline["hook"], intro_card, kind="hook")
    add(T["rules"], intro_card, kind="rules")

    for n, c in enumerate(cases, 1):
        sus = c["suspects"]
        card_sus = [{"name": s["name"], "role": s["role"], "traits": s["traits"]} for s in sus]
        add(T["case_no"].format(n=n, title=c["title"]),
            {"type": "title", "lang": language, "n": n, "title": c["title"], "subtitle": c["setting"]}, kind="title")
        scene_text = " ".join(x for x in (c["setting"], c["crime"]) if x)
        add(scene_text, {"type": "scene", "lang": language, "text": c["crime"] or c["setting"]}, ai=True,
            prompt=f"{c['scene_prompt'] or c['crime']}. {style}", kind="scene")
        roster = " ".join(f"{'ABCD'[i]}, {s['name']}, {s['role']}." for i, s in enumerate(sus))
        add(f"{T['suspects_intro']} {roster}", {"type": "suspects", "lang": language, "suspects": card_sus}, kind="suspects")
        for i, s in enumerate(sus):
            add(T["suspect"].format(letter="ABCD"[i], name=s["name"], role=s["role"], statement=s["statement"]),
                {"type": "suspect", "lang": language, "idx": i, "suspect": card_sus[i], "quote": s["statement"]},
                kind="suspect")
        for k, cl in enumerate(c["clues"], 1):
            add(T["clue"].format(k=k, text=cl["text"]), {"type": "clue", "lang": language, "k": k, "text": cl["text"]},
                ai=True, prompt=f"{cl['prompt'] or cl['text']}. {style}", kind="clue")
        timer = {"type": "timer", "lang": language, "n": think, "total": think, "suspects": card_sus}
        add(T["think"].format(s=think), timer, kind="think")
        for sec in range(think, 0, -1):
            segs.append({"text": "", "silent": True, "tick": sec, "kind": "tick", "ai": False, "prompt": "", "scene": {},
                         "card": dict(timer, n=sec)})
        add(T["reveal"].format(name=sus[c["culprit"]]["name"]),
            {"type": "reveal", "lang": language, "culprit": c["culprit"], "suspects": card_sus}, kind="reveal")
        add(c["solution"], {"type": "reasoning", "lang": language, "text": c["key_clue"]}, kind="explain")

    if outline.get("outro"):
        add(outline["outro"], {"type": "score", "lang": language, "cases": len(cases)}, kind="outro")
    return segs


# ---------------------------------------------------------------- asosiy kirish
def generate_script(km, topic, language, minutes, mode, style_hint, log, progress, cancel, state, save, opts=None):
    """script.generate_script bilan bir xil shartnoma: (outline, segments)."""
    opts = opts or {}
    n_cases = _clamp(opts.get("cases"), 1, 8, 3)
    difficulty = opts.get("difficulty") if opts.get("difficulty") in DIFFICULTY else "medium"
    lang_llm = LANG_NAMES.get(language, language)
    topic = (topic or "").strip()
    generic = (not topic) or topic.lower().startswith("detective quiz")
    theme = "varied classic mysteries, each case in a different setting (manor, train, museum, ship, school, hotel...)" \
        if generic else topic

    outline = state.get("outline")
    if not outline:
        outline = state["outline"] = generate_outline(km, lang_llm, n_cases, theme, log)
        save()
    log(f"Sarlavha: {outline.get('title')}")
    dq = state.setdefault("detective", {"cases": []})
    cases = dq["cases"]
    if cases:
        log(f"Saqlangan {len(cases)} ta keys qayta ishlatiladi")
    for i in range(len(cases), n_cases):
        if cancel.is_set():
            raise Cancelled()
        log(f"Keys {i + 1}/{n_cases} yozilmoqda...")
        case, ok = None, False
        for attempt in range(3):
            case = generate_case(km, lang_llm, theme, difficulty, [c["title"] for c in cases], log)
            if solves(km, case, lang_llm, log):
                ok = True
                break
            log(f"↻ Keys {i + 1}: mustaqil tekshiruv boshqa aybdorni topdi, qayta yoziladi ({attempt + 1}/3)")
        log(("✔ Keys tekshirildi" if ok else "⚠ Keys tekshiruvdan o'tmadi, shunday qoldirildi") + f": {case['title']}")
        cases.append(case)
        save()
        progress((i + 1) / n_cases)
    segments = build_segments(outline, cases, opts, mode, style_hint, language)
    return outline, segments
