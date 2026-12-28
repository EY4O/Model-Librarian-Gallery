"""Libraries: a folder that carries its own index, so it can be copied to a drive and opened on any PC.

A library is an ordinary folder of your files with a hidden `.mlgallery` folder inside it: the index
(library.db), the thumbnails and the daily backups. Your files stay ordinary files in ordinary folders.
Open it from any drive letter or place: the folders inside it are re-anchored to where it is now (`rebase`).
Folders added from outside it keep their full path, so on another PC they show as not reachable.

This PC's own library (the index in %LOCALAPPDATA%\\Model Librarian Gallery, no folder of its own) is still
there, as before. What belongs to a PC rather than to a library stays in that folder too (`home_dir`): the
settings (ffmpeg, ComfyUI's address...), the update check, the window's browser data and the recent libraries.

A new library can bring the ratings, tags, albums, characters and notes of the library it was made from, for
the same files (matched by fingerprint): `bring_marks`, one step in History.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid

from . import APP_NAME, private, scan
from .config import default_data_dir, write_atomic

DATA = ".mlgallery"
INFO = "library.json"
RECENT = 8


def home_dir() -> str:
    """This PC's own folder: settings, the recent libraries, the update check (MLG_HOME for the tests)."""
    env = os.environ.get("MLG_HOME")
    if env:
        return env
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), APP_NAME)


def data_dir(root: str) -> str:
    return os.path.join(root, DATA)


def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(p)))


def same(a: str, b: str) -> bool:
    return _norm(a) == _norm(b)


def inside(path: str, root: str) -> bool:
    """path is root, or in it (whole folder names: D:\\Gen isn't inside D:\\Generations' parent D:\\Ge)."""
    p, r = _norm(path), _norm(root)
    return p == r or p.startswith(r.rstrip("\\/") + os.sep)


def is_library(root: str | None) -> bool:
    return bool(root) and os.path.isfile(os.path.join(root, DATA, INFO))


def find(path: str) -> str | None:
    """The library a folder is (its own folder, or the .mlgallery inside it), or None."""
    path = os.path.abspath(str(path or "").strip().strip('"'))
    if os.path.basename(path.rstrip("\\/")).lower() == DATA:
        path = os.path.dirname(path.rstrip("\\/"))
    return path if is_library(path) else None


def enclosing(path: str) -> str | None:
    """The library a folder is inside (not counting itself)."""
    p = os.path.dirname(os.path.abspath(path).rstrip("\\/"))
    while True:
        if is_library(p):
            return p
        up = os.path.dirname(p)
        if up == p:
            return None
        p = up


