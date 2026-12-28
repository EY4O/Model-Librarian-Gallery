"""Free up space (Settings, Space): what the Gallery's own data takes, and clearing what isn't needed any more.

- Thumbnails of pictures that aren't in the index any more, or are gone from their folder, and of sizes no longer used.
  They're only copies: one that's needed after all is made again. Those of pictures the index doesn't know are also cleared
  once a day by themselves (tidy), and those of files emptied from the Trash at once (drop).
- The records of pictures that are gone (deleted or moved away outside the Gallery): kept for if they come back, with
  their ratings and tags, until you clear them here. A backup is made first. Only where the folder is there and the file
  isn't: a drive that's away says nothing about its files.
- Older backups, and the index's own unused room.

Your pictures and videos are never touched, nor the sidecars beside them.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
from contextlib import contextmanager

from . import backups, credits, fileops, private, scan, thumbs, yours
from .fileops import OpError

NAME = re.compile(r"([0-9a-f]{32}(?:-\d+--?\d+)?)_(?:(\d+)\.webp|view\.(?:jpg|webp)|strip\.webp)")
HALF_MADE = re.compile(NAME.pattern + r"\.\d+\.tmp|[0-9a-f]{40}\.webp\.\d+\.tmp")
DOWNLOAD = re.compile(r"[0-9a-f]{40}\.webp")
SHELF = re.compile(r"[0-9a-f]{2}")  # the folders they're in, by how their names begin
DAY = 86400
DOWNLOADS_KEPT = 30 * DAY  # thumbnails of new downloads: filed or deleted by then, most of them
JUST_GONE = 60             # seconds: one only on its way to another name isn't gone
LISTED = 200               # gone pictures shown of each sort


# ---------------------------------------------------------------- one clearing at a time
@contextmanager
def _alone(lib):
    if not lib.space_lock.acquire(blocking=False):
        raise OpError("The Gallery is still busy clearing. Try again in a moment.")
    try:
        yield
    finally:
        lib.space_lock.release()


# ---------------------------------------------------------------- thumbnails
def _kept(top: str):
    """Every file in the thumbnails folder: (its name's key and size, path, bytes, when). key None: not one of a picture."""
    try:
        dirs = [e for e in os.scandir(top) if e.is_dir(follow_symlinks=False) and (SHELF.fullmatch(e.name) or e.name == "downloads")]
    except OSError:
        return
    downloads = []
    while dirs:
        d = dirs.pop()
        down = d.path in downloads
        try:
            entries = list(os.scandir(d.path))
        except OSError:
            continue
        for e in entries:
            if e.is_dir(follow_symlinks=False):
                if d.name == "downloads" and SHELF.fullmatch(e.name):
                    downloads.append(e.path)
                    dirs.append(e)
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            m = None if down else NAME.fullmatch(e.name)
            if m:
                yield m[1], int(m[2] or 0), e.path, st.st_size, st.st_mtime
            else:
                yield None, "download" if down and DOWNLOAD.fullmatch(e.name) else "half" if HALF_MADE.fullmatch(e.name) else "", e.path, st.st_size, st.st_mtime


def _keys(lib) -> tuple[set, set]:
    """What thumbnails are kept under, for the files the library has and for those that are gone. The whole index, whatever is
    out of sight: a Private picture's is needed too."""
    have, gone = set(), set()
    with lib.db.hide(False), lib.db.read() as c:
        for r in c.execute("SELECT id, rel, size, mtime, fp, missing FROM files WHERE fp IS NOT NULL"):
            (gone if r["missing"] == 1 else have).add(thumbs.key(r))
    return have, gone - have


def _spare(lib) -> dict:
    """The thumbnails, and which of them aren't needed: {n, bytes, spare: [(path, bytes)], lost: those of pictures the index
    doesn't know (and what was left half made), known: how many are of ones it does}."""
    files = list(_kept(lib.thumbs.dir))  # (listed before the index is read: one made meanwhile isn't in the list)
    have, gone = _keys(lib)
    sizes, now = {int(lib.settings.get("thumb_size")), *thumbs.SHARPER, 0}, time.time()
    out = {"n": len(files), "bytes": sum(f[3] for f in files), "spare": [], "lost": [], "known": 0}
    for k, size, path, n, at in files:
        if k is None:
            lost = size == "download" and now - at > DOWNLOADS_KEPT or size == "half" and now - at > DAY
        else:
            lost = k not in have and k not in gone
            out["known"] += not lost
        if lost:
            out["lost"].append((path, n))
        if lost or k is not None and (k in gone or size not in sizes):
            out["spare"].append((path, n))
    return out


def _remove(lib, files) -> dict:
    n = size = 0
    for path, b in files:
        if lib._stop.is_set():
            break
        try:
            os.remove(path)
        except OSError:  # (being shown right now, or gone already: the next time)
            continue
        n += 1
        size += b
    return {"n": n, "bytes": size}


def drop(lib, keys) -> None:
    """The thumbnails of files emptied from the Trash or forgotten, unless another file has the same picture."""
    keys = set(keys)
    if not keys:
        return
    have, gone = _keys(lib)  # (one that's gone but still on record shows it in its list, and it couldn't be made again)
    keys -= have | gone
    dirs: dict[str, set] = {}
    for k in keys:
        dirs.setdefault(k[:2], set()).add(k)
    for d, some in dirs.items():
        try:
            names = os.listdir(os.path.join(lib.thumbs.dir, d))
        except OSError:
            continue
        _remove(lib, [(os.path.join(lib.thumbs.dir, d, f), 0) for f in names if (m := NAME.fullmatch(f)) and m[1] in some])


def tidy(lib) -> bool:
    """Once a day, by itself: the thumbnails of pictures the index doesn't know. Not while folders are being looked through,
    nor when it knows hardly any (a new index after the old one was lost: its pictures are about to be found again). -> False: not now, try again in a while."""
    today = time.strftime("%Y-%m-%d")
    with lib.db.read() as c:
        done = c.execute("SELECT value FROM library_meta WHERE key='thumbs_tidied'").fetchone()
    if done and done[0] == today:
        return True
    if lib.busy or not lib.space_lock.acquire(blocking=False):
        return False
    try:
        got = _spare(lib)
        if len(got["lost"]) <= got["known"]:
            _remove(lib, got["lost"])
    finally:
        lib.space_lock.release()
    with lib.db.write(quiet=True) as c:
        c.execute("INSERT OR REPLACE INTO library_meta (key, value) VALUES ('thumbs_tidied', ?)", (today,))
    return True


# ---------------------------------------------------------------- pictures that are gone
def _gone(c) -> list:
    rows = c.execute("SELECT f.id, f.name, f.rel, f.size, f.mtime, f.fp, f.thumb, f.gone, f.last_seen, d.id AS folder, d.path FROM files f JOIN folders d ON d.id=f.folder_id"
                     " WHERE f.missing=1 AND d.online=1 AND COALESCE(f.gone, 0)<=? ORDER BY COALESCE(f.gone, f.last_seen) DESC, f.id DESC", (time.time() - JUST_GONE,)).fetchall()
    known: dict[str, bool] = {}
    return [r for r in rows if _missing(r["path"], r["rel"], known)]


def _missing(root: str, rel: str, known: dict[str, bool]) -> bool:
    """Is the file really not there? Not when it can't be told: a folder on the way to it is there but can't be looked into (a
    drive mounted in it is away, it may not be read). known: what was found out of each folder already."""
    parts, at = rel.split("/"), root
    for k in range(len(parts)):
        if at not in known:
            try:
                with os.scandir(at) as it:
                    some = next(it, None)
                known[at] = k > 0 or os.name == "nt" or some is not None  # (elsewhere a drive that's away leaves its folder, empty)
            except OSError:
                known[at] = False
        if not known[at]:
            return False
        at = os.path.join(at, parts[k])
        if not os.path.lexists(at):
            return True
    return False


def gone(lib) -> dict:
    """The pictures that are gone but still have a record, those with nothing of yours apart from those with your ratings,
    tags and so on: {plain: {n, items, ids}, yours: {n, items, ids}}. ids: of all of them, to say which to clear."""
    with lib.db.read() as c:
        rows = _gone(c)
        said = yours.of(c, [r["id"] for r in rows])
    out = {}
    for what, some in (("plain", [r for r in rows if r["id"] not in said]), ("yours", [r for r in rows if r["id"] in said])):
        out[what] = {"n": len(some), "ids": [r["id"] for r in some], "items": [{"id": r["id"], "name": r["name"], "at": r["gone"] or r["last_seen"], "yours": said.get(r["id"], {}),
                                                "folder": "/".join([os.path.basename(os.path.normpath(r["path"])) or r["path"], *r["rel"].split("/")[:-1]])}
                                               for r in some[:LISTED]]}
    return out


def _settled(lib) -> None:
    if lib.busy:
        raise OpError("The Gallery is still looking through your folders: a picture that's gone may only have moved. Try again when it's done.")


def clear_gone(lib, ids, mine: bool = False) -> dict:
    """Forget the pictures of these that are gone (mine: also those with something of yours). Of what whoever asks sees."""
    if not isinstance(ids, list) or not all(type(i) is int for i in ids):
        raise OpError("Which pictures?")
    _settled(lib)
    with _alone(lib):
        asked = set(ids)
        with lib.db.read() as c:
            rows = [r for r in _gone(c) if r["id"] in asked]
            said = {} if mine else yours.of(c, [r["id"] for r in rows])
        rows = [r for r in rows if r["id"] not in said]
        if not rows:
            return {"n": 0, "bytes": 0}
        lib.backup(force=True)  # (it can't be undone: what was known of them is in there. None made: nothing is cleared)
        _settled(lib)
        with lib.db.write(quiet=True) as c:  # (that backup isn't written over today: see Library.backup)
            c.execute("INSERT OR REPLACE INTO library_meta (key, value) VALUES ('cleared_on', ?)", (time.strftime("%Y-%m-%d"),))
        n, ids = 0, [r["id"] for r in rows]
        for k in range(0, len(ids), 400):
            part = [(i,) for i in ids[k:k + 400]]
            with lib.db.write() as c:
                scan.keep_last_id(c)
                # (a sidecar that's still there stays: forgotten first, or it would be taken for one of a file deleted for good)
                c.executemany("DELETE FROM xmp_written WHERE file_id=? AND file_id IN (SELECT id FROM files WHERE missing=1)", part)
                n += c.executemany("DELETE FROM files WHERE id=? AND missing=1", part).rowcount
        with lib.db.write() as c:
            credits.prune(c)
            c.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM file_tags)")
        lib.db.user_change()
        drop(lib, [thumbs.key(r) for r in rows if r["fp"]])
        return {"n": n, "bytes": 0}


