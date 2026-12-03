"""Discover the isolated interpreter used for DLC and Click’n’Load."""
import sys

from app.config.paths import EXECUTABLE_DIR


def containerPython():
    if sys.platform == "win32" and (EXECUTABLE_DIR / "components" / "dlc").is_dir():
        return (EXECUTABLE_DIR / "runtime" / "python.exe").resolve()
    executable = "python.exe" if sys.platform == "win32" else "bin/python"
    return (EXECUTABLE_DIR / "pyload-runtime" / executable).resolve()
