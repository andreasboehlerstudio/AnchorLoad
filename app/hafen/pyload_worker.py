"""Use the upstream pyLoad DLC decoder with a bounded HTTPS key request."""
import base64
from importlib import import_module
import json
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


KEY_SERVICE = "https://service.jdownloader.org/dlcrypt/service.php"


class KeyServiceUnavailable(Exception):
    pass


class KeyRejected(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class KeyService:
    def load(self, plugin_url):
        # pyLoad supplies the encoded DLC trailer through its legacy URL template.
        key = plugin_url.partition("&data=")[2]
        if not re.fullmatch(r"[A-Za-z0-9+/=]{88}", key):
            raise ValueError("Invalid DLC key block.")
        query = urlencode({"srcType": "dlc", "destType": "pylo", "data": key})
        request = Request(f"{KEY_SERVICE}?{query}", headers={"User-Agent": "AnchorLoad/0.1"})
        try:
            with build_opener(NoRedirect()).open(request, timeout=10) as response:
                body = response.read(8193)
        except HTTPError as exc:
            if exc.code in (400, 404, 422):
                raise KeyRejected from None
            raise KeyServiceUnavailable from None
        except (URLError, OSError):
            raise KeyServiceUnavailable from None
        if len(body) > 8192 or not re.search(br"<rc>\s*[^<]+\s*</rc>", body):
            raise KeyRejected
        return body.decode("ascii", "replace")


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
    component = Path(__file__).resolve().parents[2] / "components" / "dlc"
    if component.is_dir():
        sys.path.insert(0, str(component))
        from anchorload_dlc_decoder import DLCDecrypter
    else:
        # Older Windows packages ship pyLoad's full plugin tree.
        import_module("pyload.core.utils.web.parse")
        from pyload.plugins.containers.DLC import DLCDecrypter

    parse = DLCDecrypter._parse_packages
    groups = []

    def capture_metadata(content):
        parsed = parse(content)
        groups.extend(describe_packages(content, parsed))
        return parsed

    # Keep the stock XML decoder while retaining metadata the plugin drops.
    DLCDecrypter._parse_packages = staticmethod(capture_metadata)
    try:
        DLCDecrypter(KeyService()).decrypt(Path(filename).read_bytes())
    finally:
        DLCDecrypter._parse_packages = staticmethod(parse)
    return groups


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
