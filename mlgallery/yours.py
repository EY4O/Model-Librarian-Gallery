"""What you've said of a file yourself: its rating, favourite, pick, tags, albums, note, characters and artist. What a
workflow, a site or a character's rules said isn't counted: it can be read again from the files."""
from __future__ import annotations

PARTS = {
    "marks": "SELECT file_id FROM marks WHERE source='user' AND (rating IS NOT NULL OR favorite=1)",
    "flags": "SELECT file_id FROM flags WHERE 1",
    "tags": "SELECT file_id FROM file_tags WHERE source NOT IN ('workflow', 'site') AND removed=0",
    "albums": "SELECT file_id FROM album_files WHERE source!='workflow' AND removed=0",
    "note": "SELECT file_id FROM file_notes WHERE source!='workflow'",
    "characters": "SELECT file_id FROM file_characters WHERE source='user' AND state='confirmed'",
    "artist": "SELECT file_id FROM credits WHERE src='user'",
}


def of(c, ids) -> dict[int, dict[str, int]]:
    """{file: {part: how many}} for the files of these that have any."""
    out: dict[int, dict[str, int]] = {}
    ids = [int(i) for i in ids]
    for k in range(0, len(ids), 500):
        part = ids[k:k + 500]
        for what, sql in PARTS.items():
            for fid, n in c.execute(f"SELECT file_id, COUNT(*) FROM ({sql} AND file_id IN ({','.join('?' * len(part))})) GROUP BY file_id", part):
                out.setdefault(fid, {})[what] = n
    return out


def count(c) -> int:
    """How much of yours an index holds, all told. (A table or column an older one lacks: nothing.)"""
    import sqlite3
    n = 0
    for sql in PARTS.values():
        try:
            n += c.execute(f"SELECT COUNT(*) FROM ({sql})").fetchone()[0]
        except sqlite3.OperationalError:
            continue
    return n
