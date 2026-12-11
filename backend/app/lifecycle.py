from __future__ import annotations

import multiprocessing as mp
import os
import queue
import secrets
import shutil
import time
import uuid
from multiprocessing.process import BaseProcess
from multiprocessing.queues import Queue

import psutil

from . import bundles, compute
from .chats import Chats, generation_dir, identifier
from .config import data_dir
from .schemas import Settings, State, Synthesis
from .storage import Storage
from .text import has_words, normalize


class Runtime:
    def __init__(self, storage: Storage):
        self.storage = storage
        self.chats = Chats(storage)
        protected = {
            row[0]
            for row in storage.db.execute(
                "SELECT id FROM generations WHERE json_extract(body, '$.source_temporary')=1"
            )
        }
        temporary_root = data_dir("cache") / "jobs"
        if temporary_root.is_dir():
            for folder in temporary_root.iterdir():
                if folder.name not in protected and folder.is_dir() and not folder.is_symlink():
                    if len(folder.name) == 32 and all(c in "0123456789abcdef" for c in folder.name):
                        shutil.rmtree(folder, ignore_errors=True)
        self.sessions: dict[str, float] = {}
        self.jobs: dict[str, dict] = {j["id"]: j for j in storage.list("queue")}
        self.order = list(reversed(self.jobs))
        for job in self.jobs.values():
            job["run"] = False
            if job["state"] not in {"completed", "error", "cancelled", "waiting"}:
                job["state"] = "cancelled"
                self.save(job)
        self.state = State.READY
        self.process: BaseProcess | None = None
        self.inbox: Queue | None = None
        self.outbox: Queue | None = None
        self.active: str | None = None
        self.idle_since = time.monotonic()
        self.stopping = False
        self.model_progress: dict = {}
        self.maintenance = False
        self.metrics: dict = {}
        self.audio_progress: dict = {}
        self.handoffs: dict[str, dict] = {}
        self.created = time.monotonic()
        self.tickets: dict[str, dict] = {}
        self.last_cleanup = time.monotonic()
        self.worker_settings: tuple | None = None
        self.compute_process: BaseProcess | None = None
        self.bundle_progress: dict[str, dict] = {}

    def session(self) -> str:
        key = secrets.token_urlsafe(24)
        self.sessions[key] = time.monotonic() + 30
        return key

    def touch(self, key: str) -> bool:
        if key not in self.sessions:
            return False
        self.sessions[key] = time.monotonic() + 30
        return True

    def release(self, key: str) -> None:
        self.sessions.pop(key, None)

    def add(self, request: Synthesis) -> dict:
        if self.stopping or self.maintenance:
            raise ValueError("Приложение завершает работу или обслуживается")
        if len([j for j in self.jobs.values() if j["state"] == "waiting"]) >= 100:
            raise ValueError("Очередь заполнена")
        settings = self.storage.settings()
        text = normalize(request.text, settings)
        if not has_words(text):
            raise ValueError("В тексте нет слов для озвучивания")
        reference = self.storage.get("voices", request.voice)
        if not reference and request.voice not in bundles.BUILTINS:
            raise ValueError("Этот голос удалён из каталога. Выберите русский голос или свой профиль.")
        engine = settings.clone_engine if reference else bundles.BUILTINS[request.voice][1]
        selected = compute.choice(settings, engine)
        if request.start:
            compute.require(engine, selected)
        revisions = {
            f["repo"]: f["revision"] for f in bundles.manifest(compute.model_key(engine, selected))["files"]
        }
        if reference and not reference.get("reference_text", "").strip():
            raise ValueError("Укажите точный текст записи в разделе «Мои голоса»")
        job: dict = {
            "id": uuid.uuid4().hex,
            "text": request.text,
            "prepared": text,
            "voice": request.voice,
            "state": "waiting",
            "chunks": [],
            "progress": 0,
            "created": time.time(),
            "playback": "pending",
            "run": request.start,
            "history": bool(request.chat_id) or (settings.history and not request.temporary),
            "error": None,
            "chat_id": request.chat_id,
            "message_id": request.message_id,
            "parameters": settings.model_dump(),
            "voice_name": (self.storage.get("voices", request.voice) or {}).get("name", request.voice),
            "engine": engine,
            "model": engine,
            "reference_text": (reference or {}).get("reference_text", ""),
            "model_revisions": revisions,
        }
        if request.chat_id:
            message = self.chats.message(request.message_id or "")
            if message["chat_id"] != request.chat_id:
                raise ValueError("Сообщение принадлежит другому чату")
        self.jobs[job["id"]] = job
        self.order.append(job["id"])
        self.save(job)
        self.idle_since = time.monotonic()
        return job

    def save(self, job: dict) -> None:
        if job.get("chat_id"):
            self.chats.sync_job(job)
            if job["state"] in {"waiting", "loading", "generating"}:
                self.storage.put("queue", job["id"], job)
            else:
                self.storage.delete("queue", job["id"])
            return
        if job["history"]:
            self.storage.put("queue", job["id"], job)

    def folder(self, job: dict):
        if job.get("source_temporary"):
            return (
                data_dir("audio") if job.get("source_legacy") else data_dir("cache") / "jobs"
            ) / identifier(job["id"])
        if job.get("chat_id"):
            return generation_dir(job["chat_id"], job["id"])
        if not job["history"]:
            return data_dir("cache") / "jobs" / identifier(job["id"])
        return data_dir("audio") / identifier(job["id"])

    def job(self, key: str) -> dict:
        if key in self.jobs:
            return self.jobs[key]
        return self.chats.generation(key)

    def finalize_move(self, job: dict) -> None:
        if not job.get("source_temporary"):
            return
        source = self.folder(job)
        target = generation_dir(job["chat_id"], job["id"])
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if source.exists() and not target.exists():
                os.replace(source, target)
            job["source_temporary"] = False
            self.save(job)
        except OSError:
            self.save(job)

    def spawn(self, settings: Settings, engine: str = "cosyvoice3") -> None:
        from .engines.alternative import worker_main

        if engine not in bundles.CATALOG:
            raise ValueError("Эта модель удалена. Выберите русскую модель.")
        context = mp.get_context("spawn")
        self.inbox = context.Queue(maxsize=2)
        self.outbox = context.Queue(maxsize=32)
        threads = settings.threads
        if settings.mode == "economy":
            threads = min(threads, 2)
        self.process = context.Process(
            target=worker_main,
            args=(self.inbox, self.outbox, threads, engine, compute.choice(settings, engine).model_dump()),
            daemon=True,
        )
        self.process.start()
        self.worker_settings = self.worker_key(settings, engine)

    @staticmethod
    def worker_key(settings: Settings, engine: str) -> tuple:
        selected = compute.choice(settings, engine)
        return (settings.threads, settings.mode, engine, selected.backend, selected.device, selected.name)

    def stop_worker(self) -> None:
        if self.process:
            try:
                helpers = (
                    psutil.Process(self.process.pid).children(recursive=True) if self.process.pid else []
                )
                for helper in helpers:
                    try:
                        helper.kill()
                    except psutil.NoSuchProcess:
                        pass
            except psutil.NoSuchProcess:
                pass
            if self.process.is_alive():
                self.process.terminate()
            self.process.join(timeout=3)
            if self.process.is_alive():
                self.process.kill()
                self.process.join(timeout=3)
            self.process.close()
            self.process = None
        for channel in (self.inbox, self.outbox):
            if channel:
                channel.cancel_join_thread()
                channel.close()
        self.inbox = self.outbox = None
        self.worker_settings = None

    def cancel(self, key: str) -> None:
        job = self.jobs[key]
        if self.active == key:
            self.stop_worker()
            self.active = None
        job["state"] = "cancelled"
        job["playback"] = "completed"
        job["run"] = False
        self.save(job)

    def delete(self, kind: str, key: str) -> dict:
        if self.maintenance:
            raise ValueError("Дождитесь завершения экспорта или обслуживания перед удалением")
        jobs = self.chats.mark_delete(kind, key)
        for job_id in jobs:
            if job_id in self.jobs:
                self.cancel(job_id)
                self.jobs.pop(job_id)
            if job_id in self.order:
                self.order.remove(job_id)
        remaining = self.chats.recover_deletions()
        return {"deleted": remaining == 0, "pending": remaining > 0}

    def tick(self) -> bool:
        now = time.monotonic()
        if now - self.last_cleanup > 2:
            self.chats.recover_deletions()
            for job in self.jobs.values():
                if job.get("source_temporary") and job["state"] not in {"loading", "generating", "waiting"}:
                    self.finalize_move(job)
            self.tickets = {key: value for key, value in self.tickets.items() if value["expires"] > now}
            self.last_cleanup = now
        self.handoffs = {key: value for key, value in self.handoffs.items() if value["expires"] > time.time()}
        self.sessions = {key: expiry for key, expiry in self.sessions.items() if expiry > now}
        if not self.sessions:
            # A vanished browser cannot leave generation or playback owning the process forever.
            for job in list(self.jobs.values()):
                if job["state"] in {"loading", "generating"}:
                    self.cancel(job["id"])
                elif job["playback"] in {
                    "playing",
                    "paused",
                }:
                    job["playback"] = "completed"
                    self.save(job)
        if self.outbox:
            for _ in range(64):
                try:
                    event = self.outbox.get_nowait()
                except queue.Empty:
                    break
                if event["id"] not in self.jobs:
                    continue
                job = self.jobs[event["id"]]
                if job["state"] == "cancelled":
                    continue
                kind = event["type"]
                if kind == "loading":
                    self.state = State.LOADING_MODEL
                    job["state"] = "loading"
                elif kind == "loaded":
                    self.metrics["model_load_seconds"] = event["seconds"]
                    self.metrics["compute"] = event.get("compute", {"backend": "cpu"})
                    job["compute"] = self.metrics["compute"]
                    job["state"] = "generating"
                    self.state = State.GENERATING
                elif kind == "progress":
                    job["progress"] = event["progress"]
                elif kind == "chunk":
                    job["state"] = "generating"
                    self.state = State.GENERATING
                    job["chunks"].append(event)
                    job["progress"] = event["progress"]
                    if len(job["chunks"]) == 1:
                        self.metrics["first_audio_seconds"] = time.monotonic() - job["started_monotonic"]
                elif kind == "done":
                    job["state"] = "ready"
                    job["duration"] = event["duration"]
                    self.metrics["rtf"] = event["seconds"] / max(event["duration"], 0.001)
                    self.active = None
                    self.finalize_move(job)
                    if job["history"] and not job.get("chat_id"):
                        self.storage.put("history", job["id"], job)
                elif kind == "error":
                    job["state"] = "error"
                    job["error"] = event["error"]
                    self.state = State.ERROR
                    self.active = None
                self.save(job)
        if self.process and not self.process.is_alive() and self.active:
            job = self.jobs[self.active]
            message = "Процесс синтеза завершился. Проверьте модель и доступную память."
            selected = compute.choice(Settings.model_validate(job.get("parameters", {})), job["engine"])
            if selected.backend != "cpu":
                message = "Процесс GPU завершился. Проверьте драйвер и свободную память видеокарты. Можно вручную выбрать CPU в настройках."
            job.update(state="error", error=message)
            self.save(job)
            self.active = None
            self.stop_worker()
        if not self.active and self.sessions and not self.maintenance and not self.stopping:
            next_job = next(
                (
                    self.jobs[k]
                    for k in self.order
                    if self.jobs[k]["state"] == "waiting" and self.jobs[k]["run"]
                ),
                None,
            )
            if next_job:
                settings = Settings.model_validate(
                    {
                        **next_job.get("parameters", self.storage.settings().model_dump()),
                        "clone_engine": "cosyvoice3",
                        "language": "ru",
                    }
                )
                engine = next_job.get("engine", "moss")
                if engine not in bundles.CATALOG:
                    next_job.update(
                        state="error", run=False, error="Модель удалена из каталога. Выберите новый голос."
                    )
                    self.save(next_job)
                    return False
                if self.process is not None and self.worker_settings != self.worker_key(settings, engine):
                    self.stop_worker()
                if self.process is None:
                    self.spawn(settings, engine)
                self.active = next_job["id"]
                next_job["state"] = "loading"
                next_job["started_monotonic"] = time.monotonic()
                reference = self.storage.get("voices", next_job["voice"])
                assert self.inbox is not None
                self.inbox.put(
                    {
                        "id": self.active,
                        "text": next_job["prepared"],
                        "voice": next_job["voice"],
                        "reference": str(data_dir("voices") / reference["id"] / "prepared.wav")
                        if reference
                        else None,
                        "output_dir": str(self.folder(next_job)),
                        "reference_text": next_job.get("reference_text", ""),
                        "language": settings.language,
                        "speech_rate": settings.speech_rate,
                    }
                )
        busy = bool(self.sessions or self.active or self.maintenance)
        if busy:
            self.idle_since = now
        elif now - self.idle_since >= 3:
            return True
        if not self.active:
            playing = any(j["playback"] == "playing" for j in self.jobs.values())
            paused = any(j["playback"] == "paused" for j in self.jobs.values())
            self.state = State.PLAYING if playing else State.PAUSED if paused else State.READY
        return self.stopping

    def close(self) -> None:
        self.state = State.SHUTTING_DOWN
        self.stopping = True
        if self.compute_process and self.compute_process.pid and self.compute_process.is_alive():
            self.compute_process.terminate()
            self.compute_process.join(timeout=5)
        self.stop_worker()
        for job in self.jobs.values():
            if job["state"] in {"loading", "generating"}:
                job.update(state="cancelled", playback="completed", run=False)
                self.save(job)
            self.finalize_move(job)
            if not job["history"]:
                shutil.rmtree(self.folder(job), ignore_errors=True)
        self.storage.close()
