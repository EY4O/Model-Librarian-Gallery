"""The nuclear option (Settings, at the bottom): forget all this library knows, and start again with an empty one.

- What goes: the index (ratings, tags, albums, notes, characters, prompts, History), its backups, a damaged one kept beside
  it, and the thumbnails. Only files the Gallery made there, by their names: anything else in its data folder stays.
- What stays: your pictures and videos, the sidecars beside them, the settings, Model Librarian's own lists (its characters
  come back from there), and what the library is for. Files in the Gallery's Trash are yours too, in a hidden folder only the
  index knows its way around: while there are any, it isn't done.
- How: asked for here (ask), done at the next start (due, wipe), which follows at once. Then nothing has the index open. It's noted
  in nuke.json, with a mark that's in that index too: another one (a copy put back, a library begun since) is never taken for
  it. As long as the index is whole, the note counts for ten minutes only, so a restart that never came doesn't wipe a library
  days later. Once the index is gone the rest is carried through, at the next start if it has to be. The thumbnails go last,
  with the new library open (rest): there can be a great many.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import stat
import time

from . import backups, fileops, log, moves, scan, space, yours
from .config import write_atomic
from .fileops import OpError

NOTE = "nuke.json"
WORD = "NUKE"
MARK = "nuke"     # (library_meta: the mark, as in the note)
SOON = 600        # seconds from asking to the restart
CLOSING = 60      # ... and that the new one waits for the old one to close
LOOKED = 1800     # ... from seeing what goes to saying the word
KEPT = ("kind", "last_file", "last_character")  # (library_meta: what it's for, and the last numbers given out. Used again, a phone would show the old picture of that number)
COUNTS = {
    "pictures": "SELECT COUNT(*) FROM files WHERE missing=0", "albums": "SELECT COUNT(*) FROM albums", "characters": "SELECT COUNT(*) FROM characters",
    "rated": f"SELECT COUNT(*) FROM ({yours.PARTS['marks']})", "tagged": f"SELECT COUNT(DISTINCT file_id) FROM ({yours.PARTS['tags']})",
    "notes": f"SELECT COUNT(*) FROM ({yours.PARTS['note']})",
}


class Off(Exception):
    """It's not done, and nothing was deleted."""


def _note(data: str) -> str:
    return os.path.join(data, NOTE)


# ---------------------------------------------------------------- asking for it
def _in_the_way(lib) -> dict:
    """{trash: files in the Trash, as whoever asks sees it; unseen: is there more, out of sight?}"""
    with lib.db.read() as c:
        n = c.execute("SELECT COUNT(*) FROM files WHERE missing=2").fetchone()[0]
    with lib.db.hide(False), lib.db.read() as c:
        every = c.execute("SELECT COUNT(*) FROM files WHERE missing=2").fetchone()[0]
    return {"trash": n, "unseen": every > n}


def overview(lib) -> dict:
    """What would go, in numbers, and what's in the way. key: to be given back with the word (ask)."""
    with lib.db.read() as c:
        out = {k: c.execute(sql).fetchone()[0] for k, sql in COUNTS.items()}
    every = backups.listing(lib.data_dir) + backups.damaged(lib.data_dir)
    kept = [f[3] for f in space._kept(lib.thumbs.dir)]
    lib.nuke_key = (secrets.token_urlsafe(12), time.monotonic())
    return {**out, "backups": len(every), "bytes": sum(kept) + backups.size([*every, lib.db.path]), **_in_the_way(lib),
            "edits": space._trash(lib)["edits"], "sidecars": bool(lib.settings.get("xmp_sidecars")), "key": lib.nuke_key[0]}


