"""FastAPI server: python app.py  ->  http://127.0.0.1:8000"""
import re
import threading
import webbrowser
import hashlib
import logging
import tempfile
import os
import time
from pathlib import Path
import httpx
from typing import Literal

import uvicorn
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from config import APP_VERSION, DEFAULT_MODELS, FLOW_TARGETS, PROJECTS_DIR, RES_DIR, VOICES
from core import pipeline
from core.script import parse_json
from core.images import NAMES, ImageError, ImagePool
from core.keys import KeyManager
from core.settings import store
from core import studio

app = FastAPI(title="YouTube Auto Video")
app.mount("/projects", StaticFiles(directory=str(PROJECTS_DIR)), name="projects")

_UPDATE_MAX_SIZE = 500 * 1024 * 1024
_UPDATE_MAX_DURATION = 20 * 60
_UPDATE_DOWNLOAD_LOCK = threading.Lock()
_UPDATE_DOWNLOAD_PROGRESS = {
    "status": "idle",
    "downloaded_bytes": 0,
    "total_bytes": 0,
    "error": "",
}


class JobRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=300)
    language: Literal["English", "Spanish", "Uzbek"] = "English"
    voice: str = ""
    rate: str = "+0%"
    minutes: int = Field(default=5, ge=1, le=30)
    image_mode: Literal["stickman", "api", "flow"] = "stickman"
    flow_target: str = "flow"
    style_hint: str = "cinematic, highly detailed, 16:9 landscape"
    caption_mode: Literal["word", "phrase", "off"] = "word"
    genre: Literal["story", "detective"] = "story"
    cases: int = Field(default=3, ge=1, le=8)
    think_seconds: int = Field(default=8, ge=3, le=30)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    transition: Literal["mix", "fade", "slide", "cut"] = "mix"
    music: Literal["off", "auto", "file"] = "auto"
    music_volume: int = Field(default=18, ge=0, le=100)
    music_file: str = ""


class KeyRequest(BaseModel):
    provider: Literal["gemini", "groq", "openrouter"]
    key: str
    label: str = ""
    model: str = ""


class ImageSettings(BaseModel):
    cf_account: str = ""
    cf_token: str = ""
    pollinations_key: str = ""
    horde_key: str = ""


class FlowSettings(BaseModel):
    profile_dir: str = ""
    cdp_url: str = ""
    timeout: int = 180
    retries: int = 2
    prompt_selector: str = ""
    submit_selector: str = ""
    batch_size: int | None = None
    per_prompt: int | None = None
    newest_first: bool | None = None
    google_email: str | None = None
    google_password: str | None = None


class UpdateSettings(BaseModel):
    url: str = ""


class ImportRequest(BaseModel):
    title: str = Field(default="Import video", max_length=200)
    image_dir: str = Field(min_length=1)
    expected_images: int | None = Field(default=None, ge=1, le=100)
    audio_file: str = ""
    narration: str = ""
    voice: str = ""
    language: Literal["English", "Spanish", "Uzbek"] = "Uzbek"
    rate: str = "+0%"
    caption_mode: Literal["word", "phrase", "off"] = "phrase"
    transition: Literal["mix", "fade", "slide", "cut"] = "mix"
    music: Literal["off", "auto", "file"] = "off"
    music_volume: int = Field(default=18, ge=0, le=100)
    music_file: str = ""


class ManualPlanRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=300)
    language: Literal["English", "Spanish", "Uzbek"] = "Uzbek"
    count: int = Field(default=20, ge=1, le=100)


class StudioCreateRequest(BaseModel):
    track: Literal["detective", "funny", "story"]
    topic: str = Field(min_length=3, max_length=300)
    language: Literal["en-US", "uz", "es", "hi", "tr"] = "uz"
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    questionCount: int = Field(default=15, ge=1, le=30)
    timerSec: int = Field(default=15, ge=3, le=60)
    durationMinutes: int = Field(default=5, ge=1, le=30)
    frameSeconds: int = Field(default=5, ge=3, le=60)
    visualStyle: Literal["cinematic", "stickman", "horror"] = "cinematic"
    aspectRatio: Literal["16:9", "9:16", "1:1"] = "16:9"
    transition: str = "cross_dissolve"