# ---------------------------------------------------------------- the index and the Trash
def _index(lib) -> dict:
    with lib.db.read() as c:
        page, pages, free = (c.execute(f"PRAGMA main.{p}").fetchone()[0] for p in ("page_size", "page_count", "freelist_count"))
    return {"bytes": page * pages, "free": page * free}


def shrink(lib) -> dict:
    """Write the index anew without the room it no longer uses."""
    with _alone(lib):
        was = _index(lib)["bytes"]
        for place in {os.path.dirname(os.path.abspath(lib.db.path)), tempfile.gettempdir()}:  # (a whole copy of it, for a moment, in both)
            if shutil.disk_usage(place).free < was * 2.2 + 50e6:
                raise OpError(f"There isn't enough room to do that: it needs {was * 2.2 / 1e9 + 0.05:.1f} GB free for a moment.")
        lib.db.compact()
        return {"n": 1, "bytes": max(0, was - _index(lib)["bytes"])}


def _trash(lib) -> dict:
    from .library import TRASHED_MOTION
    with lib.db.read() as c:
        n, size = c.execute(f"SELECT COALESCE(SUM(id NOT IN ({TRASHED_MOTION})), 0), COALESCE(SUM(size), 0) FROM files WHERE missing=2").fetchone()
        roots = [r[0] for r in c.execute("SELECT path FROM folders WHERE online=1")]
        held = private.originals(c) if lib.db.hiding else set()
    kept = 0
    for root in roots:
        for d, _, names in os.walk(os.path.join(root, fileops.TRASH, "edits")):
            for x in names:
                try:
                    p = os.path.join(d, x)
                    kept += 0 if os.path.normcase(p) in held else os.path.getsize(p)
                except OSError:
                    pass
    return {"n": n, "bytes": size, "edits": kept}


