"""User-initiated GitHub updates. Only signed manifests authorize program changes."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import httpx
import psutil
from fastapi import APIRouter, HTTPException

from updater.transaction import verify_manifest, version

from .config import BRAND, ROOT, VERSION, data_dir
from .lifecycle import Runtime


def router(runtime: Runtime) -> APIRouter:
    api = APIRouter(prefix="/api/v1/updates")
    latest: dict = {}
    progress: dict = {"state": "idle"}
    task: asyncio.Task | None = None
    prepared: dict = {}

    def asset_url(value: str) -> str:
        prefix = f"https://github.com/{BRAND['github_owner']}/{BRAND['github_repo']}/releases/download/"
        if not value.startswith(prefix):
            raise ValueError("Недопустимый адрес пакета обновления")
        return value

    def fetch_small(client: httpx.Client, url: str, limit: int = 2_000_000) -> bytes:
        body = bytearray()
        with client.stream("GET", asset_url(url)) as response:
            response.raise_for_status()
            for block in response.iter_bytes():
                body.extend(block)
                if len(body) > limit:
                    raise ValueError("Манифест обновления слишком большой")
        return bytes(body)

    def check() -> dict:
        with httpx.Client(trust_env=False, timeout=20) as client:
            response = client.get(
                f"https://api.github.com/repos/{BRAND['github_owner']}/{BRAND['github_repo']}/releases?per_page=30",
                headers={"Accept": "application/vnd.github+json", "User-Agent": "Lovox"},
            )
            response.raise_for_status()
            releases = []
            for release in response.json():
                if release.get("draft"):
                    continue
                try:
                    number = version(release["tag_name"].removeprefix("v"))
                except ValueError:
                    continue
                if number > version(VERSION):
                    releases.append((number, release))
            if not releases:
                return {"current": VERSION, "available": False}
            release = max(releases, key=lambda row: row[0])[1]
            assets = {a["name"]: a for a in release["assets"]}
            package = assets.get("LocalVoice-Update-x64.zip")
            return {
                "current": VERSION,
                "available": True,
                "version": release["tag_name"].removeprefix("v"),
                "notes": release.get("body", ""),
                "url": release["html_url"],
                "bytes": package["size"] if package else 0,
                "prerelease": release["prerelease"],
                "installable": bool(
                    BRAND.get("update_public_key")
                    and package
                    and assets.get("update-manifest.json")
                    and assets.get("update-manifest.sig")
                ),
                "assets": assets,
            }

    @api.post("/check")
    async def check_update():
        nonlocal latest
        latest = await asyncio.to_thread(check)
        return {key: value for key, value in latest.items() if key != "assets"}

    def download() -> None:
        nonlocal prepared
        folder = data_dir("updates") / "download"
        folder.mkdir(exist_ok=True)
        archive = folder / "package.zip"
        try:
            progress.update(state="downloading", bytes=0, total=latest["bytes"], error=None)
            assets = latest["assets"]
            with httpx.Client(trust_env=False, timeout=60, follow_redirects=True) as client:
                raw = fetch_small(client, assets["update-manifest.json"]["browser_download_url"])
                signature = fetch_small(client, assets["update-manifest.sig"]["browser_download_url"], 256)
                updater_version = ROOT.parent / "updater" / "_internal" / "VERSION"
                manifest = verify_manifest(
                    raw,
                    base64.b64decode(signature, validate=True),
                    BRAND["update_public_key"],
                    VERSION,
                    updater_version=updater_version.read_text(encoding="utf-8").strip()
                    if updater_version.is_file()
                    else VERSION,
                )
                if manifest["version"] != latest["version"]:
                    raise ValueError("Версия пакета не совпадает с релизом")
                checksum = hashlib.sha256()
                with client.stream(
                    "GET", asset_url(assets["LocalVoice-Update-x64.zip"]["browser_download_url"])
                ) as response:
                    response.raise_for_status()
                    with archive.open("wb") as output:
                        for block in response.iter_bytes(1024 * 1024):
                            progress["bytes"] += len(block)
                            if progress["bytes"] > manifest["archive_size"]:
                                raise ValueError("Размер пакета превышает подписанный размер")
                            checksum.update(block)
                            output.write(block)
                if (
                    progress["bytes"] != manifest["archive_size"]
                    or checksum.hexdigest() != manifest["archive_sha256"]
                ):
                    raise ValueError("Контрольная сумма пакета не совпадает")
            (folder / "manifest.json").write_bytes(raw)
            (folder / "manifest.sig").write_bytes(signature)
            prepared = {"folder": folder, "version": manifest["version"]}
            progress.update(state="ready")
        except Exception as exc:
            archive.unlink(missing_ok=True)
            prepared = {}
            progress.update(state="error", error=str(exc))

    async def downloading() -> None:
        runtime.maintenance = True
        try:
            await asyncio.to_thread(download)
        finally:
            runtime.maintenance = False

    @api.post("/download")
    async def download_update():
        nonlocal task
        if task and not task.done():
            return progress
        if runtime.maintenance or not latest.get("installable"):
            raise HTTPException(409, "Сначала проверьте наличие подписанного обновления")
        task = asyncio.create_task(downloading())
        return {"state": "downloading"}

    @api.get("/status")
    async def status():
        result = ROOT.parent / "updates/result.json"
        if progress["state"] == "idle" and result.is_file():
            previous = json.loads(result.read_text(encoding="utf-8"))
            if previous.get("state") == "error":
                return previous
        return progress

    @api.post("/apply")
    async def apply_update():
        if runtime.maintenance or runtime.stopping:
            raise HTTPException(409, "Дождитесь завершения активной операции")
        if not prepared or progress["state"] != "ready":
            raise HTTPException(409, "Сначала скачайте и проверьте обновление")
        if not getattr(sys, "frozen", False):
            raise HTTPException(409, "Обновление EXE доступно в установленной сборке")
        executable = ROOT.parent / "updater" / "LocalVoice.Updater.exe"
        if not executable.is_file():
            raise ValueError("Модуль обновления отсутствует")
        stage = data_dir("updates") / ("updater-runtime-" + uuid.uuid4().hex)
        await asyncio.to_thread(shutil.copytree, executable.parent, stage)
        executable = stage / executable.name
        folder: Path = prepared["folder"]
        receipt = data_dir("updates") / ("launch-" + uuid.uuid4().hex + ".json")
        pids = []
        for process in psutil.process_iter(["pid", "exe"]):
            try:
                if process.info["exe"] and Path(process.info["exe"]).resolve().is_relative_to(ROOT.resolve()):
                    pids.append(str(process.pid))
            except (OSError, psutil.Error):
                continue
        args = [
            str(executable),
            "--root",
            str(ROOT.parent),
            "--archive",
            str(folder / "package.zip"),
            "--manifest",
            str(folder / "manifest.json"),
            "--signature",
            str(folder / "manifest.sig"),
            "--wait-pids",
            ",".join(pids),
            "--restart",
            "--launch-result",
            str(receipt),
        ]
        with (data_dir("logs") / "updater.log").open("ab") as log:
            process = subprocess.Popen(
                args,
                cwd=stage,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        runtime.maintenance = True
        try:
            # Keep the application alive until Windows confirms the user's UAC decision.
            while not receipt.is_file():
                if process.poll() is not None:
                    raise HTTPException(409, "Не удалось запустить обновление. См. журнал обновления.")
                await asyncio.sleep(0.1)
            launch = json.loads(receipt.read_text(encoding="utf-8"))
            if launch["state"] != "accepted":
                raise HTTPException(409, launch["error"])
            runtime.stopping = True
        finally:
            runtime.maintenance = False
            receipt.unlink(missing_ok=True)
        return {"ok": True, "version": prepared["version"]}

    return api
