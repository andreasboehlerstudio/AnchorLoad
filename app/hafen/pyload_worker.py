"""Private process which runs the upstream pyLoad Core and its stock DLC plugin."""
import base64
import json
import sys
from pathlib import Path


def optional_text(node, tag):
    for child in node.childNodes:
        if child.nodeName == tag:
            encoded = "".join(part.data for part in child.childNodes if part.nodeType in (
                part.TEXT_NODE, part.CDATA_SECTION_NODE))
            try:
                return base64.b64decode("".join(encoded.split()), validate=True).decode("utf-8").strip()
            except ValueError:
                return ""
    return ""


def describe_packages(content, parsed):
    """Augment pyLoad's ordered names and links with optional fields from the same parsed DOM."""
    groups = []
    for node, (name, urls) in zip(content.getElementsByTagName("package"), parsed, strict=True):
        files = []
        for file_node, url in zip(node.getElementsByTagName("file"), urls, strict=True):
            size_text = optional_text(file_node, "size")
            # JDownloader represents unknown sizes as zero in the DLC format.
            size = int(size_text) if size_text.isascii() and size_text.isdigit() and len(size_text) <= 19 else None
            files.append({"url": url, "name": optional_text(file_node, "filename"),
                          "size": size if size and size <= (1 << 63) - 1 else None})
        groups.append({"name": name, "files": files})
    return groups


def read_packages(profile, filename):
    from pyload.core import Core
    from pyload.core.datatypes.pyfile import PyFile

    profile = Path(profile).resolve()
    copied_container = Path(filename).resolve()
    core = Core(str(profile / "config"), str(profile / "temp"), str(profile / "storage"))
    # Constructing the core loads its installed plugins. The web server and
    # download scheduler only run when Core.start() is called.
    pyfile = PyFile(core.files, -1, str(copied_container), copied_container.name,
                    0, 0, "", "DLC", -1, -1)
    try:
        pyfile.init_plugin()
        pyfile.plugin.setup()
        from pyload.plugins.containers.DLC import DLCDecrypter

        # The pinned stock plugin discards filename and size at this boundary.
        # Observe its already decrypted XML in this single-use worker, without
        # duplicating crypto, changing any requests, or patching installed files.
        parse = DLCDecrypter._parse_packages
        groups = []

        def capture_metadata(content):
            parsed = parse(content)
            groups.extend(describe_packages(content, parsed))
            return parsed

        DLCDecrypter._parse_packages = staticmethod(capture_metadata)
        try:
            pyfile.plugin.decrypt(pyfile)
        finally:
            DLCDecrypter._parse_packages = staticmethod(parse)
        return groups
    finally:
        pyfile.release()


def read_container(profile, filename):
    return [file["url"] for group in read_packages(profile, filename) for file in group["files"]]


def main():
    filename, profile, result = sys.argv[1:]
    output = Path(result).resolve()
    try:
        groups = read_packages(profile, filename)
        if not any(group["files"] for group in groups):
            raise ValueError("Keine Links im Container.")
        outcome = {"packages": groups}
    except Exception as exc:
        # Upstream exceptions can contain key or link data. Hand back types only.
        outcome = {"error": type(exc).__name__}
    output.write_text(json.dumps(outcome, ensure_ascii=True), encoding="utf-8")


if __name__ == "__main__":
    main()
