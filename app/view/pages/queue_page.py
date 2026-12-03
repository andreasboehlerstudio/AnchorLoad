"""AnchorLoad's native download queue and package browser."""
from __future__ import annotations

import sys
from collections import Counter

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QBoxLayout, QButtonGroup, QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QStyle,
    QStyledItemDelegate, QStyleOptionViewItem, QTreeView, QVBoxLayout, QWidget,
)
from qfluentwidgets import isDarkTheme, qconfig

from app.hafen.language import ui
from app.hafen.package_view import EXTRACTION_LABELS, _bytes, configurePackageExtraction
from app.hafen.queue_model import ACTIVE, ROW_ROLE, STATUS_FILTERS, QueueFilter, QueueModel, buildQueueRows
from app.models.task import TaskStatus
from app.platform.desktop import revealInFolder


STARTABLE = {TaskStatus.PAUSED, TaskStatus.FAILED}
PAUSABLE = {TaskStatus.RUNNING, TaskStatus.WAITING}
PENDING = {"imported", "failed", "cancelled", "removed", "interrupted"}


def colors():
    if isDarkTheme():
        return {
            "base": "#181c22", "panel": "#222730", "table": "#1d222a", "edge": "#343c49",
            "text": "#f0eee9", "muted": "#a7afbd", "hover": "#2b323e", "selection": "#3b3231",
            "accent": "#e9a47e", "action": "#e3a081", "onAction": "#261b17", "track": "#3a424f",
            "success": "#8fcbad", "error": "#f1a2a3", "warning": "#e4c18b",
        }
    return {
        "base": "#f2f1ee", "panel": "#faf9f7", "table": "#fffefc", "edge": "#dbd8d1",
        "text": "#262933", "muted": "#565f6d", "hover": "#edebe6", "selection": "#f5e1d4",
        "accent": "#934e32", "action": "#99573a", "onAction": "#ffffff", "track": "#e8e2d9",
        "success": "#28674c", "error": "#9e3b46", "warning": "#7a5627",
    }


class QueueTree(QTreeView):
    def drawBranches(self, painter, rect, index):
        if not self.model().hasChildren(index):
            return
        x, y = rect.right() - self.indentation() // 2, rect.center().y()
        if self.isExpanded(index):
            points = [(x - 3, y - 2), (x, y + 2), (x + 3, y - 2)]
        else:
            points = [(x - 2, y - 3), (x + 2, y), (x - 2, y + 3)]
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(colors()["accent"]), 1.5))
        painter.drawPolyline(QPolygonF([QPointF(a, b) for a, b in points]))
        painter.restore()


class QueueDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(super().sizeHint(option, index).width(), 43)

    def paint(self, painter, option, index):
        row = index.data(ROW_ROLE)
        if row is None:
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        palette = colors()
        active = row.status in ACTIVE
        stateColor = palette["accent"] if active or row.status == "gofile_queued" else (
            palette["success"] if row.status == "completed" else
            palette["error"] if row.status in {"failed", "issues"} else
            palette["warning"] if row.status == "paused" else palette["muted"])
        opt.widget.style().drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, opt, painter, opt.widget)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = opt.rect.adjusted(9, 0, -9, 0)
        column = index.column()
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.setFont(opt.font)
        painter.setPen(QColor(palette["text"]))
        if column == 0:
            mainFont = QFont(opt.font)
            mainFont.setWeight(QFont.Weight.DemiBold)
            painter.setFont(mainFont)
            nameRect = rect.adjusted(0, 2, 0, -17)
            painter.drawText(nameRect, align, painter.fontMetrics().elidedText(row.name, Qt.TextElideMode.ElideRight, nameRect.width()))
            painter.setFont(opt.font)
            painter.setPen(QColor(palette["muted"]))
            subRect = rect.adjusted(0, 19, 0, -2)
            painter.drawText(subRect, align,
                             painter.fontMetrics().elidedText(row.subtitle, Qt.TextElideMode.ElideRight, subRect.width()))
        elif column == 1:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(stateColor))
            painter.drawEllipse(QPointF(rect.left() + 3, rect.center().y()), 3, 3)
            painter.setPen(QColor(stateColor))
            labelRect = rect.adjusted(13, 0, 0, 0)
            caption = painter.fontMetrics().elidedText(row.statusText, Qt.TextElideMode.ElideRight, labelRect.width())
            painter.drawText(labelRect, align, caption)
        elif column == 2:
            painter.drawText(rect.adjusted(0, 2, 0, -12), align, row.progressText)
            track = QRectF(rect.left(), rect.center().y() + 10, max(0, rect.width()), 4)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(palette["track"]))
            painter.drawRoundedRect(track, 2, 2)
            if row.part > 0:
                painter.setBrush(QColor(stateColor))
                track.setWidth(max(4, track.width() * row.part))
                painter.drawRoundedRect(track, 2, 2)
        else:
            painter.setPen(QColor(palette["muted"]))
            painter.drawText(rect, align, index.data() or "")
        painter.restore()


