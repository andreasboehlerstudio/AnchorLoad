"""Private per-profile record of DLC container membership and confirmed transfers."""
from __future__ import annotations

import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4


MAX_FILES = 10_000
RETRYABLE = ("imported", "failed", "cancelled", "removed", "interrupted")
STATES = frozenset((*RETRYABLE, "resolving", "prepared", "handed_off",
                    "gofile_queued", "gofile_checking",
                    "waiting", "running", "paused", "completed"))


@dataclass(frozen=True)
class Entry:
    entry_id: str
    package_id: str
    url: str
    name: str
    size: int | None
    status: str = "imported"
    received: int = 0
    error: str = ""
    task_id: str | None = None


@dataclass(frozen=True)
class ImportResult:
    container_id: str
    entries: list[Entry]


@dataclass(frozen=True)
class QueueEntry:
    container_id: str
    container_name: str
    package_name: str
    extraction: str
    entry: Entry


@dataclass(frozen=True)
class Summary:
    key: str
    name: str
    count: int
    finished: int
    failed: int
    running: int
    ready: int
    known: int
    total: int
    received: int
    state: str


SCHEMA = """
CREATE TABLE IF NOT EXISTS containers (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS packages (
 id TEXT PRIMARY KEY, container_id TEXT NOT NULL REFERENCES containers(id), name TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS package_parent ON packages(container_id);
CREATE TABLE IF NOT EXISTS entries (
 id TEXT PRIMARY KEY, package_id TEXT NOT NULL REFERENCES packages(id),
 url TEXT NOT NULL, name TEXT NOT NULL, size INTEGER, received INTEGER NOT NULL DEFAULT 0,
 status TEXT NOT NULL DEFAULT 'imported', error TEXT NOT NULL DEFAULT '',
 task_id TEXT, prepared_at REAL
);
CREATE INDEX IF NOT EXISTS entry_parent ON entries(package_id);
CREATE INDEX IF NOT EXISTS entry_task ON entries(task_id) WHERE task_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS completed_files (
 entry_id TEXT PRIMARY KEY REFERENCES entries(id), path TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS package_extraction (
 package_id TEXT PRIMARY KEY REFERENCES packages(id),
 state TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', has_password INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS changes (rev INTEGER NOT NULL);
INSERT INTO changes SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM changes);
"""
ENTRY_FIELDS = "e.id AS entry_id, e.package_id, e.url, e.name, e.size, e.status, e.received, e.error, e.task_id"
TOTALS = f"""
 COUNT(e.id) AS count, SUM(e.status='completed') AS finished, SUM(e.status='failed') AS failed,
 SUM(e.status IN ('running','gofile_checking')) AS running, COUNT(e.size) AS known,
 SUM(e.status IN ({",".join(repr(s) for s in RETRYABLE)})) AS ready,
 TOTAL(e.size) AS total,
 TOTAL(CASE WHEN e.size IS NOT NULL THEN MIN(e.size, e.received) ELSE 0 END) AS received,
 CASE WHEN MIN(e.status)=MAX(e.status) THEN MIN(e.status) ELSE 'mixed' END AS state
"""


