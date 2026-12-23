"""FFmpeg orqali montaj.

Imkoniyatlar:
  * Ken Burns harakati + kirish effektlari (punch / slide)
  * kadrlar orasida SILLIQ o'tishlar (xfade: fade, slide, smooth, circleopen, fadewhite, wipe) yoki qattiq kesish
  * jonli subtitr (ASS): so'zma-so'z "pop" yoki iboralarda joriy so'zni belgilash
  * fon musiqasi (avto yaratiladi yoki o'z fayli), ovoz paytida o'zi pasayadi (sidechain ducking)
  * ovoz balandligi YouTube me'yoriga (loudnorm, -16 LUFS) keltiriladi, boshida/oxirida yumshoq so'nish
"""
import os
import random
import shutil
import subprocess
import wave
import array
import math
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from config import FPS, VIDEO_H, VIDEO_W

_FF_CACHE = {}
GOLD_ASS = "&H52B2E0&"  # (224,178,82) -> BGR

MOTIONS = ["zoom_in", "pan_right", "zoom_out", "pan_left"]
ENTRIES = ["none", "punch", "none", "slide"]
# xfade nomi, davomiyligi (soniya)
MIX_TRANSITIONS = [
    ("fade", 0.6), ("slideleft", 0.45), ("smoothright", 0.5), ("circleopen", 0.55),
    ("fadewhite", 0.4), ("slideright", 0.45), ("wipeleft", 0.5), ("smoothleft", 0.5),
]
TRANSITION_MODES = ("mix", "fade", "slide", "cut")


def _has_subtitles(ff):
    try:
        r = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        return " subtitles " in r.stdout
    except Exception:  # noqa: BLE001
        return False