class StudioSceneUpdate(BaseModel):
    voiceover: str | None = Field(default=None, max_length=5000)
    imagePrompt: str | None = Field(default=None, max_length=5000)
    overlayText: str | None = Field(default=None, max_length=1000)


class StudioSettingsUpdate(BaseModel):
    transition: str = "cross_dissolve"
    music: bool = True
    musicVolume: int = Field(default=18, ge=0, le=60)


@app.get("/")
async def index():
    return FileResponse(
        RES_DIR / "static" / "index.html",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.get("/api/options")
async def options():
    return {
        "voices": VOICES,
        "flow_targets": {k: v["label"] for k, v in FLOW_TARGETS.items()},
        "default_models": DEFAULT_MODELS,
        "app_version": APP_VERSION,
    }


def _flow_public(flow: dict) -> dict:
    """Parolni brauzerga qaytarmaymiz: faqat saqlanganligi haqida belgi."""
    out = dict(flow)
    out["has_password"] = bool(out.pop("google_password", ""))
    return out


@app.get("/api/settings")
async def get_settings():
    return {
        "keys": store.public_keys(),
        "flow": _flow_public(store.get_flow()),
        "images": store.public_images(),
        "update_url": store.get_update_url(),
    }


def _test_key(key_id: str) -> dict:
    key = next((k for k in store.get_keys() if k["id"] == key_id), None)
    if not key:
        raise HTTPException(404, "Kalit topilmadi")
    km = studio.StudioKeyManager(store)
    try:
        return km.test(key)
    finally:
        km.close()


@app.post("/api/keys")
def add_key(req: KeyRequest):
    try:
        item = store.add_key(req.provider, req.key, req.label, req.model)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": item["id"], "keys": store.public_keys()}


@app.post("/api/keys/{key_id}/test")
def test_key(key_id: str):
    result = _test_key(key_id)
    return {**result, "keys": store.public_keys()}


@app.delete("/api/keys/{key_id}")
async def del_key(key_id: str):
    if not store.remove_key(key_id):
        raise HTTPException(404, "Kalit topilmadi")
    return {"keys": store.public_keys()}


@app.put("/api/image-settings")
async def put_images(req: ImageSettings):
    store.set_images(req.model_dump())
    return {"images": store.public_images()}


@app.delete("/api/image-settings")
async def del_images():
    store.clear_images()
    return {"images": {}}


@app.post("/api/image-test/{name}")
def image_test(name: str):
    if name not in NAMES:
        raise HTTPException(404, "Noma'lum provayder")
    pool = ImagePool(store.get_images())
    try:
        if name not in pool.order:
            return {"ok": False, "message": "Account ID va API token kiritilmagan"}
        pool.attempt(name, "a red apple on a wooden table, photo", 1, PROJECTS_DIR / f"_test_{name}.png")
        return {"ok": True, "message": "Ishlayapti", "url": f"/projects/_test_{name}.png"}
    except ImageError as e:
        return {"ok": False, "message": str(e)}
    finally:
        pool.close()


@app.put("/api/flow-settings")
async def put_flow(req: FlowSettings):
    return _flow_public(store.set_flow(req.model_dump()))


def _version_tuple(value: str):
    parts = re.findall(r"\d+", value or "")
    return tuple(int(p) for p in parts[:4])


@app.put("/api/update-settings")
async def put_update_settings(req: UpdateSettings):
    url = req.url.strip()
    if url and not url.lower().startswith("https://"):
        raise HTTPException(400, "Yangilanish manifesti faqat HTTPS manzildan bo'lishi kerak")
    return {"update_url": store.set_update_url(url)}


@app.get("/api/update/check")
async def check_update():
    url = store.get_update_url()
    if not url:
        return {"current": APP_VERSION, "available": False, "configured": False}
    if not url.lower().startswith("https://"):
        raise HTTPException(400, "Yangilanish manifesti HTTPS bo'lishi kerak")
    try:
        async with httpx.AsyncClient(timeout=12, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
            manifest = response.json()
    except Exception as e:
        raise HTTPException(502, "Yangilanish serveriga ulanib bo'lmadi: " + str(e))

    latest = str(manifest.get("version") or "").strip()
    download_url = str(manifest.get("url") or "").strip()
    if not re.fullmatch(r"\d+(?:\.\d+){0,3}", latest):
        raise HTTPException(502, "Yangilanish manifestidagi versiya noto'g'ri")
    if not download_url.lower().startswith("https://"):
        raise HTTPException(502, "Yangilanish fayl manzili HTTPS bo'lishi kerak")
    available = _version_tuple(latest) > _version_tuple(APP_VERSION)
    return {
        "current": APP_VERSION,
        "available": available,
        "configured": True,
        "latest": latest,
        "notes": str(manifest.get("notes") or ""),
        "url": download_url,
        "sha256": str(manifest.get("sha256") or "").lower(),
    }


@app.post("/api/update/download")
async def download_update(req: dict):
    url = str(req.get("url") or "").strip()
    expected_hash = str(req.get("sha256") or "").strip().lower()
    if not url.lower().startswith("https://"):
        raise HTTPException(400, "Yangilanish manzili HTTPS bo'lishi kerak")
    if expected_hash and not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        raise HTTPException(400, "Sha256 tekshiruvi noto'g'ri")
    with _UPDATE_DOWNLOAD_LOCK:
        if _UPDATE_DOWNLOAD_PROGRESS["status"] in ("downloading", "verifying"):
            raise HTTPException(409, "Yangilanish allaqachon yuklanmoqda")
        _UPDATE_DOWNLOAD_PROGRESS.update(
            status="downloading", downloaded_bytes=0, total_bytes=0, error=""
        )

    destination = None
    downloaded_bytes = 0
    total_bytes = 0
    completed = False
    try:
        fd, temp_name = tempfile.mkstemp(prefix="YouTubeAutoVideo-", suffix=".exe")
        os.close(fd)
        destination = Path(temp_name)
        actual_hash = hashlib.sha256()
        started = time.monotonic()
        timeout = httpx.Timeout(connect=20.0, read=45.0, write=20.0, pool=10.0)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            async with client.stream("GET", url) as response:
                response.raise_for_status()
                try:
                    total_bytes = int(response.headers.get("content-length") or 0)
                except ValueError:
                    total_bytes = 0
                if total_bytes > _UPDATE_MAX_SIZE:
                    raise HTTPException(413, "Yangilanish fayli 500 MB dan katta")
                with _UPDATE_DOWNLOAD_LOCK:
                    _UPDATE_DOWNLOAD_PROGRESS.update(total_bytes=total_bytes)
                with destination.open("wb") as output:
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        downloaded_bytes += len(chunk)
                        if downloaded_bytes > _UPDATE_MAX_SIZE:
                            raise HTTPException(413, "Yangilanish fayli 500 MB dan katta")
                        if time.monotonic() - started > _UPDATE_MAX_DURATION:
                            raise HTTPException(504, "Yuklash 20 daqiqadan oshdi; internetni tekshirib qayta urinib ko'ring")
                        output.write(chunk)
                        actual_hash.update(chunk)
                        with _UPDATE_DOWNLOAD_LOCK:
                            _UPDATE_DOWNLOAD_PROGRESS.update(downloaded_bytes=downloaded_bytes)
        with _UPDATE_DOWNLOAD_LOCK:
            _UPDATE_DOWNLOAD_PROGRESS.update(status="verifying")
        actual = actual_hash.hexdigest()
        if expected_hash and actual != expected_hash:
            raise HTTPException(400, "Yuklangan faylning sha256 tekshiruvi muvaffaqiyatsiz")
        completed = True
        with _UPDATE_DOWNLOAD_LOCK:
            _UPDATE_DOWNLOAD_PROGRESS.update(status="complete")
        return {"path": str(destination), "sha256": actual, "size_bytes": downloaded_bytes}
    except httpx.TimeoutException as e:
        message = "Yangilanish serveri javob bermayapti. Internetni tekshirib qayta urinib ko'ring."
        with _UPDATE_DOWNLOAD_LOCK:
            _UPDATE_DOWNLOAD_PROGRESS.update(status="error", error=message)
        raise HTTPException(504, message) from e
    except HTTPException as e:
        with _UPDATE_DOWNLOAD_LOCK:
            _UPDATE_DOWNLOAD_PROGRESS.update(status="error", error=str(e.detail))
        raise
    except Exception as e:
        with _UPDATE_DOWNLOAD_LOCK:
            _UPDATE_DOWNLOAD_PROGRESS.update(status="error", error=str(e))
        raise HTTPException(502, "Yangilanish yuklanmadi: " + str(e))
    finally:
        if destination is not None and not completed:
            with _UPDATE_DOWNLOAD_LOCK:
                if _UPDATE_DOWNLOAD_PROGRESS["status"] in ("downloading", "verifying"):
                    _UPDATE_DOWNLOAD_PROGRESS.update(
                        status="error", error="Yuklash bekor qilindi"
                    )
            try:
                destination.unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).exception("Tugallanmagan yangilanish faylini o'chirib bo'lmadi")


@app.get("/api/update/progress")
async def update_download_progress():
    with _UPDATE_DOWNLOAD_LOCK:
        return dict(_UPDATE_DOWNLOAD_PROGRESS)


@app.post("/api/jobs")
async def create_job(req: JobRequest):
    if not store.get_keys():
        raise HTTPException(400, "Avval kamida bitta API kalit qo'shing.")
    voices = [v for v, _ in VOICES[req.language]]
    voice = req.voice if req.voice in voices else voices[0]
    if voice.startswith("gemini:") and not any(k["provider"] == "gemini" for k in store.get_keys()):
        raise HTTPException(400, "Gemini ovozi uchun Gemini API kalit qo'shing.")
    if not re.fullmatch(r"[+-]\d{1,2}%", req.rate):
        raise HTTPException(400, "Tezlik formati noto'g'ri")
    if req.flow_target not in FLOW_TARGETS:
        req.flow_target = "flow"
    params = req.model_dump()
    params["voice"] = voice
    job = pipeline.start_job(params)
    return {"id": job.id}


@app.post("/api/import-job")
async def create_import_job(req: ImportRequest):
    image_dir = Path(req.image_dir).expanduser()
    audio_file = Path(req.audio_file).expanduser() if req.audio_file else None
    if not image_dir.exists() or not image_dir.is_dir():
        raise HTTPException(400, "Rasm papkasi topilmadi")
    image_count = len(pipeline._natural_sorted_images(image_dir))
    if image_count == 0:
        raise HTTPException(400, "Tanlangan papkada rasm yo'q")
    if image_count > 100:
        raise HTTPException(400, "Bitta montaj uchun eng ko'p 100 ta rasm tanlash mumkin")
    if req.expected_images is not None and image_count != req.expected_images:
        raise HTTPException(400, f"Bu reja uchun {req.expected_images} ta rasm kerak, papkada {image_count} ta topildi")
    if audio_file is not None and not audio_file.is_file():
        raise HTTPException(400, "Ovoz fayli topilmadi")
    if not req.narration.strip() and audio_file is None:
        raise HTTPException(400, "Tashqi ovoz tanlang yoki ovoz matnini kiriting")
    if not re.fullmatch(r"[+-]\d{1,2}%", req.rate):
        raise HTTPException(400, "Tezlik formati noto'g'ri")
    params = req.model_dump()
    params["topic"] = req.title.strip() or req.narration.strip()[:300] or "Import video"
    params["image_mode"] = "import"
    job = pipeline.start_import_job(params)
    return {"id": job.id}


@app.post("/api/manual-plan")
def create_manual_plan(req: ManualPlanRequest):
    if not store.get_keys():
        raise HTTPException(400, "Avval Sozlamalardan Gemini/Groq/OpenRouter API kalitini qo'shing.")
    km = KeyManager(store)
    try:
        response = km.complete(
            "You are a professional YouTube writer and storyboard artist. Return only valid JSON.",
            f"""Create a complete short YouTube narration and storyboard about "{req.topic}".
Write narration in {req.language}. Return exactly {req.count} numbered scenes, suitable for downloading/generating images one by one.
Every scene must have one concise narration segment (1-2 natural spoken sentences) and one highly descriptive English image-generation prompt.
Keep visual characters, color palette and art direction consistent across all scenes. Prompts must describe one 16:9 cinematic image, with no text, words, letters, logos or watermarks.
Return this JSON shape only:
{{"title":"video title","segments":[{{"text":"narration","image_prompt":"English image prompt"}}]}}
There must be exactly {req.count} segments.""",
            temperature=0.75,
            max_tokens=12000,
            json_mode=True,
        )
        try:
            data = parse_json(response)
        except ValueError as e:
            raise HTTPException(502, "AI reja javobini o'qib bo'lmadi: " + str(e))
        raw_segments = data.get("segments")
        if not isinstance(raw_segments, list) or len(raw_segments) != req.count:
            raise HTTPException(502, f"AI aynan {req.count} ta sahna bermadi. Qaytadan urinib ko'ring.")
        segments = []
        for i, item in enumerate(raw_segments, 1):
            if not isinstance(item, dict):
                raise HTTPException(502, f"{i}-sahna formati noto'g'ri")
            text = str(item.get("text") or "").strip()
            prompt = str(item.get("image_prompt") or item.get("prompt") or "").strip()
            if not text or not prompt:
                raise HTTPException(502, f"{i}-sahnada ovoz matni yoki rasm prompti yo'q")
            segments.append({"number": i, "text": text, "image_prompt": prompt})
        return {"title": str(data.get("title") or req.topic).strip(), "topic": req.topic,
                "language": req.language, "segments": segments}
    finally:
        km.close()


@app.get("/api/studio/config")
def studio_config():
    keys = store.get_keys()
    return {
        "hasGeminiKey": any(key["provider"] == "gemini" for key in keys),
        "hasAnyAiKey": bool(keys),
        "keyCount": len(keys),
        "imageGenerationAvailable": True,
    }


@app.get("/api/studio/projects")
def studio_projects():
    return {"projects": studio.list_projects()}


@app.post("/api/studio/projects")
def create_studio_project(req: StudioCreateRequest, background_tasks: BackgroundTasks):
    if not store.get_keys():
        raise HTTPException(400, "Gemini/Groq/OpenRouter API kaliti topilmadi. Sozlamalar bo'limida kalit qo'shib, tekshiring.")
    try:
        project = studio.create_project(req.model_dump())
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc))
    background_tasks.add_task(studio.generate_project, project["id"], store)
    return {"id": project["id"], "status": project["status"]}


