from __future__ import annotations

from app.hafen.language import ui

import re
from PySide6.QtCore import QTime
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QPlainTextEdit, QSpinBox, QTimeEdit,
)

from app.config.cfg import cfg
from app.hafen.host_rules import HostRules


class HostSettings(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Hosterlimits und Zeitfenster")
        self.setMinimumWidth(440)
        rules = HostRules.load(cfg.hostRules.value)
        form = QFormLayout(self)
        self.limit = QSpinBox()
        self.limit.setRange(0, 10)
        self.limit.setSpecialValueText("Kein Zusatzlimit")
        self.limit.setValue(rules.limit)
        form.addRow(ui("Downloads je Hoster", 'Downloads per host'), self.limit)
        self.hosts = QPlainTextEdit()
        self.hosts.setPlaceholderText("ddownload.com = 2")
        self.hosts.setMaximumHeight(110)
        self.hosts.setPlainText("\n".join(f"{host} = {limit}" for host, limit in rules.overrides.items()))
        form.addRow("Ausnahmen (Host = Limit)", self.hosts)
        self.window = QCheckBox(ui("Tägliches Zeitfenster verwenden", 'Use a daily download window'))
        self.window.setChecked(rules.window)
        form.addRow(self.window)
        self.start = QTimeEdit(QTime(rules.start // 60, rules.start % 60))
        self.end = QTimeEdit(QTime(rules.end // 60, rules.end % 60))
        for field in (self.start, self.end):
            field.setDisplayFormat("HH:mm")
            field.setEnabled(rules.window)
            self.window.toggled.connect(field.setEnabled)
        form.addRow("Beginn (Ortszeit)", self.start)
        form.addRow("Ende (Ortszeit)", self.end)
        hint = QLabel(ui("Gleiche Zeiten erlauben Downloads rund um die Uhr. Fortsetzbare native Downloads "
                      "pausieren am Ende des Zeitfensters automatisch. Laufende Einzelstreams dürfen abschließen.", 'Matching times allow downloads all day. Resumable tasks pause at the end of the window. Active single streams may finish.'))
        hint.setWordWrap(True)
        form.addRow(hint)
        self.error = QLabel()
        self.error.setWordWrap(True)
        form.addRow(self.error)
        buttons = QDialogButtonBox()
        buttons.addButton(ui("Speichern", 'Save'), QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Abbrechen", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def save(self):
        overrides = {}
        for line in self.hosts.toPlainText().splitlines():
            if not line.strip():
                continue
            match = re.fullmatch(r"\s*([a-z0-9][a-z0-9.\-]*)\s*=\s*(10|[1-9])\s*", line, re.I)
            if not match:
                self.error.setText(ui("Jede Zeile benötigt einen Hostnamen und ein Limit zwischen 1 und 10.", 'Each line needs a host name and a limit from 1 to 10.'))
                return
            host = match[1].casefold().rstrip(".").removeprefix("www.")
            if not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label) for label in host.split(".")):
                self.error.setText(ui("Bitte einen gültigen Hostnamen eingeben.", 'Enter a valid host name.'))
                return
            overrides[host] = int(match[2])
        def minute(field):
            value = field.time()
            return value.hour() * 60 + value.minute()
        cfg.set(cfg.hostRules, dict(limit=self.limit.value(), overrides=overrides, window=self.window.isChecked(),
                                    start=minute(self.start), end=minute(self.end)))
        self.accept()
