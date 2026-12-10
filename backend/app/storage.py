import json
import sqlite3
import threading
from pathlib import Path

from .config import data_dir
from .schemas import Settings


class Storage:
    def __init__(self, path: Path | None = None):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path or data_dir("data") / "localvoice.sqlite", check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS records(kind TEXT, id TEXT, body TEXT, PRIMARY KEY(kind,id))"
        )
        self.db.commit()

    def put(self, kind: str, key: str, value: dict) -> None:
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO records VALUES (?,?,?)",
                (kind, key, json.dumps(value, ensure_ascii=False)),
            )

    def get(self, kind: str, key: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT body FROM records WHERE kind=? AND id=?", (kind, key)).fetchone()
            return json.loads(row[0]) if row else None

    def list(self, kind: str) -> list[dict]:
        with self.lock:
            return [
                json.loads(row[0])
                for row in self.db.execute(
                    "SELECT body FROM records WHERE kind=? ORDER BY rowid DESC", (kind,)
                )
            ]

    def delete(self, kind: str, key: str) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM records WHERE kind=? AND id=?", (kind, key))

    def settings(self) -> Settings:
        value = self.get("settings", "main") or {}
        from .bundles import BUILTINS

        value["clone_engine"] = "cosyvoice3"
        value["language"] = "ru"
        voice = value.get("default_voice", "tiny-ru-F")
        if voice not in BUILTINS and not self.get("voices", voice):
            value["default_voice"] = "tiny-ru-F"
        return Settings.model_validate(value)

    def close(self) -> None:
        self.db.close()
