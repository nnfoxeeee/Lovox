from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import time
import uuid
from builtins import list as List
from contextlib import closing
from pathlib import Path

from .config import data_dir
from .storage import Storage


def identifier(value: str) -> str:
    if not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError("Недопустимый идентификатор")
    return value


def chat_dir(chat_id: str) -> Path:
    root = data_dir("data") / "chats"
    root.mkdir(exist_ok=True)
    path = root / identifier(chat_id)
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError("Недопустимый путь чата")
    return path


def generation_dir(chat_id: str, generation_id: str) -> Path:
    root = chat_dir(chat_id)
    path = root / "audio" / identifier(generation_id)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Недопустимый путь аудио")
    return path


class Chats:
    def __init__(self, storage: Storage):
        self.store = storage
        self.db = storage.db
        self.backup = Path(str(self.db.execute("PRAGMA database_list").fetchone()[2]) + ".pre-chats")
        if not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='chats'").fetchone():
            if not self.backup.exists():
                with closing(sqlite3.connect(self.backup)) as backup:
                    self.db.backup(backup)
        with self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY, title TEXT NOT NULL,
                    created REAL NOT NULL, updated REAL NOT NULL, pinned INTEGER DEFAULT 0,
                    deleting INTEGER DEFAULT 0, kind TEXT DEFAULT 'normal');
                CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, chat_id TEXT NOT NULL,
                    text TEXT NOT NULL, voice TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                    deleting INTEGER DEFAULT 0, FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE);
                CREATE TABLE IF NOT EXISTS generations(id TEXT PRIMARY KEY, message_id TEXT NOT NULL,
                    chat_id TEXT NOT NULL, body TEXT NOT NULL,
                    FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE CASCADE);
                CREATE TABLE IF NOT EXISTS deletion_journal(id TEXT PRIMARY KEY, kind TEXT NOT NULL,
                    target TEXT NOT NULL, chat_id TEXT NOT NULL, error TEXT);
                CREATE TABLE IF NOT EXISTS chat_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat_id, created, id);
                CREATE INDEX IF NOT EXISTS generations_message ON generations(message_id);
            """)
        self.migrate_legacy()
        self.recover_deletions()
        self.recover_transfers()

    def create(self, title: str, kind: str = "normal") -> dict:
        key, now = uuid.uuid4().hex, time.time()
        with self.store.lock, self.db:
            self.db.execute(
                "INSERT INTO chats(id,title,created,updated,kind) VALUES(?,?,?,?,?)",
                (key, title.strip()[:120] or "Новый чат", now, now, kind),
            )
        chat_dir(key).mkdir(exist_ok=True)
        return self.get(key)

    def get(self, key: str) -> dict:
        identifier(key)
        row = self.db.execute(
            "SELECT id,title,created,updated,pinned,kind FROM chats WHERE id=? AND deleting=0", (key,)
        ).fetchone()
        if not row:
            raise KeyError("Чат не найден")
        return dict(zip(["id", "title", "created", "updated", "pinned", "kind"], row, strict=True))

    def list(self, search: str = "", limit: int = 100, offset: int = 0) -> list[dict]:
        term = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = self.db.execute(
            r"""SELECT DISTINCT c.id,c.title,c.created,c.updated,c.pinned,c.kind
            FROM chats c LEFT JOIN messages m ON m.chat_id=c.id AND m.deleting=0
            WHERE c.deleting=0 AND (c.title LIKE ? ESCAPE '\' OR m.text LIKE ? ESCAPE '\')
            ORDER BY c.pinned DESC,c.updated DESC,c.id LIMIT ? OFFSET ?""",
            (term, term, limit, offset),
        ).fetchall()
        return [
            dict(zip(["id", "title", "created", "updated", "pinned", "kind"], row, strict=True))
            for row in rows
        ]

    def update(self, key: str, title: str | None, pinned: bool | None) -> dict:
        row = self.get(key)
        with self.store.lock, self.db:
            self.db.execute(
                "UPDATE chats SET title=?,pinned=?,updated=? WHERE id=?",
                (
                    title.strip()[:120] if title is not None else row["title"],
                    int(pinned) if pinned is not None else row["pinned"],
                    time.time(),
                    key,
                ),
            )
        return self.get(key)

    def add_message(self, chat_id: str, text: str, voice: str) -> dict:
        self.get(chat_id)
        key, now = uuid.uuid4().hex, time.time()
        with self.store.lock, self.db:
            self.db.execute(
                "INSERT INTO messages(id,chat_id,text,voice,created,updated) VALUES(?,?,?,?,?,?)",
                (key, chat_id, text, voice, now, now),
            )
            self.db.execute("UPDATE chats SET updated=? WHERE id=?", (now, chat_id))
        return self.message(key)

    def message(self, key: str) -> dict:
        identifier(key)
        row = self.db.execute(
            """SELECT m.id,m.chat_id,m.text,m.voice,m.created,m.updated FROM messages m
            JOIN chats c ON c.id=m.chat_id WHERE m.id=? AND m.deleting=0 AND c.deleting=0""",
            (key,),
        ).fetchone()
        if not row:
            raise KeyError("Сообщение не найдено")
        value = dict(zip(["id", "chat_id", "text", "voice", "created", "updated"], row, strict=True))
        value["generations"] = [
            json.loads(r[0])
            for r in self.db.execute(
                "SELECT body FROM generations WHERE message_id=? AND id NOT IN "
                "(SELECT target FROM deletion_journal WHERE kind='generation') ORDER BY rowid",
                (key,),
            )
        ]
        return value

    def messages(self, key: str, limit: int = 30, offset: int = 0) -> dict:
        self.get(key)
        total = self.db.execute(
            "SELECT count(*) FROM messages WHERE chat_id=? AND deleting=0", (key,)
        ).fetchone()[0]
        rows = self.db.execute(
            "SELECT id FROM messages WHERE chat_id=? AND deleting=0 ORDER BY rowid DESC LIMIT ? OFFSET ?",
            (key, limit, offset),
        ).fetchall()
        return {"items": [self.message(row[0]) for row in reversed(rows)], "total": total, "offset": offset}

    def edit_message(self, key: str, text: str, voice: str) -> dict:
        row = self.message(key)
        with self.store.lock, self.db:
            self.db.execute(
                "UPDATE messages SET text=?,voice=?,updated=? WHERE id=?", (text, voice, time.time(), key)
            )
            self.db.execute("UPDATE chats SET updated=? WHERE id=?", (time.time(), row["chat_id"]))
        return self.message(key)

    def sync_job(self, job: dict) -> None:
        if not job.get("message_id"):
            return
        try:
            self.message(job["message_id"])
        except KeyError:
            return
        body = {key: value for key, value in job.items() if key != "started_monotonic"}
        body.setdefault("model", "MOSS-TTS-Nano-100M-ONNX")
        with self.store.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO generations VALUES(?,?,?,?)",
                (job["id"], job["message_id"], job["chat_id"], json.dumps(body, ensure_ascii=False)),
            )
            self.db.execute("UPDATE chats SET updated=? WHERE id=?", (time.time(), job["chat_id"]))

    def generation(self, key: str) -> dict:
        identifier(key)
        row = self.db.execute("SELECT body FROM generations WHERE id=?", (key,)).fetchone()
        if not row:
            raise KeyError("Аудиозапись не найдена")
        if self.db.execute("SELECT 1 FROM deletion_journal WHERE target=?", (key,)).fetchone():
            raise KeyError("Аудиозапись удаляется")
        value = json.loads(row[0])
        self.message(value["message_id"])
        return value

    def jobs(self, chat_id: str, message_id: str | None = None) -> List[str]:
        sql, params = "SELECT id FROM generations WHERE chat_id=?", [chat_id]
        if message_id:
            sql += " AND message_id=?"
            params.append(message_id)
        return [r[0] for r in self.db.execute(sql, params)]

    def mark_delete(self, kind: str, key: str) -> List[str]:
        if kind == "chat":
            chat_id = self.get(key)["id"]
            jobs = self.jobs(chat_id)
        elif kind == "message":
            chat_id = self.message(key)["chat_id"]
            jobs = self.jobs(chat_id, key)
        else:
            generation = self.generation(key)
            chat_id, jobs = generation["chat_id"], [key]
        with self.store.lock, self.db:
            if kind in {"chat", "message"}:
                self.db.execute(
                    f"UPDATE {'chats' if kind == 'chat' else 'messages'} SET deleting=1 WHERE id=?", (key,)
                )
            self.db.execute(
                "INSERT OR REPLACE INTO deletion_journal VALUES(?,?,?,?,NULL)", (key, kind, key, chat_id)
            )
        return jobs

    def recover_deletions(self) -> int:
        pending = list(self.db.execute("SELECT id,kind,target,chat_id FROM deletion_journal"))
        remaining = 0
        for journal_id, kind, key, chat_id in pending:
            job_ids = (
                self.jobs(chat_id, key if kind == "message" else None) if kind != "generation" else [key]
            )
            paths = (
                [chat_dir(chat_id)]
                if kind == "chat"
                else [generation_dir(chat_id, job_id) for job_id in job_ids]
            )
            for job_id in job_ids:
                row = self.db.execute("SELECT body FROM generations WHERE id=?", (job_id,)).fetchone()
                body = json.loads(row[0]) if row else {}
                if body.get("source_temporary"):
                    paths.append(
                        (data_dir("audio") if body.get("source_legacy") else data_dir("cache") / "jobs")
                        / identifier(job_id)
                    )
            try:
                for path in paths:
                    if path.exists():
                        shutil.rmtree(path)
                with self.store.lock, self.db:
                    for job_id in job_ids:
                        self.db.execute(
                            "DELETE FROM records WHERE kind IN ('history','queue') AND id=?", (job_id,)
                        )
                    if kind == "chat":
                        self.db.execute("DELETE FROM generations WHERE chat_id=?", (chat_id,))
                        self.db.execute("DELETE FROM messages WHERE chat_id=?", (chat_id,))
                        self.db.execute("DELETE FROM chats WHERE id=?", (chat_id,))
                    elif kind == "message":
                        self.db.execute("DELETE FROM generations WHERE message_id=?", (key,))
                        self.db.execute("DELETE FROM messages WHERE id=?", (key,))
                    else:
                        self.db.execute("DELETE FROM generations WHERE id=?", (key,))
                    self.db.execute("DELETE FROM deletion_journal WHERE id=?", (journal_id,))
            except OSError as exc:
                remaining += 1
                with self.db:
                    self.db.execute("UPDATE deletion_journal SET error=? WHERE id=?", (str(exc), journal_id))
        if pending and remaining == 0:
            with self.store.lock:
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        return remaining

    def recover_transfers(self) -> None:
        """Startup has no worker/file handles; finish a durable extension handover."""
        rows = list(self.db.execute("SELECT id,chat_id,body FROM generations"))
        for key, chat_id, encoded in rows:
            body = json.loads(encoded)
            if not body.get("source_temporary"):
                continue
            source = (
                data_dir("audio") if body.get("source_legacy") else data_dir("cache") / "jobs"
            ) / identifier(key)
            target = generation_dir(chat_id, key)
            try:
                if source.exists() and not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(source, target)
                body["source_temporary"] = False
                if body["state"] in {"loading", "generating"}:
                    body["state"] = "completed" if (target / "full.wav").is_file() else "cancelled"
                self.sync_job(body)
                if self.store.get("queue", key):
                    self.store.put("queue", key, body)
            except OSError:
                continue

    def migrate_legacy(self) -> None:
        if self.db.execute("SELECT 1 FROM chat_meta WHERE key='legacy_migrated'").fetchone():
            self.backup.unlink(missing_ok=True)
            return
        legacy = {row["id"]: row for row in self.store.list("queue") + self.store.list("history")}
        existing = self.db.execute("SELECT value FROM chat_meta WHERE key='legacy_chat'").fetchone()
        chat_id = existing[0] if existing else None
        if legacy and not chat_id:
            chat_id = self.create("Предыдущие озвучивания")["id"]
            with self.db:
                self.db.execute("INSERT INTO chat_meta VALUES('legacy_chat',?)", (chat_id,))
        for key, job in sorted(legacy.items(), key=lambda row: (row[1].get("created", 0), row[0])):
            identifier(key)
            if job.get("message_id"):
                continue
            assert isinstance(chat_id, str)
            mapped = self.db.execute("SELECT message_id FROM generations WHERE id=?", (key,)).fetchone()
            message_id = (
                mapped[0] if mapped else self.add_message(chat_id, job["text"], job.get("voice", "Ava"))["id"]
            )
            source, target = data_dir("audio") / key, generation_dir(chat_id, key)
            created = float(job.get("created", time.time()))
            with self.db:
                self.db.execute(
                    "UPDATE messages SET created=?,updated=? WHERE id=?", (created, created, message_id)
                )
            job.update(chat_id=chat_id, message_id=message_id, history=True, run=False)
            self.sync_job(job)
            if source.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    os.replace(source, target)
            job["state"] = "completed" if (target / "full.wav").exists() else "cancelled"
            self.sync_job(job)
            self.store.delete("history", key)
            self.store.delete("queue", key)
        with self.db:
            if chat_id:
                self.db.execute(
                    "UPDATE chats SET created=(SELECT min(created) FROM messages WHERE chat_id=?),"
                    "updated=(SELECT max(updated) FROM messages WHERE chat_id=?) WHERE id=?",
                    (chat_id, chat_id, chat_id),
                )
            self.db.execute("INSERT OR REPLACE INTO chat_meta VALUES('legacy_migrated','1')")
        self.backup.unlink(missing_ok=True)
