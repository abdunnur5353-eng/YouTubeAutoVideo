"""Butun pipeline: ssenariy -> ovoz -> rasm -> montaj. Fon oqimida ishlaydi."""
import json
import re
import shutil
import subprocess
import threading
import time
import traceback
import uuid
import wave
from pathlib import Path

from config import FLOW_TARGETS, PROJECTS_DIR
from core import script as script_mod
from core import detective, noir, stickman, tts, video
from core.flow_automation import FlowAutomation
from core.images import NAMES, ImagePool
from core.keys import Cancelled, KeyManager
from core.settings import store

# bosqich oraliqlari (umumiy progress %)
STAGES = {
    "script": (0, 12, "Ssenariy yozilmoqda"),
    "tts": (12, 30, "Ovozlashtirish"),
    "images": (30, 60, "Rasmlar yaratilmoqda"),
    "video": (60, 100, "Montaj va render"),
}


class Job:
    def __init__(self, params: dict, job_id: str | None = None):
        self.id = job_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.params = params
        self.status = "queued"
        self.stage = "Navbatda"
        self.progress = 0.0
        self.logs = []
        self.error = None
        self.result = None
        self.meta = {}
        self.cancel = threading.Event()
        self.dir = PROJECTS_DIR / self.id

    def log(self, msg):
        self.logs.append(f"[{time.strftime('%H:%M:%S')}] {msg}")

    def set_stage(self, key, frac=0.0):
        a, b, label = STAGES[key]
        self.stage = label
        self.progress = round(a + (b - a) * max(0.0, min(1.0, frac)), 1)

    def stage_cb(self, key):
        return lambda f: self.set_stage(key, f)

    def to_dict(self, since=0):
        return {
            "id": self.id,
            "status": self.status,
            "stage": self.stage,
            "progress": self.progress,
            "error": self.error,
            "logs": self.logs[since:],
            "log_total": len(self.logs),
            "result": self.result,
            "meta": self.meta,
            "params": self.params,
        }


JOBS: dict[str, Job] = {}


def resume_job(job_id: str) -> Job:
    """Uzilib qolgan loyihani saqlangan joyidan davom ettiradi."""
    old = JOBS.get(job_id)
    if old and old.status in ("queued", "running"):
        return old
    state = _load_state(PROJECTS_DIR / job_id)
    if not state.get("params"):
        raise ValueError("Bu loyihani davom ettirib bo'lmaydi")
    if state["params"].get("image_mode") == "import":
        return start_import_job(state["params"], job_id)
    return start_job(state["params"], job_id)


