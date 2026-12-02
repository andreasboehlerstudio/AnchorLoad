"""Use the private per-user mailbox of the bundled JDownloader extension."""
import json
import os
from pathlib import Path
import re
import time
from uuid import uuid4


class HosterQueue:
    def __init__(self, base=None):
        profile = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AnchorLoad" / "hoster"
        self.folder = (Path(base) if base is not None else profile) / "engine" / "cfg" / "anchorload-queue"
        self._stamp = None
        self._rows = []
        self._pending = set()

    def read(self):
        try:
            live = abs(time.time() - (self.folder / "heartbeat").stat().st_mtime) < 12
            file = self.folder / "queue.json"
            stat = file.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            if stamp != self._stamp:
                data = json.loads(file.read_bytes())
                if not isinstance(data, list):
                    raise ValueError("Die Hosterliste ist unlesbar.")
                self._rows = [row for row in data if isinstance(row, dict) and row.get("list") in ("collector", "downloads")
                              and re.fullmatch(r"[1-9][0-9]{0,18}", str(row.get("id", "")))]
                self._stamp = stamp
            return live, self._rows
        except (OSError, ValueError):
            return False, self._rows

    def command(self, action, list_name, identity):
        self.commandMany(action, [(list_name, str(identity))])

    def commandMany(self, action, keys):
        if action not in ("start", "pause", "queue") or action == "queue" and any(kind != "collector" for kind, _ in keys):
            raise ValueError("Unbekannte Aktion für die Hosterliste.")
        live, rows = self.read()
        if not live:
            raise ValueError("Der Hoster-Manager muss für diese Aktion laufen.")
        available = {(row["list"], row["id"]) for row in rows}
        if any(key not in available for key in keys):
            raise ValueError("Diese Aufgabe hat die Liste bereits verlassen.")
        for list_name, identity in keys:
            filename = f"{uuid4().hex}.{action}.{list_name}.{identity}.cmd"
            (self.folder / filename).touch(exist_ok=False)
            self._pending.add(filename)

    def command_error(self):
        if self._pending:
            report = self.folder / "last-error"
            try:
                rejected = report.read_text(encoding="ascii")
            except (OSError, UnicodeError):
                rejected = None
            error = rejected in self._pending
            self._pending = {name for name in self._pending if (self.folder / name).is_file()}
            if error:
                return "Der Hoster-Manager konnte die Aktion nicht ausführen."
        return ""
