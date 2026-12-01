"""Compile the AnchorLoad extension against the exact JDownloader engine to be shipped."""
import argparse
from pathlib import Path
import os
import subprocess
import tempfile
import zipfile


def build():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--javac", default="javac")
    parser.add_argument("--ecj", type=Path)
    parser.add_argument("--java", default="java")
    args = parser.parse_args()
    engine = args.engine.resolve()
    jars = [engine / "Core.jar", engine / "JDownloader.jar", *sorted((engine / "libs").rglob("*.jar"))]
    source = Path(__file__).with_name("AnchorLoadQueueExtension.java").resolve()
    with tempfile.TemporaryDirectory() as output:
        compiler = [args.java, "-jar", str(args.ecj.resolve()), "-17"] if args.ecj else [args.javac, "--release", "17"]
        subprocess.run([*compiler, "-encoding", "UTF-8", "-classpath", os.pathsep.join(map(str, jars)),
                        "-d", output, str(source)], check=True)
        with zipfile.ZipFile(args.target, "w", zipfile.ZIP_DEFLATED) as jar:
            for member in sorted(Path(output).rglob("*")):
                jar.write(member, member.relative_to(output).as_posix())
            jar.writestr("org/jdownloader/extensions/anchorload/version.dat", "1")


if __name__ == "__main__":
    build()
