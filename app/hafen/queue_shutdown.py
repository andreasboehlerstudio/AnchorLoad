"""One-shot Windows shutdown after the current download queue finishes."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QMessageBox

from app.hafen.language import ui


def shutdownWindows():
    command = Path(os.environ["SystemRoot"]) / "System32" / "shutdown.exe"
    subprocess.Popen([str(command), "/s", "/t", "0"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


class QueueShutdown(QObject):
    changed = Signal()
    waiting = {"WAITING", "RUNNING"}

    def __init__(self, tasks, hosters, parent=None, *, extracting=lambda: False, clock=monotonic, shutdown=shutdownWindows):
        super().__init__(parent)
        self.tasks = tasks
        self.hosters = hosters
        self.extracting = extracting
        self.clock = clock
        self.shutdown = shutdown
        self.armed = False
        self.tracked = set()
        self.deadline = None
        self.dialog = None
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.check)

    def arm(self):
        self.armed = True
        self.tracked.clear()
        self.timer.start()
        self.check()
        self.changed.emit()

    def cancel(self):
        self.armed = False
        self.tracked.clear()
        self.timer.stop()
        self.dismiss()
        self.changed.emit()

    def dismiss(self):
        self.deadline = None
        if self.dialog is not None:
            self.dialog.hide()
            self.dialog.deleteLater()
            self.dialog = None

    def check(self):
        if not self.armed:
            return
        jobs = {("native", t.taskId): t.status.name for t in self.tasks()}
        live, rows = self.hosters()
        for row in rows:
            if row["list"] == "downloads":
                status = row.get("status")
                jobs["hoster", row["id"]] = ("COMPLETED" if status == "Fertig" else
                                              "PAUSED" if status == "Deaktiviert" else "WAITING")

        self.tracked.update(key for key, value in jobs.items()
                            if value in self.waiting and (key[0] == "native" or live))
        complete = (bool(self.tracked) and all(jobs.get(key) == "COMPLETED" for key in self.tracked)
                    and (live or not any(key[0] == "hoster" for key in self.tracked))
                    and not any(key[0] == "hoster" and status == "WAITING" for key, status in jobs.items()))
        if not complete or self.extracting():
            self.dismiss()
            return

        if self.deadline is None:
            self.deadline = self.clock() + 60
            self.dialog = QMessageBox()
            self.dialog.setWindowTitle(ui("Windows herunterfahren", "Shut down Windows"))
            self.dialog.setIcon(QMessageBox.Icon.Warning)
            self.dialog.setStandardButtons(QMessageBox.StandardButton.Cancel)
            self.dialog.button(QMessageBox.StandardButton.Cancel).setText(ui("Herunterfahren abbrechen", "Cancel shutdown"))
            self.dialog.rejected.connect(self.cancel)
            self.dialog.show()
            self.dialog.raise_()
        remaining = max(0, int(self.deadline - self.clock() + 0.999))
        self.dialog.setText(ui("Downloads fertig. Windows fährt in {0} Sekunden herunter.",
                               "Downloads complete. Windows will shut down in {0} seconds.").format(remaining))
        if remaining == 0:
            self.cancel()
            try:
                self.shutdown()
            except OSError:
                QMessageBox.warning(None, "AnchorLoad", ui("Windows konnte nicht heruntergefahren werden.",
                                                           "Windows could not be shut down."))