def _value(obj, key, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def _size(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 2**63 - 1 else None


def _fallback_name(url):
    try:
        parts = urlsplit(url)
        return unquote(parts.path.rstrip("/").rsplit("/", 1)[-1]) or parts.hostname or "Datei"
    except ValueError:
        return "Datei"


class PackageStore:
    def __init__(self, path=None):
        if path is None:
            from app.config.paths import APP_DATA_DIR
            path = APP_DATA_DIR / "dlc-packages.sqlite3"
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @contextmanager
    def _write(self):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db
            if db.total_changes:
                db.execute("UPDATE changes SET rev=rev+1")

    def revision(self):
        with closing(self._connect()) as db:
            return db.execute("SELECT rev FROM changes").fetchone()[0]

    def import_container(self, name, packages):
        container_id = uuid4().hex
        package_rows = []
        entries = []
        for package in packages:
            package_id = uuid4().hex
            package_name = str(_value(package, "name") or f"Paket {len(package_rows) + 1}")
            before = len(entries)
            for file in _value(package, "files", ()):
                url = str(_value(file, "url") or "").strip()
                if not url:
                    raise ValueError("Eine Datei im DLC enthält keinen Link.")
                if len(entries) >= MAX_FILES:
                    raise ValueError(f"Der Container enthält über {MAX_FILES:,} Dateien.".replace(",", "."))
                entries.append(Entry(uuid4().hex, package_id, url, str(_value(file, "name") or _fallback_name(url)),
                                     _size(_value(file, "size"))))
            if len(entries) > before:
                package_rows.append((package_id, container_id, package_name))
        if not entries:
            raise ValueError("Der Container enthält keine Dateien.")
        with self._write() as db:
            db.execute("INSERT INTO containers VALUES (?,?)", (container_id, str(name)))
            db.executemany("INSERT INTO packages VALUES (?,?,?)", package_rows)
            db.executemany("INSERT INTO entries(id,package_id,url,name,size) VALUES (?,?,?,?,?)",
                           ((e.entry_id, e.package_id, e.url, e.name, e.size) for e in entries))
        return ImportResult(container_id, entries)

    def set_state(self, entry_ids, status, error=""):
        status = status.lower()
        if status not in STATES:
            raise ValueError(f"Unbekannter Paketstatus: {status}")
        if isinstance(entry_ids, str):
            entry_ids = [entry_ids]
        now = time.time() if status == "prepared" else None
        with self._write() as db:
            db.executemany(
                """UPDATE entries SET status=?,error=?,prepared_at=?,
                   task_id=CASE WHEN ? IN ('resolving','prepared','handed_off') THEN NULL ELSE task_id END,
                   received=CASE WHEN ? IN ('resolving','prepared') THEN 0 ELSE received END
                   WHERE id=?""",
                ((status, str(error or "")[:2048], now, status, status, item) for item in entry_ids),
            )

    def bind_task(self, entry_id, task_id):
        self.bind_tasks([entry_id], task_id)

    def bind_tasks(self, entry_ids, task_id):
        if not task_id:
            raise ValueError("Dem Download fehlt seine Aufgaben-ID.")
        with self._write() as db:
            db.executemany("UPDATE entries SET task_id=?,status='waiting',error='' WHERE id=? AND task_id IS NOT ?",
                           ((task_id, entry_id, task_id) for entry_id in entry_ids))

    def recover_task(self, entry_id, task_id, created_at):
        return bool(self.recover_tasks([(entry_id, task_id, created_at)]))

    def recover_tasks(self, associations):
        with self._write() as db:
            return db.executemany("""UPDATE entries SET task_id=?,status='waiting',error=''
                WHERE id=? AND status='prepared' AND task_id IS NULL AND prepared_at<=?""",
                ((task, entry, stamp) for entry, task, stamp in associations)).rowcount

    @staticmethod
    def _removed(db, task_ids):
        db.executemany("""UPDATE entries SET task_id=NULL, status=CASE WHEN status='completed' THEN status ELSE 'removed' END,
            error='' WHERE task_id=?""", ((task_id,) for task_id in task_ids))

    def reconcile_tasks(self, existing_task_ids):
        existing = set(existing_task_ids)
        with self._write() as db:
            stored = {r[0] for r in db.execute("SELECT DISTINCT task_id FROM entries WHERE task_id IS NOT NULL")}
            self._removed(db, stored - existing)
            db.execute("""UPDATE entries SET status='interrupted',error=''
                WHERE task_id IS NULL AND status IN ('resolving','prepared')""")

    def update_tasks(self, snapshots, removed_ids=()):
        records = []
        for snap in snapshots:
            task_id = _value(snap, "task_id")
            status = _value(snap, "status", "")
            status = getattr(status, "name", status).lower()
            if not task_id or status not in STATES:
                continue
            total = _size(_value(snap, "total"))
            received = _size(_value(snap, "received")) or 0
            total = total if total else received if status == "completed" and received else None
            records.append({"task": task_id, "status": status, "total": total, "received": received,
                            "name": _value(snap, "name") or None, "error": str(_value(snap, "error") or "")[:2048],
                            "path": (_value(snap, "path") or "") if status == "completed" else ""})
        if not records and not removed_ids:
            return
        with self._write() as db:
            db.executemany("""
                UPDATE entries SET status=:status, error=:error, name=COALESCE(:name,name),
                    received=CASE WHEN :status='completed' THEN COALESCE(:total,size,:received) ELSE :received END,
                    size=COALESCE(:total,size)
                WHERE task_id=:task AND (status IS NOT :status OR error IS NOT :error
                    OR name IS NOT COALESCE(:name,name) OR size IS NOT COALESCE(:total,size)
                    OR received IS NOT CASE WHEN :status='completed' THEN COALESCE(:total,size,:received) ELSE :received END)
            """, records)
            db.executemany("""INSERT INTO completed_files(entry_id,path)
                SELECT id,:path FROM entries WHERE task_id=:task AND :path <> ''
                ON CONFLICT(entry_id) DO UPDATE SET path=excluded.path WHERE path<>excluded.path
            """, (record for record in records if record["path"]))
            self._removed(db, removed_ids)

    def extraction_statuses(self, container_id):
        with closing(self._connect()) as db:
            return {row["package_id"]: (row["state"], row["detail"]) for row in db.execute(
                "SELECT a.* FROM package_extraction a JOIN packages p ON p.id=a.package_id WHERE p.container_id=?",
                (container_id,),
            )}

    def extraction_state(self, package_id):
        with closing(self._connect()) as db:
            row = db.execute("SELECT state FROM package_extraction WHERE package_id=?", (package_id,)).fetchone()
            return row[0] if row else ""

    def configure_extraction(self, package_id, enabled, has_password=False):
        with self._write() as db:
            if enabled:
                db.execute("""INSERT INTO package_extraction(package_id,state,has_password) VALUES (?, 'waiting', ?)
                    ON CONFLICT(package_id) DO UPDATE SET state='waiting',detail='',has_password=excluded.has_password
                    WHERE state NOT IN ('running','completed')""", (package_id, has_password))
            else:
                db.execute("DELETE FROM package_extraction WHERE package_id=? AND state <> 'running'", (package_id,))

    def claim_extraction(self):
        with self._write() as db:
            row = db.execute("""SELECT a.package_id, a.has_password FROM package_extraction a WHERE a.state='waiting'
                AND NOT EXISTS (SELECT 1 FROM entries e WHERE e.package_id=a.package_id AND e.status<>'completed')
                ORDER BY a.rowid LIMIT 1""").fetchone()
            if row is None:
                return None
            package_id = row[0]
            paths = [r[0] for r in db.execute("""SELECT f.path FROM entries e
                LEFT JOIN completed_files f ON f.entry_id=e.id WHERE e.package_id=? ORDER BY e.rowid""", (package_id,))]
            db.execute("UPDATE package_extraction SET state='running', detail='' WHERE package_id=?", (package_id,))
            return package_id, paths, bool(row[1])

    def finish_extraction(self, package_id, state, detail=""):
        with self._write() as db:
            db.execute("UPDATE package_extraction SET state=?,detail=? WHERE package_id=? AND state='running'",
                       (state, detail[:2048], package_id))

    def recover_extractions(self):
        with self._write() as db:
            db.execute("UPDATE package_extraction SET state='interrupted' WHERE state='running'")

    def summaries(self, container_id=None, failed_only=False):
        top = container_id is None
        group = "c" if top else "p"
        sql = f"""SELECT {group}.id AS key, {group}.name, {TOTALS}
                  FROM containers c JOIN packages p ON c.id=p.container_id JOIN entries e ON p.id=e.package_id"""
        if not top:
            sql += " WHERE c.id=?"
        sql += f" GROUP BY {group}.id"
        if failed_only:
            sql += " HAVING SUM(e.status='failed')>0"
        sql += f" ORDER BY {group}.rowid " + ("DESC" if top else "ASC")
        with closing(self._connect()) as db:
            return [Summary(**(dict(r) | {"total": int(r["total"]), "received": int(r["received"])}))
                    for r in db.execute(sql, () if top else (container_id,))]

    def files(self, package_id, failed_only=False, limit=250):
        sql = f"SELECT {ENTRY_FIELDS} FROM entries e WHERE e.package_id=?"
        if failed_only:
            sql += " AND e.status='failed'"
        with closing(self._connect()) as db:
            return [Entry(**dict(r)) for r in db.execute(sql + " ORDER BY e.rowid LIMIT ?", (package_id, int(limit)))]

    def queue_entries(self):
        sql = f"""SELECT c.id, c.name, p.name, COALESCE(a.state,''), {ENTRY_FIELDS}
                  FROM containers c JOIN packages p ON p.container_id=c.id
                   JOIN entries e ON e.package_id=p.id
                   LEFT JOIN package_extraction a ON a.package_id=p.id
                  ORDER BY c.rowid DESC, p.rowid, e.rowid"""
        with closing(self._connect()) as db:
            return [QueueEntry(*row[:4], Entry(*row[4:])) for row in db.execute(sql)]

    def actionable(self, kind, key, failed_only=False):
        column = {"container": "p.container_id", "package": "p.id", "file": "e.id"}[kind]
        statuses = ("failed",) if failed_only else RETRYABLE
        placeholders = ",".join("?" * len(statuses))
        sql = f"""SELECT {ENTRY_FIELDS} FROM packages p JOIN entries e ON p.id=e.package_id
                  WHERE {column}=? AND e.status IN ({placeholders}) ORDER BY p.rowid,e.rowid"""
        with closing(self._connect()) as db:
            return [Entry(**dict(r)) for r in db.execute(sql, (key, *statuses))]
