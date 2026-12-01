"""Windows application-audio capture using the bundled Spytify command-line backend."""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QProcess, QProcessEnvironment, QStandardPaths, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget
from qfluentwidgets import BodyLabel, CaptionLabel, PrimaryPushButton, PushButton, SubtitleLabel, TitleLabel

from app.config.paths import EXECUTABLE_DIR

CONTENT = r"(track|album|playlist|episode|show):([A-Za-z0-9]{22})"
KEYS = {"track": "Titel", "album": "Album", "playlist": "Playlist", "episode": "Folge", "show": "Podcast"}


def spotify_target(value):
    """Return a canonical desktop URI, or an official short link for Spotify to expand."""
    value = value.strip()
    if value.startswith("spotify:"):
        match = re.fullmatch(CONTENT, value[8:])
        return value if match else None
    try:
        parts = urlsplit(value)
        if parts.scheme != "https" or parts.username or parts.password or parts.port is not None:
            return None
        if parts.hostname == "spotify.link" and re.fullmatch(r"/[A-Za-z0-9_-]+/?", parts.path):
            return "https://spotify.link" + parts.path
        if parts.hostname != "open.spotify.com":
            return None
    except ValueError:
        return None
    match = re.fullmatch(r"/(?:intl-[A-Za-z-]+/)?(track|album|playlist|episode|show)/([A-Za-z0-9]{22})/?", parts.path)
    return f"spotify:{match[1]}:{match[2]}" if match else None


def recorder_options(folder, fmt, single):
    settings = {"output.dir": str(folder), "encode.format": fmt, "privacy.bug_tracker": "false",
                "recorder.duplicates": "suffix", "output.playlist": "true"}
    args = ["--once", "--serve", "--wait-target", "90s", "--idle-exit", "90s"]
    for key, value in settings.items():
        args.extend(["--set", f"{key}={value}"])
    return args + (["--single-track"] if single else [])


class RecordingPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.binaries = (EXECUTABLE_DIR / "components" / "spytify").resolve()
        self.process = QProcess(self)
        self.command = QProcess(self)
        self.session = None
        self.position = 0
        self.saved = 0
        self.recording = False
        self.stopping = False
        self.current_title = ""
        self.last_error = ""
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.updateEvents)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.processError)
        self.process.readyReadStandardError.connect(self.readError)
        self.process.readyReadStandardOutput.connect(self.process.readAllStandardOutput)
        self.command.finished.connect(self.commandResult)
        QApplication.instance().aboutToQuit.connect(self.closeRecorder)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 26, 30, 24)
        layout.setSpacing(12)
        layout.addWidget(TitleLabel("Musikaufnahme"))
        hint = BodyLabel("Spotify auf diesem Gerät abspielen und die Wiedergabe als Audiodateien speichern.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addSpacing(8)
        layout.addWidget(SubtitleLabel("Wiedergabe"))
        row = QHBoxLayout()
        self.link = QLineEdit()
        self.link.setPlaceholderText("Spotify-Teillink für Titel, Album oder Playlist (optional)")
        row.addWidget(self.link, 1)
        self.open = PushButton("In Spotify öffnen")
        self.open.clicked.connect(self.openSpotify)
        row.addWidget(self.open)
        layout.addLayout(row)
        layout.addWidget(SubtitleLabel("Aufnahme"))
        row = QHBoxLayout()
        self.format = QComboBox()
        self.format.addItems(["MP3", "FLAC", "AAC", "WAV"])
        row.addWidget(QLabel("Format"))
        row.addWidget(self.format)
        row.addSpacing(10)
        row.addWidget(QLabel("Speicherort"))
        self.folder = QLineEdit(str(Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation)) / "AnchorLoad"))
        row.addWidget(self.folder, 1)
        self.choose = PushButton("Wählen …")
        self.choose.clicked.connect(self.chooseFolder)
        row.addWidget(self.choose)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.start = PrimaryPushButton("Aufnahme starten")
        self.start.clicked.connect(self.startRecording)
        self.stop = PushButton("Nach diesem Titel stoppen")
        self.stop.clicked.connect(self.stopRecording)
        self.abort = PushButton("Sofort stoppen")
        self.abort.clicked.connect(self.abortRecording)
        for button in (self.start, self.stop, self.abort):
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        self.status = BodyLabel("Bereit. Öffne den Titel, starte die Aufnahme und drücke in Spotify auf Wiedergabe.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.counter = CaptionLabel("")
        layout.addWidget(self.counter)
        layout.addStretch()
        self.setControls(False)

    def setControls(self, active):
        for control in (self.start, self.choose, self.format, self.folder, self.link, self.open):
            control.setEnabled(not active)
        self.stop.setEnabled(active)
        self.abort.setEnabled(active)

    def chooseFolder(self):
        folder = QFileDialog.getExistingDirectory(self, "Aufnahmen speichern", self.folder.text())
        if folder:
            self.folder.setText(folder)

    def openSpotify(self):
        route = spotify_target(self.link.text()) if self.link.text().strip() else "spotify:"
        if not route:
            self.status.setText("Bitte einen Spotify-Teillink oder eine Spotify-URI eingeben.")
            return False
        if not QDesktopServices.openUrl(QUrl(route)):
            self.status.setText("Die Spotify-Desktop-App konnte nicht geöffnet werden. Prüfe die Installation.")
            return False
        self.status.setText("Spotify wurde angefordert. Für die Aufnahme den Titel in der Desktop-App abspielen.")
        return True

    def startRecording(self):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        target = spotify_target(self.link.text()) if self.link.text().strip() else ""
        if target is None:
            self.status.setText("Der Link gehört zu keinem unterstützten Spotify-Inhalt.")
            return
        if not (self.binaries / "spytifyd.exe").is_file():
            self.status.setText("Die Aufnahme-Komponente ist in der vollständigen Windows-Ausgabe enthalten.")
            return
        if not self.folder.text().strip():
            self.status.setText("Bitte einen Speicherort auswählen.")
            return
        folder = Path(self.folder.text()).expanduser().resolve()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            self.session = tempfile.TemporaryDirectory(prefix="al-rec-")
        except OSError:
            self.status.setText("Aufnahmeordner konnte nicht angelegt werden.")
            return
        work = Path(self.session.name)
        env = QProcessEnvironment.systemEnvironment()
        for key, value in {"SPYTIFY_TARGET_PROCESS":"Spotify", "SPYTIFY_SOCKET":"session.sock",
                           "SPYTIFY_CONFIG": str(work / "recorder.toml"), "LOCALAPPDATA": str(work),
                           "SPYTIFY_FFMPEG": str(self.binaries / "ffmpeg.exe"),
                           "SPYTIFY_TAP": str(self.binaries / "spytify-tap.exe")}.items():
            env.insert(key, value)
        for process in (self.process, self.command):
            process.setWorkingDirectory(str(work))
            process.setProcessEnvironment(env)
        self.saved = self.position = 0
        self.recording = self.stopping = False
        self.last_error = self.current_title = ""
        self.counter.clear()
        self.setControls(True)
        self.status.setText("Warte auf die Spotify-Desktop-App. Starte die Wiedergabe auf diesem Gerät.")
        args = recorder_options(folder, self.format.currentText().lower(), target.startswith(("spotify:track:", "spotify:episode:")))
        args += ["--events", str(work / "events.jsonl")]
        self.process.start(str(self.binaries / "spytifyd.exe"), args)
        self.timer.start()

    def updateEvents(self):
        if not self.session:
            return
        try:
            with (Path(self.session.name) / "events.jsonl").open("rb") as stream:
                stream.seek(self.position)
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    self.position += len(line)
                    event = json.loads(line)
                    params = event.get("params") or {}
                    kind = event.get("method")
                    if kind == "session.state":
                        self.recording = params.get("state") not in {"idle", "stopped"}
                    elif kind == "track.started":
                        track = params.get("track", params)
                        self.current_title = " – ".join(str(track.get(k) or "") for k in ("artist", "title")).strip(" –")
                    elif kind == "track.finished":
                        self.saved += 1
        except (OSError, ValueError):
            return
        if self.recording and not self.stopping:
            self.status.setText(f"Aufnahme läuft · {self.current_title}" if self.current_title else "Aufnahme bereit. Warte auf die Wiedergabe.")
        self.counter.setText(f"Gespeicherte Titel: {self.saved}")

    def stopRecording(self):
        self.stopping = True
        self.stop.setEnabled(False)
        self.status.setText("Aufnahme endet nach diesem Titel.")
        if self.recording:
            self.command.start(str(self.binaries / "spytify-cli.exe"), ["stop"])
        else:
            self.process.kill()

    def abortRecording(self):
        self.stopping = True
        self.status.setText("Aufnahme wird beendet.")
        if self.command.state() == QProcess.ProcessState.NotRunning and self.recording:
            self.command.start(str(self.binaries / "spytify-cli.exe"), ["stop", "--now"])
        else:
            self.process.kill()

    def commandResult(self, code, _kind):
        if code and self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Der Rekorder konnte den Stopp noch nicht bestätigen. Du kannst sofort stoppen.")

    def readError(self):
        lines = bytes(self.process.readAllStandardError()).decode("utf-8", "replace").splitlines()
        if lines:
            self.last_error = lines[-1][-260:]

    def processError(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.finished(1, None)

    def finished(self, code, _kind):
        self.timer.stop()
        self.updateEvents()
        self.setControls(False)
        self.status.setText("Aufnahme beendet." if not code or self.stopping else
                            "Aufnahme konnte nicht abgeschlossen werden. " + (self.last_error or "Prüfe, ob Spotify auf diesem PC läuft."))
        if self.session and self.command.state() == QProcess.ProcessState.NotRunning:
            self.session.cleanup()
            self.session = None

    def closeRecorder(self):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.abortRecording()
            if not self.process.waitForFinished(1800):
                self.process.kill()
                self.process.waitForFinished(1000)
