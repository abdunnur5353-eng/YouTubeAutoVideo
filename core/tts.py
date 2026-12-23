"""Edge-TTS orqali ovozlashtirish, aniq davomiylik va so'zma-so'z vaqtlar."""
import asyncio
import base64
import re
import subprocess
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core.video import find_ffmpeg

TICK = 10_000_000.0  # edge-tts offset/duration: 100 ns birliklarda
PAD = 0.12           # har bir gap oxiriga qo'shiladigan jimlik (s)


def _even_words(text, total):
    words = text.split()
    if not words:
        return []
    weights = [max(1, len(w)) for w in words]
    s = float(sum(weights))
    out, t = [], 0.0
    for w, wt in zip(words, weights):
        d = total * wt / s
        out.append((w, t, d))
        t += d
    return out


async def _synth_one(text, voice, rate, mp3_path: Path, sem):
    import edge_tts

    last = None
    async with sem:
        for attempt in range(5):
            try:
                events = []
                try:
                    comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
                except TypeError:  # eski versiya
                    comm = edge_tts.Communicate(text, voice, rate=rate)
                with open(mp3_path, "wb") as f:
                    async for ch in comm.stream():
                        if ch["type"] == "audio":
                            f.write(ch["data"])
                        elif ch["type"] in ("WordBoundary", "SentenceBoundary"):
                            events.append(
                                (ch["type"], ch.get("text", ""), ch["offset"] / TICK, ch["duration"] / TICK)
                            )
                if mp3_path.stat().st_size < 500:
                    raise RuntimeError("bo'sh audio")
                return events
            except Exception as e:  # noqa: BLE001
                last = e
                await asyncio.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Edge-TTS xatosi: {last}")


async def _synth_all(texts, voice, rate, mp3_paths, progress, cancel):
    sem = asyncio.Semaphore(4)
    done = 0
    results = [None] * len(texts)

    async def run(i):
        nonlocal done
        if cancel.is_set():
            return
        results[i] = await _synth_one(texts[i], voice, rate, mp3_paths[i], sem)
        done += 1
        progress(done / len(texts))

    await asyncio.gather(*[run(i) for i in range(len(texts))])
    return results


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def _to_wav(ff, mp3: Path, wav: Path, tempo: float | None = None):
    af = f"apad=pad_dur={PAD}"
    if tempo and abs(tempo - 1.0) > 0.001:
        af = f"atempo={tempo:.3f}," + af
    cmd = [
        ff, "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp3),
        "-ar", "44100", "-ac", "1", "-af", af, "-c:a", "pcm_s16le", str(wav),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"Audio konvertatsiya xatosi: {r.stderr[-300:]}")


# ----------------------------------------------------------------------------
# Gemini TTS (Google AI): gaplar guruhlab bitta so'rovda yuboriladi, audio jimlik joylaridan bo'linadi.
# Sabab: bepul tarifda kunlik so'rovlar soni juda kam, har gap uchun alohida so'rov yetmaydi.
GEMINI_MODELS = ["gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts"]  # har modelning o'z kvotasi bor
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_GROUP = 10          # bitta so'rovdagi gaplar soni
PAUSE_TAG = " <long pause> <long pause> "


