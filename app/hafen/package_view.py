"""Expandable native Qt overview for imported DLC containers and pasted links."""
from __future__ import annotations

import sys
from sqlite3 import Error as DatabaseError

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView,
                               QLineEdit, QMessageBox, QTreeWidgetItem, QVBoxLayout, QWidget)
from qfluentwidgets import BodyLabel, CaptionLabel, CheckBox, PrimaryPushButton, PushButton, TitleLabel, TreeWidget
from app.hafen.package_store import RETRYABLE
from app.hafen.language import ui
from app.hafen.providers import GOFILE, gofileCode


PAGE_SIZE = 250
STATE_LABELS = {
    "imported": ("Importiert", "Imported"), "resolving": ("Links werden aufgelöst", "Resolving links"),
    "prepared": ("Vorbereitet", "Prepared"), "waiting": ("Wartet", "Waiting"),
    "gofile_queued": ("Eingereiht · ungeprüft", "Queued · unchecked"),
    "gofile_checking": ("GoFile wird geprüft", "Checking GoFile"),
    "running": ("Wird geladen", "Downloading"), "paused": ("Pausiert", "Paused"),
    "completed": ("Fertig", "Complete"), "failed": ("Fehlgeschlagen", "Failed"),
    "handed_off": ("An Linksammler übergeben", "Sent to link grabber"), "cancelled": ("Abgebrochen", "Cancelled"),
    "removed": ("Aus Downloadliste entfernt", "Removed from downloads"),
    "interrupted": ("Vorbereitung unterbrochen", "Preparation interrupted"),
}
EXTRACTION_LABELS = {
    "waiting": ("Entpacken wartet", "Waiting to extract"), "running": ("Entpackt …", "Extracting …"),
    "completed": ("Entpackt", "Extracted"), "failed": ("Entpackfehler", "Extraction failed"),
    "interrupted": ("Entpacken unterbrochen", "Extraction interrupted"),
}


