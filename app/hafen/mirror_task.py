"""Verified whole-file HTTP mirror transfers for the regular AnchorLoad queue."""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic

from app.client import buildClient
from app.hafen.dlc_package import is_web_url
from app.models.task import Task, TaskError, TaskStatus, TaskStep, toTaskError


class MirrorUnavailable(Exception):
    """A network failure or invalid representation permits using the next URL."""


def validate_sources(urls, expected):
    sources = list(dict.fromkeys(url.strip() for url in urls if url.strip()))
    if len(sources) < 2 or not all(is_web_url(url) for url in sources):
        raise ValueError("Gib mindestens zwei verschiedene HTTP- oder HTTPS-Dateilinks ein.")
    digest = expected.strip().lower()
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Der erwartete SHA-256-Wert muss genau 64 Hexadezimalzeichen enthalten.")
    return sources, digest


def file_identity(stat):
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]


def publish_new_file(staged, destination):
    # Both operations are atomic and fail if another task created the destination.
    if os.name == "nt":
        os.rename(staged, destination)
    else:
        os.link(staged, destination)


@dataclass(kw_only=True)
class MirrorStep(TaskStep):
    sources: list[str] = field(default_factory=list)
    expected: str = ""
    activeIndex: int = 0

    async def _download(self, client, url, staged, report, throttle):
        try:
            response = await asyncio.wait_for(client.get(url), timeout=30)
        except Exception:
            raise MirrorUnavailable("Verbindung fehlgeschlagen") from None
        try:
            status = response.status.as_int()
            if status != 200:
                raise MirrorUnavailable(f"HTTP {status}")
            length = bytes(response.headers.get("content-length", b""))
            encoding = bytes(response.headers.get("content-encoding", b"identity"))
            total = int(length) if length.isdigit() and len(length) <= 19 and encoding.lower() == b"identity" else None
            self.task.fileSize = total or 0
            digest = hashlib.sha256()
            stream = response.stream().__aiter__()
            now, previous = monotonic(), 0
            with staged.open("wb") as output:
                while True:
                    try:
                        chunk = await asyncio.wait_for(anext(stream), timeout=30)
                    except StopAsyncIteration:
                        break
                    except Exception:
                        raise MirrorUnavailable("Übertragung unterbrochen") from None
                    output.write(chunk)
                    digest.update(chunk)
                    self.receivedBytes += len(chunk)
                    if total:
                        self.progress = min(99.9, 100 * self.receivedBytes / total)
                    elapsed = monotonic() - now
                    if elapsed >= 0.5:
                        self.speed = int((self.receivedBytes - previous) / elapsed)
                        previous, now = self.receivedBytes, monotonic()
                    report(len(chunk))
                    await throttle()
                if total is not None and total != self.receivedBytes:
                    raise MirrorUnavailable("Datei unvollständig")
                if digest.hexdigest() != self.expected:
                    raise MirrorUnavailable("SHA-256 stimmt nicht überein")
                output.flush()
                os.fsync(output.fileno())
        finally:
            response.close()

    async def run(self, reportSpeed, waitForSpeedLimit):
        sources, self.expected = validate_sources(self.sources, self.expected)
        destination = Path(self.task.outputPath)
        if os.path.lexists(destination):
            raise TaskError("Die Zieldatei existiert bereits. Wähle einen freien Dateinamen.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        errors = []
        client = buildClient(readTimeout=30, headers={"accept-encoding": "identity"})
        try:
            with tempfile.TemporaryDirectory(prefix=".anchorload-mirror-", dir=destination.parent) as temp:
                staged = Path(temp) / "download.part"
                for self.activeIndex, url in enumerate(sources):
                    self.progress = self.receivedBytes = self.speed = 0
                    self.task.fileSize = 0
                    try:
                        await self._download(client, url, staged, reportSpeed, waitForSpeedLimit)
                    except MirrorUnavailable as exc:
                        errors.append(f"{self.activeIndex + 1}: {exc}")
                        continue
                    # Remember this inode before publication. A racing replacement must
                    # never be mistaken for our verified file when deleting the task.
                    identity = file_identity(staged.stat())
                    try:
                        publish_new_file(staged, destination)
                    except FileExistsError:
                        raise TaskError("Die Zieldatei wurde inzwischen angelegt.") from None
                    self.task.publishedIdentity = identity
                    self.task.fileSize = self.receivedBytes
                    self.task.checksums["sha256"] = self.expected
                    return
                self.progress = self.receivedBytes = self.speed = 0
                raise TaskError("Kein Spiegel lieferte die geprüfte Datei. " + " · ".join(errors))
        finally:
            client.close()


@dataclass(kw_only=True, eq=False)
class MirrorTask(Task):
    packId: str = "mirror"
    publishedIdentity: list[int] = field(default_factory=list)

    @property
    def placeholderPaths(self):
        # The standard queue reserves filenames with an empty file. Here the verified
        # download must appear atomically and an occupied path must remain untouched.
        return []

    async def run(self, reportSpeed, waitForSpeedLimit):
        step = self.steps[0]
        try:
            await step.run(reportSpeed, waitForSpeedLimit)
        except Exception as exc:
            step.setError(toTaskError(exc))
            raise
        step.setStatus(TaskStatus.COMPLETED)

    def deleteFiles(self):
        target = Path(self.outputPath)
        try:
            if self.publishedIdentity == file_identity(target.lstat()):
                target.unlink()
        except FileNotFoundError:
            pass
        self.publishedIdentity.clear()


def create_mirror_task(urls, expected, target):
    sources, digest = validate_sources(urls, expected)
    target = Path(target)
    if not target.is_absolute() or not target.name:
        raise ValueError("Wähle einen vollständigen Zieldateinamen.")
    if os.path.lexists(target):
        raise ValueError("Die Zieldatei existiert bereits. Wähle einen freien Dateinamen.")
    # The dialog selects the complete filename. An automatic category folder
    # must not redirect that explicitly chosen destination.
    task = MirrorTask(name=target.name, url=sources[0], outputFolder=target.parent, category="",
                      steps=[MirrorStep(stepIndex=0, sources=sources, expected=digest)])
    if task.name != target.name:
        raise ValueError("Der Dateiname ist ungültig.")
    return task
