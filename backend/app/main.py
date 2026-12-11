from __future__ import annotations

import asyncio
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import psutil
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import audio_component, bundles, compute
from .audio import convert, ffmpeg
from .config import BRAND, RESOURCE, VERSION, atomic_json, data_dir, home
from .lifecycle import Runtime
from .schemas import ModelImport, Playback, PlaybackMode, Settings, SpeechRate, Synthesis
from .storage import Storage


def create_app(token: str | None = None, storage: Storage | None = None) -> FastAPI:
    token = token or secrets.token_urlsafe(32)
    runtime = Runtime(storage or Storage())

    @asynccontextmanager
    async def lifespan(app):
        async def watch():
            while True:
                if runtime.tick():
                    server = getattr(app.state, "server", None)
                    if server:
                        server.should_exit = True
                    return
                await asyncio.sleep(0.2)

        task = asyncio.create_task(watch())
        yield
        task.cancel()
        runtime.close()

    app = FastAPI(
        title=BRAND["name"],
        version=VERSION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.runtime = runtime
    app.state.token = token
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def security(request: Request, call_next):
        origin = request.headers.get("origin")
        extension_origin = "chrome-extension://" + BRAND.get("extension_id", "")
        if origin and origin not in {str(request.base_url).rstrip("/"), extension_origin}:
            return JSONResponse({"detail": "Доступ с этого сайта запрещён"}, status_code=403)
        if request.url.path.startswith("/api/"):
            candidate = request.headers.get("authorization", "").removeprefix("Bearer ")
            if not secrets.compare_digest(candidate, token):
                return JSONResponse(
                    {"detail": "Нет доступа. Откройте студию через расширение."}, status_code=401
                )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; connect-src 'self' https://api.github.com; media-src 'self' blob:; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
        )
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({"detail": str(exc.args[0])}, status_code=404)

    @app.exception_handler(Exception)
    async def internal_error(request, exc):
        import logging

        logging.getLogger("localvoice").exception("Operation failed", exc_info=exc)
        return JSONResponse(
            {"detail": "Не удалось выполнить операцию. Проверьте аудиофайл и журнал диагностики."},
            status_code=500,
        )

    @app.get("/api/status")
    async def status():
        return {
            "state": runtime.state,
            "version": VERSION,
            "api_version": 1,
            "sessions": len(runtime.sessions),
            "stopping": runtime.stopping,
            "model_loaded": runtime.process is not None,
            "model_progress": runtime.model_progress,
            "brand": {k: v for k, v in BRAND.items() if k != "update_public_key"},
        }

    @app.post("/api/sessions")
    async def session():
        return {"id": runtime.session()}

    @app.post("/api/sessions/{key}/heartbeat")
    async def heartbeat(key: str):
        if not runtime.touch(key):
            raise HTTPException(410, "Сессия истекла. Откройте студию заново.")
        return {"ok": True}

    @app.delete("/api/sessions/{key}")
    async def release(key: str):
        runtime.release(key)
        return {"ok": True}

    @app.post("/api/shutdown")
    async def shutdown():
        runtime.stopping = True
        return {"ok": True}

    @app.get("/api/settings")
    async def settings():
        return runtime.storage.settings()

    @app.put("/api/settings")
    async def save_settings(value: Settings):
        if runtime.active:
            raise HTTPException(409, "Остановите генерацию перед изменением настроек")
        runtime.storage.put("settings", "main", value.model_dump())
        runtime.stop_worker()
        return value

    @app.put("/api/settings/playback-mode")
    async def set_playback_mode(value: PlaybackMode):
        settings = runtime.storage.settings()
        settings.playback_mode = value.mode
        runtime.storage.put("settings", "main", settings.model_dump())
        return {"mode": value.mode}

    @app.put("/api/settings/speech-rate")
    async def set_speech_rate(value: SpeechRate):
        settings = runtime.storage.settings()
        settings.speech_rate = value.rate
        runtime.storage.put("settings", "main", settings.model_dump())
        return {"rate": value.rate}

    def get_job(key: str) -> dict:
        try:
            return runtime.job(key)
        except ValueError:
            raise HTTPException(404, "Задача не найдена") from None

    @app.get("/api/jobs")
    async def jobs():
        return [runtime.jobs[k] for k in runtime.order]

    @app.post("/api/jobs")
    async def add(request: Synthesis):
        return runtime.add(request)

    @app.get("/api/jobs/{key}")
    async def job(key: str):
        return get_job(key)

    @app.post("/api/jobs/{key}/start")
    async def start(key: str):
        item = get_job(key)
        if item["state"] != "waiting":
            return runtime.add(Synthesis(text=item["text"], voice=item["voice"]))
        if item.get("engine") not in bundles.CATALOG:
            raise HTTPException(400, "Эта модель удалена. Выберите русский голос и создайте новую запись.")
        saved = Settings.model_validate(
            {**item.get("parameters", {}), "clone_engine": "cosyvoice3", "language": "ru"}
        )
        compute.require(item["engine"], compute.choice(saved, item["engine"]))
        item["run"] = True
        return item

    @app.post("/api/jobs/{key}/cancel")
    async def cancel(key: str):
        item = get_job(key)
        if item["state"] in {"waiting", "loading", "generating"} and key in runtime.jobs:
            runtime.cancel(key)
        else:
            item["playback"] = "completed"
            runtime.save(item)
        return {"ok": True}

    @app.post("/api/jobs/{key}/playback")
    async def playback(key: str, value: Playback):
        item = get_job(key)
        item["playback"] = value.state
        if value.state == "completed" and item["state"] == "ready":
            item["state"] = "completed"
        runtime.save(item)
        return {"ok": True}

    @app.delete("/api/jobs/{key}")
    async def remove_job(key: str):
        get_job(key)
        runtime.cancel(key)
        runtime.jobs.pop(key)
        runtime.order.remove(key)
        runtime.storage.delete("queue", key)
        return {"ok": True}

    @app.put("/api/queue/order")
    async def order(request: Request):
        keys = await request.json()
        if not isinstance(keys, list) or set(keys) != set(runtime.order) or len(keys) != len(runtime.order):
            raise HTTPException(400, "Неверный порядок очереди")
        runtime.order = keys
        return {"ok": True}

    @app.get("/api/audio/{key}/{filename}")
    async def audio(key: str, filename: str):
        if not re.fullmatch(r"[a-f0-9]{32}", key) or not re.fullmatch(r"(?:\d+|full)\.wav", filename):
            raise HTTPException(400, "Недопустимый путь")
        path = runtime.folder(get_job(key)) / filename
        if not path.is_file():
            raise HTTPException(404, "Аудиофайл отсутствует")
        return FileResponse(path, media_type="audio/wav")

    @app.get("/api/export/{key}/{fmt}")
    async def export(key: str, fmt: str, bitrate: int = 192):
        if fmt not in {"wav", "mp3", "flac", "ogg"} or bitrate not in {96, 128, 192, 256, 320}:
            raise HTTPException(400, "Недопустимый формат")
        item = get_job(key)
        source = runtime.folder(item) / "full.wav"
        if not source.exists():
            raise HTTPException(409, "Генерация ещё не завершена")
        target = source.with_suffix("." + fmt)
        if fmt != "wav":
            runtime.maintenance = True
            try:
                args = [ffmpeg(), "-nostdin", "-v", "error", "-y", "-i", str(source)]
                if fmt in {"mp3", "ogg"}:
                    args += ["-b:a", f"{bitrate}k"]
                await asyncio.to_thread(
                    subprocess.run,
                    args + [str(target)],
                    check=True,
                    capture_output=True,
                    timeout=120,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            finally:
                runtime.maintenance = False
        return FileResponse(target, filename=f"LocalVoice-{key[:8]}.{fmt}")

    @app.get("/api/history")
    async def history():
        return runtime.storage.list("history")

    @app.delete("/api/history/{key}")
    async def remove_history(key: str):
        if runtime.active == key:
            raise HTTPException(409, "Остановите активную задачу")
        row = runtime.storage.get("history", key)
        if not row:
            raise HTTPException(404, "Запись не найдена")
        runtime.storage.delete("history", key)
        runtime.storage.delete("queue", key)
        runtime.jobs.pop(key, None)
        if key in runtime.order:
            runtime.order.remove(key)
        shutil.rmtree(data_dir("audio") / key, ignore_errors=True)
        return {"ok": True}

    @app.get("/api/voices")
    async def voices():
        return bundles.voices() + runtime.storage.list("voices")

    @app.post("/api/voices")
    async def create_voice(
        file: UploadFile = File(),
        name: str = Form(min_length=1, max_length=80),
        consent: bool = Form(),
        start: float = Form(default=0, ge=0),
        end: float | None = Form(default=None),
        normalize: bool = Form(default=False),
        denoise: bool = Form(default=False),
        reference_text: str = Form(default="", max_length=4000),
    ):
        if not consent:
            raise HTTPException(400, "Подтвердите право использования голоса")
        if end is not None and end <= start:
            raise HTTPException(400, "Конец образца должен быть позже начала")
        key = uuid.uuid4().hex
        folder = data_dir("voices") / key
        folder.mkdir()
        source = folder / "original"
        runtime.maintenance = True
        try:
            count = 0
            with source.open("wb") as stream:
                while block := await file.read(1024 * 1024):
                    count += len(block)
                    if count > 50 * 1024 * 1024:
                        raise HTTPException(413, "Максимальный размер образца — 50 МБ")
                    stream.write(block)
            info = await asyncio.to_thread(
                convert,
                source,
                folder / "prepared.wav",
                start=start,
                end=end,
                normalize=normalize,
                denoise=denoise,
            )
            result = {
                "id": key,
                "name": name,
                "created": time.time(),
                "favorite": False,
                "consent": True,
                "model": "cosyvoice3",
                "reference_text": reference_text.strip(),
                **info,
            }
            runtime.storage.put("voices", key, result)
            return result
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        finally:
            runtime.maintenance = False

    @app.patch("/api/voices/{key}")
    async def rename_voice(key: str, request: Request):
        row = runtime.storage.get("voices", key)
        if not row:
            raise HTTPException(404, "Голос не найден")
        value = await request.json()
        if set(value) - {"name", "favorite", "reference_text"}:
            raise HTTPException(400, "Недопустимые поля")
        if "name" in value and (
            not isinstance(value["name"], str) or not 1 <= len(value["name"].strip()) <= 80
        ):
            raise HTTPException(400, "Введите название голоса")
        if "favorite" in value and not isinstance(value["favorite"], bool):
            raise HTTPException(400, "Недопустимое значение")
        if "reference_text" in value:
            if not isinstance(value["reference_text"], str) or len(value["reference_text"]) > 4000:
                raise HTTPException(400, "Текст образца должен быть не длиннее 4000 символов")
            value["reference_text"] = value["reference_text"].strip()
        row.update(value)
        runtime.storage.put("voices", key, row)
        return row

    @app.get("/api/voices/{key}/sample")
    async def sample(key: str):
        if not runtime.storage.get("voices", key):
            raise HTTPException(404, "Голос не найден")
        return FileResponse(data_dir("voices") / key / "prepared.wav", media_type="audio/wav")

    @app.delete("/api/voices/{key}")
    async def delete_voice(key: str):
        if not runtime.storage.get("voices", key):
            raise HTTPException(404, "Голос не найден")
        if runtime.active and runtime.jobs[runtime.active]["voice"] == key:
            raise HTTPException(409, "Сначала остановите генерацию этим голосом")
        runtime.storage.delete("voices", key)
        shutil.rmtree(data_dir("voices") / key, ignore_errors=True)
        return {"ok": True}

    @app.get("/api/models")
    async def model_status():
        return {
            "installed": any(bundles.installed(key) for key in (*bundles.CATALOG, "cosyvoice3-native")),
            "loaded": runtime.process is not None,
            "progress": runtime.model_progress,
        }

    @app.get("/api/audio-component")
    async def audio_component_status():
        try:
            ffmpeg()
            installed = True
        except ValueError:
            installed = False
        return {
            "installed": installed,
            "progress": getattr(runtime, "audio_progress", {}),
            "size": audio_component.ARCHIVE_SIZE,
            "version": "9.0.2",
        }

    def installed_voice_default(key: str) -> None:
        settings = runtime.storage.settings()
        if key == "cosyvoice3":
            settings.clone_engine = "cosyvoice3"
            runtime.storage.put("settings", "main", settings.model_dump())
        if runtime.storage.get("voices", settings.default_voice):
            return
        if key == "cosyvoice3" or settings.default_voice not in {v["id"] for v in bundles.voices()}:
            selected = "cosyvoice3-F" if key == "cosyvoice3" else "tiny-ru-F" if key == "tiny-voca-ru" else ""
            if selected:
                settings.default_voice = selected
                runtime.storage.put("settings", "main", settings.model_dump())

    @app.get("/api/model-bundles")
    async def bundle_status():
        return [
            {
                "id": key,
                "name": bundles.manifest(key)["name"],
                "license": bundles.manifest(key)["license"],
                "size": sum(f["size"] for f in bundles.manifest(key)["files"]),
                "installed": bundles.installed(key),
                "progress": runtime.bundle_progress.get(key, {}),
            }
            for key in bundles.CATALOG
        ]

    @app.get("/api/compute")
    async def compute_status():
        return {
            "profiles": [
                {"id": key, "component": value[0], "name": value[1]}
                for key, value in compute.PROFILES.items()
            ],
            "components": [
                {
                    "id": key,
                    "installed": bundles.installed(key),
                    "size": sum(f["size"] for f in bundles.manifest(key)["files"]),
                    "progress": runtime.bundle_progress.get(key, {}),
                }
                for key in compute.COMPONENTS
            ],
        }

    @app.post("/api/compute/{backend}/probe")
    async def probe_compute(backend: str):
        if backend not in compute.PROFILES:
            raise HTTPException(400, "Неизвестный способ вычислений")
        if runtime.maintenance or runtime.active or runtime.stopping:
            raise HTTPException(409, "Сначала завершите текущую операцию")
        runtime.stop_worker()
        runtime.maintenance = True
        try:
            return await asyncio.to_thread(compute.probe, runtime, backend)
        finally:
            runtime.maintenance = False

    @app.post("/api/model-bundles/{key}/download")
    async def download_bundle(key: str):
        bundles.manifest(key)
        if runtime.maintenance or runtime.active or runtime.stopping:
            raise HTTPException(409, "Сначала завершите текущую операцию")
        runtime.stop_worker()
        runtime.maintenance = True
        progress = runtime.bundle_progress[key] = {"state": "downloading", "bytes": 0}

        def run():
            try:
                bundles.download(key, progress.update)
                installed_voice_default(key)
            except Exception as exc:
                progress.update(state="error", error=bundles.download_error(exc))
            finally:
                runtime.maintenance = False

        threading.Thread(target=run, daemon=True).start()
        return {"ok": True}

    @app.post("/api/model-bundles/{key}/choose-directory")
    async def choose_model_directory(key: str):
        from .location import choose_directory

        bundles.manifest(key)
        return {"path": await asyncio.to_thread(choose_directory, "Lovox — выберите папку с весами модели")}

    @app.post("/api/model-bundles/{key}/import")
    async def import_bundle(key: str, value: ModelImport):
        bundles.manifest(key)
        if runtime.maintenance or runtime.active or runtime.stopping:
            raise HTTPException(409, "Сначала завершите текущую операцию")
        runtime.stop_worker()
        runtime.maintenance = True
        progress = runtime.bundle_progress[key] = {"state": "importing", "bytes": 0}
        try:
            await asyncio.to_thread(bundles.import_models, key, Path(value.path), progress.update)
            installed_voice_default(key)
        except Exception as exc:
            progress.update(state="error", error=str(exc))
            raise
        finally:
            runtime.maintenance = False
        return {"ok": True}

    @app.post("/api/model-bundles/{key}/verify")
    async def verify_bundle(key: str):
        if runtime.maintenance or runtime.active:
            raise HTTPException(409, "Сначала завершите текущую операцию")
        runtime.maintenance = True
        try:
            await asyncio.to_thread(bundles.validate, key)
        finally:
            runtime.maintenance = False
        return {"ok": True}

    @app.post("/api/audio-component/download")
    async def download_audio_component():
        if runtime.maintenance or runtime.active:
            raise HTTPException(409, "Сначала завершите текущую операцию")
        runtime.maintenance = True
        runtime.audio_progress = {"state": "downloading", "bytes": 0, "total": audio_component.ARCHIVE_SIZE}

        def run():
            try:
                audio_component.download(lambda value: runtime.audio_progress.update(value))
            except Exception as exc:
                runtime.audio_progress.update(state="error", error=str(exc))
            finally:
                runtime.maintenance = False

        threading.Thread(target=run, daemon=True).start()
        return {"ok": True}

    @app.post("/api/models/download")
    async def download_models():
        return await download_bundle("kokoro-ru")

    @app.post("/api/models/verify")
    async def verify():
        return await verify_bundle("kokoro-ru")

    @app.post("/api/models/unload")
    async def unload():
        if runtime.active:
            raise HTTPException(409, "Остановите генерацию")
        runtime.stop_worker()
        return {"ok": True}

    @app.get("/api/diagnostics")
    async def diagnostics():
        import onnxruntime

        process = psutil.Process()
        processes = [process] + process.children(recursive=True)
        return {
            "version": VERSION,
            "os": platform.platform(),
            "cpu": platform.processor(),
            "cores": psutil.cpu_count(logical=False),
            "threads": psutil.cpu_count(),
            "ram_bytes": psutil.virtual_memory().total,
            "processes": [{"pid": p.pid, "rss": p.memory_info().rss} for p in processes if p.is_running()],
            "onnxruntime": onnxruntime.__version__,
            "providers": onnxruntime.get_available_providers(),
            "sessions": len(runtime.sessions),
            "state": runtime.state,
            "metrics": runtime.metrics,
            "uptime_seconds": time.monotonic() - runtime.created,
        }

    @app.post("/api/handoff")
    async def handoff(request: Synthesis):
        key = secrets.token_urlsafe(24)
        runtime.handoffs[key] = {"text": request.text, "expires": time.time() + 60}
        return {"id": key}

    @app.get("/api/handoff/{key}")
    async def receive(key: str):
        row = runtime.handoffs.pop(key, None)
        if not row or row["expires"] < time.time():
            raise HTTPException(404, "Передача текста истекла")
        return {k: v for k, v in row.items() if k != "expires"}

    from .chat_api import router

    app.state.export_audio = export
    app.include_router(router(runtime))
    from .updates import router as updates_router

    app.include_router(updates_router(runtime))

    static = RESOURCE / "frontend" / "dist"
    if static.is_dir():
        app.mount("/", StaticFiles(directory=static, html=True), name="studio")
    return app


def serve() -> None:
    from .location import pending_move
    from .processes import file_lock

    if pending_move():
        raise ValueError("Подготовлен перенос данных. Запустите Lovox через ярлык для его завершения.")
    with file_lock(home() / "server.lock", blocking=False):
        token = secrets.token_urlsafe(32)
        app = create_app(token)
        listener = socket.socket()
        try:
            listener.bind(("127.0.0.1", 8765))
        except OSError:
            listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        listener.setblocking(False)
        port = listener.getsockname()[1]
        info = {
            "url": f"http://127.0.0.1:{port}",
            "token": token,
            "pid": os.getpid(),
            "created": psutil.Process().create_time(),
            "version": VERSION,
        }
        atomic_json(home() / "connection.json", info)
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=5)
        )
        app.state.server = server
        try:
            server.run(sockets=[listener])
        finally:
            listener.close()
            (home() / "connection.json").unlink(missing_ok=True)


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    serve()
