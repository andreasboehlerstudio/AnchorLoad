"""Local daily download window and per-origin concurrency limits."""
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit


@dataclass(frozen=True)
class HostRules:
    limit: int = 0
    overrides: dict = field(default_factory=dict)
    window: bool = False
    start: int = 0
    end: int = 0

    @classmethod
    def load(cls, data):
        if not isinstance(data, dict):
            return cls()
        def number(value, maximum):
            return value if type(value) is int and 0 <= value <= maximum else 0
        overrides = data.get("overrides", {})
        return cls(number(data.get("limit"), 10),
                   {k.lower(): v for k, v in overrides.items()
                    if isinstance(k, str) and k and number(v, 10)} if isinstance(overrides, dict) else {},
                   data.get("window") is True, number(data.get("start"), 1439), number(data.get("end"), 1439))

    def is_open(self, minute=None):
        if not self.window or self.start == self.end:
            return True
        if minute is None:
            now = datetime.now()
            minute = now.hour * 60 + now.minute
        if self.start < self.end:
            return self.start <= minute < self.end
        return minute >= self.start or minute < self.end

    def host(self, url):
        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").rstrip(".").removeprefix("www.")
            if parts.scheme not in {"http", "https", "ftp", "ftps"}:
                return ""
        except ValueError:
            return ""
        # A rule for example.org covers its subdomains as one host.
        labels = host.split(".")
        for i in range(len(labels)):
            suffix = ".".join(labels[i:])
            if suffix in self.overrides:
                return suffix
        return host
