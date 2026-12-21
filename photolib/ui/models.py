"""Qt models for the browse UI, backed by SQLite through ``photolib.core.browse``.

The timeline is a ListView of *rows* (a month header, or one row of tiles) rather
than a GridView, so month headers can span the full width; with 50,000+ items
only the visible rows are ever instantiated.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QByteArray,
    QModelIndex,
    QObject,
    Qt,
    QUrl,
    Signal,
    Slot,
)

from photolib.core import browse
from photolib.core.browse import BrowseFilter, GridItem, GridRow
from photolib.core.db import Library
from photolib.core.fileops import long_path


class TimelineModel(QAbstractListModel):
    RowType, Title, Meta, Year, Tiles = range(Qt.UserRole + 1, Qt.UserRole + 6)

    def __init__(self, controller: LibraryController) -> None:
        super().__init__(controller)
        self._c = controller
        self._rows: list[GridRow] = []

    def roleNames(self) -> dict[int, QByteArray]:
        return {
            self.RowType: QByteArray(b"rowType"),
            self.Title: QByteArray(b"title"),
            self.Meta: QByteArray(b"meta"),
            self.Year: QByteArray(b"year"),
            self.Tiles: QByteArray(b"tiles"),
        }

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        r = self._rows[index.row()]
        if role == self.RowType:
            return r.kind
        if role == self.Title:
            return r.title
        if role == self.Meta:
            return r.meta
        if role == self.Year:
            return r.year if r.year is not None else -1
        if role == self.Tiles:
            return [self._c.tile(i) for i in range(r.start, r.start + r.count)] if r.kind == "tiles" else []
        return None

    def set_rows(self, rows: list[GridRow]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def rows(self) -> list[GridRow]:
        return self._rows

    def refresh_items(self, item_indexes: set[int]) -> None:
        """Re-render the tile rows holding these item indexes (selection changes)."""
        for n, r in enumerate(self._rows):
            if r.kind == "tiles" and any(r.start <= i < r.start + r.count for i in item_indexes):
                idx = self.index(n)
                self.dataChanged.emit(idx, idx, [self.Tiles])


class ItemListModel(QAbstractListModel):
    """The flat, filtered item list: the viewer's filmstrip and prev/next."""

    ItemId, Kind = range(Qt.UserRole + 1, Qt.UserRole + 3)

    def __init__(self, controller: LibraryController) -> None:
        super().__init__(controller)
        self._items: list[GridItem] = []

    def roleNames(self) -> dict[int, QByteArray]:
        return {self.ItemId: QByteArray(b"itemId"), self.Kind: QByteArray(b"kind")}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._items):
            return None
        it = self._items[index.row()]
        if role == self.ItemId:
            return it.id
        if role == self.Kind:
            return it.kind
        return None

    def set_items(self, items: list[GridItem]) -> None:
        self.beginResetModel()
        self._items = items
        self.endResetModel()


