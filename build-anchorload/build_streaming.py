"""Stage verified Windows streaming tools from their upstream releases."""
import argparse
import hashlib
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
from zipfile import ZipFile


def fetch(url, path, checksum):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == checksum:
        return path
    download = NamedTemporaryFile(dir=path.parent, delete=False)
    staged = Path(download.name)
    try:
        with download, urlopen(url, timeout=60) as response:
            shutil.copyfileobj(response, download)
        if hashlib.sha256(staged.read_bytes()).hexdigest() != checksum:
            raise ValueError(f"SHA-256 mismatch for {path.name}")
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
    return path


def copyMembers(archive, target, members):
    target.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive) as source:
        for name in members:
            with source.open(name) as original, (target / name).open("wb") as staged:
                shutil.copyfileobj(original, staged)


def install(cache, destination):
    ffmpeg = fetch(
        "https://github.com/XiaoYouChR/Ghost-Downloader-FFmpeg/releases/download/8.1.2.2/ffmpeg-win64.zip",
        cache / "ffmpeg-win64.zip",
        "6264717f9da1f0117ce93c76c6e7a3dc126f57428b54931fb62fdc9edfc3b32a",
    )
    name = "N_m3u8DL-RE_v0.6.0-beta_win-x64_20260629.zip"
    stream = fetch(
        f"https://github.com/nilaoda/N_m3u8DL-RE/releases/download/v0.6.0-beta/{name}",
        cache / name,
        "3825fd42ee502f98a9378f6fdddb2f7822709f521806214f466db6935c950f1a",
    )
    copyMembers(ffmpeg, destination / "ffmpeg", ("ffmpeg.exe", "ffprobe.exe", "VERSION"))
    copyMembers(stream, destination / "m3u8", ("N_m3u8DL-RE.exe",))
    notices = Path(__file__).with_name("streaming-licenses")
    for folder in ("ffmpeg", "m3u8"):
        shutil.copy2(notices / f"{folder}.txt", destination / folder / "LICENSE.txt")
    shutil.copy2(notices / "ffmpeg-gplv3.txt", destination / "ffmpeg" / "GPL-3.0.txt")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    install(args.cache, args.destination)
