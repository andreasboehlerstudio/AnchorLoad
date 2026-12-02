"""Extract a finished native package with the bundled 7-Zip console engine."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
from shutil import disk_usage
from sqlite3 import Error as DatabaseError
import subprocess
from tempfile import TemporaryDirectory
from threading import Event

from PySide6.QtCore import QTimer
from loguru import logger

from app.hafen.accounts import Accounts
from app.hafen.language import ui


SEVEN_ZIP = Path(__file__).with_name("archive-kit") / "7z.exe"
MULTIPART = (
    ("rar", re.compile(r"(.+)\.part(\d{1,8})\.rar", re.I), 1),
    ("split", re.compile(r"(.+\.(?:7z|zip))\.(\d{3,8})", re.I), 1),
    ("old-rar", re.compile(r"(.+)\.r(\d{2})", re.I), 0),
    ("old-zip", re.compile(r"(.+)\.z(\d{2})", re.I), 1),
)


class ArchiveError(Exception):
    pass


def archive_credential(package_id):
    return "archive/" + package_id


def archive_starters(paths):
    paths = dict.fromkeys(path for path in paths if path)
    files = [Path(path) for path in paths]
    singles = {(path.parent, path.name.casefold()): path for path in files if path.suffix.lower() in {".rar", ".zip", ".7z"}}
    groups = {}
    for path in files:
        for kind, pattern, first in MULTIPART:
            match = pattern.fullmatch(path.name)
            if match:
                stem, number = match.groups()
                groups.setdefault((path.parent, kind, stem.casefold(), first), []).append((int(number), path))
                singles.pop((path.parent, path.name.casefold()), None)
                break

    starters = list(singles.values())
    for (folder, kind, stem, first), volumes in groups.items():
        volumes.sort(key=lambda volume: volume[0])
        start = volumes[0][1]
        for offset, (number, path) in enumerate(volumes):
            if number != first + offset:
                raise ArchiveError(ui("Archivteil {0} fehlt oder ist doppelt vorhanden ({1}).",
                                      "Archive part {0} is missing or duplicated ({1}).").format(first + offset, stem))
            if not path.is_file() or path.is_symlink():
                raise ArchiveError(ui("Archivteil fehlt auf der Festplatte: {0}", "Archive part is missing on disk: {0}").format(path.name))
        if kind in ("old-rar", "old-zip"):
            extension = ".rar" if kind == "old-rar" else ".zip"
            start = singles.get((folder, stem + extension))
            if start is None:
                raise ArchiveError(ui("Erster Archivteil fehlt: {0}", "First archive part is missing: {0}").format(stem + extension))
        else:
            starters.append(start)

    if not starters:
        raise ArchiveError(ui("Kein ZIP-, RAR- oder 7z-Archiv im Paket gefunden.", "No ZIP, RAR or 7z archive found in this package."))
    for path in starters:
        if not path.is_file() or path.is_symlink():
            raise ArchiveError(ui("Archiv fehlt auf der Festplatte: {0}", "Archive is missing on disk: {0}").format(path.name))
    return starters


def _run(executable, operation, archive, password, cancelled, *options):
    arguments = [str(executable), operation, "-sccUTF-8", "-bd", "-spd", *options, "--", str(archive)]
    with subprocess.Popen(arguments, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        data = (password + "\r\n").encode("utf-8")
        while True:
            if cancelled.is_set():
                process.kill()
                process.communicate()
                raise ArchiveError(ui("Entpacken wurde unterbrochen.", "Extraction was interrupted."))
            try:
                out, err = process.communicate(data, timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                data = None
        if process.returncode:
            report = (out + err).lower()
            if any(indicator in report for indicator in (b"missing volume", b"unexpected end", b"cannot find volume")):
                raise ArchiveError(ui("Archivteile fehlen oder sind unvollständig: {0}", "Archive parts are missing or incomplete: {0}").format(archive.name))
            if b"password" in report:
                raise ArchiveError(ui("Archivpasswort fehlt oder ist falsch: {0}", "Archive password is missing or incorrect: {0}").format(archive.name))
            raise ArchiveError(ui("Archiv konnte nicht geprüft oder entpackt werden: {0}",
                                  "Archive could not be verified or extracted: {0}").format(archive.name))
    return out.decode("utf-8", errors="strict")


def _check_listing(listing):
    used = set()
    expanded_size = 0
    found = False
    for line in listing.splitlines():
        field, sep, value = line.partition(" = ")
        if not sep:
            continue
        reports_link = field in {"Symbolic Link", "Hard Link", "Copy Link", "Alternate Stream"} and value not in {"", "-"}
        special_mode = field == "Attributes" and re.search(r"(?:^|\s)[lcbps][rwxstST-]{9}(?:$|\s)", value)
        if reports_link or special_mode:
            raise ArchiveError(ui("Das Archiv enthält Verknüpfungen oder Spezialdateien.", "The archive contains links or special files."))
        if field == "Size" and value.isdecimal():
            expanded_size += int(value)
        if field == "Path":
            found = True
            parts = value.replace("\\", "/").rstrip("/").split("/")
            key = tuple(p.casefold() for p in parts)
            if key in used or any(part in {"", ".", ".."} or part.endswith((".", " "))
                                  or re.search(r'[<>:"|?*\x00-\x1f]', part) or os.path.isreserved(part) for part in parts):
                raise ArchiveError(ui("Das Archiv enthält unsichere Dateipfade.", "The archive contains unsafe file paths."))
            used.add(key)
    if not found:
        raise ArchiveError(ui("Das Archiv enthält keine lesbaren Einträge.", "The archive contains no readable entries."))
    return expanded_size


def extract_package(paths, password, cancelled, executable=SEVEN_ZIP):
    if not all(paths):
        raise ArchiveError(ui("Für mindestens eine Paketdatei fehlt der lokale Pfad.", "At least one package file has no local path."))
    starters = archive_starters(paths)
    destination = starters[0].parent
    base = starters[0].stem[:90]
    with TemporaryDirectory(prefix=".anchorload-extract-", dir=destination) as folder:
        payload = Path(folder) / "files"
        payload.mkdir()
        for index, archive in enumerate(starters, 1):
            listing = _run(executable, "l", archive, password, cancelled, "-slt", "-ba")
            if disk_usage(destination).free < _check_listing(listing):
                raise ArchiveError(ui("Zu wenig Platz zum Entpacken.", "Not enough disk space to extract the archive."))
            target = payload
            if len(starters) > 1:
                target = payload / f"{index:02d} - {archive.stem[:90]}"
                target.mkdir()
            _run(executable, "x", archive, password, cancelled, "-y", "-aos", "-sns-", "-bso0", f"-o{target}")
        for index in range(1, 1000):
            suffix = "" if index == 1 else f" {index}"
            result = destination / f"{base} (extracted{suffix})"
            try:
                payload.rename(result)
                return str(result)
            except FileExistsError:
                continue
    raise ArchiveError(ui("Kein freier Name für den Zielordner.", "No available name for the output directory."))


class PackageExtractor:
    def __init__(self, store):
        self.store = store
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="AnchorLoad-Archive")
        self._cancelled = Event()
        self._active = None
        self._revision = -1
        self._timer = QTimer(interval=1000)
        self._timer.timeout.connect(self._tick)

    @property
    def busy(self):
        return self._active is not None

    def start(self):
        self.store.recover_extractions()
        self._timer.start()

    def stop(self):
        self._timer.stop()
        self._cancelled.set()
        self._pool.shutdown(wait=False)

    def _tick(self):
        try:
            if self._active is not None:
                package_id, future = self._active
                if not future.done():
                    return
                try:
                    path = future.result()
                except ArchiveError as error:
                    self.store.finish_extraction(package_id, "failed", str(error))
                except Exception as error:
                    logger.warning("Archive extraction failed ({})", type(error).__name__)
                    self.store.finish_extraction(package_id, "failed", ui("Entpacken fehlgeschlagen.", "Extraction failed."))
                else:
                    self.store.finish_extraction(package_id, "completed", path)
                self._active = None
            revision = self.store.revision()
            if self._revision != revision:
                self._revision = revision
                claim = self.store.claim_extraction()
                if claim:
                    package_id, paths, has_password = claim
                    self._active = (package_id, self._pool.submit(self._extract, package_id, paths, has_password))
        except (OSError, DatabaseError) as error:
            self._revision = -1
            logger.warning("Could not update archive status ({})", type(error).__name__)

    def _extract(self, package_id, paths, has_password):
        password = ""
        if has_password:
            from pywintypes import error as CredentialError

            try:
                _, password = Accounts().load(archive_credential(package_id))
            except (OSError, CredentialError) as error:
                raise ArchiveError(ui("Der Archivpasswortspeicher ist nicht verfügbar.", "The archive password store is unavailable.")) from error
        return extract_package(paths, password, self._cancelled)
