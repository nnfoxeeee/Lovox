from __future__ import annotations

import asyncio
import io
import json
import os
import secrets
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import psutil
import soundfile as sf
from fastapi import APIRouter, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import Field

from .chats import chat_dir
from .config import ROOT, data_dir, home
from .lifecycle import Runtime
from .location import choose_directory, config_path, configuration, stage_move, write_configuration
from .schemas import Strict, Synthesis


class MessageBody(Strict):
    text: str = Field(min_length=1, max_length=100000)
    voice: str | None = Field(default=None, max_length=100)
    generate: bool = True


class ChatCreate(Strict):
    text: str = Field(default="", max_length=100000)
    title: str = Field(default="Новый чат", min_length=1, max_length=120)
    voice: str | None = Field(default=None, max_length=100)
    generate: bool = True


class ChatPatch(Strict):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    pinned: bool | None = None


class GenerationOptions(Strict):
    voice: str | None = Field(default=None, max_length=100)


class DataLocation(Strict):
    path: str = Field(min_length=1, max_length=32760)


class Transfer(Strict):
    text: str = Field(default="", max_length=100000)
    chat_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    job_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    position: float = Field(default=0, ge=0, le=864000)
    playing: bool = False
    section: str = Field(default="chat", pattern=r"^(chat|voices|settings|updates)$")


