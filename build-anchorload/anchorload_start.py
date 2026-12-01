"""Start the portable build and report startup failures from a windowed Python runtime."""

import ctypes
import os
import runpy
import sys
import traceback
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    caller = Path(os.environ.get("HAFEN_CALLER_DIR", root))
    for index, value in enumerate(sys.argv[1:], 1):
        if value.lower().endswith(".dlc") and not Path(value).is_absolute() and "://" not in value:
            sys.argv[index] = str((caller / value).resolve())
    # pythonw.exe may not have a console. Some CLI and logging code expects streams.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    try:
        runpy.run_path(str(root / "Ghost-Downloader-3.py"), run_name="__main__")
    except Exception:
        error = traceback.format_exc()
        path = Path(os.environ.get("LOCALAPPDATA", root)) / "AnchorLoad" / "Startfehler.log"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(error, encoding="utf-8")
            message = f"AnchorLoad konnte nicht starten. Details findest du hier:\n{path}"
        except OSError:
            message = error
        ctypes.windll.user32.MessageBoxW(None, message, "AnchorLoad", 0x10)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
