import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication

from app.hafen.package_store import PackageStore
from app.hafen.task_tracking import NativePackageTracker
from app.models.task import Task, TaskStatus
from app.services.task_draft import TaskDraft
from app.signal import BoundSignal


class NativeTrackingTests(unittest.TestCase):
    def setUp(self):
        self.qt = QCoreApplication.instance() or QCoreApplication([])
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.store = PackageStore(self.folder / "packages.db")
        svc_signals = ("taskAdded", "taskRemoved", "taskQueued", "taskStarted", "taskPaused", "taskCompleted", "taskFailed")
        self.service = SimpleNamespace(tasks=[], **{name: BoundSignal() for name in svc_signals})
        self.conflicts = SimpleNamespace(taskDeclined=BoundSignal())
        with patch("app.hafen.task_tracking.PackageStore", return_value=self.store):
            self.tracker = NativePackageTracker(self.service, self.conflicts)
        self.addCleanup(self.tracker.stop)
        self.url = "https://provider.invalid/file"
        self.entries = self.store.import_container("Dateien", [
            {"name": name, "files": [{"url": self.url, "name": name}]} for name in ("Datei A", "Datei B")
        ]).entries
        self.ids = [entry.entry_id for entry in self.entries]
        self.task = Task(name="resolved.bin", url=self.url, packId="http", outputFolder=self.folder, fileSize=42)
        self.draft = TaskDraft(SimpleNamespace(submit=self.submitted, cancel=lambda work: None),
                               SimpleNamespace(parse=lambda options: None), self.add_task)
        self.draft.setBaseOptions({"outputFolder": str(self.folder)})
        self.draft.packageStateChanged.connect(self.store.set_state)

    def submitted(self, coroutine, done, failed, item):
        self.finish_parse = lambda: done(self.task, item=item)
        return "pending"

    def add_task(self, task, auto_start):
        self.service.tasks.append(task)
        task.status = TaskStatus.PAUSED
        self.service.taskAdded.emit(task)
        return True

    def current(self):
        return [self.store.files(entry.package_id)[0] for entry in self.entries]

    def test_confirm_before_probe_binds_both_members_and_survives_removal(self):
        self.tracker.start()
        self.draft.setUrls([self.url])
        self.draft.attachPackageEntries({self.url: self.ids})
        self.draft.confirm(autoStart=False)
        self.assertTrue(all(entry.task_id is None and entry.status == "prepared" for entry in self.current()))
        with patch("app.services.task_draft.saveLastOutputFolder"):
            self.finish_parse()
        self.assertEqual(self.task.toDict()["dlcEntryIds"], self.ids)
        self.assertTrue(all(entry.task_id == self.task.taskId and entry.status == "paused" for entry in self.current()))
        self.task.status = TaskStatus.COMPLETED
        self.service.taskCompleted.emit(self.task)
        self.service.taskRemoved.emit(self.task.taskId)
        self.assertTrue(all(entry.task_id is None and entry.status == "completed" and entry.received == 42
                            for entry in self.current()))

    def test_abandoned_and_declined_entries_remain_retryable(self):
        self.tracker.start()
        self.draft.setUrls([self.url])
        self.draft.attachPackageEntries({self.url: self.ids})
        self.draft.clear()
        self.assertTrue(all(entry.status == "cancelled" for entry in self.current()))
        self.store.set_state(self.ids, "prepared")
        self.task.dlcEntryIds = self.ids
        self.conflicts.taskDeclined.emit(self.task, "cancelled")
        self.assertTrue(all(entry.status == "cancelled" and entry.task_id is None for entry in self.current()))

    def test_restored_task_recovers_only_the_confirmed_attempt(self):
        import time
        self.store.set_state(self.ids[0], "prepared")
        self.task.dlcEntryIds = self.ids
        self.task.dlcConfirmedAt = time.time()
        self.task.status = TaskStatus.PAUSED
        self.store.set_state(self.ids[1], "resolving")
        self.service.tasks.append(self.task)
        self.tracker.start()
        one, two = self.current()
        self.assertEqual((one.task_id, one.status), (self.task.taskId, "paused"))
        self.assertEqual((two.task_id, two.status), (None, "interrupted"))
