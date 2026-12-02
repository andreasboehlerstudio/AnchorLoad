"""Local JDownloader integration for AnchorLoad on Windows."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import contextmanager
from urllib.parse import urlsplit


JAVA_VERSION = "17.0.21.1+2"
JAVA_SHA256 = "739d8f2fd286dc2736d55cc8c9260980baefd275ad48cda242335bb0f08e0795"
ENGINE_SHA256 = "968b893eeb9be56346d0c59da44071a67a9dc93db5b735e1059efcb43dcb8b42"
_install_lock = threading.Lock()


@contextmanager
def _lock_file(path):
    import msvcrt

    with path.open("a+b") as lockfile:
        if not path.stat().st_size:
            lockfile.write(b"x")
            lockfile.flush()
        deadline = time.monotonic() + 300
        while True:
            try:
                lockfile.seek(0)
                msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Die Hoster-Laufzeit wird gerade in einer zweiten AnchorLoad-Instanz eingerichtet.")
                time.sleep(0.2)
        try:
            yield
        finally:
            lockfile.seek(0)
            msvcrt.locking(lockfile.fileno(), msvcrt.LK_UNLCK, 1)


def _verify(path, expected):
    if not path.is_file():
        raise FileNotFoundError(f"Die Programmkomponente {path.name} fehlt. Bitte das vollständige AnchorLoad-Archiv entpacken.")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise RuntimeError(f"Die Prüfsumme von {path.name} stimmt nicht. Bitte das AnchorLoad-Archiv erneut entpacken.")


def _write_default(path, value):
    if not path.exists():
        path.write_text(json.dumps(value), encoding="utf-8")


class Runtime:
    """Provision each user's isolated runtime. The genuine plugin UI owns all accounts."""

    def __init__(self, base=None, components=None):
        launcher = os.environ.get("HAFEN_LAUNCHER")
        app_dir = Path(launcher).resolve().parent if launcher else Path(__file__).resolve().parent
        self.components = Path(components) if components is not None else app_dir / "components"
        self.base = Path(base) if base is not None else Path(os.environ["LOCALAPPDATA"]) / "AnchorLoad" / "hoster"
        self.engine = self.base / "engine"
        self.java_root = self.base / f"temurin-{JAVA_VERSION}"

    def ensure(self):
        """Extract bundled components lazily; retain JD's own signed plugin updates."""
        self.base.mkdir(parents=True, exist_ok=True)
        with _install_lock, _lock_file(self.base / "setup.lock"):
            jar = self.engine / "JDownloader.jar"
            java = self.java_root / "bin" / "javaw.exe"
            if not java.is_file():
                from app.hafen.optional_components import find_component
                archive = find_component(self.components, self.base / "components", "temurin-jre.zip", JAVA_SHA256)
                _verify(archive, JAVA_SHA256)
                with tempfile.TemporaryDirectory(dir=self.base) as staging:
                    with zipfile.ZipFile(archive) as bundle:
                        bundle.extractall(staging)
                    candidate = Path(staging) / f"jdk-{JAVA_VERSION}-jre"
                    if not (candidate / "bin" / "javaw.exe").is_file():
                        raise RuntimeError("Die portable Java-Laufzeit ist unvollständig.")
                    candidate.rename(self.java_root)
            if not self.engine.exists():
                from app.hafen.optional_components import find_component
                archive = find_component(self.components, self.base / "components", "jd-engine.zip", ENGINE_SHA256)
                _verify(archive, ENGINE_SHA256)
                with tempfile.TemporaryDirectory(dir=self.base) as staging:
                    candidate = Path(staging) / "engine"
                    with zipfile.ZipFile(archive) as bundle:
                        bundle.extractall(candidate)
                    if not (candidate / "Core.jar").is_file() or not (candidate / "JDownloader.jar").is_file():
                        raise RuntimeError("Das Paket mit den Hoster-Plugins ist unvollständig.")
                    candidate.rename(self.engine)
            if not jar.is_file():
                raise RuntimeError(f"Die Hoster-Laufzeit in {self.engine} ist beschädigt. Bitte das Verzeichnis sichern und neu einrichten.")
            cfg = self.engine / "cfg"
            cfg.mkdir(exist_ok=True)
            extension = Path(__file__).with_name("AnchorLoadQueue.jar")
            # JD scans its bundled extractor first and skips duplicate classpath resources.
            destination = self.engine / "extensions" / "ZAnchorLoadQueue.jar"
            if not destination.is_file() or extension.read_bytes() != destination.read_bytes():
                destination.parent.mkdir(exist_ok=True)
                staged_extension = destination.with_suffix(".new")
                shutil.copyfile(extension, staged_extension)
                staged_extension.replace(destination)
                # The engine rebuilds its extension index on its next startup.
                (self.engine / "tmp" / "extensioncache" / "extensionInfos.json").unlink(missing_ok=True)
            _write_default(cfg / "org.jdownloader.api.RemoteAPIConfig.json", {
                "deprecatedapienabled": False,
                "externinterfaceenabled": False,
            })
            _write_default(cfg / "org.jdownloader.settings.GraphicalUserInterfaceSettings.json", {
                "clipboardmonitored": False,
            })
            _write_default(cfg / "language.json", "de")
        return java, jar

    def _invoke(self, arguments):
        java, jar = self.ensure()
        command = [str(java), "-jar", str(jar), *arguments]
        if len(subprocess.list2cmdline(command)) >= 31000:
            raise ValueError("Diese Linkliste ist zu lang. Bitte in kleineren Gruppen übergeben.")
        process = subprocess.Popen(
            command, cwd=self.engine,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            code = process.wait(timeout=0.4)
        except subprocess.TimeoutExpired:
            return
        if code:
            raise RuntimeError(f"Der Hoster-Manager konnte nicht gestartet werden (Fehler {code}).")

    def open_manager(self):
        """Focus the local plugin window. Account management includes special login flows."""
        self._invoke(["-focus"])

    def _checkedLinks(self, urls):
        if isinstance(urls, str):
            urls = urls.splitlines()
        links = [item.strip() for item in urls if item.strip()]
        if not links:
            raise ValueError("Bitte mindestens einen Hoster-Link eingeben.")
        for link in links:
            parsed = urlsplit(link)
            if parsed.scheme.lower() not in ("http", "https", "ftp") or not parsed.hostname:
                raise ValueError("Hoster-Links müssen mit https://, http:// oder ftp:// beginnen.")
        return links

    def add_links(self, urls):
        links = self._checkedLinks(urls)
        self._invoke(["-focus", "-add-links", *links])

    def collect_links(self, urls):
        """Ask the bundled link grabber to inspect links with auto-start and auto-confirm disabled."""
        links = self._checkedLinks(urls)
        payload = "\n".join(links).encode("utf-8")
        if len(payload) > 1024 * 1024:
            raise RuntimeError("Die Hoster-Linkliste ist zu groß.")
        self._invoke(["-focus"])
        folder = self.engine / "cfg" / "anchorload-queue"
        folder.mkdir(parents=True, exist_ok=True)
        stem = folder / uuid.uuid4().hex
        staging, message, receipt = (stem.with_suffix(f".{suffix}") for suffix in ("tmp", "links", "reply"))
        try:
            staging.write_bytes(payload)
            staging.replace(message)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                try:
                    accepted = receipt.read_text(encoding="ascii")
                except FileNotFoundError:
                    time.sleep(.2)
                    continue
                if accepted == "accepted":
                    return
                raise RuntimeError("Der Hoster-Linksammler hat die Liste abgelehnt.")
            raise RuntimeError("Der Hoster-Linksammler antwortet nicht. Bitte das Plug-in-Fenster beenden und neu öffnen.")
        finally:
            for path in (staging, message, receipt):
                path.unlink(missing_ok=True)

    def add_dlc(self, path):
        source = Path(path).resolve(strict=True)
        if not source.is_file() or source.suffix.lower() != ".dlc" or source.stat().st_size == 0:
            raise ValueError("Bitte eine gültige, nicht leere .dlc-Datei auswählen.")
        inbox = self.base / "Eingang"
        inbox.mkdir(parents=True, exist_ok=True)
        # JDownloader may remove a container after import. Only pass it a private copy.
        staged = inbox / (uuid.uuid4().hex + ".dlc")
        shutil.copyfile(source, staged)
        try:
            self._invoke(["-focus", "-add-container", str(staged)])
        except Exception:
            staged.unlink(missing_ok=True)
            raise