def ask(lib, word, key) -> None:
    """Noted, to be done at the next start (the caller restarts the Gallery)."""
    if str(word or "").strip().upper() != WORD:
        raise OpError(f"Type {WORD} to do it.")
    mine, lib.nuke_key = lib.nuke_key, None
    if not mine or not isinstance(key, str) or not secrets.compare_digest(key.encode(), mine[0].encode()) or time.monotonic() - mine[1] > LOOKED:
        raise OpError("That was a while ago. Look at what goes once more, then try again.")
    way = _in_the_way(lib)
    if way["trash"] or way["unseen"]:
        raise OpError("There are still files in the Trash. Empty it or put them back first." if way["trash"] else
                      "There's still something in the Trash that's out of sight. Show what's Private, then empty the Trash or put it back.")
    from . import characters
    mark = secrets.token_hex(16)
    with lib.db.hide(False), lib.db.write(quiet=True) as c:
        scan.keep_last_id(c)
        c.execute("INSERT OR REPLACE INTO library_meta (key, value) VALUES ('last_character', ?)", (str(characters.last_id(c)),))
        keep = {k: r[0] for k in KEPT if (r := c.execute("SELECT value FROM library_meta WHERE key=?", (k,)).fetchone())}
        c.execute("INSERT OR REPLACE INTO library_meta (key, value) VALUES (?, ?)", (MARK, mark))
    _write(lib.data_dir, {"at": time.time(), "mark": mark, "keep": keep})


def _write(data: str, d: dict) -> None:
    write_atomic(_note(data), json.dumps(d).encode("utf-8"))


def forget(data: str) -> None:
    """Not to be done after all."""
    _gone(_note(data))


def copy(lib, folder: str) -> str:
    """The index as it is now, copied into a folder of yours -> its path. Put in the data folder as library.db it's the library again."""
    folder = os.path.abspath(str(folder or "").strip().strip('"')) if str(folder or "").strip() else ""
    if not folder or not os.path.isdir(folder):
        raise OpError("That folder doesn't exist (or isn't reachable right now).")
    from . import libraries
    if libraries.inside(folder, lib.data_dir):
        raise OpError("That's the Gallery's own data folder: pick another one.")
    stem = os.path.join(folder, time.strftime("Model Librarian Gallery index %Y-%m-%d"))
    path, n = stem + ".db", 1
    while os.path.exists(path):
        n += 1
        path = f"{stem} ({n}).db"
    part = path + ".part"
    try:
        src, dst = lib.db.connect(), sqlite3.connect(part)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        if not backups.sound(part):
            raise OpError("The copy came out damaged, so it wasn't kept.")
        moves.rename(part, path)  # (never over a file)
    except (OSError, sqlite3.Error) as ex:
        raise OpError(f"The copy couldn't be made: {getattr(ex, 'strerror', None) or ex}")
    finally:
        if os.path.exists(part):
            os.remove(part)
    return path


# ---------------------------------------------------------------- at the start, before the index is opened
def _read(data: str) -> dict | None:
    """The note, of one of its two sorts: to be done (mark; begun: the index is being deleted) or all but the thumbnails done (rest)."""
    try:
        with open(_note(data), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d["at"], (int, float)) and isinstance(d.get("keep", {}), dict) and (
                isinstance(d.get("mark"), str) or isinstance(d.get("rest"), (int, float))):
            return d
    except (OSError, ValueError, KeyError):
        pass
    return None


def _asked(data: str) -> dict | None:
    """The note of one that may still have to be done, going by the note alone."""
    d = _read(data)
    return d if d and "rest" not in d and (d.get("begun") or 0 <= time.time() - d["at"] < SOON) else None


def _index(data: str) -> str:
    return os.path.join(data, "library.db")


def _in_it(data: str, sql: str):
    """One value out of the index, which nobody has open."""
    c = backups._open(_index(data), live=True)
    try:
        r = c.execute(sql).fetchone()
        return r[0] if r else None
    finally:
        c.close()


def due(data: str) -> dict | None:
    """The note, if it's to be done now (the caller has the lock)."""
    d = _asked(data)
    if not d:
        return None
    if not os.path.lexists(_index(data)):
        return d if d.get("begun") else None  # (cut short: the rest is still to go)
    if not 0 <= time.time() - d["at"] < SOON:
        return None  # (begun or not: nothing's gone yet, and that was a while ago)
    try:
        return d if _in_it(data, f"SELECT value FROM library_meta WHERE key='{MARK}'") == d["mark"] else None
    except (OSError, sqlite3.Error):
        return None


def done_before(data: str) -> dict | None:
    """Wiped, but cut short before the new library was there: as wipe gives it."""
    d = _read(data)
    return {"keep": d["keep"], "left": 0} if d and "rest" in d and "keep" in d else None


