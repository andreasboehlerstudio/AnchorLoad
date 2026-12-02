"""Hoster transfers shown beside native tasks in the Downloads page."""
from PySide6.QtCore import QAbstractTableModel, QItemSelectionModel, QModelIndex, Qt, QTimer, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import BodyLabel, CaptionLabel, PushButton, TableView

from app.format import toReadableSize
from app.hafen.hoster_queue import HosterQueue
from app.hafen.language import ui


class HosterRows(QAbstractTableModel):
    statusLabels = {"Linksammler": "Link grabber", "Deaktiviert": "Paused", "Fertig": "Complete",
                    "Lädt": "Downloading", "Wartet": "Waiting", "Offline": "Offline"}

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []
        self.headers = (ui("Datei", "File"), ui("Hoster", "Host"), "Status", ui("Fortschritt", "Progress"), ui("Tempo", "Speed"))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        row = self.rows[index.row()]
        column = index.column()
        if column == 2:
            status = str(row.get("status") or "–")
            return ui(status, self.statusLabels.get(status, status))
        if column < 2:
            return str(row.get(("name", "host")[column]) or "–")
        if column == 4:
            return f"{toReadableSize(row['speed'])}/s" if row.get("speed", 0) > 0 else "–"
        total, received = row.get("total", 0), row.get("received", 0)
        if total > 0:
            return f"{min(100, 100 * received // total)} % · {toReadableSize(total)}"
        return toReadableSize(received) if received > 0 else "–"

    def updateRows(self, rows):
        if rows == self.rows:
            return False
        if len(rows) == len(self.rows) and all((a["id"], a["list"]) == (b["id"], b["list"]) for a, b in zip(rows, self.rows)):
            self.rows = rows
            if rows:
                self.dataChanged.emit(self.index(0, 0), self.index(len(rows) - 1, len(self.headers) - 1))
            return False
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()
        return True


class HosterQueueView(QWidget):
    rowsVisibleChanged = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.queue = HosterQueue()
        self.live = False
        self._query = ""
        self._mode = "ALL"
        self._hasRows = False
        self.heading = BodyLabel(ui("Hoster-Aufträge", 'Hoster jobs'), self)
        self.notice = CaptionLabel("", self)
        self.start = PushButton(ui("Starten", 'Start'), self)
        self.pause = PushButton(ui("Deaktivieren", 'Disable'), self)
        self.enqueue = PushButton(ui("Einreihen", "Add to queue"), self)
        self.table = TableView(self)
        self.model = HosterRows(self)
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 125), (2, 145), (3, 150), (4, 90)):
            self.table.setColumnWidth(column, width)
        actions = QHBoxLayout()
        actions.addWidget(self.heading)
        actions.addWidget(self.notice)
        actions.addStretch()
        actions.addWidget(self.enqueue)
        actions.addWidget(self.start)
        actions.addWidget(self.pause)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 5, 16, 8)
        layout.addLayout(actions)
        layout.addWidget(self.table)
        self.start.clicked.connect(lambda: self._command("start", self._selected()))
        self.pause.clicked.connect(lambda: self._command("pause", self._selected()))
        self.enqueue.clicked.connect(lambda: self._command("queue", [r for r in self._selected() if r["list"] == "collector"]))
        self.table.selectionModel().selectionChanged.connect(self._buttons)
        self._buttons()
        self.hide()
        self._timer = QTimer(self, interval=2000)
        self._timer.timeout.connect(lambda: self.refresh() if parent.isVisible() else None)
        self._timer.start()

    @property
    def hasRows(self):
        return self._hasRows

    def setFilter(self, query, mode):
        self._query = query.strip().casefold()
        self._mode = mode.name
        self.refresh()

    def refresh(self):
        self.live, rows = self.queue.read()
        visible = []
        for row in rows:
            completed = row.get("status") in ("Fertig", "Offline")
            if self._mode == "COMPLETED" and not completed or self._mode == "ACTIVE" and completed:
                continue
            if self._query and not any(self._query in str(row.get(key) or "").casefold() for key in ("name", "host", "status")):
                continue
            visible.append(row)
        selected = {(row["list"], row["id"]) for row in self._selected()}
        if self.model.updateRows(visible) and selected:
            select_row = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
            for index, row in enumerate(visible):
                if (row["list"], row["id"]) in selected:
                    self.table.selectionModel().select(self.model.index(index, 0), select_row)
        self.notice.setText(self.queue.command_error() or ("" if self.live else ui("Letzter Stand · Hoster-Manager geschlossen", 'Last known status · hoster manager closed')))
        self.setVisible(bool(visible))
        if self._hasRows != bool(visible):
            self._hasRows = bool(visible)
            self.rowsVisibleChanged.emit()
        self._buttons()

    def _selected(self):
        return [self.model.rows[index.row()] for index in self.table.selectionModel().selectedRows()]

    def _buttons(self, *_):
        rows = self._selected()
        downloads = [row for row in rows if row["list"] == "downloads"]
        active = self.live and any(row.get("status") != "Fertig" for row in rows)
        self.enqueue.setEnabled(self.live and any(row["list"] == "collector" for row in rows))
        self.start.setEnabled(self.live and any(row.get("status") != "Fertig" for row in downloads))
        self.pause.setEnabled(active)

    def _command(self, action, rows):
        try:
            if action == "start":
                rows = [row for row in rows if row["list"] == "downloads"]
            self.queue.commandMany(action, [(row["list"], row["id"]) for row in rows if row.get("status") != "Fertig"])
        except (ValueError, OSError) as exc:
            self.notice.setText(str(exc))

    def commandAll(self, action):
        live, rows = self.queue.read()
        if live:
            # Linksammler-Einträge warten auf eine ausdrückliche Auswahl.
            self._command(action, [row for row in rows if row["list"] == "downloads"])
