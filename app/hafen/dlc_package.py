"""Ordered package and file descriptions for a single imported DLC container."""
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit


def localContainer(value):
    from PySide6.QtCore import QUrl

    uri = QUrl(value)
    if uri.isLocalFile():
        path = Path(uri.toLocalFile())
    elif "://" not in value:
        path = Path(value)
    else:
        return None
    return path if path.suffix.casefold() == ".dlc" else None


@dataclass(slots=True)
class DlcFile:
    url: str
    name: str
    size: int | None = None


@dataclass(slots=True)
class DlcPackage:
    name: str
    files: list[DlcFile]


def is_web_url(value):
    if not isinstance(value, str) or not value or any(char.isspace() for char in value):
        return False
    try:
        parts = urlsplit(value)
        return parts.scheme in ("https", "http") and bool(parts.hostname) and parts.username is None
    except ValueError:
        return False


def read_package_records(payload, container_name):
    """Keep package order and duplicate memberships; accept the previous worker format."""
    records = payload.get("packages")
    if records is None:
        records = [{"name": container_name, "files": payload.get("links", [])}]
    groups = []
    for record in records:
        files = []
        for item in record.get("files", []):
            if isinstance(item, str):
                item = {"url": item}
            url = item.get("url")
            if not is_web_url(url):
                continue
            name = item.get("name")
            if not name:
                parts = urlsplit(url)
                name = unquote(parts.path.rstrip("/").rsplit("/", 1)[-1]) or parts.hostname
            size = item.get("size")
            files.append(DlcFile(url, name, size if type(size) is int and size >= 0 else None))
        if files:
            groups.append(DlcPackage(record.get("name") or container_name, files))
    return groups
