"""Expandable native Qt overview for imported DLC containers and pasted links."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QHeaderView, QTreeWidgetItem, QVBoxLayout, QWidget
from qfluentwidgets import BodyLabel, CaptionLabel, CheckBox, PrimaryPushButton, TitleLabel, TreeWidget
from app.hafen.package_store import RETRYABLE


PAGE_SIZE = 250
STATE_LABELS = {
    "imported": "Importiert", "resolving": "Links werden aufgelöst", "prepared": "Vorbereitet",
    "waiting": "Wartet", "running": "Wird geladen", "paused": "Pausiert", "completed": "Fertig",
    "failed": "Fehlgeschlagen", "handed_off": "Im Plug-in-Fenster", "cancelled": "Abgebrochen",
    "removed": "Aus Downloadliste entfernt", "interrupted": "Vorbereitung unterbrochen",
}


def _bytes(value):
    number = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB"):
        if number < 1024 or unit == "EiB":
            return f"{number:.0f} {unit}" if unit == "B" else f"{number:.1f} {unit}".replace(".", ",")
        number /= 1024


def _progress(received, total):
    if total is None:
        return f"{_bytes(received)} geladen" if received else "Größe unbekannt"
    fraction = f"{min(100, received * 100 // total)} % · " if total else ""
    return f"{fraction}{_bytes(received)} / {_bytes(total)}"


def _summary_text(summary):
    status = STATE_LABELS.get(summary.state)
    if not status:
        parts = []
        if summary.running:
            parts.append(f"{summary.running} aktiv")
        if summary.failed:
            parts.append(f"{summary.failed} fehlgeschlagen")
        status = " · ".join(parts) or ("Teilweise fertig" if summary.finished else "Gemischt")
    if summary.known:
        size = _progress(summary.received, summary.total)
        if summary.known < summary.count:
            size += f" (+{summary.count - summary.known} unbek.)"
    else:
        size = "Größe unbekannt"
    return (summary.name, f"{summary.finished} / {summary.count} fertig", status, size)


class _Node(QTreeWidgetItem):
    def __init__(self, kind, key):
        super().__init__()
        self.kind = kind
        self.key = key
        self.error = ""
        self.can_prepare = False
        if kind in {"container", "package"}:
            self.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        if kind == "more":
            self.setText(0, "Weitere Dateien anzeigen …")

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
        layout.addWidget(TitleLabel("Pakete"))
        row = QHBoxLayout()
        self.countLabel = CaptionLabel("")
        row.addWidget(self.countLabel)
        row.addStretch()
        self.filter = CheckBox("Nur Fehler")
        row.addWidget(self.filter)
        layout.addLayout(row)
        self.tree = TreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Container / Paket / Datei", "Dateien", "Status", "Datenmenge"])
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        self.tree.setColumnWidth(1, 106)
        self.tree.setColumnWidth(2, 154)
        self.tree.setColumnWidth(3, 210)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setAccessibleName("Container mit Paketen und Dateien")
        layout.addWidget(self.tree, 1)
        self.emptyLabel = CaptionLabel("Öffne eine DLC-Datei oder füge Hosterlinks im Link-Eingang ein.")
        self.emptyLabel.setWordWrap(True)
        layout.addWidget(self.emptyLabel)
        self.details = BodyLabel()
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details.setWordWrap(True)
        self.details.hide()
        layout.addWidget(self.details)
        self.prepare = PrimaryPushButton("Downloads vorbereiten")
        self.prepare.setEnabled(False)
        layout.addWidget(self.prepare, alignment=Qt.AlignmentFlag.AlignLeft)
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
            self.countLabel.setText(f"{len(summaries)} Container · {sum(s.count for s in summaries)} Dateien"
                                    if not self.filter.isChecked() else
                                    f"{len(summaries)} Container · {sum(s.failed for s in summaries)} fehlgeschlagen")
            self.emptyLabel.setText("Keine fehlgeschlagenen Dateien." if self.filter.isChecked()
                                    else "Öffne eine DLC-Datei oder füge Hosterlinks im Link-Eingang ein.")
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
            self._fill(item, "package", ((s.key, _summary_text(s), "", bool(s.ready)) for s in summaries))
            for index in range(item.childCount()):
                child = item.child(index)
                if child.isExpanded():
                    self._populate(child)
        elif item.kind == "package":
            limit = self._limits.get(item.key, PAGE_SIZE)
            files = self.store.files(item.key, failed_only=failed, limit=limit + 1)
            self._fill(item, "file", (
                (e.entry_id, (e.name, "", STATE_LABELS.get(e.status, e.status), _progress(e.received, e.size)),
                 e.error, e.status in RETRYABLE)
                for e in files[:limit]
            ))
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
        detail = current.error if current in items else ""
        self.details.setText(detail)
        self.details.setVisible(bool(detail))

    def _prepare(self):
        entries = {}
        for node in self.tree.selectedItems():
            if node.kind != "more":
                for entry in self.store.actionable(node.kind, node.key, self.filter.isChecked()):
                    entries[entry.entry_id] = entry
        if entries:
            self.prepareRequested.emit(list(entries.values()))
        else:
            self.details.setText("Diese Auswahl enthält keine neuen oder wiederholbaren Downloads.")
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