def _load_state(folder: Path) -> dict:
    try:
        return json.loads((folder / "state.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def start_job(params: dict, job_id: str | None = None) -> Job:
    job = Job(params, job_id)
    JOBS[job.id] = job
    threading.Thread(target=_run, args=(job,), daemon=True, name=f"job-{job.id}").start()
    return job


def start_import_job(params: dict, job_id: str | None = None) -> Job:
    job = Job(params, job_id)
    JOBS[job.id] = job
    threading.Thread(target=_run_import, args=(job,), daemon=True, name=f"import-{job.id}").start()
    return job


def _save_script(job, outline, segments):
    data = {
        "topic": job.params["topic"],
        "title": outline.get("title"),
        "description": outline.get("description"),
        "tags": outline.get("tags"),
        "segments": [
            {k: v for k, v in s.items() if k in ("text", "prompt", "scene", "duration", "words", "kind")} for s in segments
        ],
    }
    (job.dir / "script.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _natural_sorted_images(folder: Path):
    exts = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in exts]
    return sorted(files, key=lambda p: [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", p.name)])


def _split_text(text: str, count: int):
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return [""] * count
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+|[\n]+", text) if x.strip()]
    if len(sentences) >= count:
        result = []
        per = len(sentences) / count
        for i in range(count):
            a = round(i * per)
            b = round((i + 1) * per)
            result.append(" ".join(sentences[a:b]) or sentences[min(a, len(sentences) - 1)])
        return result
    words = text.split()
    result = []
    per = len(words) / count
    for i in range(count):
        a = round(i * per)
        b = round((i + 1) * per)
        result.append(" ".join(words[a:b]) or text)
    return result


def _even_words(text: str, total: float):
    words = text.split()
    if not words or total <= 0:
        return []
    weights = [max(1, len(w)) for w in words]
    total_weight = sum(weights)
    out, start = [], 0.0
    for word, weight in zip(words, weights):
        duration = total * weight / total_weight
        out.append((word, round(start, 3), round(duration, 3)))
        start += duration
    return out


def _convert_external_audio(source: Path, output: Path, ff):
    subprocess.run(
        [ff, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source), "-ac", "1", "-ar", "44100", str(output)],
        check=True,
        capture_output=True,
    )


def _split_wav(source: Path, audio_dir: Path, count: int):
    with wave.open(str(source), "rb") as src:
        params = src.getparams()
        frames = src.readframes(src.getnframes())
    channels = params.nchannels
    sample_width = params.sampwidth
    frame_rate = params.framerate
    total_frames = len(frames) // (channels * sample_width)
    paths = []
    for i in range(count):
        a = round(i * total_frames / count)
        b = round((i + 1) * total_frames / count)
        frame_start = a * channels * sample_width
        frame_end = b * channels * sample_width
        path = audio_dir / f"{i + 1:04d}.wav"
        with wave.open(str(path), "wb") as dst:
            dst.setnchannels(channels)
            dst.setsampwidth(sample_width)
            dst.setframerate(frame_rate)
            dst.writeframes(frames[frame_start:frame_end])
        paths.append(path)
    return paths


def _run_import(job: Job):
    km = None
    try:
        p = job.params
        job.status = "running"
        job.dir.mkdir(parents=True, exist_ok=True)
        state = {"params": p}
        (job.dir / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

        images = _natural_sorted_images(Path(p["image_dir"]))
        if not images:
            raise RuntimeError("Papka ichida JPG, PNG, WEBP yoki BMP rasmi topilmadi")
        if len(images) > 100:
            raise RuntimeError("Bitta montaj uchun eng ko'p 100 ta rasm tanlash mumkin")

        job.log(f"Import rejimi: {len(images)} ta rasm")
        job.set_stage("images")
        image_dir = job.dir / "images"
        image_dir.mkdir(exist_ok=True)
        imported_images = []
        for i, source in enumerate(images, 1):
            if job.cancel.is_set():
                raise Cancelled()
            dest = image_dir / f"{i:04d}{source.suffix.lower()}"
            shutil.copy2(source, dest)
            imported_images.append(dest)
            job.set_stage("images", i / len(images))

        audio_dir = job.dir / "audio"
        audio_dir.mkdir(exist_ok=True)
        segments = [{"text": text} for text in _split_text(p.get("narration", ""), len(imported_images))]

        if p.get("audio_file"):
            job.set_stage("tts")
            job.log("Tashqi ovoz fayli montajga ulanmoqda")
            ff = video.find_ffmpeg()
            source_audio = Path(p["audio_file"])
            full_wav = job.dir / "external_full.wav"
            _convert_external_audio(source_audio, full_wav, ff)
            wav_paths = _split_wav(full_wav, audio_dir, len(imported_images))
            for i, (segment, wav_path) in enumerate(zip(segments, wav_paths)):
                duration = tts.wav_duration(wav_path)
                segment["audio"] = str(wav_path)
                segment["duration"] = round(duration, 3)
                segment["words"] = _even_words(segment["text"], max(0.2, duration - tts.PAD))
                segment["image"] = str(imported_images[i])
        else:
            job.set_stage("tts")
            from core.settings import store
            voices = []
            if p.get("language") == "English":
                voices = ["en-US-GuyNeural"]
            elif p.get("language") == "Spanish":
                voices = ["es-ES-AlvaroNeural"]
            else:
                voices = ["uz-UZ-SardorNeural"]
            voice = p.get("voice") or voices[0]
            if str(voice).startswith("gemini:") and not any(k["provider"] == "gemini" for k in store.get_keys()):
                raise RuntimeError("Gemini ovozi uchun Gemini API kalit qo'shing")
            tts.synthesize(
                segments, voice, p.get("rate", "+0%"), audio_dir,
                job.stage_cb("tts"), job.cancel, job.log,
            )
            for i, segment in enumerate(segments):
                segment["image"] = str(imported_images[i])

        job.meta = {
            "title": p.get("topic", "Import video"),
            "description": "Tartibli rasmlar va ovozdan tayyorlangan video",
            "tags": ["import", "custom montage"],
        }
        (job.dir / "script.json").write_text(json.dumps({
            "topic": p.get("topic"),
            "title": job.meta["title"],
            "segments": [{k: v for k, v in s.items() if k in ("text", "duration", "words")} for s in segments],
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        job.set_stage("video")
        _, total = video.build_video(
            job.dir, segments, p.get("caption_mode", "phrase"),
            job.stage_cb("video"), job.log, job.cancel, opts=p,
        )
        job.result = {
            "video_url": f"/projects/{job.id}/final.mp4",
            "download_url": f"/api/jobs/{job.id}/download",
            "duration": round(total, 1),
            "segments": len(segments),
        }
        job.meta["duration"] = round(total, 1)
        (job.dir / "meta.json").write_text(
            json.dumps({"id": job.id, "topic": p.get("topic"), **job.meta, "created": time.time()}, ensure_ascii=False),
            encoding="utf-8",
        )
        job.progress = 100.0
        job.stage = "Tayyor"
        job.status = "done"
        job.log(f"✅ Import videosi tayyor: {total / 60:.1f} daqiqa")
    except Cancelled:
        job.status = "cancelled"
        job.stage = "Bekor qilindi"
        job.log("Jarayon foydalanuvchi tomonidan to'xtatildi")
    except Exception as e:  # noqa: BLE001
        job.status = "error"
        job.stage = "Xatolik"
        job.error = str(e)
        job.log(f"❌ Xatolik: {e}")
        job.logs.append(traceback.format_exc()[-1500:])
    finally:
        if km:
            km.close()


def _make_images(job, segments, mode, p):
    img_dir = job.dir / "images"
    img_dir.mkdir(exist_ok=True)
    cb = job.stage_cb("images")
    detective_mode = p.get("genre") == "detective"
    # detektivda AI rasm faqat voqea joyi va dalillar uchun; matnli kartalar doim lokal chiziladi
    ai_idx = [i for i, s in enumerate(segments) if not detective_mode or s.get("ai")]
    flow_results = {}
    if mode == "flow":
        target = FLOW_TARGETS.get(p.get("flow_target"), FLOW_TARGETS["flow"])
        job.log(f"Rejim 2: Google Labs {target['label']} avtomatizatsiyasi")
        auto = FlowAutomation(store.get_flow(), target["url"], job.log, job.cancel, cb, job.dir / "debug")
        try:
            flow_results = auto.generate_all([(i, segments[i]["prompt"]) for i in ai_idx], img_dir)
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001 - rasm olinmasa ham video chiqsin
            job.log(f"⚠ Google Flow ishlamadi: {e}. Stickman rasmlari ishlatiladi.")
            flow_results = {int(f.stem) - 1: f for f in img_dir.glob("[0-9][0-9][0-9][0-9].png")}
    elif mode == "api":
        flow_results = _api_images(job, segments, img_dir, cb, ai_idx)
    else:
        job.log("Rejim 1: lokal " + ("noir kartalar" if detective_mode else "stickman rasmlari") + " chizilmoqda")

    for i, s in enumerate(segments):
        if job.cancel.is_set():
            raise Cancelled()
        if i in flow_results:
            s["image"] = str(flow_results[i])
        elif detective_mode:
            local = mode == "stickman" or not s.get("ai")
            out = img_dir / (f"{i + 1:04d}.png" if local else f"fallback_{i + 1:04d}.png")
            noir.render_card(s["card"], i + 1, out)
            s["image"] = str(out)
        else:
            out = img_dir / f"{i + 1:04d}.png"
            # Flow rejimida zaxira rasm images/ ga yozilmaydi, davom ettirilganda qayta urinadi
            if mode != "stickman":
                out = img_dir / f"fallback_{i + 1:04d}.png"
            stickman.render_scene(s.get("scene"), seed=i + 1, out_path=out)
            s["image"] = str(out)
        if mode == "stickman":
            cb((i + 1) / len(segments))


def _api_images(job, segments, img_dir: Path, cb, idx=None):
    pool = ImagePool(store.get_images(), job.log, job.cancel)
    job.log("Rasm zanjiri: " + " → ".join(NAMES[n] for n in pool.order))
    results = {}
    want = list(range(len(segments))) if idx is None else list(idx)
    try:
        for n, i in enumerate(want):
            if job.cancel.is_set():
                raise Cancelled()
            s = segments[i]
            out = img_dir / f"{i + 1:04d}.png"
            if not out.exists():
                used = pool.generate(s["prompt"], i + 1, out)
                if used:
                    job.log(f"🖼 Rasm {i + 1}/{len(segments)} ({NAMES[used]})")
                else:
                    job.log(f"✖ Rasm {i + 1}: hech bir API bermadi, zaxira rasm ishlatiladi")
            if out.exists():
                results[i] = out
            cb((n + 1) / max(1, len(want)))
    finally:
        pool.close()
    job.log(f"AI rasmlar: {len(results)}/{len(want)}")
    return results


def _run(job: Job):
    p = job.params
    km = None
    try:
        job.status = "running"
        job.dir.mkdir(parents=True, exist_ok=True)
        mode = p["image_mode"]
        km = KeyManager(store, job.log, job.cancel)

        # 1) Ssenariy
        job.set_stage("script")
        job.log(f"Mavzu: {p['topic']} | til: {p['language']} | ~{p['minutes']} daqiqa | rejim: {mode}")
        state = _load_state(job.dir)
        state["params"] = p

        def save_state():
            (job.dir / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

        save_state()
        if p.get("genre") == "detective":
            outline, segments = detective.generate_script(
                km, p["topic"], p["language"], p["minutes"], mode, p.get("style_hint", ""),
                job.log, job.stage_cb("script"), job.cancel, state, save_state, opts=p,
            )
        else:
            outline, segments = script_mod.generate_script(
                km, p["topic"], p["language"], p["minutes"], mode, p.get("style_hint", ""),
                job.log, job.stage_cb("script"), job.cancel, state, save_state,
            )
        job.meta = {"title": outline.get("title"), "description": outline.get("description"), "tags": outline.get("tags")}
        job.log(f"Ssenariy tayyor: {len(segments)} ta segment")
        _save_script(job, outline, segments)

        # 2) TTS
        job.set_stage("tts")
        tts.synthesize(segments, p["voice"], p.get("rate", "+0%"), job.dir / "audio", job.stage_cb("tts"), job.cancel, job.log)
        _save_script(job, outline, segments)

        # 3) Rasmlar
        job.set_stage("images")
        _make_images(job, segments, mode, p)
        job.set_stage("images", 1.0)

        # 4) Montaj
        job.set_stage("video")
        _, total = video.build_video(
            job.dir, segments, p.get("caption_mode", "word"), job.stage_cb("video"), job.log, job.cancel, opts=p
        )

        job.result = {
            "video_url": f"/projects/{job.id}/final.mp4",
            "download_url": f"/api/jobs/{job.id}/download",
            "duration": round(total, 1),
            "segments": len(segments),
        }
        job.meta["duration"] = round(total, 1)
        (job.dir / "meta.json").write_text(
            json.dumps({"id": job.id, "topic": p["topic"], **job.meta, "created": time.time()}, ensure_ascii=False),
            encoding="utf-8",
        )
        job.progress = 100.0
        job.stage = "Tayyor"
        job.status = "done"
        job.log(f"✅ Video tayyor: {total / 60:.1f} daqiqa")
    except Cancelled:
        job.status = "cancelled"
        job.stage = "Bekor qilindi"
        job.log("Jarayon foydalanuvchi tomonidan to'xtatildi")
    except Exception as e:  # noqa: BLE001
        job.status = "error"
        job.stage = "Xatolik"
        job.error = str(e)
        job.log(f"❌ Xatolik: {e}")
        job.logs.append(traceback.format_exc()[-1500:])
    finally:
        if km:
            km.close()


def list_projects():
    out = []
    for d in sorted(PROJECTS_DIR.iterdir(), reverse=True):
        if not d.is_dir():
            continue
        try:
            if (d / "meta.json").exists() and (d / "final.mp4").exists():
                m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
                out.append(
                    {
                        "id": d.name,
                        "done": True,
                        "title": m.get("title") or m.get("topic"),
                        "description": m.get("description"),
                        "tags": m.get("tags"),
                        "duration": m.get("duration"),
                        "video_url": f"/projects/{d.name}/final.mp4",
                        "download_url": f"/api/jobs/{d.name}/download",
                    }
                )
                continue
            job = JOBS.get(d.name)
            state = _load_state(d)
            if state.get("params") and not (job and job.status in ("queued", "running")):
                title = (state.get("outline") or {}).get("title") or state["params"]["topic"]
                out.append({"id": d.name, "done": False, "title": title})
        except Exception:  # noqa: BLE001
            continue
    return out[:30]
