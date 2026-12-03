from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from collections.abc import Callable
from time import time
from typing import Any, TYPE_CHECKING

from app.signal import Signal
from loguru import logger

from app.config.cfg import saveLastOutputFolder
from app.models.task import ResourceTaskOptions, TaskError, TaskOptions, toTaskError

if TYPE_CHECKING:
    from app.models.task import Task


@dataclass
class DraftItem:
    url: str
    parseId: str = ""
    task: Task | None = None
    error: TaskError | None = None
    categoryOverride: str | None = None
    confirmedOptions: dict | None = None
    confirmedAutoStart: bool = True
    dlcEntryIds: list[str] = field(default_factory=list)
    providerName: str = ""
    transferUrl: str = field(default="", repr=False)
    preferredName: str = ""


class TaskDraft:
    parsingBusyChanged = Signal(bool)
    parseSucceeded = Signal(str, object)
    parseFailed = Signal(str, object)
    itemsChanged = Signal()
    itemsCleared = Signal()
    addFailed = Signal(list, object)
    packageStateChanged = Signal(list, str, str)

    def __init__(self, coroutineRunner, featureService, add: Callable[[Task, bool], bool]):
        self._coroutineRunner = coroutineRunner
        self._featureService = featureService
        self._add = add
        self._items: list[DraftItem] = []
        self._baseOptions: dict[str, Any] = {}
        self._providerLinks: dict[str, tuple[str, str]] = {}
        self._packageEntries: dict[str, list[str]] = {}
        self._packageNames: dict[str, str] = {}

    def setProviderLinks(self, links: dict[str, tuple[str, str]]) -> None:
        self._providerLinks.update(links)
        changed = [item for item in self._items if item.url in links]
        for item in changed:
            if item.parseId:
                self._coroutineRunner.cancel(item.parseId)
            item.providerName, item.transferUrl = links[item.url]
            item.task = None
        if changed:
            self._resubmit(changed)

    def urls(self) -> list[str]:
        return [item.url for item in self._items]

    def items(self) -> list[DraftItem]:
        return list(self._items)

    def itemByUrl(self, url: str) -> DraftItem | None:
        for item in self._items:
            if item.url == url:
                return item
        return None

    def taskByUrl(self, url: str) -> Task | None:
        item = self.itemByUrl(url)
        return item.task if item else None

    def failCount(self) -> int:
        return sum(1 for item in self._items if item.error is not None)

    def canConfirm(self) -> bool:
        return any(item.parseId or item.task is not None for item in self._items)

    def update(self, url: str, mutate: Callable[[Task], None]) -> None:
        item = self.itemByUrl(url)
        if item is None or item.task is None:
            return
        mutate(item.task)
        self.itemsChanged.emit()

    def setBaseOptions(self, options: dict) -> None:
        self._baseOptions = options
        for item in self._items:
            if item.task is not None:
                item.task.setOptions(self._buildOptions(item))
        self.itemsChanged.emit()

    def setUrlCategory(self, url: str, categoryId: str | None) -> None:
        item = self.itemByUrl(url)
        if item is None:
            return
        item.categoryOverride = categoryId
        if item.task is not None:
            item.task.category = categoryId
        self.itemsChanged.emit()

    def setUrls(self, urls: list[str]) -> None:
        seen: set[str] = set()
        urls = [u for u in urls if u not in seen and not seen.add(u)]
        self._providerLinks = {url: link for url, link in self._providerLinks.items() if url in seen}

        previous = self._items
        bound = {item.url: item.dlcEntryIds for item in previous if item.dlcEntryIds}
        sources = {item.url: (item.providerName, item.transferUrl) for item in previous if item.providerName}
        sources.update(self._providerLinks)
        knownNames = {item.url: item.preferredName for item in previous if item.preferredName}
        discarded = [key for url, ids in bound.items() if url not in seen for key in ids]
        if discarded:
            self.packageStateChanged.emit(discarded, "cancelled", "")
        previousUrls = [item.url for item in previous]
        nextItems: list[DraftItem] = []
        submitErrors: list[tuple[str, TaskError]] = []
        matcher = SequenceMatcher(a=previousUrls, b=urls, autojunk=False)

        for tag, oldStart, oldEnd, newStart, newEnd in matcher.get_opcodes():
            if tag == "equal":
                nextItems.extend(previous[oldStart:oldEnd])
                continue
            for item in previous[oldStart:oldEnd]:
                if item.parseId:
                    self._coroutineRunner.cancel(item.parseId)
                    item.parseId = ""
            for url in urls[newStart:newEnd]:
                provider, transfer = sources.get(url, ("", ""))
                pending = self._packageEntries.pop(url, [])
                name = self._packageNames.pop(url, knownNames.get(url, ""))
                item = DraftItem(url=url, dlcEntryIds=bound.get(url, []) + pending, providerName=provider,
                                 transferUrl=transfer, preferredName=name)
                if pending:
                    self.packageStateChanged.emit(pending, "prepared", "")
                self._submit(item)
                if item.error is not None:
                    submitErrors.append((url, item.error))
                nextItems.append(item)

        self._items = nextItems
        self.parsingBusyChanged.emit(self._isParsing())
        for url, error in submitErrors:
            self.parseFailed.emit(url, error)
        self.itemsChanged.emit()

    def attachPackageEntries(self, byUrl: dict[str, list[str]], names: dict[str, str] | None = None) -> None:
        names = names or {}
        changed = []
        for url, entryIds in byUrl.items():
            item = self.itemByUrl(url)
            if item is None:
                self._packageEntries[url] = list(dict.fromkeys([*self._packageEntries.get(url, []), *entryIds]))
                if url in names:
                    self._packageNames[url] = names[url]
                continue
            wasGrouped = bool(item.dlcEntryIds)
            item.dlcEntryIds = list(dict.fromkeys([*item.dlcEntryIds, *entryIds]))
            name = names.get(url, item.preferredName)
            if not wasGrouped or item.error or name != item.preferredName:
                item.preferredName = name
                if item.parseId:
                    self._coroutineRunner.cancel(item.parseId)
                item.task = None
                changed.append(item)
            else:
                self.packageStateChanged.emit(entryIds, "prepared", "")
        if changed:
            self._resubmit(changed)

    def refresh(self, url: str) -> None:
        item = self.itemByUrl(url)
        if item is not None and item.error is not None:
            self._resubmit([item])

    def refreshFailed(self) -> None:
        self._resubmit([item for item in self._items if item.error is not None])

    def _resubmit(self, items: list[DraftItem]) -> None:
        for item in items:
            if item.dlcEntryIds:
                self.packageStateChanged.emit(item.dlcEntryIds, "prepared", "")
            self._submit(item)
        self.parsingBusyChanged.emit(self._isParsing())
        for item in items:
            if item.error is not None:
                self.parseFailed.emit(item.url, item.error)
        self.itemsChanged.emit()

    def _submit(self, item: DraftItem) -> None:
        item.error = None
        options = {**self._baseOptions, "url": item.url, "providerName": item.providerName,
                   "transferUrl": item.transferUrl, "shouldRequireFile": bool(item.dlcEntryIds)}
        try:
            taskOptions = (ResourceTaskOptions.fromOptions({**options, "name": item.preferredName})
                           if item.preferredName else TaskOptions.fromOptions(options))
            item.parseId = self._coroutineRunner.submit(
                self._featureService.parse(taskOptions),
                done=self._onParsed,
                failed=self._onParseFailed,
                item=item,
            )
        except Exception as e:
            logger.warning("Download konnte nicht vorbereitet werden ({})", type(e).__name__)
            item.error = toTaskError(e)
            if item.dlcEntryIds:
                self.packageStateChanged.emit(item.dlcEntryIds, "failed", "Der Downloadlink konnte nicht gelesen werden.")

    def addParsedTasks(self, tasks: list[Task]) -> list[str]:
        if not tasks:
            return []

        byUrl = {item.url: item for item in self._items}
        newUrls: list[str] = []

        for task in tasks:
            url = task.url
            item = byUrl.get(url)
            if item is not None:
                if item.task is not None:
                    continue
                if item.parseId:
                    self._coroutineRunner.cancel(item.parseId)
                    item.parseId = ""
            else:
                newUrls.append(url)
                item = DraftItem(url=url)
                self._items.append(item)
                byUrl[url] = item

            task.setOptions(self._buildOptions(item))
            if getattr(task, "providerName", "") and task.steps:
                item.providerName, item.transferUrl = task.providerName, task.steps[0].url
            if task.dlcEntryIds:
                item.dlcEntryIds = list(dict.fromkeys([*item.dlcEntryIds, *task.dlcEntryIds]))
            item.error = None
            item.task = task
            self.parseSucceeded.emit(url, task)

        self.parsingBusyChanged.emit(self._isParsing())
        self.itemsChanged.emit()
        return newUrls

    def confirm(self, autoStart=True) -> None:
        failures: list[tuple[Task, TaskError]] = []
        for item in self._items:
            if item.task is not None:
                if error := self._addTask(item, item.task, self._buildOptions(item), autoStart):
                    failures.append((item.task, error))
            elif item.parseId:
                item.confirmedOptions = self._buildOptions(item)
                item.confirmedAutoStart = autoStart

        for item in self._items:
            if item.parseId and item.confirmedOptions is None:
                self._coroutineRunner.cancel(item.parseId)
                item.parseId = ""

        self._items = [item for item in self._items if item.error is not None]
        self._providerLinks = {item.url: self._providerLinks[item.url] for item in self._items
                               if item.url in self._providerLinks}
        self.parsingBusyChanged.emit(self._isParsing())
        self.itemsChanged.emit()
        for task, error in failures:
            self.addFailed.emit([task], error)

    def clear(self) -> None:
        discarded = [key for item in self._items for key in item.dlcEntryIds if item.error is None]
        if discarded:
            self.packageStateChanged.emit(discarded, "cancelled", "")
        for item in self._items:
            if item.parseId:
                self._coroutineRunner.cancel(item.parseId)
                item.parseId = ""
        self._items.clear()
        self._providerLinks.clear()
        self._packageEntries.clear()
        self._packageNames.clear()
        self.itemsCleared.emit()
        self.parsingBusyChanged.emit(self._isParsing())

    def _buildOptions(self, item: DraftItem) -> dict[str, Any]:
        options = self._baseOptions.copy()
        if item.categoryOverride is not None:
            options["category"] = item.categoryOverride
        return options

    def _isParsing(self) -> bool:
        return any(item.parseId for item in self._items)

    def _addTask(self, item: DraftItem, task: Task, options: dict[str, Any], autoStart: bool) -> TaskError | None:
        task.setOptions(options)
        if item.dlcEntryIds:
            task.dlcEntryIds = list(item.dlcEntryIds)
            task.dlcConfirmedAt = time()
        folder = task.outputFolder
        try:
            self._add(task, autoStart)
        except TaskError as e:
            if item.dlcEntryIds:
                self.packageStateChanged.emit(item.dlcEntryIds, "failed", "Die Aufgabe konnte nicht angelegt werden.")
            return e
        saveLastOutputFolder(folder)
        return None

    def _onParsed(self, task: Task, item: DraftItem) -> None:
        if item.confirmedOptions is not None:
            options = item.confirmedOptions
            item.confirmedOptions = None
            if error := self._addTask(item, task, options, item.confirmedAutoStart):
                self.addFailed.emit([task], error)
            return

        if not item.parseId:
            return

        item.parseId = ""
        task.setOptions(self._buildOptions(item))
        item.task = task
        self.parseSucceeded.emit(item.url, task)
        self.parsingBusyChanged.emit(self._isParsing())
        self.itemsChanged.emit()

    def _onParseFailed(self, error, item: DraftItem) -> None:
        if item.dlcEntryIds and (item.confirmedOptions is not None or item.parseId):
            from app.i18n import toLocalizedError
            detail = toLocalizedError(error) if isinstance(error, TaskError) else "Der Downloadlink konnte nicht gelesen werden."
            self.packageStateChanged.emit(item.dlcEntryIds, "failed", detail)
        if item.confirmedOptions is not None:
            item.confirmedOptions = None
            item.parseId = ""
            logger.warning("Hintergrundanalyse fehlgeschlagen ({})", type(error).__name__)
            if self.itemByUrl(item.url) is None:
                item.error = toTaskError(error)
                self._items.append(item)
                self.parseFailed.emit(item.url, item.error)
                self.itemsChanged.emit()
            return

        if not item.parseId:
            return

        item.parseId = ""
        item.error = toTaskError(error)
        self.parseFailed.emit(item.url, item.error)
        logger.warning("Downloadanalyse fehlgeschlagen ({})", type(error).__name__)
        self.parsingBusyChanged.emit(self._isParsing())
        self.itemsChanged.emit()
