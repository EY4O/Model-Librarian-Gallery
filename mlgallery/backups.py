"""The daily copies of the index (library.db), and putting one back when the index is damaged or gone.

- One a day in the library's backups folder, the last 7 kept (library.py makes them). A copy that turns out damaged isn't
  kept, and none is dropped for it: it means the index itself is, which is said at the next start.
- An index with little or nothing of yours in it (a new one, after the old was lost) never pushes the fuller backups out:
  the fullest of those due to go stays.
- At the start: the index can't be read, or it isn't there though there are backups of it. The Gallery asks, then puts
  the newest good one in its place. The damaged one is kept beside it.
"""
from __future__ import annotations

import gc
import os
import re
import shutil
import sqlite3
import time
import urllib.parse

from . import yours

NAME = re.compile(r"library-(\d{4})-(\d\d)-(\d\d)(?:-\d{6})?\.db$")  # (with a time: an earlier one of that day, see aside)
PART = re.compile(r"library-\d{4}-\d\d-\d\d\.db\.part(-wal|-shm|-journal)?")
DAMAGED = re.compile(r"library-damaged-[\d-]+\.db(-wal|-shm)?")
MARK = "index-damaged"  # a file beside the index: the daily check found it so


def folder(data: str) -> str:
    return os.path.join(data, "backups")


def listing(data: str) -> list[str]:
    """The backups' paths, oldest first."""
    try:
        return [os.path.join(folder(data), f) for f in sorted(os.listdir(folder(data))) if NAME.match(f)]
    except OSError:
        return []


def _open(path: str, live: bool = False) -> sqlite3.Connection:
    """To read only. A backup is read as a file nobody writes to, so nothing is left beside it; live: the index in use."""
    p = os.path.abspath(path).replace(os.sep, "/")
    c = sqlite3.connect("file:///" + urllib.parse.quote(p.lstrip("/"), safe="/:") + ("?mode=ro" if live else "?immutable=1"), uri=True) if not p.startswith("//") else sqlite3.connect(path)
    return c


def said(path: str) -> int:
    """How much of yours a backup holds (0: nothing, or it can't be read)."""
    try:
        c = _open(path)
        try:
            return yours.count(c)
        finally:
            c.close()
    except sqlite3.Error:
        return 0


def sound(path: str, live: bool = False) -> bool | None:
    """Can all of it be read, and is it an index? None: it can't be told just now (it's locked, its drive is away)."""
    try:
        c = _open(path, live)
        try:
            return c.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok" and c.execute("SELECT 1 FROM sqlite_master WHERE name='files'").fetchone() is not None
        finally:
            c.close()
    except sqlite3.OperationalError:
        return None
    except (sqlite3.Error, TypeError):
        return False


def _leavings(data: str) -> None:
    """The empty -wal and the -shm that looking at a backup left beside it (until 1.43.1), and what a backup that was cut
    short on another day left (as big as the index, at worst)."""
    today = time.strftime("library-%Y-%m-%d.db")
    try:
        for f in os.listdir(folder(data)):
            if PART.fullmatch(f) and not f.startswith(today):
                os.remove(os.path.join(folder(data), f))
    except OSError:
        pass
    for p in listing(data):
        try:
            if os.path.exists(p + "-wal"):
                if os.path.getsize(p + "-wal"):
                    continue
                os.remove(p + "-wal")
            if os.path.exists(p + "-shm"):
                os.remove(p + "-shm")
        except OSError:
            pass


def aside(path: str) -> None:
    """Today's backup under a name of its own, so the next one doesn't take its place: listed before it, as it's older."""
    at = time.time()
    while os.path.exists(to := path[:-3] + time.strftime("-%H%M%S.db", time.localtime(at))):
        at += 1
    os.replace(path, to)


def prune(data: str, keep: int) -> None:
    """Drop the ones of before the last `keep` days, but not the fullest of them if the newest has far less of yours in it."""
    _leavings(data)
    there = listing(data)
    day_of = lambda p: NAME.match(os.path.basename(p)).groups()
    late = set(sorted({day_of(p) for p in there})[-keep:])
    due = [p for p in there if day_of(p) not in late]
    if not due:
        return
    n, best = max((said(p), p) for p in due)
    for p in due:
        if p == best and n > 2 * said(there[-1]):
            continue
        try:
            os.remove(p)
        except OSError:
            pass


