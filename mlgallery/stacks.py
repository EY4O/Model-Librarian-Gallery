"""Stacks: the pictures of one batch shown as one tile, with how many it holds (View, Stack batches).

A batch is what one run made: pictures in the same folder (not only library folder) with the same prompt, negative prompt, checkpoint, steps,
CFG, sampler, scheduler and size (the seed may differ: a batch of 4, or a seed counting up), each saved within GAP
seconds of the one before. The first made is the stack's top, the tile shown; the stacks table lists every file of
a batch of two or more with its top and how many there are. It's worked out again from the index (about a second at
250,000 files) when the readers have finished a round, so it follows new files, moves and deletes."""
from __future__ import annotations

import threading

GAP = 180          # seconds between two pictures of one batch, at the most
_lock = threading.Lock()


def _batches(c) -> list[list[int]]:
    rows = c.execute(
        "SELECT f.id, f.folder_id || '|' || substr(f.rel, 1, length(f.rel) - length(f.name)), f.shot, g.positive, g.negative, g.model, g.steps, g.cfg, g.sampler, g.scheduler, g.width, g.height"
        " FROM generations g JOIN files f ON f.id=g.file_id"
        " WHERE f.missing=0 AND g.positive IS NOT NULL AND g.positive<>''")
    # (what a batch has in common as one number each, not every prompt of the library kept in memory at once)
    rows = sorted((hash((r[1], *r[3:12])), r[2] or 0, r[0]) for r in rows)
    out, cur, last_key, last_shot = [], [], None, None
    for key, shot, fid in rows:
        if key == last_key and shot - last_shot <= GAP:
            cur.append(fid)
        else:
            if len(cur) > 1:
                out.append(cur)
            cur = [fid]
        last_key, last_shot = key, shot
    if len(cur) > 1:
        out.append(cur)
    return out


def rebuild(db) -> int:
    """Work the stacks out again from the index; -> how many there are. Only written when they changed."""
    with _lock:
        with db.read() as c:
            batches = _batches(c)
            have = {(r[0], r[1], r[2]) for r in c.execute("SELECT file_id, top, n FROM stacks")}
        want = {(i, b[0], len(b)) for b in batches for i in b}
        if want != have:
            with db.write() as c:
                c.execute("DELETE FROM stacks")
                c.executemany("INSERT INTO stacks (file_id, top, n) VALUES (?, ?, ?)", sorted(want))
        return len(batches)


def leave(c, ids) -> None:
    """These files leave their batches (deleted, moved away, gone): the first of those left stands for each batch, so a
    batch whose tile went doesn't vanish with it till the next rebuild."""
    ids = list(ids)
    for k in range(0, len(ids), 500):
        part = ids[k:k + 500]
        marks = ",".join("?" * len(part))
        for (top,) in c.execute(f"SELECT DISTINCT top FROM stacks WHERE file_id IN ({marks})", part).fetchall():
            left = [r[0] for r in c.execute("SELECT s.file_id FROM stacks s JOIN files f ON f.id=s.file_id WHERE s.top=? AND f.missing=0"
                                            f" AND s.file_id NOT IN ({marks}) ORDER BY COALESCE(f.shot, 0), f.id", (top, *part))]
            c.execute("DELETE FROM stacks WHERE top=?", (top,))
            if len(left) > 1:
                c.executemany("INSERT INTO stacks (file_id, top, n) VALUES (?, ?, ?)", [(i, left[0], len(left)) for i in left])


def soon(db) -> None:
    """rebuild(), in the background (a reader that has just finished a round calls this)."""
    def run():
        try:
            rebuild(db)
        except Exception:
            pass
    threading.Thread(target=run, name="stacks", daemon=True).start()
