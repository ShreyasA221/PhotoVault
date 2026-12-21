"""Saved searches, shown as smart albums (CLAUDE.md §6)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from photolib.core.browse import BrowseFilter


@dataclass(frozen=True)
class SavedSearch:
    id: int
    name: str
    filter: BrowseFilter


def _clean(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise ValueError("a smart album needs a name")
    return name


def save(conn: sqlite3.Connection, name: str, f: BrowseFilter) -> int:
    """Save a search; a search with the same name (any case) is replaced."""
    name = _clean(name)
    row = conn.execute("SELECT id FROM saved_searches WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
    if row:
        conn.execute("UPDATE saved_searches SET name = ?, query_json = ? WHERE id = ?", (name, f.to_json(), row[0]))
        search_id = row[0]
    else:
        search_id = conn.execute(
            "INSERT INTO saved_searches(name, query_json) VALUES (?, ?)", (name, f.to_json())
        ).lastrowid
    conn.commit()
    return search_id


def list_all(conn: sqlite3.Connection) -> list[SavedSearch]:
    return [
        SavedSearch(r[0], r[1], BrowseFilter.from_json(r[2]))
        for r in conn.execute("SELECT id, name, query_json FROM saved_searches ORDER BY name COLLATE NOCASE")
    ]


def get(conn: sqlite3.Connection, search_id: int) -> SavedSearch | None:
    r = conn.execute("SELECT id, name, query_json FROM saved_searches WHERE id = ?", (search_id,)).fetchone()
    return SavedSearch(r[0], r[1], BrowseFilter.from_json(r[2])) if r else None


def rename(conn: sqlite3.Connection, search_id: int, name: str) -> None:
    conn.execute("UPDATE saved_searches SET name = ? WHERE id = ?", (_clean(name), search_id))
    conn.commit()


def delete(conn: sqlite3.Connection, search_id: int) -> None:
    conn.execute("DELETE FROM saved_searches WHERE id = ?", (search_id,))
    conn.commit()