def dropped(data: str) -> str | None:
    """There's a note, but it isn't to be done (due): it's taken away. -> what to say about it."""
    d = _read(data)
    if d and "rest" in d:
        return None  # (the thumbnails: rest)
    if not os.path.lexists(_note(data)):
        return None
    try:
        forget(data)
    except OSError as ex:
        log.oops("Taking the note of a wipe away", ex)
    if d and d.get("begun") and os.path.lexists(_index(data)) and not 0 <= time.time() - d["at"] < SOON:
        return "Wiping the library was cut short, and that was a while ago, so it's off. What's in the library now is as it was; ask again in Settings if you still want it wiped."
    return "The library wasn't wiped: the Gallery didn't start again in time, or another library is here now. Ask again in Settings if you still want it."


def off(lib) -> None:
    """The library is open and stays: no note counts for it any more."""
    with lib.db.hide(False), lib.db.write(quiet=True) as c:
        c.execute("DELETE FROM library_meta WHERE key=?", (MARK,))


def wait(lock, data: str, seconds: float = CLOSING) -> bool:
    """The Gallery that asked for it is closing: its lock, once it's let go of. False: it stayed open, and it's off (or another
    start is at it already)."""
    end = time.monotonic() + seconds
    while d := _asked(data):
        if lock.acquire():
            return True
        if time.monotonic() > end:
            if not d.get("begun"):
                forget(data)
            break
        time.sleep(0.2)
    return False


def _gone(path: str, patience: float = 8) -> None:
    """Deleted; one that's in use for a moment (a virus scanner) is waited for. Raises when it can't be."""
    end = time.monotonic() + patience
    while True:
        try:
            return fileops.remove(path)
        except FileNotFoundError:
            return
        except OSError:
            if time.monotonic() > end:
                raise
            time.sleep(0.2)


def _index_gone(data: str, patience: float = 8) -> None:
    """The index deleted, unless there's something in the Trash after all: looked at each time, since whoever has it open for a
    moment longer (the Gallery that's closing) may be putting it there."""
    end = time.monotonic() + patience
    while os.path.lexists(_index(data)):
        if _in_it(data, "SELECT COUNT(*) FROM files WHERE missing=2"):
            raise Off("The library wasn't wiped: a file was put in the Trash just before. Empty the Trash or put it back, then ask again.")
        try:
            fileops.remove(_index(data))
        except FileNotFoundError:
            pass
        except OSError:
            if time.monotonic() > end:
                raise
            time.sleep(0.2)


def _on_its_own(data: str) -> None:
    """A library that travels: nothing is brought in from another one again."""
    from . import libraries
    root = os.path.dirname(data)
    if os.path.basename(data) == libraries.DATA and libraries.is_library(root):
        info = os.path.join(data, libraries.INFO)
        if not os.access(info, os.W_OK):
            os.chmod(info, stat.S_IREAD | stat.S_IWRITE)
        libraries.update_info(root, bring_from=None, brought=None)


def wipe(data: str, home: str, note: dict) -> dict:
    """-> {keep, left: how many files couldn't be deleted}. Off: it's not done, and the library is as it was. OSError: the index is
    gone, but something in its way isn't, and the next start goes on with it. The thumbnails are left to rest()."""
    db, whole = _index(data), os.path.lexists(_index(data))
    try:
        try:
            _on_its_own(data)
        except (OSError, ValueError):
            if whole:
                raise
        _write(data, {**note, "begun": True})
        _index_gone(data)
    except (OSError, sqlite3.Error, Off) as ex:
        if not os.path.lexists(db):
            raise
        try:
            forget(data)
        except OSError as ex2:  # (off() makes it count for nothing)
            log.oops("Taking the note of a wipe away", ex2)
        raise ex if isinstance(ex, Off) else Off(f"The library couldn't be wiped ({getattr(ex, 'strerror', None) or ex}). Nothing was deleted: it's as it was.") from ex
    for p in [db + end for end in ("-wal", "-shm", "-journal")]:  # (a new index would read these as its own)
        _gone(p)
    folder = backups.folder(data)
    rest = [os.path.join(folder, f) for f in _names(folder) if backups.PART.fullmatch(f) or backups.NAME.match(f.removesuffix("-wal").removesuffix("-shm"))]
    rest += [os.path.join(data, f) for f in _names(data) if backups.DAMAGED.fullmatch(f) or f in (backups.MARK, "library.db.part") or f == "import.json" and _an_import(data)]
    left, end = 0, time.monotonic() + 10  # (for all of them together)
    for p in rest + _window_cache(home):
        try:
            _gone(p, max(0, min(2, end - time.monotonic())))
        except OSError:
            left += 1
    _forget_counts(data, home)
    keep = note.get("keep") or {}
    _write(data, {"at": time.time(), "rest": time.time(), "keep": keep})
    return {"keep": keep, "left": left}


