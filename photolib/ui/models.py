"""Qt models for the browse UI, backed by SQLite through ``photolib.core``.

The timeline is a ListView of *rows* (a month header, or one row of tiles) rather
than a GridView, so month headers can span the full width; with 50,000+ items
only the visible rows are ever instantiated.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import replace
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

from photolib.core import browse, printing, saved, tagging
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
        same_shape = len(rows) == len(self._rows) and all(
            (a.kind, a.start, a.count) == (b.kind, b.start, b.count) for a, b in zip(rows, self._rows)
        )
        if same_shape and rows:
            # Same layout (e.g. after tagging): update in place so the view keeps its scroll position.
            self._rows = rows
            self.dataChanged.emit(self.index(0), self.index(len(rows) - 1))
            return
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
        if [i.id for i in items] == [i.id for i in self._items]:
            self._items = items
            return
        self.beginResetModel()
        self._items = items
        self.endResetModel()


class DictListModel(QAbstractListModel):
    """A list of dicts with fixed keys, each key a role (albums, the tag list)."""

    def __init__(self, keys: list[str], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._keys = keys
        self._rows: list[dict] = []

    def roleNames(self) -> dict[int, QByteArray]:
        return {Qt.UserRole + 1 + n: QByteArray(k.encode()) for n, k in enumerate(self._keys)}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        n = role - Qt.UserRole - 1
        return self._rows[index.row()].get(self._keys[n]) if 0 <= n < len(self._keys) else None

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()


def _thousands(n: int) -> str:
    return f"{n:,}"


class LibraryController(QObject):
    """Everything QML talks to: search, the timeline rows, selection, tags, albums."""

    changed = Signal()  # the item list / filter changed
    selectionChanged = Signal()
    columnsChanged = Signal()
    tagsChanged = Signal()  # tags or albums changed (names, kinds, counts)
    savedChanged = Signal()
    albumsFilterChanged = Signal()
    ignoreChanged = Signal()
    printsChanged = Signal()  # something was queued, exported or printed
    printNotice = Signal(str)  # short message for a toast
    printAgainAsked = Signal("QVariantList", str)  # item ids, "Printed on <date>. Add again?"

    def __init__(self, lib: Library, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._lib = lib
        self._filter = BrowseFilter()
        self._columns = 6
        self._items: list[GridItem] = []
        self._index_by_id: dict[int, int] = {}
        self._selected: set[int] = set()  # item ids
        self._month_tags: dict[str, list[str]] = {}
        self._active_saved = -1
        self._timeline = TimelineModel(self)
        self._list = ItemListModel(self)
        self._albums = DictListModel(["tagId", "name", "kind", "kindLabel", "countText", "covers"], self)
        self._album_kind = "all"
        self._album_query = ""
        self._tag_rows = DictListModel(["tagId", "name", "kind", "count"], self)
        # id -> (absolute path, sha1, kind, on_laptop), read by the image provider threads
        self.media_index: dict[int, tuple[Path, str, str, bool]] = {}
        self.reload()
        self._reload_tags()

    # ----------------------------------------------------------- loading

    @property
    def library(self) -> Library:
        return self._lib

    @property
    def filter(self) -> BrowseFilter:
        return self._filter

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

    def _set_filter(self, f: BrowseFilter, *, keep_saved: bool = False) -> None:
        if f == self._filter:
            return
        self._filter = f
        if not keep_saved:
            self._active_saved = -1
        self.reload()

    def _rebuild_rows(self) -> None:
        self._timeline.set_rows(
            browse.build_rows(
                self._items, self._columns, by_date=self._filter.by_date, month_tags=self._month_tags
            )
        )

    def _reload_tags(self) -> None:
        conn = self._lib.conn
        kind = None if self._album_kind == "all" else self._album_kind
        self._albums.set_rows([
            {
                "tagId": a.id,
                "name": a.name,
                "kind": a.kind,
                "kindLabel": " · ".join(p for p in (tagging.KIND_LABELS.get(a.kind, a.kind),
                                                    a.span if a.kind in ("event", "other") else "") if p),
                "countText": _thousands(a.count),
                "covers": list(a.cover_ids),
            }
            for a in tagging.list_albums(conn, kind=kind, query=self._album_query)
        ])
        self._tag_rows.set_rows([
            {"tagId": t.id, "name": t.name, "kind": t.kind, "count": t.count} for t in tagging.list_tags(conn)
        ])
        self.tagsChanged.emit()

    def _after_tag_edit(self) -> None:
        """Tags changed: albums, month meta lines and tag searches may all change."""
        self._reload_tags()
        self.reload()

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
            "print": it.print_state,
        }

    # ----------------------------------------------------------- timeline properties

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
        if kind in browse.KINDS:
            self._set_filter(self._filter.with_(kind=kind))

    kind = Property(str, _get_kind, _set_kind, notify=changed)

    def _get_sort(self) -> str:
        return self._filter.sort

    def _set_sort(self, sort: str) -> None:
        if sort in browse.SORTS:
            self._set_filter(self._filter.with_(sort=sort), keep_saved=True)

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

    def _get_all_years(self) -> list:
        """Every year in the library (for the year filter), newest first."""
        return [r[0] for r in self._lib.conn.execute(
            "SELECT DISTINCT CAST(substr(taken_at, 1, 4) AS INTEGER) FROM items "
            "WHERE taken_at IS NOT NULL AND deleted_at IS NULL ORDER BY 1 DESC")]

    allYears = Property("QVariantList", _get_all_years, notify=changed)

    def _get_root(self) -> str:
        return str(self._lib.root)

    libraryRoot = Property(str, _get_root, constant=True)

    # ----------------------------------------------------------- backup drives / settings

    def set_connected_drives(self, drives: list) -> None:
        """Called by the BackupController when drives come and go (offloaded videos play from them)."""
        self._drives = list(drives)

    def _drive_copy(self, rel_path: str) -> Path | None:
        from photolib.core.backup import locate_on_drives

        return locate_on_drives(self._lib, rel_path, getattr(self, "_drives", []))

    def _get_tag_ignore(self) -> list:
        return self._lib.tag_ignore()

    tagIgnore = Property("QVariantList", _get_tag_ignore, notify=ignoreChanged)

    @Slot(str)
    def addIgnore(self, name: str) -> None:
        name = name.strip()
        if name:
            self._lib.conn.execute("INSERT OR IGNORE INTO tag_ignore(name) VALUES (?)", (name,))
            self._lib.conn.commit()
            self.ignoreChanged.emit()

    @Slot(str)
    def removeIgnore(self, name: str) -> None:
        self._lib.conn.execute("DELETE FROM tag_ignore WHERE name = ?", (name,))
        self._lib.conn.commit()
        self.ignoreChanged.emit()

    # ----------------------------------------------------------- search

    def _get_search_tags(self) -> list:
        return list(self._filter.tags)

    searchTags = Property("QVariantList", _get_search_tags, notify=changed)

    def _get_search_text(self) -> str:
        return self._filter.text

    searchText = Property(str, _get_search_text, notify=changed)

    @Slot(str)
    def addSearchTag(self, name: str) -> None:
        name = tagging.clean_name(name)
        if name and name.casefold() not in {t.casefold() for t in self._filter.tags}:
            self._set_filter(self._filter.with_(tags=(*self._filter.tags, name)))

    @Slot(str)
    def removeSearchTag(self, name: str) -> None:
        self._set_filter(self._filter.with_(tags=tuple(t for t in self._filter.tags if t != name)))

    @Slot(str)
    def setSearchText(self, text: str) -> None:
        self._set_filter(self._filter.with_(text=" ".join(text.split())))

    @Slot(str, result=bool)
    def isTag(self, name: str) -> bool:
        return self._lib.conn.execute(
            "SELECT 1 FROM tags WHERE name = ?", (tagging.clean_name(name),)).fetchone() is not None

    @Slot(str)
    def openTag(self, name: str) -> None:
        """Show one album (tag) on the timeline."""
        self._set_filter(BrowseFilter(sort=self._filter.sort, tags=(name,)))

    def _get_year(self) -> int:
        return self._filter.year or 0

    def _set_year(self, year: int) -> None:
        self._set_filter(self._filter.with_(year=int(year) or None))

    filterYear = Property(int, _get_year, _set_year, notify=changed)

    def _get_date_from(self) -> str:
        return self._filter.date_from or ""

    def _get_date_to(self) -> str:
        return self._filter.date_to or ""

    dateFrom = Property(str, _get_date_from, notify=changed)
    dateTo = Property(str, _get_date_to, notify=changed)

    @Slot(str, str, result=bool)
    def setDateRange(self, date_from: str, date_to: str) -> bool:
        """Both YYYY-MM-DD or empty. False (nothing changed) if either is not a real date."""
        candidate = self._filter.with_(date_from=date_from.strip() or None, date_to=date_to.strip() or None)
        try:
            candidate.validate()
            for d in (candidate.date_from, candidate.date_to):
                if d:
                    browse.date.fromisoformat(d)
        except ValueError:
            return False
        self._set_filter(candidate)
        return True

    def _get_untagged(self) -> bool:
        return self._filter.untagged

    def _set_untagged(self, value: bool) -> None:
        self._set_filter(self._filter.with_(untagged=bool(value)))

    untaggedOnly = Property(bool, _get_untagged, _set_untagged, notify=changed)

    def _get_hidden_sources(self) -> list:
        return list(self._filter.hidden_sources)

    hiddenSources = Property("QVariantList", _get_hidden_sources, notify=changed)

    def _get_source_options(self) -> list:
        return [{"key": s, "label": s or "Unknown source"} for s in browse.SOURCES]

    sourceOptions = Property("QVariantList", _get_source_options, constant=True)

    @Slot(str)
    def toggleSource(self, source: str) -> None:
        hidden = list(self._filter.hidden_sources)
        hidden.remove(source) if source in hidden else hidden.append(source)
        order = {s: n for n, s in enumerate(browse.SOURCES)}
        self._set_filter(self._filter.with_(hidden_sources=tuple(sorted(hidden, key=lambda s: order.get(s, 99)))))

    def _get_source_label(self) -> str:
        hidden = self._filter.hidden_sources
        if not hidden:
            return "Source: all"
        if hidden == ("WhatsApp",):
            return "Source: all · WhatsApp hidden"
        shown = [s for s in browse.SOURCES if s and s not in hidden]
        return "Source: " + (", ".join(shown) if shown else "none")

    sourceLabel = Property(str, _get_source_label, notify=changed)

    def _get_extra_filters(self) -> int:
        f = self._filter
        return sum(bool(x) for x in (f.year, f.date_from or f.date_to, f.untagged, f.printing))

    def _get_print_filter(self) -> str:
        return self._filter.printing

    def _set_print_filter(self, value: str) -> None:
        if value in browse.PRINT_FILTERS:
            self._set_filter(self._filter.with_(printing=value))

    printFilter = Property(str, _get_print_filter, _set_print_filter, notify=changed)

    def _get_print_filter_options(self) -> list:
        return [{"key": k, "label": browse.PRINT_FILTER_LABELS[k]} for k in browse.PRINT_FILTERS]

    printFilterOptions = Property("QVariantList", _get_print_filter_options, constant=True)

    extraFilterCount = Property(int, _get_extra_filters, notify=changed)

    def _get_is_search(self) -> bool:
        return self._filter.is_search

    isSearch = Property(bool, _get_is_search, notify=changed)

    def _get_status(self) -> str:
        n = len(self._items)
        noun = "item" if n == 1 else "items"
        if self._filter.is_search:
            return f"{_thousands(n)} {'match' if n == 1 else 'matches'} for {self._filter.describe()}"
        return f"{_thousands(n)} {noun}"

    statusText = Property(str, _get_status, notify=changed)

    @Slot()
    def clearSearch(self) -> None:
        self._set_filter(BrowseFilter(sort=self._filter.sort))

    # ----------------------------------------------------------- saved searches (smart albums)

    def _get_saved(self) -> list:
        return [{"id": s.id, "name": s.name, "description": s.filter.describe()}
                for s in saved.list_all(self._lib.conn)]

    savedSearches = Property("QVariantList", _get_saved, notify=savedChanged)

    def _get_active_saved(self) -> int:
        return self._active_saved

    activeSavedSearch = Property(int, _get_active_saved, notify=changed)

    @Slot(str, result=bool)
    def saveSearch(self, name: str) -> bool:
        try:
            self._active_saved = saved.save(self._lib.conn, name, self._filter)
        except ValueError:
            return False
        self.savedChanged.emit()
        self.changed.emit()
        return True

    @Slot(int)
    def openSavedSearch(self, search_id: int) -> None:
        s = saved.get(self._lib.conn, search_id)
        if s:
            self._filter = BrowseFilter()  # force a reload even if the filter is the same
            self._set_filter(s.filter, keep_saved=True)
            self._active_saved = search_id
            self.changed.emit()

    @Slot(int, str, result=bool)
    def renameSavedSearch(self, search_id: int, name: str) -> bool:
        try:
            saved.rename(self._lib.conn, search_id, name)
        except ValueError:
            return False
        self.savedChanged.emit()
        return True

    @Slot(int)
    def deleteSavedSearch(self, search_id: int) -> None:
        saved.delete(self._lib.conn, search_id)
        if self._active_saved == search_id:
            self._active_saved = -1
        self.savedChanged.emit()
        self.changed.emit()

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
    def selectAll(self) -> None:
        self._selected = set(self._index_by_id)
        self._timeline.refresh_items(set(range(len(self._items))))
        self.selectionChanged.emit()

    @Slot()
    def clearSelection(self) -> None:
        indexes = {self._index_by_id[i] for i in self._selected if i in self._index_by_id}
        self._selected.clear()
        self._timeline.refresh_items(indexes)
        self.selectionChanged.emit()

    def _selected_ids(self) -> list[int]:
        return sorted(self._selected, key=lambda i: self._index_by_id.get(i, 0))

    # ----------------------------------------------------------- tags on items

    @Slot(str, "QVariantList", result="QVariantList")
    def suggestTags(self, text: str, exclude: list) -> list:
        return tagging.suggest(self._lib.conn, text, exclude=[str(e) for e in exclude or []])

    def _get_tag_kinds(self) -> list:
        return [{"key": k, "label": tagging.KIND_LABELS[k]} for k in tagging.TAG_KINDS]

    tagKinds = Property("QVariantList", _get_tag_kinds, constant=True)

    @Slot("QVariantList", str, result="QVariantList")
    def tagSelection(self, names: list, kind: str = "other") -> list:
        """Bulk tagging: add tags to every selected item. Returns the names as stored."""
        if not self._selected:
            return []
        added = tagging.add_tags(self._lib.conn, self._selected_ids(), [str(n) for n in names],
                                 kind=kind if kind in tagging.TAG_KINDS else "other")
        self._after_tag_edit()
        return added

    @Slot(int, str, result=bool)
    def addTag(self, index: int, name: str) -> bool:
        if not 0 <= index < len(self._items) or not tagging.clean_name(name):
            return False
        tagging.add_tags(self._lib.conn, [self._items[index].id], [name])
        self._after_tag_edit()
        return True

    @Slot(int, str)
    def removeTagFromItem(self, index: int, name: str) -> None:
        if not 0 <= index < len(self._items):
            return
        row = self._lib.conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
        if row:
            tagging.remove_tag(self._lib.conn, [self._items[index].id], row[0])
            self._after_tag_edit()

    # ----------------------------------------------------------- albums and tag management

    def _get_albums(self) -> DictListModel:
        return self._albums

    albums = Property(QObject, _get_albums, constant=True)

    def _get_album_kind(self) -> str:
        return self._album_kind

    def _set_album_kind(self, kind: str) -> None:
        if kind in ("all", *tagging.ALL_KINDS) and kind != self._album_kind:
            self._album_kind = kind
            self._reload_tags()
            self.albumsFilterChanged.emit()

    albumKind = Property(str, _get_album_kind, _set_album_kind, notify=albumsFilterChanged)

    def _get_album_query(self) -> str:
        return self._album_query

    def _set_album_query(self, query: str) -> None:
        if query != self._album_query:
            self._album_query = query
            self._reload_tags()
            self.albumsFilterChanged.emit()

    albumQuery = Property(str, _get_album_query, _set_album_query, notify=albumsFilterChanged)

    def _get_kind_counts(self) -> dict:
        return tagging.kind_counts(self._lib.conn)

    albumCounts = Property("QVariantMap", _get_kind_counts, notify=tagsChanged)

    def _get_tag_list(self) -> DictListModel:
        return self._tag_rows

    tagList = Property(QObject, _get_tag_list, constant=True)

    def _get_tag_names(self) -> list:
        return [r[0] for r in self._lib.conn.execute("SELECT name FROM tags ORDER BY name COLLATE NOCASE")]

    tagNames = Property("QVariantList", _get_tag_names, notify=tagsChanged)

    def _get_merge_suggestions(self) -> list:
        return tagging.library_merge_suggestions(self._lib.conn)

    mergeSuggestions = Property("QVariantList", _get_merge_suggestions, notify=tagsChanged)

    @Slot(int, str, result=bool)
    def renameTag(self, tag_id: int, name: str) -> bool:
        try:
            tagging.rename_tag(self._lib.conn, tag_id, name)
        except ValueError:
            return False
        self._after_tag_edit()
        return True

    @Slot(int, str)
    def setTagKind(self, tag_id: int, kind: str) -> None:
        tagging.set_kind(self._lib.conn, tag_id, kind)
        self._reload_tags()

    @Slot(int)
    def deleteTag(self, tag_id: int) -> None:
        tagging.delete_tag(self._lib.conn, tag_id)
        self._after_tag_edit()

    @Slot("QVariantList", str)
    def mergeTagNames(self, names: list, target: str) -> None:
        """Merge tags (by name) into ``target``, which must be one of them or an existing tag."""
        conn = self._lib.conn
        target_row = conn.execute("SELECT id FROM tags WHERE name = ?", (target,)).fetchone()
        if not target_row:
            return
        ids = [r[0] for n in names if (r := conn.execute("SELECT id FROM tags WHERE name = ?", (str(n),)).fetchone())]
        tagging.merge_tags(conn, ids, target_row[0])
        # the search may name a tag that no longer exists
        if any(t.casefold() != target.casefold() and t in names for t in self._filter.tags):
            self._filter = self._filter.with_(tags=tuple(dict.fromkeys(
                target if t in names else t for t in self._filter.tags)))
        self._after_tag_edit()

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
    def firstItemInRow(self, row: int) -> int:
        rows = self._timeline.rows()
        return rows[row].start if 0 <= row < len(rows) and rows[row].kind == "tiles" else -1

    @Slot(int, result=int)
    def indexOfItem(self, item_id: int) -> int:
        return self._index_by_id.get(item_id, -1)

    @Slot(int, result=str)
    def kindAt(self, index: int) -> str:
        return self._items[index].kind if 0 <= index < len(self._items) else ""

    @Slot(int, result=int)
    def itemIdAt(self, index: int) -> int:
        return self._items[index].id if 0 <= index < len(self._items) else -1

    @Slot(int, result="QVariantMap")
    def details(self, index: int) -> dict:
        if not 0 <= index < len(self._items):
            return {}
        d = browse.item_details(self._lib.conn, self._items[index].id)
        d["onDrive"] = bool(not d.get("onLaptop") and self._drive_copy(d["relPath"]))
        status, printed = printing.state(self._lib.conn, d["id"])
        d["printState"] = status
        day = printing.format_day(printed)
        text = {
            "none": "Not printed" if d["kind"] != "video" else "",
            "queued": "In the print queue",
            "exported": "Exported, waiting for the lab",
            "printed": f"Printed on {day}",
        }[status]
        if printed and status in ("queued", "exported"):
            text += f" (printed before on {day})"
        d["printText"] = text
        return d

    # ----------------------------------------------------------- print queue (CLAUDE.md §13)

    def _get_print_queue_count(self) -> int:
        return printing.queued_count(self._lib.conn)

    printQueueCount = Property(int, _get_print_queue_count, notify=printsChanged)

    @Slot(int)
    def togglePrint(self, index: int) -> None:
        """The P key: the item at ``index``, or the selection when ``index`` < 0."""
        if index < 0:
            ids = self._selected_ids()
        elif 0 <= index < len(self._items):
            ids = [self._items[index].id]
        else:
            ids = []
        if not ids:
            return
        result = printing.toggle(self._lib.conn, ids)
        self.refresh_print_states()
        self._notify_print(result)
        if result.printed_before:
            self.printAgainAsked.emit(list(result.printed_before), result.question)

    @Slot("QVariantList")
    def printAgain(self, item_ids: list) -> None:
        """Yes to "Printed on <date>. Add again?": queue extra copies."""
        result = printing.queue(self._lib.conn, [int(i) for i in item_ids], again=True)
        self.refresh_print_states()
        self._notify_print(result)

    def _notify_print(self, r: printing.QueueResult) -> None:
        parts = []
        if r.added:
            parts.append("Added to the print queue" if len(r.added) == 1
                         else f"Added {len(r.added)} photos to the print queue")
        if r.removed:
            parts.append("Removed from the print queue" if len(r.removed) == 1
                         else f"Removed {len(r.removed)} photos from the print queue")
        if r.exported:
            parts.append("Already exported for the lab" if len(r.exported) == 1
                         else f"{len(r.exported)} already exported for the lab")
        if r.videos:
            parts.append("Videos can't be printed")
        if parts:
            self.printNotice.emit(" · ".join(parts))

    def refresh_print_states(self) -> None:
        """Re-read every item's print badge and update the tiles in place (keeps the scroll)."""
        states = dict(self._lib.conn.execute(
            "SELECT item_id, CASE WHEN SUM(status <> 'printed') > 0 THEN 'queued' ELSE 'printed' END "
            "FROM print_items GROUP BY item_id"))
        changed = set()
        for n, it in enumerate(self._items):
            state = states.get(it.id, "")
            if state != it.print_state:
                self._items[n] = replace(it, print_state=state)
                changed.add(n)
        if changed:
            self._timeline.refresh_items(changed)
        self.printsChanged.emit()

    @Slot(int, result=QUrl)
    def videoUrl(self, index: int) -> QUrl:
        if not 0 <= index < len(self._items):
            return QUrl()
        it = self._items[index]
        if it.on_laptop:
            return QUrl.fromLocalFile(str(self._lib.root / it.rel_path))
        on_drive = self._drive_copy(it.rel_path)
        return QUrl.fromLocalFile(str(on_drive)) if on_drive else QUrl()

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