@app.get("/api/studio/projects/{project_id}")
def get_studio_project(project_id: str):
    try:
        return studio.get_project(project_id)
    except FileNotFoundError:
        raise HTTPException(404, "Loyiha topilmadi")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/studio/projects/{project_id}/resume")
def resume_studio_project(project_id: str, background_tasks: BackgroundTasks):
    if not store.get_keys():
        raise HTTPException(400, "AI kaliti topilmadi. Sozlamalardan kalit qo'shing.")
    try:
        project = studio.queue_project(project_id)
    except FileNotFoundError:
        raise HTTPException(404, "Loyiha topilmadi")
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    background_tasks.add_task(studio.generate_project, project["id"], store)
    return {"id": project["id"], "status": project["status"]}


@app.put("/api/studio/projects/{project_id}/scenes/{scene_index}")
def update_studio_scene(project_id: str, scene_index: int, req: StudioSceneUpdate):
    try:
        return studio.update_scene(project_id, scene_index, req.model_dump(exclude_unset=True))
    except FileNotFoundError:
        raise HTTPException(404, "Loyiha topilmadi")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.put("/api/studio/projects/{project_id}/settings")
def update_studio_settings(project_id: str, req: StudioSettingsUpdate):
    try:
        return studio.update_settings(project_id, req.model_dump())
    except FileNotFoundError:
        raise HTTPException(404, "Loyiha topilmadi")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/studio/projects/{project_id}/generate-images")
