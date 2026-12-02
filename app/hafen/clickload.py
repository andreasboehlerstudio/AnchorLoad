"""Receive native Click'n'Load 2 link packages over the loopback interface."""
from __future__ import annotations

import asyncio
import base64
import re
import sqlite3
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from app.hafen.dlc_package import is_web_url, read_package_records
from app.services.aria2_rpc import buildHttpResponse, parseHead
from app.services.websocket_stream import readHead

PORT = 9666
MAX_BODY = 512 * 1024
PLAIN = "/flash/add"
ENCRYPTED = "/flash/addcrypted2"
CHECK = frozenset({"/jdcheck.js", "/flash/jdcheck.js"})
HOME = frozenset({"/", "/flash", "/flash/"})
LOCAL_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
KEY = r"[0-9a-fA-F]{32}"
KEY_FUNCTION = re.compile(r"""function\s+f\s*\(\s*\)\s*\{\s*return\s*(['"])(""" + KEY + r""")\1\s*;?\s*\}\s*;?""")


def decodeLinks(form, interpreter):
    script = form.get("jk", "").strip()
    key = form.get("k", "").strip()
    if script:
        match = KEY_FUNCTION.fullmatch(script)
        if not match:
            raise ValueError("Unsupported CNL2 key format.")
        key = match[2]
    if not re.fullmatch(KEY, key):
        raise ValueError("Missing or invalid CNL2 key.")
    encrypted = base64.b64decode("".join(form.get("crypted", "").split()), validate=True)
    if not encrypted or len(encrypted) % 16:
        raise ValueError("Invalid CNL2 ciphertext.")
    result = subprocess.run(
        [str(interpreter), "-I", "-B", str(Path(__file__).with_name("clickload_crypto.py").resolve())],
        input=key.encode("ascii") + b"\n" + encrypted, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=12, check=True,
    )
    plaintext = result.stdout
    pad = plaintext[-1]
    if 1 <= pad <= 16 and plaintext.endswith(bytes([pad]) * pad):
        plaintext = plaintext[:-pad]
    return plaintext.rstrip(b"\x00").decode("utf-8-sig")


class ClickLoad:
    def __init__(self, store, interpreter, received):
        self.store = store
        self.interpreter = interpreter
        self.received = received
        self.receiving = False

    async def handle(self, reader, writer):
        try:
            async with asyncio.timeout(18):
                head = await readHead(reader)
                request = parseHead(head) if head else None
                if request:
                    writer.write(await self._respond(request, reader, writer.get_extra_info("sockname")[1]))
                    await writer.drain()
        except (TimeoutError, ConnectionError):
            return

    async def _respond(self, request, reader, port):
        headers = {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store",
                   "X-Content-Type-Options": "nosniff"}
        try:
            host = urlsplit("//" + request.headers.get("host", ""))
            if (host.hostname not in LOCAL_NAMES or host.port not in (None, port)
                    or host.username is not None or host.path or host.query or host.fragment):
                return buildHttpResponse(403, b"Invalid host.", headers)
        except ValueError:
            return buildHttpResponse(403, b"Invalid host.", headers)
        path, method = request.path, request.method
        if method in ("GET", "HEAD") and path in CHECK:
            headers["Content-Type"] = "application/javascript; charset=utf-8"
            return buildHttpResponse(200, b"var jdownloader=true;" if method == "GET" else b"", headers)
        if method in ("GET", "HEAD") and path in HOME:
            return buildHttpResponse(200, b"JDownloader" if method == "GET" else b"", headers)
        if method == "OPTIONS" and path in (HOME | CHECK | {PLAIN, ENCRYPTED}):
            headers.update({"Access-Control-Allow-Methods": "GET, HEAD, POST, OPTIONS",
                            "Access-Control-Allow-Headers": "Content-Type",
                            "Access-Control-Allow-Private-Network": "true"})
            return buildHttpResponse(204, headers=headers)
        if method != "POST" or path not in (PLAIN, ENCRYPTED):
            return buildHttpResponse(404, headers=headers)
        if self.receiving:
            return buildHttpResponse(429, b"Another package is being imported.", headers)
        if ("transfer-encoding" in request.headers or "content-encoding" in request.headers
                or request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                != "application/x-www-form-urlencoded"):
            return buildHttpResponse(415, b"Expected a URL-encoded form.", headers)
        self.receiving = True
        try:
            length = int(request.headers.get("content-length", "0"))
            if length > MAX_BODY:
                return buildHttpResponse(413, b"Package is too large.", headers)
            if length <= 0:
                raise ValueError("Empty form.")
            body = await reader.readexactly(length)
            fields = parse_qs(body.decode("utf-8"), max_num_fields=24, errors="strict")
            form = {key: values[0] for key, values in fields.items()}
            links = (await asyncio.to_thread(decodeLinks, form, self.interpreter)
                     if path == ENCRYPTED else form.get("urls", ""))
            urls = list(dict.fromkeys(url for line in links.splitlines()
                                     if (url := line.strip()) and not any(ord(c) < 32 for c in url) and is_web_url(url)))
            if not urls:
                raise ValueError("No web links.")
            source = request.headers.get("origin") or form.get("source") or ""
            origin = urlsplit(source).hostname or ""
            label = form.get("package") or form.get("packagename") or ("Click’n’Load · " + origin if origin else "Click’n’Load")
            name = "".join(c for c in label if c.isprintable()).strip()[:160] or "Click’n’Load"
            groups = read_package_records({"links": urls}, "Dateien")
            result = await asyncio.to_thread(self.store.import_container, name, groups)
        except (ValueError, asyncio.IncompleteReadError):
            return buildHttpResponse(400, b"Unrecognized Click'n'Load package.", headers)
        except (OSError, sqlite3.Error, subprocess.SubprocessError):
            return buildHttpResponse(503, b"Click'n'Load import unavailable.", headers)
        finally:
            self.receiving = False
        self.received(result.container_id, len(result.entries))
        return buildHttpResponse(200, b"success", headers)
