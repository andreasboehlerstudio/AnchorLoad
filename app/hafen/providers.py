"""DLC, LinkSnappy and DDownload integration for AnchorLoad. Blocking worker API."""
import http.cookiejar
import json
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from app.hafen.dlc_package import DlcPackage, is_web_url as _web_url, read_package_records


class ProviderError(RuntimeError):
    """A message safe to display without disclosing credentials or source URLs."""


DDOWNLOAD_HOSTS = frozenset({"ddownload.com", "ddl.to", "ddl.ch"})
HOSTER_PAGES = DDOWNLOAD_HOSTS | {"rapidgator.net", "rg.to", "gofile.io", "1fichier.com",
                               "nitroflare.com", "turbobit.net", "katfile.com", "filefactory.com"}


def hostOf(url):
    try:
        return (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")
    except ValueError:
        return ""


class _BlockRedirect(urllib.request.HTTPRedirectHandler):
    # API calls carry credentials and the original file URLs.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _API:
    def __init__(self, base):
        self.base = base
        self.opener = urllib.request.build_opener(
            _BlockRedirect(), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def get(self, endpoint, **query):
        location = self.base + endpoint
        if query:
            location += "?" + urllib.parse.urlencode(query)
        request = urllib.request.Request(location, headers={"Accept": "application/json", "User-Agent": "AnchorLoad/1"})
        try:
            with self.opener.open(request, timeout=30) as reply:
                body = reply.read(2_000_001)
        except urllib.error.HTTPError as error:
            raise ProviderError(f"Der Anbieter hat die Anfrage abgelehnt (HTTP {error.code}).") from None
        except (OSError, ValueError):
            raise ProviderError("Der Anbieter ist nicht erreichbar. Bitte Verbindung prüfen.") from None
        if len(body) > 2_000_000:
            raise ProviderError("Die Antwort des Anbieters ist zu groß.")
        try:
            response = json.loads(body)
        except (ValueError, UnicodeError):
            raise ProviderError("Der Anbieter hat keine gültige API-Antwort geliefert.") from None
        if not isinstance(response, dict):
            raise ProviderError("Der Anbieter hat ein unbekanntes Antwortformat geliefert.")
        return response


class DDownload:
    def __init__(self, api_key):
        self.key = api_key.strip()
        self.api = _API("https://api-v2.ddownload.com/api/")

    def resolve(self, url):
        if not self.key:
            raise ProviderError("Bitte den vollständigen API-Schlüssel deines DDownload-Kontos eingeben.")
        if not _web_url(url):
            raise ProviderError("DDownload benötigt einen gültigen Dateilink.")
        parts = urllib.parse.urlsplit(url)
        if hostOf(url) not in DDOWNLOAD_HOSTS:
            raise ProviderError("Dieses Konto lädt nur Links von DDownload.")
        code = re.match(r"^/(?:(?:vid)?embed(?:mp3)?-|mp3embed-)?([A-Za-z0-9]{12})(?=[/.-]|$)", parts.path)
        if not code:
            raise ProviderError("Dieser DDownload-Link enthält keinen unterstützten Dateicode.")
        result = self.api.get("file/direct_link", file_code=code[1], intent="download", key=self.key)
        record = result.get("result")
        status = str(result.get("status", ""))
        if status != "200" or not isinstance(record, dict) or not _web_url(record.get("url")):
            if status in ("401", "403"):
                raise ProviderError("DDownload verweigert den Zugriff. API-Schlüssel, Ultimate-Status und Kontingent prüfen.")
            if status == "404":
                raise ProviderError("Diese Datei ist bei DDownload nicht verfügbar.")
            raise ProviderError("DDownload hat keinen Downloadlink geliefert. Datei, Konto und Kontingent prüfen.")
        return record["url"]


def _ls_ok(response):
    error = str(response.get("error", "")).lower()
    if str(response.get("status", "")).upper() != "OK" and (response.get("status") or error):
        if "two-factor" in error or "verification" in error:
            raise ProviderError("LinkSnappy verlangt eine Kontobestätigung. Bitte das Konto oder die E-Mail prüfen.")
        if "password" in error or "authentication" in error or "login" in error:
            raise ProviderError("LinkSnappy verlangt gültige Zugangsdaten oder ein Dateipasswort.")
        if "limit" in error or "traffic" in error:
            raise ProviderError("Das LinkSnappy-Kontingent für diesen Download ist erschöpft.")
        raise ProviderError("LinkSnappy hat die Anfrage abgelehnt. Konto, Dateilink und Hosterstatus prüfen.")


class LinkSnappy:
    def __init__(self, username, password):
        self.username, self.password = username.strip(), password
        self.api = _API("https://linksnappy.com/api/")
        self.connected = False

    def resolve(self, url):
        if not self.username or not self.password:
            raise ProviderError("Bitte Benutzername und Passwort des LinkSnappy-Kontos eingeben.")
        if not _web_url(url):
            raise ProviderError("LinkSnappy benötigt einen gültigen HTTP- oder HTTPS-Link.")
        if not self.connected:
            _ls_ok(self.api.get("AUTHENTICATE", username=self.username, password=self.password))
            self.connected = True
        response = self.api.get("linkgen", genLinks=json.dumps({"link": url, "type": ""}))
        _ls_ok(response)
        entries = response.get("links")
        if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
            raise ProviderError("LinkSnappy konnte für diesen Hoster keinen Downloadlink erzeugen.")
        entry = entries[0]
        _ls_ok(entry)
        if not _web_url(entry.get("generated")):
            raise ProviderError("LinkSnappy hat keinen gültigen Downloadlink geliefert.")
        if entry.get("cacheDL") and entry.get("hash"):
            self._wait_for_cache(entry["hash"])
        return entry["generated"]

    def _wait_for_cache(self, cache_id):
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            progress = self.api.get("CACHEDLSTATUS", id=cache_id)
            _ls_ok(progress)
            state = progress.get("return")
            if isinstance(state, dict) and str(state.get("percent")) == "100":
                return
            time.sleep(5)
        raise ProviderError("LinkSnappy bereitet die Datei noch vor. Bitte später erneut versuchen.")


class PyLoadImporter:
    def __init__(self, python_executable):
        self.python = Path(python_executable).resolve()

    def links(self, path):
        return list(dict.fromkeys(file.url for package in self.packages(path) for file in package.files))

    def packages(self, path) -> list[DlcPackage]:
        path = Path(path)
        if path.suffix.lower() != ".dlc" or not path.is_file():
            raise ProviderError("Bitte eine vorhandene .dlc-Datei auswählen.")
        if not 88 < path.stat().st_size <= 16 * 1024 * 1024:
            raise ProviderError("Die DLC-Datei ist leer, beschädigt oder größer als 16 MiB.")
        if not self.python.is_file():
            raise ProviderError("Die mitgelieferte pyLoad-Laufzeit fehlt.")
        worker = Path(__file__).with_name("pyload_worker.py").resolve()
        with tempfile.TemporaryDirectory(prefix="anchorload-dlc-") as temp:
            root = Path(temp)
            copied = root / "container.dlc"
            result = root / "result.json"
            try:
                shutil.copyfile(path, copied)
                proc = subprocess.run(
                    [str(self.python), "-I", "-B", str(worker), str(copied), str(root), str(result)],
                    cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=16, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
                )
                if proc.returncode or not result.is_file():
                    raise ProviderError("Der lokale pyLoad-Importer konnte nicht gestartet werden.")
                payload = json.loads(result.read_text(encoding="utf-8"))
            except subprocess.TimeoutExpired:
                raise ProviderError("Zeitüberschreitung beim DLC-Import. Bitte den Schlüsseldienst später erneut versuchen.") from None
            except (OSError, ValueError):
                raise ProviderError("Der lokale DLC-Import ist fehlgeschlagen.") from None
        if error := payload.get("error"):
            message = {
                "KeyServiceUnavailable": "Der DLC-Schlüsseldienst ist gerade nicht erreichbar. Bitte später erneut versuchen.",
                "KeyRejected": "Der Schlüsseldienst hat keinen gültigen Schlüssel für diese DLC geliefert.",
            }.get(error, "Die DLC-Datei ist beschädigt oder nutzt ein unbekanntes Format.")
            raise ProviderError(message)
        groups = read_package_records(payload, path.stem)
        if not groups:
            raise ProviderError("Der Container enthält keine unterstützten HTTP- oder HTTPS-Links.")
        return groups
