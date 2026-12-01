"""Assemble the relocatable CPython runtime for the unmodified pyLoad engine."""
import argparse
import shutil
from pathlib import Path


def build(python_dir, venv, dest):
    dest.mkdir(parents=True, exist_ok=True)
    for pattern in ("python.exe", "pythonw.exe", "*.dll", "LICENSE*"):
        for item in python_dir.glob(pattern):
            shutil.copy2(item, dest)
    shutil.copytree(python_dir / "DLLs", dest / "DLLs", dirs_exist_ok=True)
    shutil.copytree(python_dir / "Lib", dest / "Lib", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("site-packages", "__pycache__", "ensurepip", "idlelib", "turtledemo"))
    shutil.copytree(venv / "Lib" / "site-packages", dest / "Lib" / "site-packages",
                    dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("python_dir", "venv", "dest"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    build(args.python_dir, args.venv, args.dest)