def router(runtime: Runtime) -> APIRouter:
    api = APIRouter(prefix="/api/v1")
    chats = runtime.chats

    @api.post("/import-text")
    async def import_text(file: UploadFile):
        content = await file.read(2_000_001)
        await file.close()
        if len(content) > 2_000_000:
            raise ValueError("Максимальный размер файла — 2 МБ")
        name = (file.filename or "").lower()
        if name.endswith((".txt", ".md")):
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise ValueError("Сохраните текстовый файл в UTF-8") from None
        elif name.endswith(".docx"):
            try:
                with zipfile.ZipFile(io.BytesIO(content)) as archive:
                    info = archive.getinfo("word/document.xml")
                    if info.file_size > 5_000_000:
                        raise ValueError("Документ слишком большой")
                    xml = archive.read(info)
                if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                    raise ValueError("Документ содержит недопустимый XML")
                root = ElementTree.fromstring(xml)
                ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                text = "\n".join(
                    "".join(node.text or "" for node in paragraph.iter(ns + "t"))
                    for paragraph in root.iter(ns + "p")
                )
            except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
                raise ValueError("Не удалось прочитать DOCX") from None
        else:
            raise ValueError("Поддерживаются TXT, MD и DOCX")
        if not text.strip() or len(text) > 100000:
            raise ValueError("Файл должен содержать от 1 до 100 000 символов")
        return {"text": text}

    def enqueue(message: dict, voice: str | None = None) -> dict:
        return runtime.add(
            Synthesis(
                text=message["text"],
                voice=voice or message["voice"],
                chat_id=message["chat_id"],
                message_id=message["id"],
            )
        )

    @api.get("/chats")
    async def list_chats(
        search: str = "", limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0)
    ):
        return chats.list(search, limit, offset)

    @api.post("/chats")
    async def create_chat(value: ChatCreate):
        title = " ".join(value.text.split())[:70] if value.text else value.title
        chat = chats.create(title)
        message = None
        job = None
        if value.text:
            message = chats.add_message(
                chat["id"], value.text, value.voice or runtime.storage.settings().default_voice
            )
            if value.generate:
                job = enqueue(message)
        return {"chat": chat, "message": message, "job": job}

    @api.get("/chats/{key}")
    async def get_chat(key: str):
        chat = chats.get(key)
        folder = chat_dir(key)
        chat["bytes"] = (
            sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) if folder.exists() else 0
        )
        chat["audio_count"] = len(chats.jobs(key))
        return chat

    @api.patch("/chats/{key}")
    async def update_chat(key: str, value: ChatPatch):
        return chats.update(key, value.title, value.pinned)

    @api.delete("/chats/{key}")
    async def delete_chat(key: str):
        return runtime.delete("chat", key)

    @api.get("/chats/{key}/messages")
    async def messages(key: str, limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0)):
        return chats.messages(key, limit, offset)

    @api.post("/chats/{key}/messages")
    async def add_message(key: str, value: MessageBody):
        message = chats.add_message(key, value.text, value.voice or runtime.storage.settings().default_voice)
        job = enqueue(message) if value.generate else None
        return {"message": chats.message(message["id"]), "job": job}

    @api.patch("/messages/{key}")
    async def edit_message(key: str, value: MessageBody):
        previous = chats.message(key)
        return chats.edit_message(key, value.text, value.voice or previous["voice"])

    @api.delete("/messages/{key}")
    async def delete_message(key: str):
        return runtime.delete("message", key)

    @api.post("/messages/{key}/generate")
    @api.post("/messages/{key}/regenerate")
    async def generate(key: str, value: GenerationOptions):
        return enqueue(chats.message(key), value.voice)

    @api.post("/jobs/{key}/cancel")
    async def cancel(key: str):
        if key in runtime.jobs:
            runtime.cancel(key)
        return {"ok": True}

    @api.get("/audio/{key}")
    async def audio(key: str):
        generation = chats.generation(key)
        path = runtime.folder(generation) / "full.wav"
        if not path.is_file() or generation["state"] not in {"ready", "completed"}:
            raise HTTPException(409, "Аудио ещё не готово")
        return FileResponse(path, media_type="audio/wav")

    @api.get("/audio/{key}/download")
    async def download(key: str, request: Request, format: str = "wav", bitrate: int = 192):
        return await request.app.state.export_audio(key, format, bitrate)

    @api.get("/audio/{key}/waveform")
    async def waveform(key: str):
        generation = chats.generation(key)
        folder = runtime.folder(generation)
        cache = folder / "waveform.json"
        if cache.is_file():
            return json.loads(cache.read_text(encoding="utf-8"))
        if generation["state"] not in {"ready", "completed"} or not (folder / "full.wav").is_file():
            raise HTTPException(409, "Аудио ещё не готово")
        peaks = []
        with sf.SoundFile(folder / "full.wav") as audio:
            stride = max(1, (len(audio) + 127) // 128)
            # Bounded reads avoid decoding an entire long recording into RAM.
            for start in range(0, len(audio), stride):
                peak = 0.0
                remaining = min(stride, len(audio) - start)
                while remaining:
                    block = audio.read(min(65536, remaining), dtype="float32", always_2d=True)
                    peak = max(peak, float(np.max(np.abs(block))))
                    remaining -= len(block)
                peaks.append(round(peak, 4))
        result = {"peaks": peaks}
        cache.write_text(json.dumps(result), encoding="utf-8")
        return result

    @api.delete("/audio/{key}")
    async def delete_audio(key: str):
        return runtime.delete("generation", key)

    @api.post("/extension/transfer")
    async def transfer(value: Transfer):
        if value.chat_id:
            chats.get(value.chat_id)
        key = secrets.token_urlsafe(24)
        runtime.handoffs[key] = {
            **value.model_dump(),
            "expires": time.time() + 60,
            "autosend": runtime.storage.settings().transfer_autosend,
        }
        return {"id": key}

    @api.post("/extension/speak")
    async def speak(value: MessageBody):
        settings = runtime.storage.settings()
        if settings.save_site_readings:
            rows = runtime.storage.db.execute(
                "SELECT id FROM chats WHERE kind='web' AND deleting=0 LIMIT 1"
            ).fetchone()
            chat = chats.get(rows[0]) if rows else chats.create("Озвучивание сайтов", kind="web")
            message = chats.add_message(chat["id"], value.text, value.voice or settings.default_voice)
            return enqueue(message)
        return runtime.add(
            Synthesis(text=value.text, voice=value.voice or settings.default_voice, temporary=True)
        )

    @api.post("/extension/save-to-chat")
    async def save_to_chat(value: Transfer):
        if not value.job_id:
            raise ValueError("Не указана аудиозапись")
        job = runtime.job(value.job_id)
        if job.get("chat_id"):
            return {"chat_id": job["chat_id"], "message_id": job["message_id"]}
        chat = chats.get(value.chat_id) if value.chat_id else chats.create(" ".join(job["text"].split())[:70])
        message = chats.add_message(chat["id"], job["text"], job["voice"])
        source = runtime.folder(job)
        job.update(chat_id=chat["id"], message_id=message["id"], history=True, source_temporary=True)
        # A running worker retains its current file handles. Move only after it closes full.wav.
        job["source_legacy"] = source.parent == data_dir("audio")
        runtime.jobs[job["id"]] = job
        runtime.save(job)
        if job["state"] not in {"loading", "generating", "waiting"}:
            runtime.finalize_move(job)
        return {"chat_id": chat["id"], "message_id": message["id"]}

    @api.get("/storage/status")
    async def storage_status():
        root = data_dir("data") / "chats"
        return {
            "chats": runtime.storage.db.execute("SELECT count(*) FROM chats WHERE deleting=0").fetchone()[0],
            "data_path": str(home()),
            "source_override": bool(os.environ.get("LOCALVOICE_HOME")),
            "bytes": sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) if root.exists() else 0,
            "pending_deletions": runtime.storage.db.execute(
                "SELECT count(*) FROM deletion_journal"
            ).fetchone()[0],
        }

    @api.post("/storage/choose-directory")
    async def choose_data_directory():
        if runtime.maintenance:
            raise HTTPException(409, "Дождитесь завершения активной операции")
        runtime.maintenance = True
        try:
            return {"path": await asyncio.to_thread(choose_directory)}
        finally:
            runtime.maintenance = False

    @api.post("/storage/move")
    async def move_data(value: DataLocation):
        if runtime.maintenance or runtime.stopping:
            raise HTTPException(409, "Дождитесь завершения экспорта или обслуживания")
        runtime.maintenance = True
        staged = False
        try:
            program = ROOT.parent if getattr(sys, "frozen", False) else ROOT
            await asyncio.to_thread(stage_move, home(), Path(value.path), program)
            staged = True
            for job in list(runtime.jobs.values()):
                if job["state"] in {"waiting", "loading", "generating"}:
                    runtime.cancel(job["id"])
            command = (
                [str(ROOT / "Lovox.exe")]
                if getattr(sys, "frozen", False)
                else [sys.executable, "-m", "backend.app.launcher"]
            )
            command += [
                "--move-data",
                value.path,
                "--wait-pid",
                str(os.getpid()),
                "--wait-created",
                str(psutil.Process().create_time()),
            ]
            log_path = config_path().with_name("migration.log")
            with log_path.open("ab") as log:
                subprocess.Popen(
                    command,
                    cwd=ROOT,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            runtime.stopping = True
            return {"restart": True}
        except Exception:
            if staged:
                config = configuration()
                config.pop("migration", None)
                write_configuration(config)
            raise
        finally:
            runtime.maintenance = False

    @api.post("/storage/clear-cache")
    async def clear_cache():
        if runtime.active or runtime.maintenance:
            raise HTTPException(409, "Дождитесь завершения активной операции")
        root = data_dir("cache")
        for path in root.iterdir():
            if path.name == "jobs":
                continue
            if path.is_file():
                path.unlink()
        return {"ok": True}

    @api.delete("/storage/history")
    async def delete_all():
        rows = list(runtime.storage.db.execute("SELECT id FROM chats WHERE deleting=0"))
        for row in rows:
            runtime.delete("chat", row[0])
        return {"pending": chats.recover_deletions() > 0}

    @api.post("/sessions/ticket")
    async def session_ticket():
        key = secrets.token_urlsafe(32)
        runtime.tickets[key] = {"expires": time.monotonic() + 15}
        return {"ticket": key}

    @api.websocket("/sessions/ws")
    async def session_socket(websocket: WebSocket):
        ticket = runtime.tickets.pop(websocket.query_params.get("ticket", ""), None)
        if not ticket or ticket["expires"] < time.monotonic():
            await websocket.close(code=1008)
            return
        origin = websocket.headers.get("origin", "")
        expected = "http://" + websocket.headers.get("host", "")
        if origin and origin != expected:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        session = runtime.session()
        try:
            while True:
                await websocket.send_json({"type": "ping", "state": runtime.state})
                await asyncio.wait_for(websocket.receive_text(), 25)
                runtime.touch(session)
                await asyncio.sleep(5)
        except (WebSocketDisconnect, TimeoutError, RuntimeError):
            pass
        finally:
            runtime.release(session)

    return api