class _GeminiTTS:
    def __init__(self, keys, voice, log, cancel):
        import httpx

        self.httpx = httpx
        self.combos = [(m, k) for m in GEMINI_MODELS for k in keys]
        self.dead = {}
        self.voice, self.log, self.cancel = voice, log, cancel
        self.client = httpx.Client(timeout=httpx.Timeout(180.0, connect=20.0))

    def close(self):
        self.client.close()

    def _sleep(self, sec):
        from core.keys import Cancelled

        end = time.time() + sec
        while time.time() < end:
            if self.cancel.is_set():
                raise Cancelled()
            time.sleep(min(0.5, max(0.0, end - time.time())))

    @staticmethod
    def _extract(data):
        """javobdan audio baytlarini oladi; WAV bo'lsa o'zini, xom PCM bo'lsa WAV'ga o'raydi."""
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError):
            return None
        for p in parts:
            blob = p.get("inlineData") or p.get("inline_data")
            if blob and blob.get("data"):
                raw = base64.b64decode(blob["data"])
                if raw[:4] == b"RIFF":
                    return raw
                import io

                buf = io.BytesIO()
                with wave.open(buf, "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(24000)
                    w.writeframes(raw)
                return buf.getvalue()
        return None

    def speak(self, text) -> bytes:
        body = {
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"voice": self.voice}},
            },
        }
        for attempt in range(14):
            combo = next((c for c in self.combos if c not in self.dead), None)
            if combo is None:
                reasons = "; ".join(sorted({v for v in self.dead.values()}))
                raise RuntimeError(
                    "Gemini ovozi ishlamadi (" + reasons + "). Kunlik limit tugagan bo'lsa, u Tinch okean vaqti bilan "
                    "yarim tunda yangilanadi (Toshkentda taxminan 13:00). Tayyor qismlar saqlandi: keyin 'Davom ettirish' "
                    "ni bosing yoki boshqa (Edge) ovozni tanlang."
                )
            model, key = combo
            try:
                r = self.client.post(GEMINI_URL.format(model=model), headers={"x-goog-api-key": key}, json=body)
            except self.httpx.HTTPError as e:
                self.log(f"⚠ Gemini ovozi: ulanish xatosi ({type(e).__name__}), qayta urinaman")
                self._sleep(3 * (attempt + 1))
                continue
            if r.status_code == 200:
                try:
                    audio = self._extract(r.json())
                except ValueError:
                    audio = None
                if audio:
                    return audio
                self.log("⚠ Gemini ovozi bo'sh javob berdi, qayta urinaman")
                self._sleep(3)
                continue
            low = " ".join(r.text[:800].split()).lower()
            if r.status_code == 429:
                if "perday" in low.replace(" ", "") or "per day" in low or "daily" in low:
                    self.dead[combo] = "kunlik limit tugagan"
                    self.log(f"⛔ Gemini ({model}) kunlik limiti tugadi, keyingisiga o'taman")
                    continue
                m = re.search(r'retrydelay"?\s*:\s*"?(\d+(?:\.\d+)?)s', low) or re.search(r"retry in (\d+(?:\.\d+)?)s", low)
                wait = min(90.0, float(m.group(1)) + 2) if m else 30.0
                self.log(f"⏳ Gemini ovozi: daqiqalik limit, {wait:.0f} soniya kutaman")
                self._sleep(wait)
                continue
            if r.status_code in (400, 401, 403, 404):
                self.dead[combo] = f"HTTP {r.status_code}: {low[:140]}"
                self.log(f"⚠ Gemini ({model}) rad etdi: {low[:140]}")
                continue
            if r.status_code >= 500:
                self.log(f"⚠ Gemini serveri xato berdi (HTTP {r.status_code}), qayta urinaman")
                self._sleep(4 * (attempt + 1))
                continue
            raise RuntimeError(f"Gemini ovozi xatosi: HTTP {r.status_code} {low[:200]}")
        raise RuntimeError("Gemini ovozi bir necha urinishdan keyin ham ishlamadi")


