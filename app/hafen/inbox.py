from __future__ import annotations

from app.hafen.language import ui

import asyncio
import sqlite3
import sys
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget,
)
from qfluentwidgets import BodyLabel, CaptionLabel, FluentIcon, PrimaryPushButton, PushButton, SubtitleLabel, TitleLabel, isDarkTheme, qconfig

from app.config.constants import ANCHORLOAD_ICON as ICON
from app.hafen.container_runtime import containerPython
from app.hafen.dlc_package import localContainer
from app.hafen.accounts import Accounts
from app.hafen.providers import GOFILE, gofileCode

DIRECT = "Direktdownload"
DDE = "DDownload"
SNAPPY = "LinkSnappy"
PLUGINS = "JDownloader-Plug-ins"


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
        self.setWindowTitle(ui("Downloadkonten", 'Download accounts'))
        self.setMinimumWidth(410)
        self.accounts = accounts
        layout = QFormLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        self.provider = QComboBox()
        self.provider.addItems([DDE, SNAPPY, GOFILE])
        self.provider.setCurrentText(provider if provider in (DDE, SNAPPY, GOFILE) else DDE)
        self.user = QLineEdit()
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.userLabel = QLabel(ui("Benutzername", 'Username'))
        self.secretLabel = QLabel()
        layout.addRow("Dienst", self.provider)
        layout.addRow(self.userLabel, self.user)
        layout.addRow(self.secretLabel, self.secret)
        note = CaptionLabel(ui("Gespeichert in der Windows-Anmeldeinformationsverwaltung.", 'Stored in Windows Credential Manager.')
                            if sys.platform == "win32" else ui("Für diese Sitzung gespeichert.", 'Saved for this session.'))
        note.setWordWrap(True)
        layout.addRow(note)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addRow(self.status)
        buttons = QDialogButtonBox()
        save = buttons.addButton(ui("Speichern", 'Save'), QDialogButtonBox.ButtonRole.AcceptRole)
        remove = buttons.addButton(ui("Entfernen", 'Remove'), QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(ui("Schließen", 'Close'), QDialogButtonBox.ButtonRole.RejectRole)
        layout.addRow(buttons)
        self.provider.currentTextChanged.connect(self.load)
        save.clicked.connect(self.save)
        remove.clicked.connect(self.remove)
        buttons.rejected.connect(self.reject)
        self.load(self.provider.currentText())

    def load(self, service):
        self.userLabel.setVisible(service == SNAPPY)
        self.user.setVisible(service == SNAPPY)
        labels = {SNAPPY: ui("Passwort", 'Password'), DDE: ui("API-Schlüssel", 'API key'),
                  GOFILE: ui("Premium-API-Token", "Premium API token")}
        self.secretLabel.setText(labels[service])
        self.user.clear()
        self.secret.clear()
        try:
            user, secret = self.accounts.load(service)
        except Exception:
            self.status.setText(ui("Der Zugangsspeicher konnte nicht geöffnet werden.", 'The credential store could not be opened.'))
            return
        self.user.setText(user)
        self.secret.setText(secret)
        self.status.setText(ui("Zugangsdaten hinterlegt.", 'Credentials saved.') if secret else "")

    def save(self):
        service = self.provider.currentText()
        if not self.secret.text() or (service == SNAPPY and not self.user.text().strip()):
            self.status.setText(ui("Bitte die Zugangsdaten vollständig eingeben.", 'Enter all required credentials.'))
            return
        try:
            self.accounts.save(service, self.user.text().strip(), self.secret.text())
        except Exception:
            self.status.setText(ui("Die Zugangsdaten konnten nicht gespeichert werden.", 'Could not save credentials.'))
            return
        self.accept()

    def remove(self):
        try:
            self.accounts.remove(self.provider.currentText())
        except Exception:
            self.status.setText(ui("Der Zugang konnte nicht entfernt werden.", 'Could not remove credentials.'))
            return
        self.load(self.provider.currentText())


class Inbox(QScrollArea):
    clickLoadReceived = Signal(str, int)

    def __init__(self, runner, addDirect, parent=None, *, packageStore=None, showPackages=None, showRecorder=None, showTasks=None):
        super().__init__(parent)
        self.runner = runner
        self.addDirect = addDirect
        self.packageStore = packageStore
        self.showPackages = showPackages
        self.showRecorder = showRecorder
        self.showTasks = showTasks
        self.accounts = Accounts()
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self._initWidget()
        self._initLayout()
        self._bind()
        self._initClickLoad()
        self.applyColors()
        qconfig.themeChangedFinished.connect(self.applyColors)

    def _initWidget(self):
        self.content = QWidget()
        self.content.setObjectName("inboxContent")
        self.setWidget(self.content)
        self.title = TitleLabel(ui("Link-Eingang", 'Inbox'))
        self.logo = QSvgWidget()
        self.logo.setFixedSize(191, 39)
        self.logo.setAccessibleName("AnchorLoad")
        self.source = QPlainTextEdit()
        self.source.setPlaceholderText(ui("Links einfügen, jeweils einen pro Zeile …", 'Paste one link per line …'))
        self.source.setMinimumHeight(98)
        self.source.setMaximumHeight(190)
        self.source.setAccessibleName(ui("Links für den Download", 'Download links'))
        self.choose = PushButton(FluentIcon.FOLDER_ADD, ui("DLC öffnen …", 'Open DLC …'))
        self.groupLinks = PushButton(ui("Links gruppieren …", 'Group links …'))
        self.mirrors = PushButton(ui("Spiegelserver …", 'Mirrors …'))
        self.accountButton = PushButton(FluentIcon.PEOPLE, ui("Konten …", 'Accounts …'))
        self.clickLoadButton = PushButton(ui("Click’n’Load aktivieren", 'Enable Click’n’Load'))
        self.pluginsButton = PushButton(ui("Plug-in-Fenster öffnen", 'Open plug-in manager'))
        self.method = QComboBox()
        for key in (DIRECT, GOFILE, SNAPPY, DDE, PLUGINS):
            self.method.addItem(self.methodLabel(key), key)
        self.method.setAccessibleName(ui("Download über", 'Download method'))
        self.submit = PrimaryPushButton(ui("Downloads vorbereiten", 'Prepare downloads'))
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
        row.addWidget(self.clickLoadButton)
        row.addWidget(self.accountButton)
        layout.addWidget(banner)
        layout.addSpacing(4)
        composer = QFrame()
        composer.setObjectName("composeCard")
        form = QVBoxLayout(composer)
        form.setContentsMargins(18, 13, 18, 16)
        form.setSpacing(9)
        form.addWidget(self.title)
        form.addWidget(self.status)
        form.addWidget(self.source)
        controls = QHBoxLayout()
        controls.addWidget(self.choose)
        controls.addWidget(self.groupLinks)
        controls.addWidget(self.mirrors)
        controls.addStretch()
        form.addLayout(controls)
        methods = QHBoxLayout()
        methods.addWidget(BodyLabel(ui("Download über", "Download method")))
        methods.addWidget(self.method)
        methods.addStretch()
        form.addLayout(methods)
        action = QHBoxLayout()
        action.addWidget(self.hint, 1)
        action.addWidget(self.submit)
        form.addLayout(action)
        layout.addWidget(composer)
        layout.addSpacing(10)
        layout.addWidget(SubtitleLabel(ui("Hoster-Plug-ins", 'Hoster plug-ins')))
        helpText = CaptionLabel(ui("Weitere Hoster- und Multihoster-Konten sowie deren Downloads verwaltest du im Plug-in-Fenster.", 'Use the plug-in manager for additional hosts and accounts.'))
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
        self.accountButton.clicked.connect(lambda: self.openAccounts(self.method.currentData()))
        self.method.currentIndexChanged.connect(lambda: self.methodChanged(self.method.currentData()))
        self.methodChanged(self.method.currentData())

    @staticmethod
    def methodLabel(method):
        return {DIRECT: ui("Direktdownload", "Direct download"),
                PLUGINS: ui("JDownloader-Plug-ins", "JDownloader plug-ins")}.get(method, method)

    def chooseMethod(self, title, prompt, methods, selected):
        names = {self.methodLabel(method): method for method in methods}
        choice, accepted = QInputDialog.getItem(self.window(), title, prompt, list(names), methods.index(selected), False)
        return names.get(choice, choice) if accepted else None

    def _initClickLoad(self):
        from qfluentwidgets import ConfigItem
        from app.hafen.clickload import ClickLoad, PORT
        from app.services.port_listener import PortListener

        receiver = ClickLoad(self.packageStore, containerPython(), self.clickLoadReceived.emit)
        enabled = ConfigItem("ClickLoad", "Enabled", False)
        listener = self._clickLoadListener = PortListener(
            self.runner, receiver.handle, isEnabled=enabled, port=ConfigItem("ClickLoad", "Port", PORT),
        )
        def toggle():
            enabled.value = not enabled.value
            if not enabled.value:
                self.status.setText(ui("Click’n’Load ist aus.", 'Click’n’Load is off.'))

        self.clickLoadButton.clicked.connect(toggle)
        listener.stateChanged.connect(self._showClickLoadStatus, owner=self)
        self.clickLoadReceived.connect(self._onClickLoadReceived)
        listener.start()

    def closeClickLoad(self):
        self._clickLoadListener.stop()

    def _showClickLoadStatus(self, state):
        from app.services.port_listener import ListenStatus

        self.clickLoadButton.setEnabled(state.status != ListenStatus.STARTING)
        if state.status == ListenStatus.LISTENING:
            self.clickLoadButton.setText(ui("Click’n’Load deaktivieren", 'Disable Click’n’Load'))
            self.status.setText(ui("Click’n’Load bereit. Öffne den Button im Browser. Übergebene Links erscheinen unter Pakete.", 'Click’n’Load is ready. Click the website button to see the links under Packages.'))
        elif state.status == ListenStatus.FAILED:
            self.clickLoadButton.setText(ui("Click’n’Load deaktivieren", 'Disable Click’n’Load'))
            self.status.setText(ui("Click’n’Load konnte Port 9666 nicht öffnen. Prüfe, ob dort bereits ein anderer Downloadmanager lauscht.", 'Click’n’Load could not open port 9666. Another download manager may be using it.'))
        else:
            self.clickLoadButton.setText(ui("Click’n’Load aktivieren", 'Enable Click’n’Load'))

    def _onClickLoadReceived(self, container_id, count):
        self.status.setText(ui("{0} Links per Click’n’Load empfangen.", "Received {0} links via Click’n’Load.").format(count))
        if self.showPackages:
            self.showPackages(container_id)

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
            DIRECT: ui("Dateilinks, Torrents und Medien mit der Download-Engine öffnen.", 'Open direct files, torrents and media with AnchorLoad’s download engine.'),
            GOFILE: ui("GoFile-Freigaben werden beim Start mit deinem Premium-API-Token geprüft.",
                       "GoFile shares are checked with your Premium API token when downloads start."),
            SNAPPY: ui("Unterstützte Hosterlinks mit deinem LinkSnappy-Konto auflösen.", 'Resolve supported hoster links through your LinkSnappy account.'),
            DDE: ui("DDownload-Links mit deinem persönlichen API-Schlüssel laden.", 'Download DDownload links using your API key.'),
            PLUGINS: ui("Die ausgewählten Links an den Linksammler der mitgelieferten JDownloader-Engine geben.", 'Send these links to the bundled JDownloader link grabber.'),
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
                return False, ui("Der Vorgang ist fehlgeschlagen. Prüfe Verbindung, Zugang und Laufzeitdateien.", 'The operation failed. Check your connection, account and runtime files.')

        self.runner.submit(asyncio.to_thread(execute), done=finish, owner=self)

    def chooseFile(self):
        files, _ = QFileDialog.getOpenFileNames(self, ui("DLC-Dateien öffnen", 'Open DLC files'), "", ui("DLC-Linkcontainer (*.dlc *.DLC)", 'DLC link containers (*.dlc *.DLC)'))
        if files:
            self.importFiles([Path(f) for f in files])

    def groupPastedLinks(self):
        from app.hafen.dlc_package import is_web_url, read_package_records
        urls = list(dict.fromkeys(line.strip() for line in self.source.toPlainText().splitlines() if line.strip()))
        if not urls or any(not is_web_url(url) for url in urls):
            self.status.setText(ui("Für ein eigenes Paket HTTP- oder HTTPS-Dateilinks einfügen, einen pro Zeile.", 'Paste HTTP or HTTPS file links, one per line, to create a package.'))
            self.source.setFocus()
            return
        name, ok = QInputDialog.getText(self.window(), ui("Links gruppieren", 'Group links'), ui("Paketname", 'Package name'))
        if not ok or not name.strip():
            return
        groups = read_package_records({"links": urls}, ui("Dateien", 'Files'))
        try:
            result = self.packageStore.import_container(name.strip(), groups)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        except (OSError, sqlite3.Error):
            self.status.setText(ui("Das Paket konnte nicht gespeichert werden.", 'Could not save the package.'))
            return
        self.source.clear()
        self.status.setText(ui("{0} Links als Paket gespeichert.", "Saved {0} links as a package.").format(len(urls)))
        self.showPackages(result.container_id)

    def openMirrors(self):
        from app.hafen.mirrors import open_mirror_dialog
        open_mirror_dialog(self)

    def importFiles(self, files):
        if not self.choose.isEnabled():
            self.addInput([str(f) for f in files])
            return
        from app.hafen.providers import PyLoadImporter
        def read():
            importer = PyLoadImporter(containerPython())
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
            self.status.setText("\n".join([ui("{0} DLC-Container importiert.", "Imported {0} DLC containers.").format(len(containers)), *failures]))
            if containers and self.showPackages:
                self.showPackages(containers[0])
                if failures:
                    QMessageBox.warning(self.window(), ui("DLC-Import", 'DLC import'), "\n".join(failures))
        self.run(read, loaded, ui("DLC wird geöffnet. AnchorLoad wartet auf den Schlüsseldienst …", 'Opening DLC. Waiting for the key service …'))

    def suggestedMethod(self, urls):
        from app.hafen.providers import DDOWNLOAD_HOSTS, HOSTER_PAGES, hostOf

        urls = list(urls)
        if urls and all(gofileCode(url) for url in urls):
            return GOFILE
        hosts = {hostOf(url) for url in urls}
        if not hosts.intersection(HOSTER_PAGES):
            return DIRECT
        if hosts <= DDOWNLOAD_HOSTS:
            try:
                _, secret = self.accounts.load(DDE)
                if secret:
                    return DDE
            except Exception:
                pass
        return PLUGINS

    def preparePackage(self, entries):
        if not entries:
            return
        if not self.submit.isEnabled():
            QMessageBox.information(self.window(), ui("DLC-Pakete", 'DLC packages'), ui("Ein Auftrag wird gerade vorbereitet.", 'An operation is already in progress.'))
            return
        methods = [DIRECT, GOFILE, SNAPPY, DDE, PLUGINS]
        selected = self.method.currentData()
        suggested = self.suggestedMethod(entry.url for entry in entries)
        if suggested == GOFILE or selected in (DIRECT, GOFILE, PLUGINS):
            selected = suggested
        if selected == PLUGINS:
            selected = DIRECT
        method = self.chooseMethod(
            ui("In Warteschlange übernehmen", "Add to queue"),
            ui("Downloadweg für {0} Dateien wählen. JDownloader startet nur bei Auswahl seiner Plug-ins.",
               "Choose a download method for {0} files. JDownloader only starts if you select its plug-ins.").format(len(entries)),
            methods, selected,
        )
        if not method:
            return
        ids_by_url = {}
        for entry in entries:
            ids_by_url.setdefault(entry.url, []).append(entry.entry_id)
        if method in (DIRECT, GOFILE):
            if method == GOFILE and not all(gofileCode(url) for url in ids_by_url):
                QMessageBox.information(self.window(), "GoFile", ui("Wähle für diese Auswahl Direktdownload oder nur GoFile-Links.",
                                                                      "Choose Direct download for this selection or select only GoFile links."))
                return
            names = {entry.url: entry.name for entry in entries if gofileCode(entry.url)}
            self.addDirect(list(ids_by_url), ids_by_url, packageNames=names)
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
                runtime.collect_links(ids_by_url)
                finish_state([key for ids in ids_by_url.values() for key in ids], "handed_off")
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
            if method == PLUGINS and self.showTasks:
                self.showTasks()
            elif self.showPackages:
                self.showPackages()

        def failed(message):
            if pending:
                finish_state(list(pending), "failed", message)
            QMessageBox.warning(self.window(), ui("DLC-Dateien vorbereiten", 'Prepare DLC files'), message)

        message = ui("{0} bereitet {1} Dateien vor …", "{0} is preparing {1} files …")
        self.run(resolve, prepared, message.format(self.methodLabel(method), len(entries)), failed)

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
            QMessageBox.warning(self.window(), ui("Downloadkonten", 'Download accounts'), ui("Der Zugangsspeicher konnte nicht geöffnet werden.", 'The credential store could not be opened.'))
            return None
        return DDownload(secret) if method == DDE else LinkSnappy(user, secret)

    def openPlugins(self):
        from app.hafen.jdbridge import Runtime
        self.run(lambda: Runtime().open_manager(), lambda _: self.status.setText(ui("Plug-in-Fenster angefordert.", 'Opening the plug-in manager.')),
                 ui("Plug-in-Engine wird gestartet …", 'Starting the plug-in manager …'))

    def prepare(self):
        from app.hafen.providers import ProviderError
        entries = list(dict.fromkeys(v.strip() for v in self.source.toPlainText().splitlines() if v.strip()))
        if not entries:
            self.status.setText(ui("Füge zuerst einen Link ein oder öffne eine DLC-Datei.", 'Paste a link or open a DLC file first.'))
            self.source.setFocus()
            return
        method = self.method.currentData()
        if len(entries) == 1 and self.showRecorder:
            from app.hafen.recording import spotify_target
            if spotify_target(entries[0]):
                self.showRecorder(entries[0])
                return
        containers = [(v, localContainer(v)) for v in entries]
        files = [path for _, path in containers if path is not None]
        if files:
            self.source.setPlainText("\n".join(value for value, path in containers if path is None))
            self.importFiles(files)
            return
        if method == DIRECT:
            suggested = self.suggestedMethod(entries)
            if suggested != DIRECT:
                methods = [PLUGINS, GOFILE, DDE, SNAPPY, DIRECT]
                method = self.chooseMethod(
                    ui("Hosterlinks erkannt", "Hoster links detected"),
                    ui("Wähle, wie AnchorLoad die Dateilinks ermitteln soll.", "Choose how AnchorLoad should resolve these file links."),
                    methods, suggested,
                )
                if not method:
                    return
                self.method.setCurrentIndex(self.method.findData(method))
        if method in (DIRECT, GOFILE):
            if method == GOFILE and not all(gofileCode(url) for url in entries):
                self.status.setText(ui("Füge gültige GoFile-Freigabelinks ein oder wähle Direktdownload.",
                                       "Paste valid GoFile share URLs or choose Direct download."))
                return
            self.addDirect(entries)
            return
        if method == PLUGINS:
            from app.hafen.jdbridge import Runtime
            def submit():
                runtime = Runtime()
                for batch in linkBatches(entries):
                    runtime.add_links(batch)
            self.run(submit, lambda _: self.status.setText(ui("An den Plug-in-Linksammler übergeben. Dort kannst du die Downloads starten.", 'Sent to the link grabber. Choose which items to queue in Downloads.')),
                     ui("Übergabe an die Plug-in-Engine …", 'Sending links to the plug-in manager …'))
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