def find_ffmpeg():
    """Tizim ffmpeg'ini (subtitles filtri bor bo'lsa) yoki imageio-ffmpeg binarini topadi."""
    if "ff" in _FF_CACHE:
        return _FF_CACHE["ff"]
    cands = []
    sysff = shutil.which("ffmpeg")
    if sysff:
        cands.append(sysff)
    try:
        import imageio_ffmpeg

        cands.append(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:  # noqa: BLE001
        pass
    if not cands:
        raise RuntimeError("FFmpeg topilmadi. `pip install imageio-ffmpeg` yoki ffmpeg'ni o'rnating.")
    chosen = next((c for c in cands if _has_subtitles(c)), cands[0])
    _FF_CACHE["ff"] = chosen
    _FF_CACHE["subs"] = _has_subtitles(chosen)
    return chosen


def supports_subtitles():
    find_ffmpeg()
    return _FF_CACHE.get("subs", False)


def _caps(ff):
    """FFmpeg imkoniyatlari (bir marta tekshiriladi)."""
    if "caps" in _FF_CACHE:
        return _FF_CACHE["caps"]
    caps = {"xfade": False, "sidechain": False, "loudnorm": False, "amix_norm": False}
    try:
        out = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=30).stdout
        caps["xfade"] = " xfade " in out
        caps["sidechain"] = " sidechaincompress " in out
        caps["loudnorm"] = " loudnorm " in out
        amix = subprocess.run([ff, "-hide_banner", "-h", "filter=amix"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=30).stdout
        caps["amix_norm"] = "normalize" in amix
    except Exception:  # noqa: BLE001
        pass
    _FF_CACHE["caps"] = caps
    return caps


# ----------------------------------------------------------------------------
def _run(cmd, cwd=None):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    if r.returncode != 0:
        raise RuntimeError(f"FFmpeg xatosi: {(r.stderr or '')[-700:]}")


def _motion_exprs(motion, frames, t, entry="none", direction=1):
    """zoompan ifodalari. t - kadr vaqti ifodasi (o'tish uchun siljitilgan bo'lishi mumkin)."""
    n = max(frames - 1, 1)
    if entry == "slide":
        # chetdan markazga sirpanib kiradi, keyin sekin teskari tomonga suriladi
        ease = f"pow(max(0,1-({t})/{round(FPS * 0.4)}),2)"
        frac = f"(0.5+{direction}*0.5*{ease}-{direction}*0.12*({t})/{n})"
        return "1.15", f"(iw-iw/zoom)*{frac}", "ih/2-(ih/zoom/2)"
    if motion == "static":
        z, x, y = "1", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    elif motion == "zoom_in":
        z, x, y = f"1+0.12*({t})/{n}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    elif motion == "zoom_out":
        z, x, y = f"1.12-0.12*({t})/{n}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    elif motion == "pan_left":
        z, x, y = "1.12", f"(iw-iw/zoom)*(1-({t})/{n})", "ih/2-(ih/zoom/2)"
    else:
        z, x, y = "1.12", f"(iw-iw/zoom)*({t})/{n}", "ih/2-(ih/zoom/2)"
    if entry == "punch":
        z = f"({z})+0.2*pow(max(0,1-({t})/{round(FPS * 0.35)}),2)"
    return z, x, y


def _zp(spec, frames_out):
    """Bitta rasm uchun filtr zanjiri. spec: img, frames (slot), off (boshlang'ich kadr), motion, entry, dir."""
    t = f"min(on+{spec['off']},{max(spec['frames'] - 1, 1)})"
    z, x, y = _motion_exprs(spec["motion"], spec["frames"], t, spec["entry"], spec["dir"])
    return (
        f"scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1,"
        f"zoompan=z='{z}':x='{x}':y='{y}':d={frames_out}:s={VIDEO_W}x{VIDEO_H}:fps={FPS},"
        f"format=yuv420p,setpts=PTS-STARTPTS"
    )


def render_clip(ff, out: Path, a: dict, total_frames: int, b: dict | None = None, ov: int = 0, trans: str = "fade"):
    """Klip = o'z rasmi (a) + oxirida keyingi rasmga (b) `ov` kadrlik o'tish."""
    inputs = ["-i", str(a["img"])]
    if b is not None and ov > 0:
        inputs += ["-i", str(b["img"])]
        graph = ";".join((
            f"[0:v]{_zp(a, total_frames)}[a]",
            f"[1:v]{_zp(b, ov)}[b]",
            f"[a][b]xfade=transition={trans}:duration={ov / FPS:.3f}:offset={(total_frames - ov) / FPS:.3f}[v]",
        ))
    else:
        graph = f"[0:v]{_zp(a, total_frames)}[v]"
    cmd = [
        ff, "-y", "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex", graph, "-map", "[v]",
        "-frames:v", str(total_frames), "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
        "-r", str(FPS), "-threads", "2", "-an", str(out),
    ]
    _run(cmd)


# ----------------------------------------------------------------------------
def _ass_time(t):
    cs = max(0, round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    return f"{h}:{m:02d}:{cs / 100:05.2f}"


def _esc(txt):
    return txt.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def build_ass(segments, starts, mode, path: Path):
    """word: har bir so'z 'pop' bilan chiqadi. phrase: 3 so'zli ibora, aytilayotgan so'z oltin rangda."""
    per = 1 if mode == "word" else 3
    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {VIDEO_W}\nPlayResY: {VIDEO_H}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Cap,Arial,{62 if per == 1 else 52},&H00FFFFFF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,5,3,2,70,70,64,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    lines = []
    for seg, st in zip(segments, starts):
        words = seg.get("words") or []
        if not words:
            continue
        seg_end = st + seg["duration"]
        if per == 1:
            for j, (w, off, _d) in enumerate(words):
                t0 = st + off
                t1 = st + words[j + 1][1] if j + 1 < len(words) else seg_end
                if t1 - t0 < 0.08:
                    t1 = t0 + 0.08
                txt = "{\\fscx82\\fscy82\\t(0,120,\\fscx100\\fscy100)\\fad(40,30)}" + _esc(w.upper())
                lines.append(f"Dialogue: 0,{_ass_time(t0)},{_ass_time(t1)},Cap,,0,0,0,,{txt}")
            continue
        for i in range(0, len(words), per):
            grp = words[i: i + per]
            nxt = words[i + per][1] if i + per < len(words) else None
            for k, (_w, off, _d) in enumerate(grp):
                t0 = st + off
                if k + 1 < len(grp):
                    t1 = st + grp[k + 1][1]
                else:
                    t1 = st + nxt if nxt is not None else seg_end
                if t1 - t0 < 0.08:
                    t1 = t0 + 0.08
                parts = []
                for m, (w2, _o, _d2) in enumerate(grp):
                    w2 = _esc(w2)
                    parts.append(("{\\1c" + GOLD_ASS + "}" + w2 + "{\\1c&HFFFFFF&}") if m == k else w2)
                lines.append(f"Dialogue: 0,{_ass_time(t0)},{_ass_time(t1)},Cap,,0,0,0,,{' '.join(parts)}")
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------
def concat_audio(segments, out_wav: Path):
    with wave.open(segments[0]["audio"], "rb") as w0:
        params = w0.getparams()
    with wave.open(str(out_wav), "wb") as out:
        out.setparams(params)
        for s in segments:
            with wave.open(s["audio"], "rb") as w:
                out.writeframes(w.readframes(w.getnframes()))


# fon musiqasi: akkordlar (Hz), har biri uchun 3 ovoz + bas
MOODS = {
    "noir": [(146.83, 174.61, 220.00, 73.42), (116.54, 146.83, 174.61, 58.27),
             (98.00, 116.54, 146.83, 49.00), (110.00, 138.59, 164.81, 55.00)],
    "calm": [(130.81, 164.81, 196.00, 65.41), (110.00, 130.81, 164.81, 55.00),
             (87.31, 110.00, 130.81, 43.65), (98.00, 123.47, 146.83, 49.00)],
}


def make_ambient(ff, out: Path, mood="calm"):
    """FFmpeg bilan yumshoq ambient pad yaratadi (~32 soniya, takrorlab ishlatiladi). Mualliflik huquqi muammosi yo'q."""
    dur, xf = 10, 2.5
    chords = MOODS.get(mood, MOODS["calm"])
    srcs, chain = [], []
    for i, notes in enumerate(chords):
        expr = "+".join(f"sin(2*PI*{f:.2f}*t)+sin(2*PI*{f * 1.004:.2f}*t)" for f in notes)
        srcs.append(f"aevalsrc='0.06*({expr})':s=44100:d={dur}[c{i}]")
    prev = "c0"
    for i in range(1, len(chords)):
        chain.append(f"[{prev}][c{i}]acrossfade=d={xf}[x{i}]")
        prev = f"x{i}"
    total = len(chords) * dur - (len(chords) - 1) * xf
    tail = (f"[{prev}]lowpass=f=950,tremolo=f=0.12:d=0.35,aecho=0.8:0.85:90|180:0.35|0.25,"
            f"aformat=channel_layouts=stereo,afade=t=in:d=2,afade=t=out:st={total - 2:.1f}:d=2[out]")
    graph = ";".join(srcs + chain + [tail])
    _run([ff, "-y", "-hide_banner", "-loglevel", "error", "-filter_complex", graph, "-map", "[out]",
          "-ar", "44100", str(out)])


def _plan_transitions(segments, frames_list, mode, rng):
    """Har bir chegara uchun (xfade nomi, kadrlar soni). 0 = qattiq kesish."""
    n = len(segments)
    ovf, names = [0] * max(n - 1, 0), [""] * max(n - 1, 0)
    if mode == "cut":
        return ovf, names
    seq, prev = 0, None
    for i in range(n - 1):
        if segments[i].get("tick") or segments[i + 1].get("tick"):
            continue
        if mode == "fade":
            name, sec = "fade", 0.6
        elif mode == "slide":
            name, sec = ("slideleft" if seq % 2 == 0 else "slideright"), 0.45
        else:
            name, sec = rng.choice([t for t in MIX_TRANSITIONS if t[0] != prev])
        f = min(round(sec * FPS), int(frames_list[i] * 0.4), int(frames_list[i + 1] * 0.4))
        if f >= 4:
            ovf[i], names[i], prev = f, name, name
            seq += 1
    return ovf, names


def build_video(job_dir: Path, segments, caption_mode, progress, log, cancel, opts=None):
    """segments: har birida image, audio, duration, words. progress(0..1)."""
    from core.keys import Cancelled

    opts = opts or {}
    ff = find_ffmpeg()
    caps = _caps(ff)
    clips_dir = job_dir / "clips"
    clips_dir.mkdir(exist_ok=True)

    # vaqt chizig'i (yig'indi yaxlitlash bilan, sinxron drift bo'lmasligi uchun)
    starts, t = [], 0.0
    for s in segments:
        starts.append(t)
        t += s["duration"]
    total = t
    n = len(segments)
    frames_list = []
    for i, s in enumerate(segments):
        a = round(starts[i] * FPS)
        b = round((starts[i] + s["duration"]) * FPS)
        frames_list.append(max(2, b - a))

    rng = random.Random(42)
    mode = opts.get("transition") if opts.get("transition") in TRANSITION_MODES else "mix"
    if mode != "cut" and not caps["xfade"]:
        log("⚠ Bu FFmpeg'da 'xfade' filtri yo'q: kadrlar kesish bilan ulanadi.")
        mode = "cut"
    ovf, tnames = _plan_transitions(segments, frames_list, mode, rng)

    # harakat va kirish effektlari
    motions, entries, prev_m, prev_e = [], [], None, None
    for s in segments:
        m = rng.choice([x for x in MOTIONS if x != prev_m])
        e = rng.choice([x for x in ENTRIES if x != prev_e or x == "none"])
        motions.append(m)
        entries.append(e)
        prev_m, prev_e = m, e
    dirs = [rng.choice((-1, 1)) for _ in segments]
    for i, s in enumerate(segments):
        if s.get("tick"):  # taymer kadrlari: harakatsiz
            motions[i], entries[i] = "static", "none"
        if i > 0 and ovf[i - 1] and tnames[i - 1].startswith(("slide", "smooth", "wipe", "circle")):
            entries[i] = "none"  # o'tish o'zi harakat: ustiga yana kirish effekti qo'ymaymiz

    def spec(i, off):
        return {"img": segments[i]["image"], "frames": frames_list[i], "off": off,
                "motion": motions[i], "entry": entries[i], "dir": dirs[i]}

    jobs = []
    for i in range(n):
        o_in = ovf[i - 1] if i > 0 else 0
        o_out = ovf[i] if i < n - 1 else 0
        total_f = max(2, frames_list[i] - o_in + o_out)
        jobs.append((i, spec(i, o_in), total_f, spec(i + 1, 0) if o_out else None, o_out, tnames[i] if o_out else ""))
    used = sorted({x for x in tnames if x})
    log(f"Klipler tayyorlanmoqda ({n} ta), o'tishlar: {', '.join(used) if used else 'kesish'}...")

    workers = max(1, min(3, (os.cpu_count() or 4) // 2))
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {}
        for i, a, total_f, b, ov, name in jobs:
            out = clips_dir / f"c{i + 1:04d}.mp4"
            futs[ex.submit(render_clip, ff, out, a, total_f, b, ov, name or "fade")] = i
        for f in as_completed(futs):
            if cancel.is_set():
                for ff_ in futs:
                    ff_.cancel()
                raise Cancelled()
            f.result()
            done += 1
            progress(0.6 * done / n)

    (job_dir / "clips.txt").write_text("\n".join(f"file 'clips/c{i + 1:04d}.mp4'" for i in range(n)) + "\n", encoding="utf-8")
    concat_audio(segments, job_dir / "audio_full.wav")

    # ---- subtitr
    sub = ""
    if caption_mode in ("word", "phrase"):
        if supports_subtitles():
            build_ass(segments, starts, caption_mode, job_dir / "captions.ass")
            fonts = job_dir / "fonts"
            if os.name == "nt":
                win_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
                for name in ("arialbd.ttf", "arial.ttf"):
                    src = win_fonts / name
                    if src.exists():
                        fonts.mkdir(exist_ok=True)
                        shutil.copy(src, fonts / name)
            sub = "subtitles=captions.ass" + (":fontsdir=fonts" if fonts.exists() else "") + ","
        else:
            log("⚠ Bu FFmpeg'da 'subtitles' filtri yo'q: subtitrsiz render qilinadi. To'liq FFmpeg o'rnating (winget install Gyan.FFmpeg).")

    # ---- fon musiqasi
    music_in, vol = None, max(0, min(100, int(opts.get("music_volume", 18)))) / 100.0
    kind = opts.get("music", "auto")
    if kind != "off" and vol > 0 and caps["sidechain"]:
        mf = opts.get("music_file") or ""
        if kind == "file" and mf and Path(mf).exists():
            music_in = Path(mf)
            log(f"Fon musiqasi: {Path(mf).name}")
        else:
            if kind == "file":
                log("⚠ Musiqa fayli topilmadi: avto musiqa ishlatiladi")
            bed = job_dir / "music_bed.wav"
            try:
                if not bed.exists():
                    make_ambient(ff, bed, "noir" if opts.get("genre") == "detective" else "calm")
                music_in = bed
                log("Fon musiqasi: avto (ambient)")
            except RuntimeError as e:
                log(f"⚠ Musiqa yaratilmadi, musiqasiz davom etaman: {str(e)[:120]}")

    # ---- yakuniy filtrlar
    fade_out_v = max(total - 0.8, 0.0)
    vgraph = f"[0:v]{sub}fade=t=in:st=0:d=0.5,fade=t=out:st={fade_out_v:.2f}:d=0.8[v]"
    tail = ""
    loudnorm_ok = caps["loudnorm"]
    try:
        with wave.open(str(job_dir / "audio_full.wav"), "rb") as wav:
            samples = array.array("h")
            samples.frombytes(wav.readframes(wav.getnframes()))
            if samples:
                if samples.itemsize == 1:
                    samples.byteswap()
                rms = math.sqrt(sum((v * v) for v in samples) / len(samples))
                loudnorm_ok = loudnorm_ok and rms > 25
    except Exception:  # noqa: BLE001
        loudnorm_ok = False
    if loudnorm_ok:
        tail = "loudnorm=I=-16:TP=-1.5:LRA=11,"
    tail += f"afade=t=in:st=0:d=0.4,afade=t=out:st={max(total - 1.0, 0):.2f}:d=1.0"
    if music_in is not None:
        norm = ":normalize=0" if caps["amix_norm"] else ""
        comp = "" if caps["amix_norm"] else ",volume=2"
        agraph = (
            "[1:a]aformat=channel_layouts=stereo,asplit=2[v1][v2];"
            f"[2:a]volume={vol:.3f},aformat=channel_layouts=stereo[m];"
            "[m][v2]sidechaincompress=threshold=0.03:ratio=5:attack=30:release=600[duck];"
            f"[v1][duck]amix=inputs=2:duration=first:dropout_transition=0{norm}{comp}[mix];"
            f"[mix]{tail}[a]"
        )
    else:
        agraph = f"[1:a]aformat=channel_layouts=stereo,{tail}[a]"

    final = job_dir / "final.mp4"
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
           "-f", "concat", "-safe", "0", "-i", "clips.txt", "-i", "audio_full.wav"]
    if music_in is not None:
        cmd += ["-stream_loop", "-1", "-i", str(music_in)]
    cmd += ["-filter_complex", vgraph + ";" + agraph, "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-t", f"{total:.3f}", "final.mp4"]
    log("Yakuniy render (o'tishlar, subtitr, musiqa, ovoz me'yori)...")
    proc = subprocess.Popen(cmd, cwd=str(job_dir), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", bufsize=1)
    tail_lines = []
    for line in proc.stdout:
        line = line.strip()
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                sec = int(line.split("=")[1]) / 1_000_000.0
                progress(0.6 + 0.4 * min(1.0, sec / max(total, 0.1)))
            except ValueError:
                pass
        elif line and "=" not in line:
            tail_lines.append(line)
        if cancel.is_set():
            proc.kill()
            raise Cancelled()
    proc.wait()
    if proc.returncode != 0 or not final.exists():
        raise RuntimeError("Yakuniy render xatosi: " + " | ".join(tail_lines[-6:]))
    progress(1.0)
    return final, total
