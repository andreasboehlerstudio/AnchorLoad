"""A shared tree model for standalone downloads and imported packages."""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QAbstractItemModel, QModelIndex, QSortFilterProxyModel, Qt

from app.hafen.language import ui
from app.hafen.package_view import STATE_LABELS, _bytes
from app.hafen.providers import GOFILE, gofileCode, hostOf
from app.hafen.task_tracking import NativePackageTracker


ROW_ROLE = int(Qt.ItemDataRole.UserRole) + 1
ACTIVE = {"running", "gofile_checking"}
STATUS_FILTERS = {"active": ACTIVE, "waiting": {"gofile_queued", "paused", "waiting"},
                  "completed": {"completed"}, "failed": {"failed"}}


@dataclass(frozen=True)
class QueueRow:
    key: str
    kind: str
    name: str
    status: str
    subtitle: str = ""
    size: int | None = None
    received: int = 0
    speed: int = 0
    part: float = 0.0
    count: int = 1
    finished: int = 0
    taskId: str = ""
    packageId: str = ""
    extraction: str = ""
    category: str = ""
    error: str = ""
    children: tuple[QueueRow, ...] = ()

    @property
    def progressText(self):
        if self.children:
            return ui("{0} / {1} fertig", "{0} / {1} complete").format(self.finished, self.count)
        if self.size or self.part or self.status == "completed":
            return f"{self.part:.0%}"
        return "—"

    @property
    def statusText(self):
        return ui(*STATE_LABELS.get(self.status, {
            "mixed": ("Gemischt", "Mixed"),
            "issues": ("Mit Fehlern", "With errors"),
        }.get(self.status, (self.status, self.status))))

    @property
    def etaText(self):
        if not self.speed or not self.size or self.received >= self.size:
            return "—"
        minutes, seconds = divmod((self.size - self.received + self.speed - 1) // self.speed, 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"

    def leaves(self):
        if not self.children:
            yield self
        for child in self.children:
            yield from child.leaves()


def buildQueueRows(tasks, packageEntries, categoryOf):
    taskRows = {}
    for task in tasks:
        progress, speed, _ = task.currentSnapshot()
        state = NativePackageTracker._snapshot(task)
        finished = int(state["status"] == "completed")
        taskRows[task.taskId] = QueueRow(
            task.taskId, "task", task.name, state["status"],
            getattr(task, "providerName", "") or hostOf(task.url),
            state["total"] or None, state["received"], speed, 1.0 if finished else min(1.0, max(0.0, progress / 100)),
            finished=finished, taskId=task.taskId, category=categoryOf(task), error=state["error"],
        )

    grouped = {}
    accountedTasks = set()
    for record in packageEntries:
        entry = record.entry
        packages = grouped.setdefault(record.container_id, {})
        children = packages.setdefault(entry.package_id, [])
        taskRow = taskRows.get(entry.task_id)
        if taskRow:
            accountedTasks.add(entry.task_id)
        status = taskRow.status if taskRow else entry.status
        size = (taskRow.size if taskRow else None) or entry.size
        finished = int(status == "completed")
        part = 1.0 if finished else min(1.0, entry.received / size) if size else 0.0
        row = QueueRow(
            entry.entry_id, "file", taskRow.name if taskRow else entry.name, status,
            taskRow.subtitle if taskRow else GOFILE if gofileCode(entry.url) else hostOf(entry.url),
            size, taskRow.received if taskRow else entry.received, taskRow.speed if taskRow else 0,
            taskRow.part if taskRow else part, finished=finished, taskId=entry.task_id or "",
            packageId=entry.package_id, category=taskRow.category if taskRow else "",
            error=(taskRow.error or entry.error) if taskRow else entry.error,
        )
        children.append((record, row))

    def group(key, kind, name, children, packageId="", extraction=""):
        statuses = {row.status for row in children}
        status = next(iter(statuses)) if len(statuses) == 1 else "issues" if statuses & {"failed", "issues"} else (
            "running" if statuses & ACTIVE else "mixed")
        size = sum(row.size for row in children) if all(row.size is not None for row in children) else None
        count = sum(row.count for row in children)
        finished = sum(row.finished for row in children)
        hosts = {row.subtitle for child in children for row in child.leaves() if row.subtitle}
        subtitle = ui("{0} Dateien", "{0} files").format(count)
        if len(hosts) == 1:
            subtitle += " · " + next(iter(hosts))
        return QueueRow(key, kind, name, status, subtitle, size, sum(row.received for row in children),
                        sum(row.speed for row in children), sum(row.part * row.count for row in children) / count,
                        count, finished, packageId=packageId, extraction=extraction, children=tuple(children))

    rows = []
    for containerId, packages in grouped.items():
        packageRows = []
        for packageId, records in packages.items():
            record = records[0][0]
            packageRows.append(group(packageId, "package", record.package_name, [row for _, row in records],
                                     packageId, record.extraction))
        if len(packageRows) == 1:
            package = packageRows[0]
            rows.append(group(containerId, "container", record.container_name, package.children,
                              package.packageId, package.extraction))
        else:
            rows.append(group(containerId, "container", record.container_name, packageRows))
    rows.extend(row for taskId, row in taskRows.items() if taskId not in accountedTasks)
    return tuple(rows)


@dataclass
class _Node:
    row: QueueRow | None = None
    parent: _Node | None = None
    position: int = 0
    children: list[_Node] = field(default_factory=list)


class QueueModel(QAbstractItemModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._root = _Node()
        self._byKey = {}
        self._structure = ()

    @staticmethod
    def _keys(rows):
        return tuple((row.key, QueueModel._keys(row.children)) for row in rows)

    def updateRows(self, rows):
        structure = self._keys(rows)
        if structure != self._structure:
            self.beginResetModel()
            self._structure = structure
            self._byKey.clear()
            self._attach(self._root, rows)
            self.endResetModel()
            return
        self._update(self._root, rows)

    def _attach(self, parent, rows):
        parent.children = []
        for position, row in enumerate(rows):
            node = _Node(row, parent, position)
            self._byKey[row.key] = node
            parent.children.append(node)
            self._attach(node, row.children)

    def _update(self, parent, rows):
        for node, row in zip(parent.children, rows, strict=True):
            if node.row != row:
                node.row = row
                self.dataChanged.emit(self.createIndex(node.position, 0, node),
                                      self.createIndex(node.position, self.columnCount() - 1, node))
            self._update(node, row.children)

    def indexForKey(self, key):
        node = self._byKey.get(key)
        return self.createIndex(node.position, 0, node) if node else QModelIndex()

    def index(self, row, column, parent=QModelIndex()):
        node = parent.internalPointer() if parent.isValid() else self._root
        if parent.column() > 0 or not 0 <= row < len(node.children) or not 0 <= column < self.columnCount():
            return QModelIndex()
        return self.createIndex(row, column, node.children[row])

    def parent(self, index):
        if index.isValid():
            node = index.internalPointer().parent
            if node is not self._root:
                return self.createIndex(node.position, 0, node)
        return QModelIndex()

    def rowCount(self, parent=QModelIndex()):
        if parent.column() > 0:
            return 0
        return len((parent.internalPointer() if parent.isValid() else self._root).children)

    def columnCount(self, parent=QModelIndex()):
        return 6

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole and 0 <= section < 6:
            return (ui("Name", "Name"), "Status", ui("Fortschritt", "Progress"), ui("Größe", "Size"),
                    ui("Tempo", "Speed"), ui("Restzeit", "ETA"))[section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = index.internalPointer().row
        if role == ROW_ROLE:
            return row
        if role == Qt.ItemDataRole.ToolTipRole:
            return row.error if index.column() == 1 and row.error else self.data(index)
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        column = index.column()
        if column == 0:
            return row.name
        if column == 1:
            return row.statusText
        if column == 2:
            return row.progressText
        if column == 3:
            return _bytes(row.size) if row.size is not None else "—"
        if column == 4:
            return f"{_bytes(row.speed)}/s" if row.speed else "—"
        return row.etaText


class QueueFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.scope = "all"
        self.status = "all"
        self.query = ""
        self.setRecursiveFilteringEnabled(True)

    def setFilters(self, scope, status, query):
        self.beginFilterChange()
        self.scope, self.status, self.query = scope, status, query.casefold().strip()
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    def filterAcceptsRow(self, row, parent):
        source = self.sourceModel()
        index = source.index(row, 0, parent)
        item = index.data(ROW_ROLE)
        if item is None or item.children:
            return False
        if self.scope == "packages" and item.kind != "file":
            return False
        if self.scope == "single" and item.kind != "task":
            return False
        if self.scope.startswith("category:") and item.category != self.scope.removeprefix("category:"):
            return False
        if self.status != "all" and item.status not in STATUS_FILTERS[self.status]:
            return False
        while self.query and index.isValid():
            candidate = index.data(ROW_ROLE)
            if self.query in f"{candidate.name} {candidate.subtitle}".casefold():
                return True
            index = index.parent()
        return not self.query