def generate_studio_images(project_id: str, background_tasks: BackgroundTasks):
    try:
        project = studio.mark_images_queued(project_id)
    except FileNotFoundError:
        raise HTTPException(404, "Loyiha topilmadi")
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    background_tasks.add_task(studio.generate_images, project_id, store)
    return {"status": project["mediaProgress"]["status"], "total": project["mediaProgress"]["total"]}


@app.post("/api/studio/projects/{project_id}/scenes/{scene_index}/upload")
async def upload_studio_media(project_id: str, scene_index: int, file: UploadFile = File(...)):
    try:
        content = await file.read(80 * 1024 * 1024 + 1)
        project = studio.save_uploaded_media(project_id, scene_index, file.filename or "", content)
        return {"ok": True, "scene": next(scene for scene in project["scenes"] if scene["index"] == scene_index)}
    except FileNotFoundError:
        raise HTTPException(404, "Loyiha topilmadi")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    finally:
        await file.close()


@app.get("/api/studio/projects/{project_id}/export/{kind}")
def export_studio_project(project_id: str, kind: Literal["json", "txt", "script", "image-prompts", "voiceover", "timeline"]):
    try:
        project = studio.get_project(project_id)
        body, media_type, filename = studio.export_content(project, kind)
    except FileNotFoundError:
        raise HTTPException(404, "Loyiha topilmadi")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return Response(
        body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/jobs")
async def list_jobs():
    return {"projects": pipeline.list_projects()}


@app.get("/api/jobs/{job_id}")
async def job_status(job_id: str, since: int = 0):
    job = pipeline.JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Job topilmadi")
    return job.to_dict(since)


@app.post("/api/jobs/{job_id}/resume")
async def resume(job_id: str):
    if not re.fullmatch(r"[\w-]+", job_id):
        raise HTTPException(400, "Noto'g'ri id")
    if not store.get_keys():
        raise HTTPException(400, "Avval kamida bitta API kalit qo'shing.")
    try:
        job = pipeline.resume_job(job_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": job.id}


@app.post("/api/jobs/{job_id}/cancel")
async def cancel(job_id: str):
    job = pipeline.JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Job topilmadi")
    job.cancel.set()
    return {"ok": True}


@app.get("/api/jobs/{job_id}/download")
async def download(job_id: str):
    if not re.fullmatch(r"[\w-]+", job_id):
        raise HTTPException(400, "Noto'g'ri id")
    f = PROJECTS_DIR / job_id / "final.mp4"
    if not f.exists():
        raise HTTPException(404, "Video topilmadi")
    return FileResponse(f, media_type="video/mp4", filename=f"{job_id}.mp4")


if __name__ == "__main__":
    threading.Timer(1.5, lambda: webbrowser.open("http://127.0.0.1:8000")).start()
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