def overview(lib) -> dict:
    got = _spare(lib)
    olds = backups.older(lib.data_dir, quick=True)
    every, bad = backups.listing(lib.data_dir), backups.damaged(lib.data_dir)
    with lib.db.read() as c:
        n = len(_gone(c))
    return {"thumbs": {"n": got["n"], "bytes": got["bytes"], "spare": len(got["spare"]), "spare_bytes": sum(b for _, b in got["spare"])},
            "backups": {"n": len(every), "bytes": backups.size(every), "spare": len(olds), "spare_bytes": backups.size(olds)},
            "damaged": {"n": len(bad), "bytes": backups.size(bad)}, "gone": {"n": n}, "index": _index(lib), "trash": _trash(lib), "free": shutil.disk_usage(lib.data_dir).free}


def clear(lib, what: str, mine: bool = False, ids=None) -> dict:
    """-> {n, bytes}: how many went, and the room that freed."""
    if what == "gone":
        return clear_gone(lib, ids, mine)
    if what == "index":
        return shrink(lib)
    if what not in ("thumbs", "backups", "damaged"):
        raise OpError("Clear what?")
    with _alone(lib):
        if what == "thumbs":
            return _remove(lib, _spare(lib)["spare"])
        return backups.thin(lib.data_dir) if what == "backups" else backups.drop(backups.damaged(lib.data_dir))