def damaged(data: str) -> list[str]:
    """The damaged indexes a backup took the place of. What was rated after that backup is nowhere else."""
    try:
        return [os.path.join(data, f) for f in sorted(os.listdir(data)) if DAMAGED.fullmatch(f)]
    except OSError:
        return []


def size(paths) -> int:
    n = 0
    for p in paths:
        try:
            n += os.path.getsize(p)
        except OSError:
            pass
    return n


def older(data: str, quick: bool = False) -> list[str]:
    """Those that can go: all but the one that would be put back, and the fullest if that has far more of yours in it. None
    when no backup is any good: what's in the others may be all there is. quick: without reading the whole of one to see that it's good (to say how
    much that is; thin looks)."""
    keep = next((p for p in reversed(listing(data)) if said(p)), None) if quick else best(data)
    if not keep:
        return []
    n, full = max((said(p), p) for p in listing(data))
    return [p for p in listing(data) if p != keep and not (p == full and n > 2 * said(keep))]


def thin(data: str) -> dict:
    return drop(older(data))


def drop(paths) -> dict:
    n = freed = 0
    for p in paths:
        b = size([p])
        try:
            os.remove(p)
        except OSError:
            continue
        n += 1
        freed += b
    return {"n": n, "bytes": freed}


def mark(data: str) -> None:
    with open(os.path.join(data, MARK), "w", encoding="utf-8") as f:
        f.write("The daily check couldn't read all of library.db. At its next start the Gallery offers a backup.\n")


def unmark(data: str) -> None:
    try:
        os.remove(os.path.join(data, MARK))
    except OSError:
        pass


def wrong(data: str) -> str | None:
    """What's the matter with the index before it's opened: "missing" (there are backups of it), "damaged" (the daily check said so)."""
    db = os.path.join(data, "library.db")
    if not os.path.exists(db) or not os.path.getsize(db):  # (an empty file would open as a new library)
        return "missing" if listing(data) else None
    return "damaged" if os.path.exists(os.path.join(data, MARK)) else None


def best(data: str) -> str | None:
    """The one to put back: the newest that's sound and has something of yours, else the newest sound one."""
    good = [p for p in reversed(listing(data)) if sound(p)]
    return next((p for p in good if said(p)), good[0] if good else None)


def day(path: str) -> str:
    y, m, d = (int(x) for x in NAME.search(os.path.basename(path)).groups())
    return time.strftime(f"{d} %B {y}", (y, m, d, 0, 0, 0, 0, 1, -1))


def question(why: str, path: str) -> str:
    return ((f"This library's index is {why}. It holds your ratings, tags, albums, characters and notes; your pictures and videos aren't affected.\n\n"
             f"Put back the backup of {day(path)}? What you did after that day isn't in it: new files are found again by themselves, ratings and tags given since aren't.")
            + (" The damaged index is kept beside it." if why == "damaged" else "")
            + ("\n\nNo: start with an empty index. The backups stay." if why == "missing" else "\n\nNo: leave it as it is."))


def restore(data: str, path: str) -> str | None:
    """Put a backup in the index's place. -> the damaged one's new name, if there was one."""
    db = os.path.join(data, "library.db")
    part = db + ".part"
    shutil.copyfile(path, part)
    gc.collect()  # (a connection that failed to open may still hold the file)
    kept, done = os.path.join(data, f"library-damaged-{time.strftime('%Y-%m-%d-%H%M%S')}.db"), []
    had = os.path.exists(db)
    try:
        for end in ("-wal", "-shm", ""):  # (with the old one's unwritten changes: not to be read into this one)
            if os.path.exists(db + end):
                os.replace(db + end, kept + end)
                done.append(end)
        os.replace(part, db)
    except OSError:  # (another program has one of them open: all as it was, never an empty library)
        for end in reversed(done):
            os.replace(kept + end, db + end)
        os.remove(part)
        raise
    kept = kept if had else None
    unmark(data)
    return kept