class LibraryController(QObject):
    """Everything QML talks to: filters, the timeline rows, selection, item details."""

    changed = Signal()
    selectionChanged = Signal()
    columnsChanged = Signal()

    def __init__(self, lib: Library, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._lib = lib
        self._filter = BrowseFilter()
        self._columns = 6
        self._items: list[GridItem] = []
        self._index_by_id: dict[int, int] = {}
        self._selected: set[int] = set()  # item ids
        self._month_tags: dict[str, list[str]] = {}
        self._timeline = TimelineModel(self)
        self._list = ItemListModel(self)
        # id -> (absolute path, sha1, kind, on_laptop), read by the image provider threads
        self.media_index: dict[int, tuple[Path, str, str, bool]] = {}
        self.reload()

    # ----------------------------------------------------------- loading

    @property
    def library(self) -> Library:
        return self._lib

    @Slot()
    def reload(self) -> None:
        self._items = browse.query_items(self._lib.conn, self._filter)
        self._index_by_id = {it.id: n for n, it in enumerate(self._items)}
        self._month_tags = browse.month_tags(self._lib.conn, self._filter)
        self._selected &= set(self._index_by_id)
        self.media_index = {
            it.id: (self._lib.root / it.rel_path, it.sha1, it.kind, it.on_laptop) for it in self._items
        }
        self._list.set_items(self._items)
        self._rebuild_rows()
        self.changed.emit()
        self.selectionChanged.emit()

    def _rebuild_rows(self) -> None:
        self._timeline.set_rows(
            browse.build_rows(
                self._items, self._columns, by_date=self._filter.by_date, month_tags=self._month_tags
            )
        )

    def tile(self, index: int) -> dict:
        it = self._items[index]
        return {
            "index": index,
            "itemId": it.id,
            "video": it.kind == "video",
            "duration": browse.format_duration(it.duration) if it.kind == "video" else "",
            "onLaptop": it.on_laptop,
            "hasRaw": it.has_raw,
            "selected": it.id in self._selected,
        }

    # ----------------------------------------------------------- properties

    def _get_timeline(self) -> TimelineModel:
        return self._timeline

    timeline = Property(QObject, _get_timeline, constant=True)

    def _get_items(self) -> ItemListModel:
        return self._list

    items = Property(QObject, _get_items, constant=True)

    def _get_columns(self) -> int:
        return self._columns

    def _set_columns(self, n: int) -> None:
        n = max(1, int(n))
        if n != self._columns:
            self._columns = n
            self._rebuild_rows()
            self.columnsChanged.emit()
            self.changed.emit()

    columns = Property(int, _get_columns, _set_columns, notify=columnsChanged)

    def _get_kind(self) -> str:
        return self._filter.kind

    def _set_kind(self, kind: str) -> None:
        if kind in browse.KINDS and kind != self._filter.kind:
            self._filter = BrowseFilter(kind, self._filter.hide_whatsapp, self._filter.sort)
            self.reload()

    kind = Property(str, _get_kind, _set_kind, notify=changed)

    def _get_hide_wa(self) -> bool:
        return self._filter.hide_whatsapp

    def _set_hide_wa(self, hide: bool) -> None:
        if bool(hide) != self._filter.hide_whatsapp:
            self._filter = BrowseFilter(self._filter.kind, bool(hide), self._filter.sort)
            self.reload()

    hideWhatsApp = Property(bool, _get_hide_wa, _set_hide_wa, notify=changed)

    def _get_sort(self) -> str:
        return self._filter.sort

    def _set_sort(self, sort: str) -> None:
        if sort in browse.SORTS and sort != self._filter.sort:
            self._filter = BrowseFilter(self._filter.kind, self._filter.hide_whatsapp, sort)
            self.reload()

    sort = Property(str, _get_sort, _set_sort, notify=changed)

    def _get_sort_label(self) -> str:
        return browse.SORT_LABELS[self._filter.sort]

    sortLabel = Property(str, _get_sort_label, notify=changed)

    def _get_sort_options(self) -> list:
        return [{"key": k, "label": v} for k, v in browse.SORT_LABELS.items()]

    sortOptions = Property("QVariantList", _get_sort_options, constant=True)

    def _get_count(self) -> int:
        return len(self._items)

    count = Property(int, _get_count, notify=changed)

    def _get_years(self) -> list:
        return [
            {"year": y if y is not None else -1, "label": str(y) if y is not None else "Undated", "row": row}
            for y, row in browse.year_index(self._timeline.rows())
        ]

    years = Property("QVariantList", _get_years, notify=changed)

    def _get_root(self) -> str:
        return str(self._lib.root)

    libraryRoot = Property(str, _get_root, constant=True)

    def _get_backup(self) -> list:
        rows = self._lib.conn.execute(
            "SELECT label, last_sync_at FROM backup_targets ORDER BY label"
        ).fetchall()
        return [{"label": label, "lastSync": last or ""} for label, last in rows]

    backupDrives = Property("QVariantList", _get_backup, notify=changed)

    # ----------------------------------------------------------- selection

    def _get_selected_count(self) -> int:
        return len(self._selected)

    selectedCount = Property(int, _get_selected_count, notify=selectionChanged)

    @Slot(int)
    def toggleSelected(self, index: int) -> None:
        if not 0 <= index < len(self._items):
            return
        item_id = self._items[index].id
        self._selected ^= {item_id}
        self._timeline.refresh_items({index})
        self.selectionChanged.emit()

    @Slot()
    def clearSelection(self) -> None:
        indexes = {self._index_by_id[i] for i in self._selected if i in self._index_by_id}
        self._selected.clear()
        self._timeline.refresh_items(indexes)
        self.selectionChanged.emit()

    # ----------------------------------------------------------- items

    @Slot(int, result=int)
    def rowYear(self, row: int) -> int:
        """Year shown at a timeline row; -1 = Undated, -2 = no year (non-date sorts)."""
        rows = self._timeline.rows()
        if not 0 <= row < len(rows) or not self._filter.by_date:
            return -2
        year = rows[row].year
        return year if year is not None else -1

    @Slot(int, result=int)
    def rowForItem(self, index: int) -> int:
        for n, r in enumerate(self._timeline.rows()):
            if r.kind == "tiles" and r.start <= index < r.start + r.count:
                return n
        return -1

    @Slot(int, result=int)
    def itemIdAt(self, index: int) -> int:
        return self._items[index].id if 0 <= index < len(self._items) else -1

    @Slot(int, result="QVariantMap")
    def details(self, index: int) -> dict:
        if not 0 <= index < len(self._items):
            return {}
        return browse.item_details(self._lib.conn, self._items[index].id)

    @Slot(int, result=QUrl)
    def videoUrl(self, index: int) -> QUrl:
        if not 0 <= index < len(self._items):
            return QUrl()
        it = self._items[index]
        return QUrl.fromLocalFile(str(self._lib.root / it.rel_path)) if it.on_laptop else QUrl()

    @Slot(int, str, result=bool)
    def addTag(self, index: int, name: str) -> bool:
        name = " ".join(name.split())
        if not name or not 0 <= index < len(self._items):
            return False
        conn = self._lib.conn
        row = conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
        tag_id = row[0] if row else conn.execute(
            "INSERT INTO tags(name, kind) VALUES (?, 'other')", (name,)
        ).lastrowid
        conn.execute(
            "INSERT OR IGNORE INTO item_tags(item_id, tag_id, source) VALUES (?, ?, 'manual')",
            (self._items[index].id, tag_id),
        )
        conn.commit()
        return True

    @Slot(int)
    def showInFolder(self, index: int) -> None:
        """Open Explorer with the file selected (the selection's first item if index < 0)."""
        if index < 0:
            index = min((self._index_by_id[i] for i in self._selected if i in self._index_by_id), default=-1)
        if not 0 <= index < len(self._items):
            return
        path = self._lib.root / self._items[index].rel_path
        if sys.platform == "win32":
            if long_path(path).exists():
                subprocess.Popen(["explorer", "/select,", str(path)])
            else:
                os.startfile(path.parent)  # type: ignore[attr-defined]
