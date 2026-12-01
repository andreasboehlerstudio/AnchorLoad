"""Install optional release assets for the compact Windows distribution."""
import hashlib
import os
import tempfile
import urllib.request
from pathlib import Path


RELEASE = "https://github.com/andreasboehlerstudio/AnchorLoad/releases/download/v0.1.0/"


def find_component(bundled, cache, name, checksum):
    source = Path(bundled) / name
    if source.is_file():
        return source
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / name
    if target.is_file():
        with target.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == checksum:
                return target
    request = urllib.request.Request(RELEASE + name, headers={"User-Agent": "AnchorLoad/0.1"})
    partial = None
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            with tempfile.NamedTemporaryFile(dir=cache, delete=False) as dest:
                partial = Path(dest.name)
                total = 0
                digest = hashlib.sha256()
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > 300 * 1024 * 1024:
                        raise RuntimeError("Die optionale Komponente überschreitet die erwartete Größe.")
                    digest.update(chunk)
                    dest.write(chunk)
        if digest.hexdigest() != checksum:
            raise RuntimeError(f"Die Prüfsumme von {name} stimmt nicht.")
        os.replace(partial, target)
        return target
    except OSError as exc:
        raise RuntimeError(f"{name} konnte nicht geladen werden. Internetverbindung prüfen oder die Vollversion entpacken.") from exc
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)