def configurePackageExtraction(parent, store, package_id):
    from pywintypes import error as CredentialError
    from app.hafen.accounts import Accounts
    from app.hafen.archive_extraction import archive_credential

    extraction = store.extraction_state(package_id)
    if extraction in {"running", "completed"}:
        return
    credential = archive_credential(package_id)
    accounts = Accounts()
    try:
        _, saved = accounts.load(credential) if extraction else ("", "")
    except (OSError, CredentialError):
        QMessageBox.warning(parent, "AnchorLoad", ui("Der Passwortspeicher ist nicht verfügbar.", "The password store is unavailable."))
        return

    dialog = QDialog(parent)
    dialog.setWindowTitle(ui("Paket entpacken", "Extract package"))
    form = QFormLayout(dialog)
    enabled = CheckBox(ui("Nach dem vollständigen Download entpacken", "Extract after all package files finish"), dialog)
    enabled.setChecked(True)
    form.addRow(enabled)
    password = QLineEdit(dialog)
    password.setEchoMode(QLineEdit.EchoMode.Password)
    password.setMaxLength(256)
    password.setText(saved)
    form.addRow(ui("Archivpasswort", "Archive password"), password)
    enabled.toggled.connect(password.setEnabled)
    hint = BodyLabel(ui("Gilt für AnchorLoad-Downloads dieses Pakets. Die Originalarchive bleiben erhalten.",
                        "Applies to this package’s AnchorLoad downloads. Original archives are kept."), dialog)
    hint.setWordWrap(True)
    form.addRow(hint)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, dialog)
    buttons.button(QDialogButtonBox.StandardButton.Save).setText(ui("Speichern", "Save"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(ui("Abbrechen", "Cancel"))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        try:
            if store.extraction_state(package_id) in {"running", "completed"}:
                return
            has_password = bool(password.text())
            if enabled.isChecked() and has_password:
                accounts.save(credential, package_id, password.text())
            elif saved:
                accounts.remove(credential)
            store.configure_extraction(package_id, enabled.isChecked(), has_password)
        except (OSError, CredentialError, DatabaseError):
            QMessageBox.warning(parent, "AnchorLoad", ui("Die Entpackoption konnte nicht gespeichert werden.",
                                                       "The extraction setting could not be saved."))


def _bytes(value):
    number = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB"):
        if number < 1024 or unit == "EiB":
            return f"{number:.0f} {unit}" if unit == "B" else f"{number:.1f} {unit}".replace(".", ",")
        number /= 1024


def _progress(received, total):
    if total is None:
        return ui("{0} geladen", "{0} downloaded").format(_bytes(received)) if received else ui("Größe unbekannt", "Unknown size")
    fraction = f"{min(100, received * 100 // total)} % · " if total else ""
    return f"{fraction}{_bytes(received)} / {_bytes(total)}"


def _summary_text(summary):
    labels = STATE_LABELS.get(summary.state)
    status = ui(*labels) if labels else ""
    if not status:
        parts = []
        if summary.running:
            parts.append(ui("{0} aktiv", "{0} active").format(summary.running))
        if summary.failed:
            parts.append(ui("{0} fehlgeschlagen", "{0} failed").format(summary.failed))
        status = " · ".join(parts) or (ui("Teilweise fertig", "Partly complete") if summary.finished else ui("Gemischt", "Mixed"))
    if summary.known:
        size = _progress(summary.received, summary.total)
        if summary.known < summary.count:
            size += ui(" (+{0} unbek.)", " (+{0} unknown)").format(summary.count - summary.known)
    else:
        size = ui("Größe unbekannt", 'Unknown size')
    return (summary.name, ui("{0} / {1} fertig", "{0} / {1} complete").format(summary.finished, summary.count), status, size)


class _Node(QTreeWidgetItem):
    def __init__(self, kind, key):
        super().__init__()
        self.kind = kind
        self.key = key
        self.error = ""
        self.can_prepare = False
        self.extraction = ""
        if kind in {"container", "package"}:
            self.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        if kind == "more":
            self.setText(0, ui("Weitere Dateien anzeigen …", 'Show more files …'))

    def show_text(self, texts):
        for column, value in enumerate(texts):
            if self.text(column) != value:
                self.setText(column, value)
                self.setToolTip(column, value)


class PackageView(QWidget):
    prepareRequested = Signal(object)

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.setObjectName("packageView")
        self.store = store
        self._revision = -1
        self._limits = {}
        self._busy = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 26, 30, 24)
        layout.setSpacing(12)
        layout.addWidget(TitleLabel(ui("Pakete", 'Packages')))
        row = QHBoxLayout()
        self.countLabel = CaptionLabel("")
        row.addWidget(self.countLabel)
        row.addStretch()
        self.filter = CheckBox(ui("Nur Fehler", 'Errors only'))
        row.addWidget(self.filter)
        layout.addLayout(row)
        self.tree = TreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels([ui("Container / Paket / Datei", 'Container / Package / File'), ui("Dateien / Hoster", 'Files / Host'), "Status", ui("Datenmenge", 'Size')])
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        self.tree.setColumnWidth(1, 106)
        self.tree.setColumnWidth(2, 172)
        self.tree.setColumnWidth(3, 210)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setAccessibleName(ui("Container mit Paketen und Dateien", 'Containers with packages and files'))
        layout.addWidget(self.tree, 1)
        self.emptyLabel = CaptionLabel(ui("Öffne eine DLC-Datei oder füge Hosterlinks im Link-Eingang ein.", 'Open a DLC file or paste hoster links in the inbox.'))
        self.emptyLabel.setWordWrap(True)
        layout.addWidget(self.emptyLabel)
        self.details = BodyLabel()
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details.setWordWrap(True)
        self.details.hide()
        layout.addWidget(self.details)
        self.prepare = PrimaryPushButton(ui("In Warteschlange …", "Add to queue …"))
        self.prepare.setEnabled(False)
        actions = QHBoxLayout()
        actions.addWidget(self.prepare)
        self.extract = PushButton(ui("Entpacken …", "Extract …"))
        self.extract.setToolTip(ui("Wähle ein Unterpaket, um automatisches Entpacken einzurichten.",
                                   "Select a package to configure automatic extraction."))
        self.extract.setVisible(sys.platform == "win32")
        self.extract.clicked.connect(self._configure_extraction)
        actions.addWidget(self.extract)
        actions.addStretch()
        layout.addLayout(actions)
        self.tree.itemExpanded.connect(self._opened)
        self.tree.itemCollapsed.connect(self._closed)
        self.tree.itemSelectionChanged.connect(self._selection)
        self.tree.itemActivated.connect(self._activate)
        self.prepare.clicked.connect(self._prepare)
        self.filter.toggled.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._poll)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self._poll()
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def _poll(self):
        if self.store.revision() != self._revision:
            self.refresh()

    def refresh(self, *_):
        self._revision = self.store.revision()
        self.tree.setUpdatesEnabled(False)
        self._busy = True
        try:
            summaries = self.store.summaries(failed_only=self.filter.isChecked())
            root = self.tree.invisibleRootItem()
            self._fill(root, "container", ((s.key, _summary_text(s), "", bool(s.ready)) for s in summaries))
            for index in range(root.childCount()):
                item = root.child(index)
                if item.isExpanded():
                    self._populate(item)
            pattern = (ui("{0} Container · {1} Dateien", "{0} containers · {1} files")
                       if not self.filter.isChecked() else
                       ui("{0} Container · {1} fehlgeschlagen", "{0} containers · {1} failed"))
            count = sum(s.failed if self.filter.isChecked() else s.count for s in summaries)
            self.countLabel.setText(pattern.format(len(summaries), count))
            self.emptyLabel.setText(ui("Keine fehlgeschlagenen Dateien.", 'No failed files.') if self.filter.isChecked()
                                    else ui("Öffne eine DLC-Datei oder füge Hosterlinks im Link-Eingang ein.", 'Open a DLC file or paste hoster links in the inbox.'))
            self.emptyLabel.setVisible(not summaries)
        finally:
            self._busy = False
            self.tree.setUpdatesEnabled(True)
        self._selection()

    def _fill(self, parent, kind, values):
        existing = {parent.child(i).key: parent.child(i) for i in range(parent.childCount())}
        for index, (key, texts, error, can_prepare) in enumerate(values):
            node = existing.pop(key, None)
            if node is None:
                node = _Node(kind, key)
                parent.insertChild(index, node)
            node.show_text(texts)
            node.error = error
            node.can_prepare = can_prepare
            node.setToolTip(2, error or texts[2])
        for node in existing.values():
            parent.removeChild(node)

    def _opened(self, item):
        if not self._busy:
            self._populate(item)

    def _closed(self, item):
        if not self._busy:
            item.takeChildren()

    def _populate(self, item):
        failed = self.filter.isChecked()
        if item.kind == "container":
            summaries = self.store.summaries(item.key, failed_only=failed)
            extraction = self.store.extraction_statuses(item.key)

            def row(summary):
                state, detail = extraction.get(summary.key, ("", ""))
                name, count, status, size = _summary_text(summary)
                if state in EXTRACTION_LABELS:
                    status = ui(*EXTRACTION_LABELS[state])
                if state == "waiting" and summary.state == "handed_off":
                    detail = ui("Dieses Paket liegt im Hoster-Manager. Dort stehen eigene Archivoptionen zur Verfügung.",
                                "This package is in the hosting manager, which has its own archive options.")
                return summary.key, (name, count, status, size), detail, bool(summary.ready)

            self._fill(item, "package", (row(s) for s in summaries))
            for index in range(item.childCount()):
                child = item.child(index)
                child.extraction = extraction.get(child.key, ("", ""))[0]
                if child.isExpanded():
                    self._populate(child)
        elif item.kind == "package":
            limit = self._limits.get(item.key, PAGE_SIZE)
            files = self.store.files(item.key, failed_only=failed, limit=limit + 1)

            def row(entry):
                host = GOFILE if gofileCode(entry.url) else ""
                status = ui(*STATE_LABELS.get(entry.status, (entry.status, entry.status)))
                detail = entry.error
                if entry.status == "gofile_queued":
                    detail = ui("AnchorLoad prüft den Link beim Start mit dem GoFile-Premium-API-Token aus deinen Konten.",
                                "AnchorLoad checks the link on start using the GoFile Premium API token from your accounts.")
                return (entry.entry_id, (entry.name, host, status, _progress(entry.received, entry.size)),
                        detail, entry.status in RETRYABLE)

            self._fill(item, "file", (row(entry) for entry in files[:limit]))
            if len(files) > limit:
                item.addChild(_Node("more", item.key + ":more"))

    def _activate(self, item, _column):
        if item.kind == "more":
            parent = item.parent()
            self._limits[parent.key] = self._limits.get(parent.key, PAGE_SIZE) + PAGE_SIZE
            self._populate(parent)

    def _selection(self):
        if self._busy:
            return
        items = [item for item in self.tree.selectedItems() if item.kind != "more"]
        self.prepare.setEnabled(any(item.can_prepare for item in items))
        current = self.tree.currentItem()
        self.extract.setEnabled(len(items) == 1 and current in items and current.kind == "package"
                                and current.extraction not in {"running", "completed"})
        detail = current.error if current in items else ""
        self.details.setText(detail)
        self.details.setVisible(bool(detail))

    def _configure_extraction(self):
        item = self.tree.currentItem()
        if item is not None and item.kind == "package":
            configurePackageExtraction(self, self.store, item.key)
            self.refresh()

    def _prepare(self):
        entries = {}
        for node in self.tree.selectedItems():
            if node.kind != "more":
                for entry in self.store.actionable(node.kind, node.key, self.filter.isChecked()):
                    entries[entry.entry_id] = entry
        if entries:
            self.prepareRequested.emit(list(entries.values()))
        else:
            self.details.setText(ui("Diese Auswahl enthält keine neuen oder wiederholbaren Downloads.", 'The selection has no new or retryable downloads.'))
            self.details.show()

    def focus_container(self, container_id):
        if self.filter.isChecked():
            self.filter.setChecked(False)
        self.refresh()
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            node = root.child(i)
            if node.key == container_id:
                self.tree.setCurrentItem(node)
                self.tree.scrollToItem(node)
                break
