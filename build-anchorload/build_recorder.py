"""Verify the official Spytify release before staging the headless Windows recorder."""
import argparse
import hashlib
import shutil
import urllib.request
import zipfile
from pathlib import Path

VERSION = "2.0.2"
NAME = f"spytify-{VERSION}-windows-amd64"
SHA256 = "a209a9cebfda8ec157a45f9d2a6bc560057c3ecf471b22d2bbe96f7eca57596d"
FILES = ("spytifyd.exe", "spytify-cli.exe", "spytify-tap.exe", "ffmpeg.exe",
         "LICENSE", "ffmpeg-LICENSE.txt", "ffmpeg-README.txt", "README.md")

def install(source, destination):
    if not source.exists():
        url = f"https://github.com/spytify/spytify/releases/download/{VERSION}/{NAME}.zip"
        urllib.request.urlretrieve(url, source)
    if hashlib.sha256(source.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Spytify-Download hat eine unerwartete SHA-256-Prüfsumme.")
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as bundle:
        for name in FILES:
            with bundle.open(f"{NAME}/{name}") as src, (destination / name).open("wb") as target:
                shutil.copyfileobj(src, target)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    install(args.archive, args.destination)
