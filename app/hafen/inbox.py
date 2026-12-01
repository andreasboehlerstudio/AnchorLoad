from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QIcon
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget,
)
from qfluentwidgets import BodyLabel, CaptionLabel, FluentIcon, PrimaryPushButton, PushButton, SubtitleLabel, TitleLabel, isDarkTheme, qconfig

from app.config.paths import EXECUTABLE_DIR
from app.hafen.accounts import Accounts

ICON = Path(__file__).with_name("hafen.ico")
DIRECT = "Direktdownload"
DDE = "DDownload"
SNAPPY = "LinkSnappy"
PLUGINS = "JDownloader-Plug-ins"


def localContainer(value):
    uri = QUrl(value)
    if uri.isLocalFile():
        path = Path(uri.toLocalFile())
    elif "://" not in value:
        path = Path(value)
    else:
        return None
    return path if path.suffix.casefold() == ".dlc" else None


def linkBatches(urls):
    """Reserve room for the Windows JVM launcher and its quoting overhead."""
    batch = []
    length = 0
    for url in urls:
        units = len(url.encode("utf-16-le")) // 2 + 3
        if batch and length + units > 16000:
            yield batch
            batch, length = [], 0
        batch.append(url)
        length += units
    if batch:
        yield batch


class AccountDialog(QDialog):
    def __init__(self, accounts, provider, parent):
        super().__init__(parent)
        self.setWindowTitle("Downloadkonten")
        self.setMinimumWidth(410)
        self.accounts = accounts
        layout = QFormLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        self.provider = QComboBox()
        self.provider.addItems([DDE, SNAPPY])
        self.provider.setCurrentText(provider if provider in (DDE, SNAPPY) else DDE)
        self.user = QLineEdit()
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.userLabel = QLabel("Benutzername")
        self.secretLabel = QLabel()
        layout.addRow("Dienst", self.provider)
        layout.addRow(self.userLabel, self.user)
        layout.addRow(self.secretLabel, self.secret)
        note = CaptionLabel("Gespeichert in der Windows-Anmeldeinformationsverwaltung."
                            if sys.platform == "win32" else "Für diese Sitzung gespeichert.")
        note.setWordWrap(True)
        layout.addRow(note)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addRow(self.status)
        buttons = QDialogButtonBox()
        save = buttons.addButton("Speichern", QDialogButtonBox.ButtonRole.AcceptRole)
        remove = buttons.addButton("Entfernen", QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton("Schließen", QDialogButtonBox.ButtonRole.RejectRole)
        layout.addRow(buttons)
        self.provider.currentTextChanged.connect(self.load)
        save.clicked.connect(self.save)
        remove.clicked.connect(self.remove)
        buttons.rejected.connect(self.reject)
        self.load(self.provider.currentText())

    def load(self, service):
        self.userLabel.setVisible(service == SNAPPY)
        self.user.setVisible(service == SNAPPY)
        self.secretLabel.setText("Passwort" if service == SNAPPY else "API-Schlüssel")
        self.user.clear()
        self.secret.clear()
        try:
            user, secret = self.accounts.load(service)
        except Exception:
            self.status.setText("Der Zugangsspeicher konnte nicht geöffnet werden.")
            return
        self.user.setText(user)
        self.secret.setText(secret)
        self.status.setText("Zugangsdaten hinterlegt." if secret else "")

    def save(self):
        service = self.provider.currentText()
        if not self.secret.text() or (service == SNAPPY and not self.user.text().strip()):
            self.status.setText("Bitte die Zugangsdaten vollständig eingeben.")
            return
        try:
            self.accounts.save(service, self.user.text().strip(), self.secret.text())
        except Exception:
            self.status.setText("Die Zugangsdaten konnten nicht gespeichert werden.")
            return
        self.accept()

    def remove(self):
        try:
            self.accounts.remove(self.provider.currentText())
        except Exception:
            self.status.setText("Der Zugang konnte nicht entfernt werden.")
            return
        self.load(self.provider.currentText())


class Inbox(QScrollArea):
    def __init__(self, runner, addDirect, parent=None, *, packageStore=None, showPackages=None, showRecorder=None):
        super().__init__(parent)
        self.runner = runner
        self.addDirect = addDirect
        self.packageStore = packageStore
        self.showPackages = showPackages
        self.showRecorder = showRecorder
        self.accounts = Accounts()
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self._initWidget()
        self._initLayout()
        self._bind()
        self.applyColors()
        qconfig.themeChangedFinished.connect(self.applyColors)

    def _initWidget(self):
        self.content = QWidget()
        self.content.setObjectName("inboxContent")
        self.setWidget(self.content)
        self.title = TitleLabel("Link-Eingang")
        self.logo = QSvgWidget()
        self.logo.setFixedSize(191, 39)
        self.logo.setAccessibleName("AnchorLoad")
        self.source = QPlainTextEdit()
        self.source.setPlaceholderText("Links einfügen, jeweils einen pro Zeile …")
        self.source.setMinimumHeight(98)
        self.source.setMaximumHeight(190)
        self.source.setAccessibleName("Links für den Download")
        self.choose = PushButton(FluentIcon.FOLDER_ADD, "DLC öffnen …")
        self.groupLinks = PushButton("Links gruppieren …")
        self.mirrors = PushButton("Spiegelserver …")
        self.accountButton = PushButton(FluentIcon.PEOPLE, "Konten …")
        self.pluginsButton = PushButton("Plug-in-Fenster öffnen")
        self.method = QComboBox()
        self.method.addItems([DIRECT, SNAPPY, DDE, PLUGINS])
        self.method.setAccessibleName("Download über")
        self.submit = PrimaryPushButton("Downloads vorbereiten")
        self.status = BodyLabel("")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.hint = CaptionLabel("")
        self.hint.setWordWrap(True)

    def _initLayout(self):
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(24, 18, 24, 20)
        layout.setSpacing(10)
        banner = QFrame()
        banner.setObjectName("inboxBanner")
        banner.setFixedHeight(86)
        row = QHBoxLayout(banner)
        row.setContentsMargins(22, 14, 18, 14)
        row.addWidget(self.logo)
        row.addStretch()
        row.addWidget(self.accountButton)
        layout.addWidget(banner)
        layout.addSpacing(4)
        composer = QFrame()
        composer.setObjectName("composeCard")
        form = QVBoxLayout(composer)
        form.setContentsMargins(18, 13, 18, 16)
        form.setSpacing(9)
        form.addWidget(self.title)
        form.addWidget(self.source)
        controls = QHBoxLayout()
        controls.addWidget(self.choose)
        controls.addWidget(self.groupLinks)
        controls.addWidget(self.mirrors)
        controls.addStretch()
        controls.addWidget(BodyLabel("Download über"))
        controls.addWidget(self.method)
        form.addLayout(controls)
        action = QHBoxLayout()
        action.addWidget(self.hint, 1)
        action.addWidget(self.submit)
        form.addLayout(action)
        layout.addWidget(composer)
        layout.addWidget(self.status)
        layout.addSpacing(10)
        layout.addWidget(SubtitleLabel("Hoster-Plug-ins"))
        helpText = CaptionLabel("Weitere Hoster- und Multihoster-Konten sowie deren Downloads verwaltest du im Plug-in-Fenster.")
        helpText.setWordWrap(True)
        layout.addWidget(helpText)
        layout.addWidget(self.pluginsButton, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()

    def _bind(self):
        self.choose.clicked.connect(self.chooseFile)
        self.groupLinks.clicked.connect(self.groupPastedLinks)
        self.mirrors.clicked.connect(self.openMirrors)
        self.submit.clicked.connect(self.prepare)
        self.pluginsButton.clicked.connect(self.openPlugins)
        self.accountButton.clicked.connect(lambda: self.openAccounts(self.method.currentText()))
        self.method.currentTextChanged.connect(self.methodChanged)
        self.methodChanged(self.method.currentText())

    def applyColors(self, *_):
        dark = isDarkTheme()
        background, field, text, line = (("#14232A", "#203038", "#FFF6E6", "#506169") if dark
                                        else ("#F3F4F1", "#FFFFFF", "#10242C", "#A7B2B0"))
        self.logo.load(str(Path(__file__).with_name("lockup-light.svg")))
        banner = Path(__file__).with_name("harbor-banner.jpg").as_posix()
        self.setStyleSheet(
            f"QWidget#inboxContent {{ background: {background}; }}"
            f"QFrame#inboxBanner {{ border-image: url(\"{banner}\") 0 0 0 0 stretch stretch; background-color: #10242C; border-radius: 9px; }}"
            f"QFrame#composeCard {{ background: {field}; border: 1px solid {line}; border-radius: 9px; }}"
            f"QWidget#inboxContent QLabel {{ color: {text}; background: transparent; }}"
            f"QPlainTextEdit, QComboBox {{ background: {field}; color: {text}; border: 1px solid {line};"
            "border-radius: 6px; padding: 8px; selection-background-color: #22746D; selection-color: white; }"
            f"QComboBox QAbstractItemView {{ background: {field}; color: {text}; }}"
        )

    def methodChanged(self, method):
        self.hint.setText({
            DIRECT: "Dateilinks, Torrents und Medien mit der Download-Engine öffnen.",
            SNAPPY: "Unterstützte Hosterlinks mit deinem LinkSnappy-Konto auflösen.",
            DDE: "DDownload-Links mit deinem persönlichen API-Schlüssel laden.",
            PLUGINS: "Die ausgewählten Links an den Linksammler der mitgelieferten JDownloader-Engine geben.",
        }[method])

    def addInput(self, values):
        entries = [v.strip() for v in self.source.toPlainText().splitlines() if v.strip()]
        self.source.setPlainText("\n".join(dict.fromkeys(entries + list(values))))

    def run(self, fn, done, message, failed=None):
        self.status.setText(message)
        controls = (self.submit, self.choose, self.groupLinks, self.pluginsButton, self.method, self.accountButton, self.source)
        for control in controls:
            control.setEnabled(False)

        def finish(result):
            for control in controls:
                control.setEnabled(True)
            ok, value = result
            if ok:
                done(value)
            else:
                self.status.setText(value)
                if failed:
                    failed(value)

        def execute():
            try:
                return True, fn()
            except Exception as exc:
                # Provider modules supply safe errors; never log auth or signed URLs.
                if type(exc).__name__ in ("ProviderError", "BridgeError", "RuntimeError", "JDBridgeError", "RuntimeUnavailable"):
                    return False, str(exc)
                return False, "Der Vorgang ist fehlgeschlagen. Prüfe Verbindung, Zugang und Laufzeitdateien."

        self.runner.submit(asyncio.to_thread(execute), done=finish, owner=self)

    def chooseFile(self):
        files, _ = QFileDialog.getOpenFileNames(self, "DLC-Dateien öffnen", "", "DLC-Linkcontainer (*.dlc *.DLC)")
        if files:
            self.importFiles([Path(f) for f in files])

    def groupPastedLinks(self):
        from app.hafen.dlc_package import is_web_url, read_package_records
        urls = list(dict.fromkeys(line.strip() for line in self.source.toPlainText().splitlines() if line.strip()))
        if not urls or any(not is_web_url(url) for url in urls):
            self.status.setText("Für ein eigenes Paket HTTP- oder HTTPS-Dateilinks einfügen, einen pro Zeile.")
            self.source.setFocus()
            return
        name, ok = QInputDialog.getText(self.window(), "Links gruppieren", "Paketname")
        if not ok or not name.strip():
            return
        groups = read_package_records({"links": urls}, "Dateien")
        try:
            result = self.packageStore.import_container(name.strip(), groups)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        except (OSError, sqlite3.Error):
            self.status.setText("Das Paket konnte nicht gespeichert werden.")
            return
        self.source.clear()
        self.status.setText(f"{len(urls)} Links als Paket gespeichert.")
        self.showPackages(result.container_id)

    def openMirrors(self):
        from app.hafen.mirrors import open_mirror_dialog
        open_mirror_dialog(self)

    def importFiles(self, files):
        if not self.choose.isEnabled():
            self.addInput([str(f) for f in files])
            return
        from app.hafen.providers import PyLoadImporter
        interpreter = EXECUTABLE_DIR / "pyload-runtime" / ("python.exe" if sys.platform == "win32" else "bin/python")
        def read():
            importer = PyLoadImporter(interpreter)
            containers, failures = [], []
            for path in files:
                try:
                    packages = importer.packages(path)
                    result = self.packageStore.import_container(path.name, packages)
                    containers.append(result.container_id)
                except Exception as exc:
                    failures.append(f"{path.name}: {exc}")
            return containers, failures
        def loaded(result):
            containers, failures = result
            self.status.setText("\n".join([f"Importiert: {len(containers)} DLC-Container.", *failures]))
            if containers and self.showPackages:
                self.showPackages(containers[0])
                if failures:
                    QMessageBox.warning(self.window(), "DLC-Import", "\n".join(failures))
        self.run(read, loaded, "DLC wird mit der lokalen pyLoad-Engine gelesen …")

    def preparePackage(self, entries):
        if not entries:
            return
        if not self.submit.isEnabled():
            QMessageBox.information(self.window(), "DLC-Pakete", "Ein Auftrag wird gerade vorbereitet.")
            return
        methods = [DIRECT, SNAPPY, DDE, PLUGINS]
        method, accepted = QInputDialog.getItem(
            self.window(), "DLC-Dateien vorbereiten", f"{len(entries)} Dateien herunterladen über",
            methods, methods.index(self.method.currentText()), False,
        )
        if not accepted:
            return
        self.method.setCurrentText(method)
        ids_by_url = {}
        for entry in entries:
            ids_by_url.setdefault(entry.url, []).append(entry.entry_id)
        if method == DIRECT:
            self.addDirect(list(ids_by_url), ids_by_url)
            return
        account = None if method == PLUGINS else self.providerAccount(method)
        if method != PLUGINS and account is None:
            return
        pending = {entry.entry_id for entry in entries}
        self.packageStore.set_state(list(pending), "resolving")

        def finish_state(ids, status, message=""):
            self.packageStore.set_state(ids, status, message)
            pending.difference_update(ids)

        def resolve():
            from app.hafen.providers import ProviderError
            if method == PLUGINS:
                from app.hafen.jdbridge import Runtime
                runtime = Runtime()
                for batch in linkBatches(ids_by_url):
                    runtime.add_links(batch)
                    finish_state([key for url in batch for key in ids_by_url[url]], "handed_off")
                return {}
            prepared = {}
            for url, ids in ids_by_url.items():
                try:
                    final_url = account.resolve(url)
                except ProviderError as exc:
                    finish_state(ids, "failed", str(exc))
                else:
                    prepared[url] = (method, final_url)
            return prepared

        def prepared(mapping):
            if mapping:
                self.addDirect(list(mapping), {url: ids_by_url[url] for url in mapping}, providerLinks=mapping)
            if self.showPackages:
                self.showPackages()

        def failed(message):
            if pending:
                finish_state(list(pending), "failed", message)
            QMessageBox.warning(self.window(), "DLC-Dateien vorbereiten", message)

        self.run(resolve, prepared, f"{method} bereitet {len(entries)} Dateien vor …", failed)

    def openAccounts(self, method):
        return AccountDialog(self.accounts, method, self).exec() == QDialog.DialogCode.Accepted

    def providerAccount(self, method):
        from app.hafen.providers import DDownload, LinkSnappy
        try:
            user, secret = self.accounts.load(method)
            if not secret:
                if not self.openAccounts(method):
                    return None
                user, secret = self.accounts.load(method)
        except Exception:
            QMessageBox.warning(self.window(), "Downloadkonten", "Der Zugangsspeicher konnte nicht geöffnet werden.")
            return None
        return DDownload(secret) if method == DDE else LinkSnappy(user, secret)

    def openPlugins(self):
        from app.hafen.jdbridge import Runtime
        self.run(lambda: Runtime().open_manager(), lambda _: self.status.setText("Plug-in-Fenster angefordert."),
                 "Plug-in-Engine wird gestartet …")

    def prepare(self):
        from app.hafen.providers import ProviderError
        entries = list(dict.fromkeys(v.strip() for v in self.source.toPlainText().splitlines() if v.strip()))
        if not entries:
            self.status.setText("Füge zuerst einen Link ein oder öffne eine DLC-Datei.")
            self.source.setFocus()
            return
        method = self.method.currentText()
        if len(entries) == 1 and self.showRecorder:
            from app.hafen.recording import spotify_target
            if spotify_target(entries[0]):
                self.showRecorder(entries[0])
                return
        containers = [(v, localContainer(v)) for v in entries]
        if method != PLUGINS and any(path for _, path in containers):
            self.source.setPlainText("\n".join(v for v, path in containers if path is None))
            self.importFiles([path for _, path in containers if path])
            return
        if method == DIRECT:
            self.addDirect(entries)
            return
        if method == PLUGINS:
            from app.hafen.jdbridge import Runtime
            def submit():
                runtime = Runtime()
                urls = [v for v, path in containers if path is None]
                for batch in linkBatches(urls):
                    runtime.add_links(batch)
                for _, path in containers:
                    if path is not None:
                        runtime.add_dlc(path)
            self.run(submit, lambda _: self.status.setText("An den Plug-in-Linksammler übergeben. Dort kannst du die Downloads starten."),
                     "Übergabe an die Plug-in-Engine …")
            return
        account = self.providerAccount(method)
        if account is None:
            return
        def resolve():
            resolved, failed, messages = {}, [], []
            for index, value in enumerate(entries, 1):
                try:
                    resolved[value] = (method, account.resolve(value))
                except ProviderError as exc:
                    failed.append(value)
                    messages.append(f"Link {index}: {exc}")
            return resolved, failed, messages
        def resolved(result):
            links, failed, messages = result
            self.source.setPlainText("\n".join(failed))
            self.status.setText("\n".join([f"{len(links)} Links vorbereitet.", *messages]))
            if links:
                self.addDirect(list(links), providerLinks=links)
        self.run(resolve, resolved, f"{method} bereitet die Links vor …")