class QueuePage(QWidget):
    prepareRequested = Signal(object)
    addRequested = Signal()
    advancedRequested = Signal()

    def __init__(self, store, service, categories, parent=None):
        super().__init__(parent)
        self.store = store
        self.service = service
        self.categories = categories
        self._revision = -1
        self._entries = []
        self._rows = ()
        self._expanded = set()
        self._scope, self._status, self._query = "all", "all", ""
        self._preferDetails = True
        self._startupReady = True
        self._initWidget()
        self._initLayout()
        self._bind()
        self._applyTheme()
        self._layoutDetails()

    def _initWidget(self):
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName("QueuePage")
        self.model = QueueModel(self)
        self.proxy = QueueFilter(self)
        self.proxy.setSourceModel(self.model)
        self.tree = QueueTree()
        self.tree.setModel(self.proxy)
        self.tree.setItemDelegate(QueueDelegate(self.tree))
        self.tree.setAccessibleName(ui("Warteschlange mit Downloads und Paketen", "Queue with downloads and packages"))
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(19)
        self.tree.setAlternatingRowColors(True)
        self.tree.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.tree.setSelectionMode(QTreeView.SelectionMode.ExtendedSelection)
        self.tree.setSelectionBehavior(QTreeView.SelectionBehavior.SelectRows)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(64)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate((158, 118, 79, 84, 76), start=1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            header.resizeSection(column, width)

        self.scopeGroup = QButtonGroup(self)
        self.statusGroup = QButtonGroup(self)
        self.scopeButtons = {
            "all": self._button(ui("Übersicht", "Overview"), "queueScope", True),
            "packages": self._button(ui("Pakete", "Packages"), "queueScope", True),
            "single": self._button(ui("Einzeldateien", "Single files"), "queueScope", True),
        }
        self.categoryButtons = {}
        self.statusButtons = {key: self._button(label, "queueFilter", True) for key, label in (
            ("all", ui("Alle", "All")), ("active", ui("Aktiv", "Active")),
            ("waiting", ui("Wartend", "Waiting")), ("completed", ui("Fertig", "Complete")),
            ("failed", ui("Fehler", "Errors")),
        )}
        self.add = self._button(ui("+ Links hinzufügen", "+ Add links"), "queuePrimary")
        self.startAll = self._button(ui("Alle starten", "Start all"))
        self.pauseAll = self._button(ui("Alle pausieren", "Pause all"))
        self.advanced = self._button(ui("Erweitert", "Advanced"))
        self.detailsToggle = self._button(ui("Details", "Details"), checkable=True)
        self.detailsToggle.setChecked(True)
        self.title = self._label(ui("Warteschlange", "Queue"), "queueTitle")
        self.summary = self._label("", "queueMeta")
        self.empty = self._label("", "queueEmpty")
        self.detailName = self._label("", "queueDetailTitle")
        self.detailStatus = self._label("", "queueDetailStatus")
        self.detailInfo = self._label("", "queueMeta")
        self.detailLocation = self._label("", "queueMeta")
        self.detailError = self._label("", "queueError")
        for label in (self.detailName, self.detailStatus, self.detailInfo, self.detailLocation, self.detailError):
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detailStart = self._button("", "queuePrimary")
        self.detailPrepare = self._button("")
        self.detailPause = self._button(ui("Pausieren", "Pause"))
        self.detailExtract = self._button(ui("Entpacken …", "Extract …"))
        self.detailFolder = self._button(ui("Ordner öffnen", "Open folder"))
        self.speed = self._label("0 B/s", "queueSpeed")
        self.speedCaption = self._label(ui("Gesamttempo", "Total speed"), "queueMeta")
        self.refreshTimer = QTimer(self, interval=800)
        self.updateTimer = QTimer(self, singleShot=True)

    def _initLayout(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(15, 13, 17, 15)
        layout.setSpacing(13)
        sidebar = QFrame(objectName="queueSidebar")
        sidebar.setFixedWidth(160)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(10, 15, 10, 12)
        side.setSpacing(5)
        side.addWidget(self._label(ui("Ansichten", "Views"), "queueSection"))
        for button in self.scopeButtons.values():
            side.addWidget(button)
        side.addSpacing(15)
        self.categoryHeading = self._label(ui("Kategorien", "Categories"), "queueSection")
        side.addWidget(self.categoryHeading)
        self.categoryLayout = QVBoxLayout()
        self.categoryLayout.setSpacing(5)
        side.addLayout(self.categoryLayout)
        side.addStretch()
        meter = QFrame(objectName="queueMeter")
        meterLayout = QVBoxLayout(meter)
        meterLayout.setContentsMargins(10, 8, 8, 8)
        meterLayout.setSpacing(2)
        meterLayout.addWidget(self.speedCaption)
        meterLayout.addWidget(self.speed)
        side.addWidget(meter)
        layout.addWidget(sidebar)

        main = QVBoxLayout()
        main.setSpacing(11)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(7)
        for button in (self.add, self.startAll, self.pauseAll):
            toolbar.addWidget(button)
        toolbar.addStretch()
        toolbar.addWidget(self.advanced)
        toolbar.addWidget(self.detailsToggle)
        main.addLayout(toolbar)
        main.addWidget(self.title)
        main.addWidget(self.summary)
        filters = QHBoxLayout()
        filters.setSpacing(5)
        for button in self.statusButtons.values():
            filters.addWidget(button)
        filters.addStretch()
        main.addLayout(filters)

        self._body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._body.setSpacing(10)
        listPanel = QVBoxLayout()
        listPanel.setSpacing(0)
        listPanel.addWidget(self.tree, 1)
        listPanel.addWidget(self.empty)
        self._body.addLayout(listPanel, 1)
        self.detail = QFrame(objectName="queueDetails")
        detailLayout = QVBoxLayout(self.detail)
        detailLayout.setContentsMargins(14, 12, 14, 12)
        detailLayout.setSpacing(7)
        detailLayout.addWidget(self.detailName)
        detailLayout.addWidget(self.detailStatus)
        detailLayout.addWidget(self.detailInfo)
        detailLayout.addWidget(self.detailLocation)
        detailLayout.addWidget(self.detailError)
        self._detailSpacer = detailLayout.count()
        detailLayout.insertStretch(self._detailSpacer, 1)
        self.detailActions = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.detailActions.setSpacing(6)
        for button in (self.detailStart, self.detailPrepare, self.detailPause, self.detailExtract, self.detailFolder):
            self.detailActions.addWidget(button)
        detailLayout.addLayout(self.detailActions)
        main.addLayout(self._body, 1)
        self._body.addWidget(self.detail)
        layout.addLayout(main, 1)

    def _bind(self):
        for key, button in self.scopeButtons.items():
            self.scopeGroup.addButton(button)
            button.clicked.connect(lambda _checked=False, scope=key: self.setScope(scope))
        for key, button in self.statusButtons.items():
            self.statusGroup.addButton(button)
            button.clicked.connect(lambda _checked=False, status=key: self._setStatus(status))
        self.scopeButtons["all"].setChecked(True)
        self.statusButtons["all"].setChecked(True)
        self.tree.expanded.connect(lambda index: self._expanded.add(index.data(ROW_ROLE).key))
        self.tree.collapsed.connect(lambda index: self._expanded.discard(index.data(ROW_ROLE).key))
        self.tree.selectionModel().selectionChanged.connect(self._selectionChanged)
        self.model.modelReset.connect(self._restoreExpansion)
        self.add.clicked.connect(self.addRequested)
        self.advanced.clicked.connect(self.advancedRequested)
        self.startAll.clicked.connect(self.service.startAll)
        self.pauseAll.clicked.connect(self.service.pauseAll)
        self.detailsToggle.toggled.connect(self._toggleDetails)
        self.detailStart.clicked.connect(self._startSelection)
        self.detailPrepare.clicked.connect(self._prepareSelection)
        self.detailPause.clicked.connect(self._pauseSelection)
        self.detailExtract.clicked.connect(self._extractSelection)
        self.detailFolder.clicked.connect(self._openSelection)
        self.refreshTimer.timeout.connect(self.refresh)
        self.updateTimer.timeout.connect(self.refresh)
        for signal in (self.service.taskAdded, self.service.taskRemoved, self.service.taskQueued, self.service.taskStarted,
                       self.service.taskPaused, self.service.taskCompleted, self.service.taskFailed, self.service.queueChanged):
            signal.connect(self._queueChanged, owner=self)
        self.categories.categoriesChanged.connect(self._rebuildCategories, owner=self)
        qconfig.themeChangedFinished.connect(self._applyTheme)
        self._rebuildCategories()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.refreshTimer.start()

    def hideEvent(self, event):
        self.refreshTimer.stop()
        self.updateTimer.stop()
        super().hideEvent(event)

    def _queueChanged(self, *_):
        if self.isVisible():
            self.updateTimer.start()

    def setStartupReady(self, ready):
        self._startupReady = ready
        self.add.setEnabled(ready)
        self.advanced.setEnabled(ready)
        for button in (self.detailStart, self.detailPrepare, self.detailPause, self.detailExtract, self.detailFolder):
            button.setEnabled(ready)
        self.refresh()
        self._updateCounts()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layoutDetails()

    def _layoutDetails(self):
        wide = self.width() >= 1140
        self._wide = wide
        self._body.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)
        self.detailActions.setDirection(QBoxLayout.Direction.TopToBottom if wide else QBoxLayout.Direction.LeftToRight)
        self.detail.setMinimumWidth(248 if wide else 0)
        self.detail.setMaximumWidth(248 if wide else 16777215)
        self.detail.layout().setStretch(self._detailSpacer, int(wide))
        self.tree.setColumnHidden(5, self.width() < 1000 or wide and self.width() < 1200)
        self.tree.setColumnHidden(3, self.width() < 890)
        self._selectionChanged()

    def _label(self, text, name):
        label = QLabel(text, objectName=name)
        label.setTextFormat(Qt.TextFormat.PlainText)
        return label

    def _button(self, text, name="queueButton", checkable=False):
        button = QPushButton(text, objectName=name, checkable=checkable)
        if sys.platform == "win32":
            button.setFont(QFont("Segoe UI", 9))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def _rebuildCategories(self):
        for button in self.categoryButtons.values():
            self.scopeGroup.removeButton(button)
            self.categoryLayout.removeWidget(button)
            button.deleteLater()
        self.categoryButtons.clear()
        for category in self.categories.categories():
            scope = f"category:{category.categoryId}"
            button = self._button(category.name, "queueScope", True)
            button.setProperty("baseLabel", category.name)
            button.clicked.connect(lambda _checked=False, key=scope: self.setScope(key))
            self.categoryButtons[scope] = button
            self.scopeGroup.addButton(button)
            self.categoryLayout.addWidget(button)
        if self._scope.startswith("category:") and self._scope not in self.categoryButtons:
            self.setScope("all")
        self._updateCounts()

    @property
    def searchPlaceholder(self):
        return ui("Warteschlange durchsuchen", "Search queue")

    def setSearchText(self, text):
        self._query = text
        self._updateFilters()

    def setScope(self, scope):
        self._scope = scope
        (self.scopeButtons | self.categoryButtons)[scope].setChecked(True)
        self._updateFilters()

    def _setStatus(self, status):
        self._status = status
        self.statusButtons[status].setChecked(True)
        self._updateFilters()

    def _updateFilters(self):
        self.proxy.setFilters(self._scope, self._status, self._query)
        self._restoreExpansion()
        self._updateEmpty()
        self._selectionChanged()

    def _restoreExpansion(self):
        previous = self.tree.blockSignals(True)
        if self._query.strip() or self._status != "all":
            self.tree.expandAll()
        else:
            self.tree.collapseAll()
            for key in self._expanded:
                index = self.proxy.mapFromSource(self.model.indexForKey(key))
                if index.isValid():
                    self.tree.expand(index)
        self.tree.blockSignals(previous)

    def focusContainer(self, containerId):
        self.setScope("packages")
        self._setStatus("all")
        self.refresh()
        index = self.proxy.mapFromSource(self.model.indexForKey(containerId))
        if index.isValid():
            self.tree.setCurrentIndex(index)
            self.tree.scrollTo(index)

    def refresh(self):
        from sqlite3 import Error as DatabaseError

        try:
            revision = self.store.revision()
            if revision != self._revision:
                self._entries = self.store.queue_entries()
                self._revision = revision
        except DatabaseError:
            self.empty.setText(ui("Die Paketdatenbank ist vorübergehend nicht verfügbar.",
                                  "The package database is temporarily unavailable."))
            self.empty.show()
            return
        tasks = self.service.tasks
        waiting = {key: index for index, key in enumerate(self.service.waitingOrder())}
        tasks.sort(key=lambda task: waiting.get(task.taskId, len(waiting)))
        rows = buildQueueRows(tasks, self._entries, self.categories.categoryOf)
        if rows != self._rows:
            previous = [row.key for row in self._selectedRows()]
            self._rows = rows
            self.model.updateRows(rows)
            if previous and not self._selectedRows():
                from PySide6.QtCore import QItemSelectionModel
                for key in previous:
                    index = self.proxy.mapFromSource(self.model.indexForKey(key))
                    if index.isValid():
                        self.tree.selectionModel().select(index, QItemSelectionModel.SelectionFlag.Select |
                                                          QItemSelectionModel.SelectionFlag.Rows)
            self._updateCounts()
        self._updateEmpty()
        self._selectionChanged()

    def _updateCounts(self):
        leaves = [leaf for row in self._rows for leaf in row.leaves()]
        byStatus = Counter(row.status for row in leaves)
        packages = sum(row.kind == "container" for row in self._rows)
        singles = sum(row.kind == "task" for row in self._rows)
        categories = Counter(f"category:{row.category}" for row in leaves)
        self.scopeButtons["all"].setText(ui("Übersicht", "Overview") + f"  {len(leaves)}")
        self.scopeButtons["packages"].setText(ui("Pakete", "Packages") + f"  {packages}")
        self.scopeButtons["single"].setText(ui("Einzeldateien", "Single files") + f"  {singles}")
        for key, button in self.categoryButtons.items():
            count = categories[key]
            button.setVisible(count > 0 or self._scope == key)
            button.setText(f"{button.property('baseLabel')}  {count}")
        self.categoryHeading.setVisible(any(categories[key] for key in self.categoryButtons))
        amounts = {"all": len(leaves), **{key: sum(byStatus[s] for s in states) for key, states in STATUS_FILTERS.items()}}
        names = {"all": ui("Alle", "All"), "active": ui("Aktiv", "Active"), "waiting": ui("Wartend", "Waiting"),
                 "completed": ui("Fertig", "Complete"), "failed": ui("Fehler", "Errors")}
        for key, button in self.statusButtons.items():
            button.setText(f"{names[key]}  {amounts[key]}")
        total = sum(task.currentSnapshot()[1] for task in self.service.tasks)
        self.speed.setText(f"{_bytes(max(0, total))}/s")
        filesText = ui("1 Datei", "1 file") if len(leaves) == 1 else ui("{0} Dateien", "{0} files").format(len(leaves))
        packagesText = ui("1 Paket", "1 package") if packages == 1 else ui("{0} Pakete", "{0} packages").format(packages)
        activeText = ui("{0} aktiv", "{0} active").format(amounts["active"])
        self.summary.setText("  ·  ".join((filesText, packagesText, activeText)) if self._startupReady else
                             ui("Download-Funktionen werden geladen …", "Loading download features …"))
        self.startAll.setEnabled(self._startupReady and bool(amounts["waiting"] or amounts["failed"]))
        self.pauseAll.setEnabled(self._startupReady and bool(amounts["active"] or byStatus["waiting"]))

    def _updateEmpty(self):
        empty = self.proxy.rowCount() == 0
        self.empty.setVisible(empty)
        self.tree.setVisible(not empty)
        self.empty.setText(ui("Keine passenden Downloads.", "No matching downloads.") if self._rows else
                           ui("Füge Links hinzu oder öffne eine DLC-Datei im Eingang.",
                              "Add links or open a DLC file from the inbox."))

    def _selectedRows(self):
        return [index.data(ROW_ROLE) for index in self.tree.selectionModel().selectedRows()
                if index.data(ROW_ROLE) is not None]

    def _selectedTasks(self, rows):
        ids = dict.fromkeys(leaf.taskId for leaf in self._selectionLeaves(rows) if leaf.taskId)
        return [task for taskId in ids if (task := self.service.taskById(taskId)) is not None]

    def _selectionLeaves(self, rows):
        filtered = self._status != "all" or self._query.strip() or self._scope.startswith("category:")
        for row in rows:
            for leaf in row.leaves():
                if not filtered or self.proxy.mapFromSource(self.model.indexForKey(leaf.key)).isValid():
                    yield leaf

    def _selectionChanged(self, *_):
        rows = self._selectedRows()
        self.detail.setVisible(bool(rows) and self._preferDetails)
        if not rows:
            return
        row = rows[0]
        tasks = self._selectedTasks(rows)
        canStart = any(task.status in STARTABLE for task in tasks)
        canPrepare = any(not leaf.taskId and leaf.status in PENDING for leaf in self._selectionLeaves(rows))
        canRetry = len(rows) == 1 and not row.children and row.status == "failed"
        title = row.name if len(rows) == 1 else ui("{0} ausgewählt", "{0} selected").format(len(rows))
        width = 218 if self._wide else max(180, self.width() - 230)
        self.detailName.setText(self.detailName.fontMetrics().elidedText(title, Qt.TextElideMode.ElideMiddle, width))
        self.detailName.setToolTip(title)
        status = row.statusText
        if row.progressText != "—":
            status += f"  ·  {row.progressText}"
        self.detailStatus.setText(status if len(rows) == 1 else "")
        info = row.subtitle
        if row.extraction in EXTRACTION_LABELS:
            info += "  ·  " + ui(*EXTRACTION_LABELS[row.extraction])
        elif row.status == "gofile_queued":
            info += "\n" + ui("Prüfung beim Start mit GoFile-Premium-API-Token.",
                                "Checked on start with a GoFile Premium API token.")
        self.detailInfo.setText(info.strip() if len(rows) == 1 else "")
        hasLocation = len(rows) == len(tasks) == 1 and not row.children
        if hasLocation:
            path = tasks[0].outputFolder
            location = ui("Zielordner", "Destination") + " · " + (path.name or str(path))
            self.detailLocation.setText(self.detailLocation.fontMetrics().elidedText(location, Qt.TextElideMode.ElideMiddle, width))
            self.detailLocation.setToolTip(str(path))
        self.detailLocation.setVisible(hasLocation)
        self.detailError.setText(row.error if len(rows) == 1 else "")
        self.detailError.setVisible(bool(row.error) and len(rows) == 1)
        self.detailStart.setText(ui("Erneut versuchen", "Retry") if canRetry else ui("Starten", "Start"))
        self.detailStart.setVisible(canStart)
        self.detailPrepare.setText(ui("Erneut versuchen", "Retry") if canRetry else
                                   ui("In Warteschlange …", "Add to queue …"))
        self.detailPrepare.setVisible(canPrepare)
        self.detailPause.setVisible(any(task.status in PAUSABLE and task.canPause for task in tasks))
        self.detailExtract.setVisible(sys.platform == "win32" and len(rows) == 1 and bool(row.children) and
                                      bool(row.packageId) and row.extraction not in {"running", "completed"})
        self.detailFolder.setVisible(len(rows) == len(tasks) == 1 and not row.children and tasks[0].hasOutputFile)

    def _toggleDetails(self, enabled):
        self._preferDetails = enabled
        self._selectionChanged()

    def _startSelection(self):
        for task in self._selectedTasks(self._selectedRows()):
            if task.status in STARTABLE:
                self.service.start(task)
        self.refresh()

    def _prepareSelection(self):
        entries = {}
        wanted = {row.key for row in self._selectionLeaves(self._selectedRows())
                  if row.kind == "file" and not row.taskId and row.status in PENDING}
        for record in self._entries:
            entry = record.entry
            if entry.entry_id in wanted:
                entries[entry.entry_id] = entry
        if entries:
            self.prepareRequested.emit(list(entries.values()))

    def _pauseSelection(self):
        for task in self._selectedTasks(self._selectedRows()):
            if task.status in PAUSABLE and task.canPause:
                self.service.pause(task)
        self.refresh()

    def _extractSelection(self):
        rows = self._selectedRows()
        if len(rows) == 1 and rows[0].packageId:
            configurePackageExtraction(self, self.store, rows[0].packageId)
            self.refresh()

    def _openSelection(self):
        tasks = self._selectedTasks(self._selectedRows())
        if len(tasks) == 1:
            revealInFolder(tasks[0].outputPath)

    def _applyTheme(self):
        c = colors()
        systemFont = 'font-family: "Segoe UI";' if sys.platform == "win32" else ""
        self.setStyleSheet(f"""
            #QueuePage {{ background: {c['base']}; }}
            QLabel, QTreeView, QHeaderView {{ {systemFont} }}
            QLabel {{ color: {c['text']}; }}
            #queueTitle {{ font-size: 30px; font-weight: 600; }}
            #queueSection {{ font-size: 13px; font-weight: 600; padding: 0 7px 4px; }}
            #queueMeta {{ color: {c['muted']}; font-size: 12px; }}
            #queueSidebar, #queueDetails, #queueMeter {{ background: {c['panel']}; border: 1px solid {c['edge']}; border-radius: 12px; }}
            #queueMeter {{ background: {c['table']}; border-radius: 8px; }}
            #queueSpeed {{ font-size: 21px; font-weight: 600; color: {c['accent']}; }}
            #queueDetailTitle {{ font-size: 15px; font-weight: 600; }}
            #queueDetailStatus {{ color: {c['accent']}; font-size: 12px; }}
            #queueError {{ color: {c['error']}; }}
            #queueEmpty {{ background: {c['table']}; color: {c['muted']}; padding: 26px; border-radius: 10px; }}
            QPushButton {{ color: {c['text']}; background: {c['panel']}; border: 1px solid {c['edge']};
                          padding: 7px 10px; min-height: 17px; border-radius: 7px; }}
            QPushButton:disabled {{ color: {c['muted']}; background: {c['base']}; }}
            QPushButton:hover {{ background: {c['hover']}; }}
            QPushButton:focus {{ border-color: {c['accent']}; }}
            QPushButton:checked {{ background: {c['selection']}; color: {c['accent']}; }}
            #queuePrimary {{ background: {c['action']}; color: {c['onAction']}; font-weight: 600; }}
            #queuePrimary:hover {{ background: {c['accent']}; }}
            #queueScope {{ text-align: left; background: transparent; padding-left: 9px; border-color: transparent; }}
            #queueScope:checked {{ background: {c['selection']}; color: {c['accent']}; border-color: {c['edge']}; }}
            #queueScope:hover {{ background: {c['hover']}; }}
            #queueFilter {{ padding: 4px 10px; }}
            QTreeView {{ color: {c['text']}; background: {c['table']}; alternate-background-color: {c['base']};
                         border: 1px solid {c['edge']}; border-radius: 9px; outline: 0; }}
            QTreeView::item {{ border-bottom: 1px solid {c['edge']}; }}
            QTreeView::item:selected {{ background: {c['selection']}; }}
            QTreeView::item:hover:!selected {{ background: {c['hover']}; }}
            QHeaderView::section {{ color: {c['muted']}; background: {c['panel']}; font-weight: 600;
                                    border: 0; border-bottom: 1px solid {c['edge']}; padding: 9px; }}
        """)
        self.tree.viewport().update()