def rest(lib) -> None:
    """The old library's thumbnails, with the new one open: those made before it was. Cut short, it goes on at the next start."""
    d = _read(lib.data_dir)
    if not d or "rest" not in d:
        return
    top = lib.thumbs.dir
    with lib.space_lock:
        for known, sort, path, _, when in list(space._kept(top)):
            if lib._stop.is_set():
                return
            if (known or sort) and when <= d["rest"]:
                try:
                    _gone(path, 0)
                except OSError:
                    pass  # (being shown: the daily tidying up has it)
        for folder in (os.path.join(top, "downloads"), top):
            for name in os.listdir(folder) if os.path.isdir(folder) else ():
                p = os.path.join(folder, name)
                if space.SHELF.fullmatch(name) and not os.path.islink(p) and not os.path.isjunction(p):
                    try:
                        os.rmdir(p)  # (only an empty one goes)
                    except OSError:
                        pass
        forget(lib.data_dir)


def _an_import(data: str) -> bool:
    """Is import.json there the Gallery's own (cardimport.py)?"""
    try:
        with open(os.path.join(data, "import.json"), encoding="utf-8") as f:
            return {"src", "dest", "done", "total", "part"} == set(json.load(f))
    except (OSError, ValueError, TypeError):
        return False


def _names(folder: str) -> list[str]:
    try:
        return sorted(e.name for e in os.scandir(folder) if e.is_file(follow_symlinks=False))
    except OSError:
        return []


def _window_cache(home: str) -> list[str]:
    """What the window kept of the pictures it showed (WebView2's cache, in its own folder)."""
    top = os.path.join(home, "webview", "EBWebView")
    return [os.path.join(d, f) for d, _, fs in os.walk(top) if "Cache" in os.path.relpath(d, top).split(os.sep) for f in fs]


def _forget_counts(data: str, home: str) -> None:
    """How often each model was used here (modeluse.py). Where they were written stays, so that Model Librarian's are taken back too."""
    from . import modeluse
    part = modeluse.part_of(home, data)
    try:
        was = modeluse._load(part)
        if was and "models" in was:
            write_atomic(part, json.dumps({"dir": was.get("dir")}).encode("utf-8"))
    except OSError:
        pass  # (counted anew once the Gallery is open)


def begin(lib, done: dict) -> None:
    """The new, empty library, just opened: what it's for, and numbers that go on from the old one's."""
    with lib.db.write() as c:
        for k, v in done["keep"].items():
            if k not in KEPT or not isinstance(v, str):
                continue
            if k == "kind":
                c.execute("INSERT OR REPLACE INTO library_meta (key, value) VALUES (?, ?)", (k, v))
            elif v.isdecimal():
                was = c.execute("SELECT value FROM library_meta WHERE key=?", (k,)).fetchone()
                c.execute("INSERT OR REPLACE INTO library_meta (key, value) VALUES (?, ?)", (k, str(max(int(v), int(was[0]) if was else 0))))
    lib.wiped = True
    d = _read(lib.data_dir)
    if d and "rest" in d:
        _write(lib.data_dir, {"at": d["at"], "rest": d["rest"]})
    if done["left"]:
        lib.note = (f"The library was wiped, but {done['left']:,} of its files were in use and are still there: backups of the index "
                    f"(in {backups.folder(lib.data_dir)}), or pictures the window had kept.")
