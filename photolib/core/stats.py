"""The Progress page: how much of the library is tagged, by year, source and album."""

from __future__ import annotations

import sqlite3

# Items the browse UI shows (a RAW paired with its JPG is shown as the JPG)
_VISIBLE = (
    "i.deleted_at IS NULL AND i.id NOT IN "
    "(SELECT paired_raw_id FROM items WHERE paired_raw_id IS NOT NULL)"
)
# Tagged = has a tag of its own: a Person, Place, Event or Other tag (source tags are automatic)
_TAGGED = (
    "EXISTS (SELECT 1 FROM item_tags x JOIN tags y ON y.id = x.tag_id "
    "WHERE x.item_id = i.id AND y.kind <> 'source')"
)


def _has_kind(kind: str) -> str:
    return ("EXISTS (SELECT 1 FROM item_tags x JOIN tags y ON y.id = x.tag_id "
            f"WHERE x.item_id = i.id AND y.kind = '{kind}')")


def scorecard(conn: sqlite3.Connection) -> dict:
    """Counts for the Progress page. Every number is of items as the timeline shows them."""
    total, photos, videos, tagged, people, events, places = conn.execute(
        f"""SELECT COUNT(*), COALESCE(SUM(i.kind <> 'video'), 0), COALESCE(SUM(i.kind = 'video'), 0),
                   COALESCE(SUM({_TAGGED}), 0), COALESCE(SUM({_has_kind('people')}), 0),
                   COALESCE(SUM({_has_kind('event')}), 0), COALESCE(SUM({_has_kind('place')}), 0)
            FROM items i WHERE {_VISIBLE}""").fetchone()
    years = [
        {"year": int(y) if y else 0, "total": n, "tagged": t, "untagged": n - t}
        for y, n, t in conn.execute(
            f"""SELECT substr(i.taken_at, 1, 4) AS y, COUNT(*), COALESCE(SUM({_TAGGED}), 0)
                FROM items i WHERE {_VISIBLE} GROUP BY y ORDER BY y IS NULL, y DESC""")
    ]
    sources = [
        {"source": s, "total": n, "tagged": t, "untagged": n - t}
        for s, n, t in conn.execute(
            f"""SELECT i.source, COUNT(*), COALESCE(SUM({_TAGGED}), 0) FROM items i
                WHERE {_VISIBLE} AND i.source IS NOT NULL AND i.source <> ''
                GROUP BY i.source ORDER BY COUNT(*) DESC""")
    ]
    # Per album: its photos, and how many of them carry no other tag of their own: those still
    # need tagging (for a source album such as WhatsApp: its untagged photos).
    albums = [
        {"name": name, "kind": kind, "total": n, "only": only, "more": n - only}
        for name, kind, n, only in conn.execute(
            f"""SELECT t.name, t.kind, COUNT(*),
                       COALESCE(SUM(NOT EXISTS (SELECT 1 FROM item_tags x JOIN tags y ON y.id = x.tag_id
                                     WHERE x.item_id = i.id AND y.id <> t.id AND y.kind <> 'source')), 0)
                FROM tags t JOIN item_tags it ON it.tag_id = t.id
                JOIN items i ON i.id = it.item_id AND {_VISIBLE}
                GROUP BY t.id ORDER BY COUNT(*) DESC, t.name COLLATE NOCASE""")
    ]
    return {
        "total": total, "photos": photos, "videos": videos, "tagged": tagged, "untagged": total - tagged,
        "people": people, "events": events, "places": places,
        "years": years, "sources": sources, "albums": albums,
    }