def info(root: str) -> dict:
    try:
        with open(os.path.join(root, DATA, INFO), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    d.setdefault("name", os.path.basename(os.path.abspath(root).rstrip("\\/")) or root)
    return d


def update_info(folder: str, /, **changes) -> dict:
    """Change library.json (None removes a key); `root` is one of its keys, so the folder is positional."""
    d = info(folder)
    for k, v in changes.items():
        if v is None:
            d.pop(k, None)
        else:
            d[k] = v
    write_atomic(os.path.join(folder, DATA, INFO), json.dumps(d, indent=1).encode("utf-8"))
    return d


def _hide(path: str) -> None:
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(path, 0x2)  # FILE_ATTRIBUTE_HIDDEN
        except Exception:
            pass


def create(root: str, name: str | None = None, bring_from: dict | None = None) -> dict:
    """Make a folder a library -> {root, name, existing}. A folder that's one already is simply returned."""
    root = os.path.abspath(os.path.expanduser(str(root or "").strip().strip('"')))
    if not str(root).strip() or not os.path.isdir(root):
        raise ValueError("That folder doesn't exist (or isn't reachable right now).")
    if is_library(root):
        return {"root": root, "name": info(root)["name"], "existing": True}
    if os.path.basename(root.rstrip("\\/")).lower() == DATA:
        raise ValueError("That's the Gallery's own data folder: pick the folder of your files.")
    if any(p.lower().endswith(".library") for p in root.replace("\\", "/").split("/")):
        raise ValueError("That's inside an Eagle library, which Eagle manages: pick a folder of your own.")
    outer = enclosing(root)
    if outer:
        raise ValueError(f"That folder is inside the library {outer}: open that one instead.")
    d = data_dir(root)
    os.makedirs(d, exist_ok=True)
    _hide(d)
    meta = {"v": 1, "id": uuid.uuid4().hex, "name": (str(name or "").strip()[:100] or os.path.basename(root.rstrip("\\/")) or root), "created": time.time(), "root": root}
    if bring_from:
        meta["bring_from"] = bring_from
    write_atomic(os.path.join(d, INFO), json.dumps(meta, indent=1).encode("utf-8"))
    return {"root": root, "name": meta["name"], "existing": False}


def rebase(db, root: str) -> int:
    """Re-anchor the folders inside the library to where it is now (another drive letter, another place).
    -> how many folders moved. Only paths change: files, marks and History refer to folders by id."""
    old = info(root).get("root") or root
    moved = 0
    if _norm(old) != _norm(root):
        with db.write() as c:
            rows = c.execute("SELECT id, path FROM folders").fetchall()
            taken = {_norm(f["path"]) for f in rows}
            for f in rows:
                if inside(f["path"], old):
                    rel = os.path.relpath(os.path.abspath(f["path"]), os.path.abspath(old))
                    new = os.path.normpath(root if rel == "." else os.path.join(root, rel))
                    if _norm(new) in taken:
                        continue  # one of its folders already is that path: this one stays where it was (shown as not reachable)
                    taken.discard(_norm(f["path"]))
                    taken.add(_norm(new))
                    c.execute("UPDATE folders SET path=? WHERE id=?", (new, f["id"]))
                    private.moved(c, f["path"], new)
                    moved += 1
    if info(root).get("root") != root:
        update_info(root, root=root)
    return moved


def prepare(lib) -> None:
    """A library just opened, before it starts: its folders follow it to where it is now, and a new one
    indexes its own folder (once: removing that folder afterwards sticks)."""
    if not lib.root:
        return
    if not info(lib.root).get("id"):  # made by 1.2/1.3: an id, so the recent list knows it wherever it's opened from
        update_info(lib.root, id=uuid.uuid4().hex)
    rebase(lib.db, lib.root)
    if not info(lib.root).get("opened"):
        with lib.db.write() as c:
            if not c.execute("SELECT 1 FROM folders LIMIT 1").fetchone():
                c.execute("INSERT INTO folders (path, added) VALUES (?, ?)", (os.path.normpath(lib.root), time.time()))
        update_info(lib.root, opened=time.time())


# ---------------------------------------------------------------- recent libraries (this PC)
def _recent_path() -> str:
    return os.path.join(home_dir(), "libraries.json")


def _load() -> dict:
    try:
        with open(_recent_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: dict) -> None:
    write_atomic(_recent_path(), json.dumps(d, indent=1).encode("utf-8"))


def _entries(d: dict) -> list[dict]:
    """The recent list as {root, id}: a path alone (1.2/1.3) has no id."""
    out = []
    for r in d.get("recent") or []:
        if isinstance(r, str):
            out.append({"root": r, "id": None})
        elif isinstance(r, dict) and isinstance(r.get("root"), str):
            out.append({"root": r["root"], "id": r["id"] if isinstance(r.get("id"), str) else None})
    return out


def remember(root: str | None) -> None:
    """The library open now (None: this PC's library), first in the recent list and opened next time. The same
    library seen before somewhere it isn't any more (another drive letter, a folder it was moved from) is dropped:
    it's listed once, where it is now. A copy that's still there (a backup, say) stays listed as well."""
    d = _load()
    rec = _entries(d)
    if root:
        lid = info(root).get("id")
        rec = [r for r in rec if _norm(r["root"]) != _norm(root) and not (lid and r["id"] == lid and not is_library(r["root"]))]
        rec.insert(0, {"root": root, "id": lid})
    d.update(last=root, recent=rec[:RECENT])
    _save(d)


def forget(root: str) -> None:
    d = _load()
    d["recent"] = [r for r in _entries(d) if _norm(r["root"]) != _norm(root)]
    if d.get("last") and _norm(d["last"]) == _norm(root):
        d["last"] = None
    _save(d)


def recent() -> list[dict]:
    out = []
    for r in _entries(_load()):
        root, ok = r["root"], is_library(r["root"])
        out.append({"root": root, "name": info(root)["name"] if ok else os.path.basename(root.rstrip("\\/")) or root, "reachable": ok})
    return out


def choose(library: str | None = None, data: str | None = None, app_root: str | None = None, local: bool = False) -> dict:
    """Which library to open -> {data, home, root, note, remember}.

    --library > --data (a data folder of its own, settings in it: the tests, a throwaway) > MLG_DATA > --local >
    the library the portable Gallery sits in > the last library opened (when it's reachable) > this PC's library."""
    if library:
        root = find(library)
        if not root:
            raise ValueError(f"{library} isn't a library: it has no {DATA} folder. Make it one from Settings, New library.")
        return {"data": data_dir(root), "home": home_dir(), "root": root, "note": None, "remember": True}
    explicit = data or os.environ.get("MLG_DATA")
    if explicit:
        explicit = os.path.abspath(explicit)  # (it starts itself again from another folder)
        return {"data": explicit, "home": explicit, "root": None, "note": None, "remember": False}
    local_lib = {"data": default_data_dir(), "home": home_dir(), "root": None, "note": None, "remember": True}
    if local:
        return local_lib
    if app_root and is_library(os.path.dirname(os.path.abspath(app_root))):
        root = os.path.dirname(os.path.abspath(app_root))
        return {"data": data_dir(root), "home": home_dir(), "root": root, "note": None, "remember": True}
    last = _load().get("last")
    if isinstance(last, str) and last:
        if is_library(last):
            return {"data": data_dir(last), "home": home_dir(), "root": last, "note": None, "remember": True}
        local_lib["note"] = f"The last library ({last}) isn't reachable, so this PC's library is open. Plug in its drive, then open it from Settings."
        local_lib["remember"] = False  # it stays the one to open next time
    return local_lib


class Lock:
    """One Gallery per data folder (a second one would fight the first over the index): a file kept open and
    locked while it runs. The launcher checks the same file before it swaps in an update."""

    def __init__(self, folder: str, name: str = "gallery.lock"):
        self.path = os.path.join(folder, name)
        self.f = None

    def acquire(self) -> bool:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.f = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.f.close()
            self.f = None
            return False

    def release(self) -> None:
        if self.f:
            self.f.close()
            self.f = None


def in_use(data: str) -> bool:
    """Is a Gallery running with this data folder?"""
    if not os.path.isdir(data):
        return False
    lock = Lock(data)
    if lock.acquire():
        lock.release()
        return False
    return True


def launch_command(target: list[str], browser: bool = False) -> tuple[list[str], str]:
    """How to start another Gallery with `target` arguments -> (command, working folder): the portable
    folder's launcher (it also swaps in a waiting update), or this Python with the checkout's mlgallery."""
    import sys
    from . import update
    pkg = update.portable_root()
    if pkg:
        cmd, cwd = [os.path.join(pkg, f"{APP_NAME}.exe"), "--wait", *target], pkg
    else:
        exe = sys.executable
        pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if not browser and os.path.isfile(pyw):
            exe = pyw
        cmd, cwd = [exe, "-m", "mlgallery", *target], os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return cmd + (["--browser"] if browser else []), cwd


# ---------------------------------------------------------------- bringing marks from another library
def _source(path: str) -> sqlite3.Connection:
    if not os.path.isfile(path):
        raise ValueError("The library to bring marks from isn't there any more.")
    import urllib.parse
    p = os.path.abspath(path)
    if p.startswith("\\\\"):  # \\server\share: opened as a plain path, and only asked, never told (query_only)
        c = sqlite3.connect(p)
        c.execute("PRAGMA query_only = 1")
    else:  # read-only; encoded, so a # or space in a folder name is part of the name
        c = sqlite3.connect("file:///" + urllib.parse.quote(p.replace(os.sep, "/").lstrip("/"), safe="/:") + "?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def _one_file(there, here) -> bool:
    """Are a file of another library and one of this, whose fingerprints match, the same file? Where another could have that
    fingerprint (scan.doubtful): the same name and date say so, else they're compared; one not there to compare, only by its name."""
    if there["size"] != here["size"]:
        return False
    if not scan.doubtful(here["name"], here["size"]):
        return True
    named = there["name"].casefold() == here["name"].casefold()
    if named and abs((there["mtime"] or 0) - (here["mtime"] or 0)) <= 2:  # (2 s: how coarse a USB stick's dates are)
        return True
    a, b = (os.path.join(r["path"], *r["rel"].split("/")) for r in (there, here))
    return scan.same(a, b) if os.path.isfile(a) and os.path.isfile(b) else named


def bring_marks(db, source_db: str, name: str) -> dict:
    """Give this library's files the ratings, favourites, tags, albums, characters, notes and the artists and sources
    you typed that the same files (by fingerprint) have in another library, and this library that one's smart folders.
    Yours here win; one History step, undoable (`undo_bring`)."""
    from . import bulk, credits, fileops, metadata, search
    from . import characters as chars
    src = _source(source_db)
    try:
        by_fp: dict[str, list] = {}
        cols = "f.id, f.fp, f.size, f.mtime, f.name, f.rel, d.path FROM files f JOIN folders d ON d.id=f.folder_id"
        with db.read() as c:
            for r in c.execute(f"SELECT {cols} WHERE f.missing=0 AND f.fp IS NOT NULL"):
                by_fp.setdefault(r["fp"], []).append(r)
        pairs = [(r["id"], ids) for r in src.execute(f"SELECT {cols} WHERE f.missing!=2 AND f.fp IS NOT NULL").fetchall()
                 if r["fp"] in by_fp and (ids := [h["id"] for h in by_fp[r["fp"]] if _one_file(r, h)])]
        sid_to = dict(pairs)
        fp_of = {r["id"]: r["fp"] for r in src.execute("SELECT id, fp FROM files WHERE fp IS NOT NULL")}
        q = lambda sql, ids: [r for ch in _chunks(list(ids)) for r in src.execute(sql % ",".join("?" * len(ch)), ch)]  # noqa: E731
        s_marks = q("SELECT file_id, rating, favorite, source FROM marks WHERE source != 'workflow' AND file_id IN (%s)", sid_to)
        s_flags = (q("SELECT file_id, flag, at FROM flags WHERE file_id IN (%s)", sid_to)
                   if src.execute("SELECT 1 FROM sqlite_master WHERE name='flags'").fetchone() else [])  # (picks and rejects: none before 1.30.0)
        s_tags = q("SELECT ft.file_id, t.name, ft.source, ft.removed FROM file_tags ft JOIN tags t ON t.id=ft.tag_id"
                   " WHERE (ft.source != 'workflow' OR ft.removed = 1) AND ft.file_id IN (%s)", sid_to)
        s_albums = q("SELECT af.file_id, a.name, a.icon, a.color, a.cover, af.source, af.removed FROM album_files af JOIN albums a ON a.id=af.album_id"
                     " WHERE (af.source != 'workflow' OR af.removed = 1) AND af.file_id IN (%s)", sid_to)
        has = {r[1] for r in src.execute("PRAGMA table_info(albums)")}
        s_smart = src.execute(f"SELECT name, icon, color, cover, query, {'rules' if 'rules' in has else 'NULL'} AS rules FROM albums"
                              " WHERE query IS NOT NULL ORDER BY id").fetchall() if "query" in has else []  # (none before 1.6.0)
        s_notes = q("SELECT file_id, note, source FROM file_notes WHERE file_id IN (%s)", sid_to)
        has_who = any(r[1] == "who" for r in src.execute("PRAGMA table_info(characters)"))
        s_chars = src.execute(f"SELECT id, name, aliases, cover, created, {'who' if has_who else chr(39) + 'character' + chr(39)} AS who FROM characters").fetchall()
        s_rules = src.execute("SELECT character_id, kind, value, strength, muted FROM character_rules").fetchall()
        s_decided = q("SELECT file_id, character_id, state, source FROM file_characters WHERE state IN ('confirmed', 'rejected') AND file_id IN (%s)", sid_to)
        s_folders = src.execute("SELECT path, icon, color FROM folders WHERE icon IS NOT NULL OR color IS NOT NULL").fetchall()
        has_credits = bool(src.execute("SELECT 1 FROM sqlite_master WHERE name='credits'").fetchone())  # (a library from before 1.5.0 has none)
        s_credits = q("SELECT file_id, artist, site, post, url FROM credits WHERE src='user' AND file_id IN (%s)", sid_to) if has_credits else []
        s_artists = src.execute("SELECT name, aliases, links FROM artists WHERE auto=0").fetchall() if has_credits else []
        s_private = src.execute("SELECT kind, name FROM private").fetchall() if src.execute("SELECT 1 FROM sqlite_master WHERE name='private'").fetchone() else []  # (1.44.0)
    finally:
        src.close()

    def here(sid):
        return sid_to.get(sid) or []

    def cover(sid):
        ids = (here(sid) or [h["id"] for h in by_fp.get(fp_of.get(sid)) or () if not scan.doubtful(h["name"], h["size"])]) if sid else None
        return ids[0] if ids else None
    now = time.time()
    rec = {"marks": [], "tags": [], "albums": [], "notes": [], "new_albums": [], "new_characters": [], "decided": [], "folders": [],
           "credits": [], "new_artists": [], "flags": [], "private": [], "smart": [], "artists_to": {}, "folders_to": {}}  # ("to": what it gave, so Undo knows what you changed since)
    touched = set()
    with db.write() as c:
        for m in s_marks:
            for fid in here(m["file_id"]):
                cur = c.execute("SELECT rating, favorite, source, updated FROM marks WHERE file_id=?", (fid,)).fetchone()
                if cur and cur["source"] == "user":
                    continue  # yours here win
                rec["marks"].append({"file_id": fid, "was": dict(cur) if cur else None, "to": {"rating": m["rating"], "favorite": m["favorite"]}})
                c.execute("INSERT OR REPLACE INTO marks (file_id, rating, favorite, source, updated) VALUES (?,?,?,?,?)",
                          (fid, m["rating"], m["favorite"], m["source"], now))
                touched.add(fid)
        for fl in s_flags:
            for fid in here(fl["file_id"]):
                if not c.execute("SELECT 1 FROM flags WHERE file_id=?", (fid,)).fetchone():  # (yours here win)
                    c.execute("INSERT INTO flags (file_id, flag, at) VALUES (?,?,?)", (fid, fl["flag"], fl["at"]))
                    rec["flags"].append({"file_id": fid, "to": fl["flag"]})
        for t in s_tags:
            tid = metadata.tag_id(c, t["name"])
            for fid in here(t["file_id"]):
                cur = c.execute("SELECT source, removed FROM file_tags WHERE file_id=? AND tag_id=?", (fid, tid)).fetchone()
                if cur and (cur["removed"] or cur["source"] not in ("workflow", "site") or (cur["source"], cur["removed"]) == (t["source"], t["removed"])):
                    continue  # (put on or taken off here: yours here win)
                rec["tags"].append({"file_id": fid, "tag": t["name"], "was": dict(cur) if cur else None})
                c.execute("INSERT OR REPLACE INTO file_tags (file_id, tag_id, source, removed) VALUES (?,?,?,?)", (fid, tid, t["source"], t["removed"]))
                touched.add(fid)
        for a in s_albums:
            if not c.execute("SELECT 1 FROM albums WHERE name=? COLLATE NOCASE", (a["name"],)).fetchone():
                aid = bulk.album_id(c, a["name"])
                c.execute("UPDATE albums SET icon=?, color=?, cover=? WHERE id=?", (a["icon"], a["color"], cover(a["cover"]), aid))
                rec["new_albums"].append(aid)
            aid = bulk.album_id(c, a["name"])
            if not aid:
                continue  # a smart album of that name here: its search decides what's in it
            for fid in here(a["file_id"]):
                cur = c.execute("SELECT source, removed FROM album_files WHERE album_id=? AND file_id=?", (aid, fid)).fetchone()
                if cur and (cur["removed"] or cur["source"] != "workflow" or (cur["source"], cur["removed"]) == (a["source"], a["removed"])):
                    continue
                rec["albums"].append({"album": aid, "file_id": fid, "was": dict(cur) if cur else None})
                c.execute("INSERT INTO album_files (album_id, file_id, source, removed, added) VALUES (?,?,?,?,?)"
                          " ON CONFLICT (album_id, file_id) DO UPDATE SET source=excluded.source, removed=excluded.removed", (aid, fid, a["source"], a["removed"], now))
                touched.add(fid)
        for n in s_notes:
            for fid in here(n["file_id"]):
                cur = c.execute("SELECT note, source FROM file_notes WHERE file_id=?", (fid,)).fetchone()
                if cur and cur["source"] == "user":
                    continue
                rec["notes"].append({"file_id": fid, "was": dict(cur) if cur else None, "to": {"note": n["note"], "source": n["source"]}})
                c.execute("INSERT OR REPLACE INTO file_notes (file_id, note, source) VALUES (?,?,?)", (fid, n["note"], n["source"]))
        cid_of = {}
        for ch in s_chars:
            have = c.execute("SELECT id FROM characters WHERE name=? COLLATE NOCASE", (ch["name"],)).fetchone()
            if have:
                cid_of[ch["id"]] = have[0]  # a character of the same name here: its own rules stay
                continue
            cid = c.execute("INSERT INTO characters (id, name, aliases, cover, created, who) VALUES (?,?,?,?,?,?)",
                            (chars.new_id(c), ch["name"], ch["aliases"], cover(ch["cover"]), ch["created"] or now, ch["who"] or "character")).lastrowid
            cid_of[ch["id"]] = cid
            rec["new_characters"].append(cid)
            for r in s_rules:
                if r["character_id"] == ch["id"]:
                    c.execute("INSERT INTO character_rules (character_id, kind, value, strength, muted) VALUES (?,?,?,?,?)",
                              (cid, r["kind"], r["value"], r["strength"], r["muted"]))
        for d in s_decided:
            cid = cid_of.get(d["character_id"])
            for fid in here(d["file_id"]):
                cur = c.execute("SELECT state, source, at FROM file_characters WHERE file_id=? AND character_id=?", (fid, cid)).fetchone()
                if cur and cur["state"] in ("confirmed", "rejected"):
                    continue  # yours here win
                rec["decided"].append({"file_id": fid, "character": cid, "was": dict(cur) if cur else None, "to": d["state"]})
                c.execute("INSERT OR REPLACE INTO file_characters (file_id, character_id, state, source, at) VALUES (?,?,?,?,?)",
                          (fid, cid, d["state"], d["source"], now))
        for cid in rec["new_characters"]:
            chars.rematch(c, cid)  # files read before the rules arrived
        names = credits.name_map(c)
        for a in s_artists:  # the artists you made or changed there (their other names, their pages), if there's none of the name here
            if credits.norm(a["name"]) in names or c.execute("SELECT 1 FROM artists WHERE name=? COLLATE NOCASE", (a["name"],)).fetchone():
                continue
            aid = c.execute("INSERT INTO artists (name, aliases, links, auto, created) VALUES (?,?,?,0,?)", (a["name"], a["aliases"], a["links"], now)).lastrowid
            rec["new_artists"].append(aid)
            rec["artists_to"][str(aid)] = [a["aliases"], a["links"]]
        for cr in s_credits:
            for fid in here(cr["file_id"]):
                if c.execute("SELECT 1 FROM credits WHERE file_id=? AND src='user'", (fid,)).fetchone():
                    continue  # yours here win
                c.execute("INSERT INTO credits (file_id, src, artist, site, post, url) VALUES (?, 'user', ?,?,?,?)", (fid, cr["artist"], cr["site"], cr["post"], cr["url"]))
                rec["credits"].append({"file_id": fid, "to": {k: cr[k] for k in ("artist", "site", "post", "url")}})
        credits.resolve(c, [it["file_id"] for it in rec["credits"]])
        mine = {search.album_name(r[0]).casefold() for r in c.execute("SELECT name FROM albums")}
        for a in s_smart if pairs else ():  # (one of that name here: yours)
            if search.album_name(a["name"]).casefold() in mine:
                continue
            aid = c.execute("INSERT INTO albums (name, created, icon, color, cover, query, rules) VALUES (?,?,?,?,?,?,?)",
                            (a["name"], now, a["icon"], a["color"], cover(a["cover"]), a["query"], a["rules"])).lastrowid
            rec["smart"].append([aid, a["name"], a["query"]])
        looks = {_norm(f["path"]): f for f in s_folders}
        for f in c.execute("SELECT id, path, icon, color FROM folders WHERE icon IS NULL AND color IS NULL").fetchall():
            src_f = looks.get(_norm(f["path"]))
            if src_f:
                rec["folders"].append(f["id"])
                rec["folders_to"][str(f["id"])] = [src_f["icon"], src_f["color"]]
                c.execute("UPDATE folders SET icon=?, color=? WHERE id=?", (src_f["icon"], src_f["color"], f["id"]))
        for fid in touched:
            metadata.refresh_search(c, fid)
        smart = [a for a in s_smart if a["name"] in {x[1] for x in rec["smart"]}]
        came = {"tag": {x["name"] for x in s_tags} | {n for a in smart for n in private.looks_for("tag", a["query"])},
                "album": {x["name"] for x in s_albums} | {n for a in smart for n in (a["name"], *private.looks_for("album", a["query"]))}}
        for r in s_private:  # (a tag or album that came along, or that a smart folder looks for, or a folder that's in this library too)
            if (bool(private._folders(c, r["name"])) if r["kind"] == "folder" else private.among(r["kind"], r["name"], came[r["kind"]])) \
                    and private.add(c, r["kind"], r["name"]):
                rec["private"].append([r["kind"], r["name"]])
        files = len({fid for _, ids in pairs for fid in ids})
        changed = sum(len(rec[k]) for k in ("marks", "tags", "albums", "notes", "decided", "new_characters", "new_albums", "folders", "credits", "new_artists", "flags", "private", "smart"))
        op = fileops.record(c, "carry", f"Brought ratings, tags, albums, characters, notes and artists from {name} ({files:,} file{'s' if files != 1 else ''} matched)",
                            rec) if changed else None
    private.refresh(db)
    return {"op": op, "files": files, "ratings": len(rec["marks"]), "tags": len(rec["tags"]), "albums": len(rec["albums"]),
            "notes": len(rec["notes"]), "characters": len(rec["new_characters"]), "decisions": len(rec["decided"]), "artists": len(rec["credits"]), "smart": len(rec["smart"])}


def undo_bring(db, data: dict) -> dict:
    """Each list backwards, back to how this library was before. What you changed since stays (each item's "to" is what
    was brought in; History from before 1.35.7 doesn't have it: those go back as they were)."""
    from . import bulk, metadata
    with db.write() as c:
        ids = {i["file_id"] for k in ("marks", "tags", "albums", "notes", "decided") for i in data[k]}
        alive = {r[0] for ch in _chunks(list(ids)) for r in c.execute(f"SELECT id FROM files WHERE id IN ({','.join('?' * len(ch))})", ch)}
        data = {**data, **{k: [i for i in data[k] if i["file_id"] in alive] for k in ("marks", "tags", "albums", "notes", "decided")}}
        for it in reversed(data["decided"]):
            cur = c.execute("SELECT state FROM file_characters WHERE file_id=? AND character_id=?", (it["file_id"], it["character"])).fetchone()
            if "to" in it and (not cur or cur["state"] != it["to"]):
                continue
            if it["was"] is None:
                c.execute("DELETE FROM file_characters WHERE file_id=? AND character_id=?", (it["file_id"], it["character"]))
            else:
                w = it["was"]
                c.execute("INSERT OR REPLACE INTO file_characters (file_id, character_id, state, source, at) VALUES (?,?,?,?,?)",
                          (it["file_id"], it["character"], w["state"], w["source"], w["at"]))
        for cid in data["new_characters"]:  # its rules and matches go with it (one you've said yes or no to since stays)
            c.execute("DELETE FROM characters WHERE id=? AND NOT EXISTS (SELECT 1 FROM file_characters WHERE character_id=? AND source='user'"
                      " AND state IN ('confirmed', 'rejected'))", (cid, cid))
        if data.get("credits") or data.get("new_artists"):  # (a step from before 1.5.0 has neither)
            from . import credits
            got = [it["file_id"] for it in data.get("credits") or []
                   if "to" not in it or bulk._credits_of(c, [it["file_id"]]).get(it["file_id"]) == {"file_id": it["file_id"], **it["to"]}]
            to = data.get("artists_to")
            data["new_artists"] = [a for a in data.get("new_artists") or [] if to is None or c.execute(
                "SELECT 1 FROM artists WHERE id=? AND aliases IS ? AND links IS ?", (a, *to.get(str(a), (None, None)))).fetchone()]
            c.executemany("DELETE FROM credits WHERE file_id=? AND src='user'", [(f,) for f in got])
            c.executemany("UPDATE artists SET auto=1 WHERE id=?", [(a,) for a in data.get("new_artists") or []])
            c.executemany("UPDATE artists SET aliases='[]', links='[]' WHERE id=?", [(a,) for a in data.get("new_artists") or []])
            credits.resolve(c, [f for f in got if c.execute("SELECT 1 FROM files WHERE id=?", (f,)).fetchone()])
            credits.prune(c)
        for it in reversed(data["notes"]):
            cur = c.execute("SELECT note, source FROM file_notes WHERE file_id=?", (it["file_id"],)).fetchone()
            if "to" in it and (dict(cur) if cur else None) != it["to"]:
                continue
            if it["was"] is None:
                c.execute("DELETE FROM file_notes WHERE file_id=?", (it["file_id"],))
            else:
                c.execute("INSERT OR REPLACE INTO file_notes (file_id, note, source) VALUES (?,?,?)", (it["file_id"], it["was"]["note"], it["was"]["source"]))
        for it in reversed(data["albums"]):
            if it["was"] is None:
                c.execute("DELETE FROM album_files WHERE album_id=? AND file_id=?", (it["album"], it["file_id"]))
            else:
                c.execute("UPDATE album_files SET source=?, removed=? WHERE album_id=? AND file_id=?",
                          (it["was"]["source"], it["was"]["removed"], it["album"], it["file_id"]))
        for aid in data["new_albums"]:
            c.execute("DELETE FROM albums WHERE id=? AND id NOT IN (SELECT album_id FROM album_files)", (aid,))
        c.executemany("DELETE FROM albums WHERE id=? AND name=? AND query=?", data.get("smart") or [])  # (one you've changed since stays)
        for it in reversed(data["tags"]):
            tid = metadata.tag_id(c, it["tag"])
            if it["was"] is None:
                c.execute("DELETE FROM file_tags WHERE file_id=? AND tag_id=?", (it["file_id"], tid))
            else:
                c.execute("INSERT OR REPLACE INTO file_tags (file_id, tag_id, source, removed) VALUES (?,?,?,?)",
                          (it["file_id"], tid, it["was"]["source"], it["was"]["removed"]))
        c.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM file_tags)")
        for it in reversed(data["marks"]):
            if "to" in it:
                bulk.marks_back(c, it["file_id"], it["was"], it["to"])
            elif it["was"] is None:
                c.execute("DELETE FROM marks WHERE file_id=?", (it["file_id"],))
            else:
                w = it["was"]
                c.execute("INSERT OR REPLACE INTO marks (file_id, rating, favorite, source, updated) VALUES (?,?,?,?,?)",
                          (it["file_id"], w["rating"], w["favorite"], w["source"], w.get("updated") or time.time()))
        c.executemany("DELETE FROM flags WHERE file_id=? AND flag=COALESCE(?, flag)", [(it["file_id"], it.get("to")) for it in data.get("flags") or []])
        for fid in data["folders"]:
            to = (data.get("folders_to") or {}).get(str(fid))
            if to is None or c.execute("SELECT 1 FROM folders WHERE id=? AND icon IS ? AND color IS ?", (fid, *to)).fetchone():
                c.execute("UPDATE folders SET icon=NULL, color=NULL WHERE id=?", (fid,))
        for fid in {i["file_id"] for k in ("marks", "tags", "albums", "notes") for i in data[k]}:
            metadata.refresh_search(c, fid)
        c.executemany("DELETE FROM private WHERE kind=? AND name=?", data.get("private") or [])
    private.refresh(db)
    return {"undone": sum(len(data[k]) for k in ("marks", "tags", "albums", "notes", "decided", "new_characters"))}


def _chunks(ids: list, size: int = 900):
    for i in range(0, len(ids), size):
        yield ids[i:i + size]


def bring_when_scanned(lib, root: str) -> None:
    """In the background on a new library's first start: once its folders are indexed, bring the marks
    library.json asks for (`bring_from`), and note what came in (`brought`)."""
    src = info(root).get("bring_from")
    if not isinstance(src, dict) or not src.get("data"):
        return
    while not lib._stop.is_set():
        with lib.db.read() as c:
            waiting = c.execute("SELECT COUNT(*) FROM folders WHERE last_scan IS NULL AND online=1").fetchone()[0]
        if not waiting and not lib.scanning and not lib._queue:
            break
        time.sleep(0.5)
    else:
        return
    lib.bringing = src.get("name") or "another library"
    try:
        r = bring_marks(lib.db, os.path.join(src["data"], "library.db"), lib.bringing)
        update_info(root, bring_from=None, brought=dict(r, name=lib.bringing, at=time.time()))
    except (ValueError, sqlite3.Error) as ex:
        update_info(root, bring_from=None, brought={"name": lib.bringing, "error": str(ex)[:300], "at": time.time()})
    finally:
        lib.bringing = None
