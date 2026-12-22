"""Editing tags, and tags seen as albums (CLAUDE.md §6).

An *album* is a tag: Events, People, Places and Other are its ``kind``; the
automatic WhatsApp/Screenshot/Camera/Phone tags are kind ``source``.
Tags only ever change rows in the database; no file is touched.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from photolib.core.tags import suggest_merges

TAG_KINDS = ("event", "people", "place", "other")
ALL_KINDS = (*TAG_KINDS, "source")
KIND_LABELS = {"event": "Event", "people": "Person", "place": "Place", "other": "Other", "source": "Source"}
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# Items the browse UI shows (a RAW paired with its JPG is shown as the JPG)
_VISIBLE = (
    "i.deleted_at IS NULL AND i.id NOT IN "
    "(SELECT paired_raw_id FROM items WHERE paired_raw_id IS NOT NULL)"
)


@dataclass(frozen=True)
class Album:
    id: int
    name: str
    kind: str
    count: int
    span: str  # "Oct 2019", "2018", "2014–2025" or ""
    cover_ids: tuple[int, ...]  # up to 3 item ids, newest first


def clean_name(name: str) -> str:
    return " ".join(name.split())


def _with_raws(conn: sqlite3.Connection, item_ids: Iterable[int]) -> list[int]:
    """The items plus the RAW files paired with them (a pair is one item in the UI)."""
    ids = list(dict.fromkeys(int(i) for i in item_ids))
    raws: list[int] = []
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        raws += [r[0] for r in conn.execute(
            f"SELECT paired_raw_id FROM items WHERE paired_raw_id IS NOT NULL AND id IN ({','.join('?' * len(chunk))})",
            chunk,
        )]
    return list(dict.fromkeys(ids + raws))


def ensure_tag(conn: sqlite3.Connection, name: str, kind: str) -> tuple[int, str]:
    """The tag called ``name`` (any case), made if needed. Returns (id, name as stored).

    Tagging someone as a Person (or a Place, an Event) makes the tag that kind even if it already
    existed, e.g. from a folder name. "Other" never changes a kind, and neither does "source": an
    existing tag is never turned into a source tag (it may be the user's own "Camera" album).
    Source tags (WhatsApp, Camera, ...) stay sources."""
    row = conn.execute("SELECT id, name, kind FROM tags WHERE name = ?", (name,)).fetchone()
    if row:
        if kind not in ("other", "source") and row[2] not in (kind, "source"):
            conn.execute("UPDATE tags SET kind = ? WHERE id = ?", (kind, row[0]))
        return row[0], row[1]
    return conn.execute("INSERT INTO tags(name, kind) VALUES (?, ?)", (name, kind)).lastrowid, name


def prune_unused(conn: sqlite3.Connection, tag_ids: Iterable[int]) -> None:
    """Forget plain ("other") tags no item carries any more, so no empty album is left behind.
    A Person, Place or Event tag is kept even when empty: it keeps its kind for the next photo
    tagged with it (and Manage tags can delete it)."""
    conn.executemany(
        "DELETE FROM tags WHERE id = ? AND kind = 'other' AND NOT EXISTS (SELECT 1 FROM item_tags WHERE tag_id = ?)",
        [(t, t) for t in tag_ids])


def add_tags(
    conn: sqlite3.Connection, item_ids: Sequence[int], names: Iterable[str], *, kind: str = "other"
) -> list[str]:
    """Add tags to items. New tags get ``kind``; an existing tag takes ``kind`` too unless it is
    "other" (see ``_ensure``). Returns the tag names as stored."""
    if kind not in TAG_KINDS:
        raise ValueError(f"unknown tag kind {kind!r}")
    targets = _with_raws(conn, item_ids)
    added: list[str] = []
    seen: set[str] = set()
    for raw in names:
        name = clean_name(raw)
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        tag_id, stored = ensure_tag(conn, name, kind)
        # Tagged by hand: if an import had already put this tag on the item (folder name), it
        # becomes the user's own, so undoing that import no longer takes it away.
        conn.executemany(
            "INSERT INTO item_tags(item_id, tag_id, source) VALUES (?, ?, 'manual') "
            "ON CONFLICT(item_id, tag_id) DO UPDATE SET source = 'manual', import_id = NULL",
            [(i, tag_id) for i in targets],
        )
        added.append(stored)
    conn.commit()
    return added


def remove_tag(conn: sqlite3.Connection, item_ids: Sequence[int], tag_id: int) -> None:
    targets = _with_raws(conn, item_ids)
    conn.executemany("DELETE FROM item_tags WHERE item_id = ? AND tag_id = ?", [(i, tag_id) for i in targets])
    prune_unused(conn, [tag_id])
    conn.commit()


def merge_tags(conn: sqlite3.Connection, source_ids: Iterable[int], target_id: int) -> None:
    """Fold tags into ``target_id``: their items get the target tag, then they are deleted.

    Each link keeps its ``source`` and ``import_id``, so undoing an import still works.
    """
    for src in source_ids:
        if src == target_id:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO item_tags(item_id, tag_id, source, import_id) "
            "SELECT item_id, ?, source, import_id FROM item_tags WHERE tag_id = ?",
            (target_id, src),
        )
        conn.execute("DELETE FROM item_tags WHERE tag_id = ?", (src,))
        conn.execute("DELETE FROM tags WHERE id = ?", (src,))
    conn.commit()


def rename_tag(conn: sqlite3.Connection, tag_id: int, new_name: str) -> int:
    """Rename a tag. Renaming to another tag's name merges into that tag. Returns the surviving id."""
    name = clean_name(new_name)
    if not name:
        raise ValueError("a tag needs a name")
    other = conn.execute("SELECT id FROM tags WHERE name = ? AND id <> ?", (name, tag_id)).fetchone()
    if other:
        merge_tags(conn, [tag_id], other[0])
        return other[0]
    conn.execute("UPDATE tags SET name = ? WHERE id = ?", (name, tag_id))
    conn.commit()
    return tag_id


def set_kind(conn: sqlite3.Connection, tag_id: int, kind: str) -> None:
    if kind not in ALL_KINDS:
        raise ValueError(f"unknown tag kind {kind!r}")
    conn.execute("UPDATE tags SET kind = ? WHERE id = ?", (kind, tag_id))
    conn.commit()


def delete_tag(conn: sqlite3.Connection, tag_id: int) -> None:
    """Remove a tag from every item and forget it. Files are not touched."""
    conn.execute("DELETE FROM item_tags WHERE tag_id = ?", (tag_id,))
    conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
    conn.commit()


def format_span(first: str | None, last: str | None) -> str:
    if not first or not last:
        return ""
    a, b = datetime.fromisoformat(first), datetime.fromisoformat(last)
    if (a.year, a.month) == (b.year, b.month):
        return f"{_MONTHS[a.month - 1]} {a.year}"
    if a.year == b.year:
        return str(a.year)
    return f"{a.year}–{b.year}"


def list_albums(conn: sqlite3.Connection, *, kind: str | None = None, query: str = "") -> list[Album]:
    """Tags as albums, most items first. ``kind`` None = every kind."""
    where, args = ["1 = 1"], []
    if kind:
        where.append("t.kind = ?")
        args.append(kind)
    if query.strip():
        where.append("t.name LIKE ? ESCAPE '\\'")
        q = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        args.append(f"%{q}%")
    rows = conn.execute(
        f"""SELECT t.id, t.name, t.kind, COUNT(i.id), MIN(i.taken_at), MAX(i.taken_at)
            FROM tags t
            JOIN item_tags it ON it.tag_id = t.id
            JOIN items i ON i.id = it.item_id AND {_VISIBLE}
            WHERE {' AND '.join(where)}
            GROUP BY t.id
            ORDER BY COUNT(i.id) DESC, t.name COLLATE NOCASE""",
        args,
    ).fetchall()
    # Three newest photos per tag as the cover, in one query (one per tag froze the UI on big libraries).
    ids = [r[0] for r in rows]
    covers: dict[int, list[int]] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        for tag_id, item_id in conn.execute(
            f"""SELECT tag_id, id FROM (
                    SELECT it.tag_id, i.id, ROW_NUMBER() OVER (
                        PARTITION BY it.tag_id ORDER BY i.taken_at IS NULL, i.taken_at DESC, i.id DESC) AS n
                    FROM item_tags it JOIN items i ON i.id = it.item_id
                    WHERE it.tag_id IN ({','.join('?' * len(chunk))}) AND {_VISIBLE} AND i.kind <> 'video')
                WHERE n <= 3 ORDER BY tag_id, n""",
            chunk,
        ):
            covers.setdefault(tag_id, []).append(item_id)
    albums = []
    for tag_id, name, tkind, count, first, last in rows:
        albums.append(Album(tag_id, name, tkind, count, format_span(first, last), tuple(covers.get(tag_id, ()))))
    return albums


def kind_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Albums per kind, for the tab labels ("Events · 31")."""
    counts = {k: 0 for k in ALL_KINDS}
    for kind, n in conn.execute(
        f"""SELECT t.kind, COUNT(DISTINCT t.id) FROM tags t
            JOIN item_tags it ON it.tag_id = t.id JOIN items i ON i.id = it.item_id AND {_VISIBLE}
            GROUP BY t.kind"""
    ):
        counts[kind] = n
    counts["all"] = sum(counts[k] for k in ALL_KINDS)
    return counts


def suggest(
    conn: sqlite3.Connection, text: str, *, limit: int = 8, exclude: Iterable[str] = ()
) -> list[str]:
    """Autocomplete: names starting with ``text`` first, then names containing it; most used first."""
    text = clean_name(text).casefold()
    skip = {e.casefold() for e in exclude}
    rows = conn.execute(
        """SELECT t.name, COUNT(it.item_id) AS n FROM tags t LEFT JOIN item_tags it ON it.tag_id = t.id
           GROUP BY t.id ORDER BY n DESC, t.name COLLATE NOCASE"""
    ).fetchall()
    starts = [n for n, _ in rows if n.casefold().startswith(text) and n.casefold() not in skip]
    contains = [n for n, _ in rows if text in n.casefold() and not n.casefold().startswith(text)
                and n.casefold() not in skip]
    return (starts + contains)[:limit]


def library_merge_suggestions(conn: sqlite3.Connection) -> list[list[str]]:
    """Groups of existing tags that look like one tag (Diwali / Diwali pics / diwali 2019)."""
    names = [r[0] for r in conn.execute(
        """SELECT t.name FROM tags t LEFT JOIN item_tags it ON it.tag_id = t.id WHERE t.kind <> 'source'
           GROUP BY t.id ORDER BY COUNT(it.item_id) DESC, t.name COLLATE NOCASE"""
    )]
    return suggest_merges(names)


@dataclass(frozen=True)
class TagRow:
    id: int
    name: str
    kind: str
    count: int


def album_names(conn: sqlite3.Connection) -> list[str]:
    """Tags a photo can be added to by hand (not the automatic source tags), most used first."""
    return [r[0] for r in conn.execute(
        """SELECT t.name FROM tags t LEFT JOIN item_tags it ON it.tag_id = t.id WHERE t.kind <> 'source'
           GROUP BY t.id ORDER BY COUNT(it.item_id) DESC, t.name COLLATE NOCASE""")]


def list_tags(conn: sqlite3.Connection) -> list[TagRow]:
    """Every tag, with how many (visible) items carry it, by name. For the Manage tags screen."""
    return [
        TagRow(*r)
        for r in conn.execute(
            f"""SELECT t.id, t.name, t.kind, COUNT(i.id) FROM tags t
                LEFT JOIN item_tags it ON it.tag_id = t.id
                LEFT JOIN items i ON i.id = it.item_id AND {_VISIBLE}
                GROUP BY t.id ORDER BY t.name COLLATE NOCASE"""
        )
    ]


# ====================================================================== folder-name rules


def list_rules(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """(folder tag name, tag it becomes), by name."""
    return list(conn.execute("SELECT name, tag FROM tag_rules ORDER BY name COLLATE NOCASE"))


def add_rule(conn: sqlite3.Connection, name: str, tag: str) -> None:
    """From now on a folder that would make the tag ``name`` makes ``tag`` instead. Rules that led
    to ``name`` follow it, so a chain (a -> b, then b -> c) stays one step: a -> c, b -> c."""
    name, tag = clean_name(name), clean_name(tag)
    if not name or not tag:
        return
    if name.casefold() == tag.casefold():
        # renamed back (or only its case changed): no rule needed for itself
        conn.execute("DELETE FROM tag_rules WHERE name = ?", (name,))
    else:
        conn.execute("INSERT OR REPLACE INTO tag_rules(name, tag) VALUES (?, ?)", (name, tag))
    conn.execute("UPDATE tag_rules SET tag = ? WHERE tag = ? COLLATE NOCASE", (tag, name))
    conn.execute("DELETE FROM tag_rules WHERE name = tag COLLATE NOCASE")
    conn.commit()


def remove_rule(conn: sqlite3.Connection, name: str) -> None:
    conn.execute("DELETE FROM tag_rules WHERE name = ?", (name,))
    conn.commit()
