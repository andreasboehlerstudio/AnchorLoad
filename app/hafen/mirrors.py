"""Dialog for adding a single verified mirror download to the native queue."""
from app.hafen.language import ui
from pathlib import Path
from urllib.parse import unquote, urlsplit

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QVBoxLayout)

from app.config.cfg import currentOutputFolder
from app.hafen.mirror_task import create_mirror_task
from app.models.task import TaskError
from app.platform.filesystem import toSafeFilename


class MirrorDialog(QDialog):
    def __init__(self, add_task, parent):
        super().__init__(parent)
        self.add_task = add_task
        self.setWindowTitle("Spiegel-Download")
        self.resize(550, 360)
        layout = QVBoxLayout(self)
        intro = QLabel(ui("Gib die direkten Dateilinks in der gewünschten Reihenfolge ein. "
                       "Bei einem Übertragungs- oder Prüffehler versucht AnchorLoad den nächsten Spiegel.", 'Enter direct file URLs in the order you want to try them. AnchorLoad uses the next mirror if the transfer or checksum fails.'))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        layout.addLayout(form)
        self.sources = QPlainTextEdit()
        self.sources.setPlaceholderText("Ein HTTP- oder HTTPS-Dateilink pro Zeile")
        form.addRow("Spiegel", self.sources)
        self.digest = QLineEdit()
        self.digest.setPlaceholderText("SHA-256 vom Anbieter der Originaldatei")
        form.addRow("Erwarteter SHA-256", self.digest)
        self.destination = QLineEdit()
        self.destination.setPlaceholderText(ui("Vollständiger Pfad zur neuen Datei", 'Full path of the new file'))
        browse = QPushButton(ui("Auswählen …", 'Browse …'))
        browse.clicked.connect(self.choose_file)
        destination_row = QHBoxLayout()
        destination_row.addWidget(self.destination, 1)
        destination_row.addWidget(browse)
        form.addRow("Zieldatei", destination_row)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Download starten")
        buttons.button(QDialogButtonBox.Cancel).setText("Abbrechen")
        buttons.accepted.connect(self.submit)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def choose_file(self):
        lines = self.sources.toPlainText().strip().splitlines()
        try:
            suggestion = unquote(urlsplit(lines[0]).path).rsplit("/", 1)[-1] if lines else ""
        except ValueError:
            suggestion = ""
        suggested_path = Path(currentOutputFolder()) / toSafeFilename(suggestion, fallback="download.bin")
        path, _ = QFileDialog.getSaveFileName(self, ui("Neue Zieldatei wählen", 'Choose a new destination file'),
                                              self.destination.text().strip() or str(suggested_path))
        if path:
            self.destination.setText(path)

    def submit(self):
        try:
            task = create_mirror_task(self.sources.toPlainText().splitlines(), self.digest.text(),
                                      self.destination.text().strip())
            self.add_task(task)
        except (ValueError, TaskError, OSError) as exc:
            self.message.setText(str(exc))
            return
        self.accept()


def open_mirror_dialog(parent):
    window = parent.window()
    dialog = MirrorDialog(window._taskService.add, window)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        window.showTasks()
