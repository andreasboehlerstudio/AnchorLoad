"""Keep DLC file records in step with the native download queue."""
from __future__ import annotations

import sqlite3

from loguru import logger
from PySide6.QtCore import QTimer

from app.hafen.package_store import PackageStore
from app.hafen.providers import GOFILE
from app.models.task import TaskStatus


class NativePackageTracker:
    def __init__(self, service, conflicts):
        self._service = service
        self._conflicts = conflicts
        self._store = PackageStore()
        self._known = set()
        self._active = {}
        self._timer = QTimer()
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    def _write(self, operation, *args, **kwargs):
        try:
            operation(*args, **kwargs)
        except (OSError, sqlite3.Error) as error:
            logger.warning("DLC-Paketstatus konnte nicht gespeichert werden: {}", type(error).__name__)

    def start(self):
        restored = self._service.tasks
        associations = []
        for task in restored:
            if task.dlcEntryIds:
                self._known.add(task.taskId)
                self._track(task)
                associations.extend((entry_id, task.taskId, task.dlcConfirmedAt) for entry_id in task.dlcEntryIds)
        if associations:
            self._write(self._store.recover_tasks, associations)
        self._write(self._store.update_tasks, [self._snapshot(t) for t in restored if t.dlcEntryIds])
        self._write(self._store.reconcile_tasks, [t.taskId for t in restored])
        self._service.taskAdded.connect(self._added)
        self._service.taskRemoved.connect(self._removed)
        for signal in (self._service.taskQueued, self._service.taskStarted, self._service.taskPaused,
                       self._service.taskCompleted, self._service.taskFailed):
            signal.connect(self._changed)
        self._conflicts.taskDeclined.connect(self._declined)

    def stop(self):
        self._timer.stop()
        self._tick()

    def _added(self, task):
        if task.dlcEntryIds:
            self._known.add(task.taskId)
            self._write(self._store.bind_tasks, task.dlcEntryIds, task.taskId)
            self._changed(task)

    def _removed(self, task_id):
        if task_id in self._known:
            self._known.discard(task_id)
            self._active.pop(task_id, None)
            self._write(self._store.update_tasks, [], removed_ids=[task_id])
            if not self._active:
                self._timer.stop()

    def _declined(self, task, status):
        if task.dlcEntryIds:
            error = "Die Aufgabe konnte nicht angelegt werden." if status == "failed" else ""
            self._write(self._store.set_state, task.dlcEntryIds, status, error)

    def _changed(self, task):
        if task.taskId in self._known:
            self._track(task)
            self._write(self._store.update_tasks, [self._snapshot(task)])

    def _track(self, task):
        if task.status in (TaskStatus.WAITING, TaskStatus.RUNNING):
            self._active[task.taskId] = task
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._active.pop(task.taskId, None)
            if not self._active:
                self._timer.stop()

    def _tick(self):
        if self._active:
            self._write(self._store.update_tasks, [self._snapshot(t) for t in self._active.values()])

    @staticmethod
    def _snapshot(task):
        received = max(0, task.currentSnapshot()[2])
        total = max(0, task.fileSize)
        status = task.status.name.lower()
        error = "Der Download ist fehlgeschlagen." if task.status == TaskStatus.FAILED else ""
        if getattr(task, "providerName", "") == GOFILE:
            if task.status == TaskStatus.FAILED and task.lastError is not None:
                # GoFile reports user-facing errors without request URLs or credentials.
                error = str(task.lastError)
            elif not task.steps[0].entityOrigin:
                if task.status in (TaskStatus.PAUSED, TaskStatus.WAITING):
                    status = "gofile_queued"
                elif task.status == TaskStatus.RUNNING:
                    status = "gofile_checking"
        if task.status == TaskStatus.COMPLETED and total:
            received = total
        return {
            "task_id": task.taskId,
            "status": status,
            "name": task.name,
            "path": task.outputPath if task.status == TaskStatus.COMPLETED and task.hasOutputFile else "",
            "received": received,
            "total": total,
            "error": error,
        }