def _silences(ff, wav: Path):
    r = subprocess.run(
        [ff, "-hide_banner", "-nostats", "-i", str(wav), "-af", "silencedetect=noise=-38dB:d=0.25", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out, start = [], None
    for line in r.stderr.splitlines():
        m = re.search(r"silence_start:\s*(-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
            continue
        m = re.search(r"silence_end:\s*([\d.]+)", line)
        if m and start is not None:
            out.append((start, float(m.group(1))))
            start = None
    return out, start  # start: oxirigacha davom etgan jimlik boshlanishi (yoki None)


def split_group_audio(ff, wav: Path, n: int):
    """n ta gapdan iborat audioni gaplar orasidagi eng uzun n-1 ta jimlik bo'yicha bo'ladi.
    Aniq bo'linmasa None qaytaradi. Qaytaradi: [(start, end), ...] soniyalarda."""
    total = wav_duration(wav)
    sil, open_start = _silences(ff, wav)
    if open_start is not None:
        sil.append((open_start, total))
    lead_end = 0.0
    trail_start = total
    internal = []
    for s, e in sil:
        if s < 0.15:
            lead_end = e
        elif e > total - 0.15:
            trail_start = s
        else:
            internal.append((s, e))
    if n == 1:
        return [(max(0.0, lead_end - 0.05), min(total, trail_start + 0.06))]
    if len(internal) < n - 1:
        return None
    ranked = sorted(internal, key=lambda x: x[1] - x[0], reverse=True)
    chosen, rest = sorted(ranked[: n - 1]), ranked[n - 1:]
    bmin = min(e - s for s, e in chosen)
    rmax = max((e - s for s, e in rest), default=0.0)
    if bmin < 0.5 or bmin < 1.35 * rmax:
        return None
    starts = [lead_end] + [e for _, e in chosen]
    ends = [s for s, _ in chosen] + [trail_start]
    spans = [(max(0.0, a - 0.05), min(total, b + 0.06)) for a, b in zip(starts, ends)]
    if any(b - a < 0.4 for a, b in spans):
        return None
    return spans


def _cut(src: Path, a: float, b: float, out: Path):
    with wave.open(str(src), "rb") as w:
        params, rate = w.getparams(), w.getframerate()
        w.setpos(min(w.getnframes(), int(a * rate)))
        frames = w.readframes(max(1, int((b - a) * rate)))
    with wave.open(str(out), "wb") as o:
        o.setparams(params)
        o.writeframes(frames)


def _tempo(rate: str) -> float:
    try:
        return 1.0 + int(str(rate).replace("%", "")) / 100.0
    except ValueError:
        return 1.0


def _synth_gemini(segments, voice_name, rate, wavs, ff, progress, cancel, log):
    """Gemini ovozi: tayyor wav'larni o'tkazib yuboradi (Davom ettirish ishlaydi)."""
    from core.keys import Cancelled
    from core.settings import store

    keys = [k["key"] for k in store.get_keys() if k["provider"] == "gemini"]
    if not keys:
        raise RuntimeError("Gemini ovozi uchun Gemini API kalit kerak (o'ng paneldan qo'shing).")
    tts = _GeminiTTS(keys, voice_name, log, cancel)
    tempo = _tempo(rate)
    work = wavs[0].parent
    done = sum(1 for w in wavs if w.exists())
    total = len(wavs)

    def save(idx, span_wav):
        nonlocal done
        _to_wav(ff, span_wav, wavs[idx], tempo)
        done += 1
        progress(done / total)

    def do(idxs):
        if cancel.is_set():
            raise Cancelled()
        texts = [segments[i]["text"] for i in idxs]
        audio = tts.speak(PAUSE_TAG.join(texts))
        grp = work / "_group.wav"
        grp.write_bytes(audio)
        std = work / "_group_std.wav"
        _to_wav(ff, grp, std)  # standart PCM wav (44.1 kHz), kesish uchun
        spans = split_group_audio(ff, std, len(idxs))
        if spans is None:
            if len(idxs) == 1:
                spans = [(0.0, wav_duration(std))]
            else:
                log(f"↔ {len(idxs)} ta gapni jimlik bo'yicha ajratib bo'lmadi, guruh kichraytiriladi")
                mid = len(idxs) // 2
                do(idxs[:mid])
                do(idxs[mid:])
                return
        for i, (a, b) in zip(idxs, spans):
            piece = work / f"_piece_{i + 1:04d}.wav"
            _cut(std, a, b, piece)
            save(i, piece)
            piece.unlink(missing_ok=True)

    try:
        todo = [i for i in range(total) if not wavs[i].exists()]
        if len(todo) < total:
            log(f"Saqlangan {total - len(todo)} ta ovoz qayta ishlatiladi")
        # ketma-ket bo'lmagan bo'laklar alohida guruhlanadi
        groups, cur = [], []
        for i in todo:
            if cur and (i != cur[-1] + 1 or len(cur) >= GEMINI_GROUP):
                groups.append(cur)
                cur = []
            cur.append(i)
        if cur:
            groups.append(cur)
        log(f"Gemini ovozi ({voice_name}): {len(todo)} ta gap, {len(groups)} ta so'rov")
        for g in groups:
            do(g)
    finally:
        tts.close()
        for f in ("_group.wav", "_group_std.wav"):
            (work / f).unlink(missing_ok=True)


def _synthesize_core(segments, voice, rate, audio_dir: Path, progress, cancel, log):
    """Har bir segment uchun wav yaratadi. segments[i] ga 'audio', 'duration', 'words' yozadi."""
    from core.keys import Cancelled

    audio_dir.mkdir(parents=True, exist_ok=True)
    texts = [s["text"] for s in segments]
    mp3s = [audio_dir / f"{i + 1:04d}.mp3" for i in range(len(texts))]
    wavs = [audio_dir / f"{i + 1:04d}.wav" for i in range(len(texts))]

    ff = find_ffmpeg()
    if str(voice).startswith("gemini:"):
        _synth_gemini(segments, str(voice).split(":", 1)[1], rate, wavs, ff, lambda f: progress(f * 0.95), cancel, log)
        if cancel.is_set():
            raise Cancelled()
        events = [None] * len(texts)
    else:
        events = asyncio.run(_synth_all(texts, voice, rate, mp3s, lambda f: progress(f * 0.8), cancel))
        if cancel.is_set():
            raise Cancelled()
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(lambda a: _to_wav(ff, a[0], a[1]), zip(mp3s, wavs)))
    progress(0.95)

    for i, seg in enumerate(segments):
        dur = wav_duration(wavs[i])
        seg["audio"] = str(wavs[i])
        seg["duration"] = round(dur, 3)
        speech_end = max(0.2, dur - PAD)
        words = []
        evs = events[i] or []
        wb = [e for e in evs if e[0] == "WordBoundary"]
        if wb:
            for _, t, off, d in wb:
                off = min(off, speech_end)
                words.append((t, off, max(0.05, min(d, speech_end - off + 0.05))))
        elif evs:  # faqat gap chegaralari bor: gap ichida so'zlarni proporsional bo'lamiz
            for _, t, off, d in evs:
                for w, o, dd in _even_words(t, max(0.1, d)):
                    words.append((w, min(off + o, speech_end), dd))
        if not words:
            words = _even_words(seg["text"], speech_end)
        seg["words"] = [(w, round(o, 3), round(d, 3)) for w, o, d in words]
    log(f"Ovoz tayyor: jami {sum(s['duration'] for s in segments):.1f} soniya")
    return segments


# ----------------------------------------------------------------------------
# Jim segmentlar (detektiv viktorina taymeri): matnsiz, 1 soniyalik "tik" tovushi
def _write_tick(path: Path, n: int):
    import array
    import math

    rate = 44100
    buf = array.array("h", [0] * rate)

    def tone(freq, dur, amp, start=0.0, overtone=0.0):
        s0 = int(start * rate)
        for i in range(int(dur * rate)):
            t = i / rate
            env = math.exp(-t * (7.0 if dur < 0.2 else 4.0))
            v = math.sin(2 * math.pi * freq * t) + overtone * math.sin(2 * math.pi * freq * 2 * t)
            idx = s0 + i
            if idx < rate:
                buf[idx] = max(-32767, min(32767, buf[idx] + int(amp * 32767 * env * v / (1 + overtone))))

    if n <= 1:
        tone(880, 0.45, 0.42, overtone=0.5)     # yakuniy "ding"
    elif n <= 3:
        tone(1500, 0.09, 0.38)                  # shoshiltiruvchi tik
    else:
        tone(1000, 0.055, 0.30)                 # oddiy tik
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(buf.tobytes())


def synthesize(segments, voice, rate, audio_dir: Path, progress, cancel, log):
    """Oddiy segmentlar ovozlanadi; 'silent' segmentlar (taymer) uchun 1 soniyalik tik tovushi yasaladi."""
    spoken = [s for s in segments if not s.get("silent")]
    if len(spoken) == len(segments):
        return _synthesize_core(segments, voice, rate, audio_dir, progress, cancel, log)
    audio_dir.mkdir(parents=True, exist_ok=True)
    if spoken:
        _synthesize_core(spoken, voice, rate, audio_dir / "voice", lambda f: progress(f * 0.95), cancel, log)
    for i, s in enumerate(segments):
        if s.get("silent"):
            p = audio_dir / f"tick_{i + 1:04d}.wav"
            _write_tick(p, int(s.get("tick", 5)))
            s["audio"], s["duration"], s["words"] = str(p), 1.0, []
    progress(1.0)
    return segments
