"""Private: a folder, an album or a tag kept out of sight until you ask for it. Out of sight, not locked away: the files
stay where they are, as they are, and Explorer or another program shows them as ever.

What's Private is a short list of names (the private table): a folder by its path, an album or a tag by its name, so
one deleted and brought back is still Private. Which pictures that makes is worked out from the index as it is at that
moment, never kept: a picture tagged, moved or found a second ago is in it already.

It holds everywhere because it's done where the index is read (db.Database.read). While something is out of sight, what a
page asks for is read on connections where every table is seen through a view of its own name that leaves the Private
pictures out, and with them the folders, albums, tags, characters and artists that would only be there because of them.
A question written for the whole library needs nothing about Private in it, and neither does one written next year; a new
table that says something about files (file_id) is seen through one too. The Gallery's own work (scans, thumbnails,
backups, moves once it's settled which files) goes by the whole index: db.hide(False).
"""
from __future__ import annotations

import json
import os
import re

KINDS = ("folder", "album", "tag")
LOOK = 2000     # History steps looked through, at the most, for the ones to show
WHOLE = {"eagle", "carry", "empty"}  # History steps about a whole library, that say nothing of one picture


def _fold(name) -> str:
    return " ".join(str(name or "").split()).casefold()


def _album(name) -> str:
    from .search import album_name
    return album_name(name).casefold()


def _path(p: str) -> str:
    return os.path.normcase(os.path.normpath(p))


def _in(name: str, of: str, sep: str) -> bool:
    return name == of or name.startswith(of.rstrip(sep) + sep)


def rules(c) -> list[tuple[str, str]]:
    return [(r[0], r[1]) for r in c.execute("SELECT kind, name FROM main.private ORDER BY kind, name COLLATE NOCASE")]


# ---------------------------------------------------------------- which pictures
def _folders(c, path: str) -> list[tuple[int, str]]:
    """(library folder, the part of it: "" for all of it) that a Private path covers."""
    out, want = [], _path(path)
    for fid, root in c.execute("SELECT id, path FROM main.folders").fetchall():
        at = _path(root)
        if _in(at, want, os.sep):
            out.append((fid, ""))
        elif _in(want, at, os.sep):
            out.append((fid, os.path.normpath(path)[len(os.path.normpath(root)):].strip("\\/").replace("\\", "/")))
    return out


def _members(c, kind: str, name: str) -> list[tuple[str, tuple]]:
    """What that rule covers, as (a SELECT of file ids, its values)."""
    if kind == "tag":
        return [("SELECT file_id FROM main.file_tags WHERE removed=0 AND tag_id=(SELECT id FROM main.tags WHERE name=? COLLATE NOCASE)", (name,))]
    if kind == "album":
        ids = [r[0] for r in c.execute("SELECT id, name FROM main.albums WHERE query IS NULL").fetchall() if _in(_album(r[1]), _album(name), " / ")]
        return [("SELECT file_id FROM main.album_files WHERE removed=0 AND album_id=?", (i,)) for i in ids]
    return [("SELECT id FROM main.files WHERE folder_id=? AND rel>=? AND rel<?", (fid, rel + "/", rel + "0")) if rel
            else ("SELECT id FROM main.files WHERE folder_id=?", (fid,)) for fid, rel in _folders(c, name)]


def count(c, kind: str, name: str) -> int:
    """How many files (not those in the Trash or gone) that would keep out of sight."""
    ids: set[int] = set()
    for sql, args in _members(c, kind, name):
        ids |= {r[0] for r in c.execute(f"SELECT id FROM main.files WHERE missing=0 AND id IN ({sql})", args)}
    return len(ids)


# ---------------------------------------------------------------- the views
TEMP = """
CREATE TEMP TABLE hidden (file_id INTEGER PRIMARY KEY);
CREATE TEMP TABLE hidden_tags (id INTEGER PRIMARY KEY);
CREATE TEMP TABLE hidden_albums (id INTEGER PRIMARY KEY);
CREATE TEMP TABLE hidden_characters (id INTEGER PRIMARY KEY);
CREATE TEMP TABLE hidden_artists (id INTEGER PRIMARY KEY);
CREATE TEMP TABLE hidden_folders (id INTEGER PRIMARY KEY);
CREATE TEMP TABLE hidden_dirs (folder_id INTEGER NOT NULL, rel TEXT NOT NULL);
CREATE TEMP TABLE restacked (file_id INTEGER PRIMARY KEY, top INTEGER NOT NULL, n INTEGER NOT NULL);
"""
FILLED = ("hidden", "hidden_tags", "hidden_albums", "hidden_characters", "hidden_artists", "hidden_folders", "hidden_dirs", "restacked")
NAMED = {"tags": "hidden_tags", "albums": "hidden_albums", "characters": "hidden_characters", "artists": "hidden_artists", "folders": "hidden_folders"}
IN_DIR = "EXISTS (SELECT 1 FROM temp.hidden_dirs h WHERE h.folder_id={t}.folder_id AND substr({t}.rel || '/', 1, length(h.rel) + 1) = h.rel || '/' COLLATE NOCASE)"


def _views(c) -> None:
    c.executescript(TEMP)
    tables = [r[0] for r in c.execute("SELECT name FROM main.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'search%'")]
    for t in tables:
        cols = [r["name"] for r in c.execute(f"PRAGMA main.table_info({t})")]
        to = {r["from"]: r["table"] for r in c.execute(f"PRAGMA main.foreign_key_list({t})")}
        where = []
        if t == "files":
            where.append("t.id NOT IN (SELECT file_id FROM temp.hidden)")
        elif t in NAMED:
            where.append(f"t.id NOT IN (SELECT id FROM temp.{NAMED[t]})")
        if "file_id" in cols:
            where.append("t.file_id NOT IN (SELECT file_id FROM temp.hidden)")
        elif t not in ("files", *NAMED):
            where += [f"t.{col} NOT IN (SELECT id FROM temp.{NAMED[other]})" for col, other in to.items() if other in NAMED]
        shown = []
        for col in cols:
            if to.get(col) == "files" and col != "file_id":  # (an album's cover, say)
                shown.append(f"CASE WHEN t.{col} IN (SELECT file_id FROM temp.hidden) THEN NULL ELSE t.{col} END AS {col}")
            elif t == "folders" and col == "file_count":
                shown.append("(SELECT COUNT(*) FROM main.files f WHERE f.folder_id=t.id AND f.missing=0 AND f.id NOT IN (SELECT file_id FROM temp.hidden)) AS file_count")
            else:
                shown.append(f"t.{col}")
        frm = f"main.{t} t"
        if t == "dirs":
            where.append(f"NOT {IN_DIR.format(t='t')}")
        elif t == "private":
            where.append("0")
        elif t == "stacks":  # (a batch some of which is Private: the first of the others stands for it)
            frm += " LEFT JOIN temp.restacked r ON r.file_id=t.file_id"
            shown = ["t.file_id", "COALESCE(r.top, t.top) AS top", "COALESCE(r.n, t.n) AS n"]
            where.append("COALESCE(r.n, t.n) > 1")
        elif t in ("uses", "file_tags"):
            shown.append("t.rowid AS rowid")  # (the order they were read in, or tagged in)
        c.execute(f"CREATE TEMP VIEW {t} AS SELECT {', '.join(shown)} FROM {frm}" + (f" WHERE {' AND '.join(where)}" if where else ""))


def look(c) -> None:
    """Ready this connection for reading with what's Private left out, as the index is now: a transaction begins, and what's
    read until it ends is one moment's."""
    if not getattr(c, "views", False):
        _views(c)
        c.views, c.seen = True, None
    c.execute("BEGIN")
    c.execute("SELECT COUNT(*) FROM main.private").fetchone()  # (from here on the index stands still for it)
    now = c.execute("PRAGMA main.data_version").fetchone()[0]
    if c.seen == now:
        return
    c.seen = None
    _fill(c)
    c.seen = now


def looks_for(kind: str, query: str) -> list[str]:
    """The tags (or albums) a search names."""
    from .search import ALBUM_FILTER, TAG_FILTER
    return [m.group(2) if m.group(2) is not None else m.group(3) for m in (TAG_FILTER if kind == "tag" else ALBUM_FILTER).finditer(query or "")]


def _fill(c) -> None:
    for t in FILLED:
        c.execute(f"DELETE FROM temp.{t}")
    named = rules(c)
    for kind, name in named:
        for sql, args in _members(c, kind, name):
            c.execute(f"INSERT OR IGNORE INTO temp.hidden (file_id) {sql}", args)
        if kind == "folder":
            for fid, rel in _folders(c, name):
                c.execute("INSERT INTO temp.hidden_dirs (folder_id, rel) VALUES (?, ?)" if rel else "INSERT OR IGNORE INTO temp.hidden_folders (id) VALUES (?)",
                          (fid, rel) if rel else (fid,))
        elif kind == "tag":
            c.execute("INSERT OR IGNORE INTO temp.hidden_tags SELECT id FROM main.tags WHERE name=? COLLATE NOCASE", (name,))
    # a Live Photo's video goes with its photo
    c.execute("INSERT OR IGNORE INTO temp.hidden (file_id) SELECT motion FROM main.files WHERE motion IS NOT NULL AND id IN (SELECT file_id FROM temp.hidden)")
    # what's only there because of Private pictures: a tag, an album, a character, an artist
    for into, table, col, extra in (("hidden_tags", "file_tags", "tag_id", " AND x.removed=0"), ("hidden_albums", "album_files", "album_id", " AND x.removed=0"),
                                    ("hidden_characters", "file_characters", "character_id", " AND x.state<>'rejected'")):
        c.execute(f"INSERT OR IGNORE INTO temp.{into} SELECT u.i FROM (SELECT DISTINCT {col} AS i FROM temp.hidden h JOIN main.{table} t ON t.file_id=h.file_id) u"
                  f" WHERE NOT EXISTS (SELECT 1 FROM main.{table} x WHERE x.{col}=u.i{extra} AND x.file_id NOT IN (SELECT file_id FROM temp.hidden))")
    c.execute("INSERT OR IGNORE INTO temp.hidden_artists SELECT u.i FROM (SELECT DISTINCT t.artist_id AS i FROM temp.hidden h JOIN main.files t ON t.id=h.file_id"
              " WHERE t.artist_id IS NOT NULL) u WHERE NOT EXISTS (SELECT 1 FROM main.files x WHERE x.artist_id=u.i AND x.id NOT IN (SELECT file_id FROM temp.hidden))")
    # the albums called so, those inside them, and the smart ones that look for something Private by its name
    albums, tags = [_album(n) for k, n in named if k == "album"], {_fold(n) for k, n in named if k == "tag"}
    for i, name, q in c.execute("SELECT id, name, query FROM main.albums").fetchall() if albums or tags else ():
        if any(_in(_album(n), a, " / ") for a in albums for n in (name, *looks_for("album", q))) or any(_fold(t) in tags for t in looks_for("tag", q)):
            c.execute("INSERT OR IGNORE INTO temp.hidden_albums (id) VALUES (?)", (i,))
    # the batches some of whose pictures are Private
    c.execute("INSERT INTO temp.restacked (file_id, top, n) SELECT i, first_value(i) OVER (PARTITION BY top ORDER BY at, i), COUNT(*) OVER (PARTITION BY top)"
              " FROM (SELECT s.file_id AS i, s.top, COALESCE(f.shot, 0) AS at FROM main.stacks s JOIN main.files f ON f.id=s.file_id"
              " WHERE s.top IN (SELECT s2.top FROM temp.hidden h JOIN main.stacks s2 ON s2.file_id=h.file_id)"
              " AND f.missing=0 AND s.file_id NOT IN (SELECT file_id FROM temp.hidden))")


# ---------------------------------------------------------------- asked on such a connection
def hides_file(c, fid) -> bool:
    return c.execute("SELECT 1 FROM temp.hidden WHERE file_id=?", (int(fid),)).fetchone() is not None


def hides(c, table: str, i) -> bool:
    """Is that folder, album, tag, character or artist (its id) out of sight?"""
    return c.execute(f"SELECT 1 FROM temp.{NAMED[table]} WHERE id=?", (int(i),)).fetchone() is not None


def hides_names(c, kind: str, names) -> bool:
    """Is one of these an album or tag (its name) that's out of sight?"""
    if kind == "album":
        want = {_album(n) for n in names}
        rows = [(r[0], _album(r[1])) for r in c.execute("SELECT id, name FROM main.albums").fetchall()]
        return any(_in(w, _album(n), " / ") for k, n in rules(c) if k == "album" for w in want) or any(n in want and hides(c, "albums", i) for i, n in rows)
    return any((r := c.execute("SELECT id FROM main.tags WHERE name=? COLLATE NOCASE", (str(n).strip(),)).fetchone()) and hides(c, "tags", r[0]) for n in names)


def hides_dir(c, fid, rel: str) -> bool:
    """Is that folder inside a library folder Private, or in one that is?"""
    rel = str(rel or "").replace("\\", "/").strip("/")
    return hides(c, "folders", fid) or c.execute(f"SELECT 1 FROM (SELECT ? AS folder_id, ? AS rel) x WHERE {IN_DIR.format(t='x')}", (int(fid), rel)).fetchone() is not None


def holds(c, fid, rel: str = "") -> bool:
    """Is anything out of sight in that folder (rel: a folder inside the library folder)?"""
    rel = str(rel or "").replace("\\", "/").strip("/")
    if rel:
        return (c.execute("SELECT 1 FROM temp.hidden h JOIN main.files f ON f.id=h.file_id WHERE f.folder_id=? AND f.missing<>1"
                          " AND substr(f.rel, 1, ?) = ? COLLATE NOCASE LIMIT 1", (int(fid), len(rel) + 1, rel + "/")).fetchone() is not None
                or c.execute("SELECT 1 FROM temp.hidden_dirs WHERE folder_id=? AND substr(rel, 1, ?) = ? COLLATE NOCASE LIMIT 1",
                             (int(fid), len(rel) + 1, rel + "/")).fetchone() is not None)
    return (c.execute("SELECT 1 FROM temp.hidden h JOIN main.files f ON f.id=h.file_id WHERE f.folder_id=? LIMIT 1", (int(fid),)).fetchone() is not None
            or c.execute("SELECT 1 FROM temp.hidden_dirs WHERE folder_id=? LIMIT 1", (int(fid),)).fetchone() is not None)


# steps whose summary names no picture: made while what's Private was out of sight, they may have changed Private ones too
WIDE = {"tag_names", "artist_delete", "artist", "character_delete", "album_delete", "dupes_unkept"}
JUST_NOW = 600  # seconds a step made then can be undone though it's about something Private (you just made it)
PLAIN = {"move": "Moved files", "trash": "Moved files to the Trash", "restore": "Put files back from the Trash", "marks": "Changed ratings or favourites",
         "flags": "Changed flags", "tags": "Changed tags", "tag_names": "Changed the names of tags", "albums": "Changed what's in an album", "album_move": "Renamed an album",
         "album_delete": "Deleted an album", "characters": "Changed a character's pictures", "review": "Reviewed a character's pictures", "credits": "Changed an artist or source",
         "artist_delete": "Deleted an artist", "artist": "Changed an artist", "character": "Changed a character", "character_delete": "Deleted a character", "notes": "Changed a note", "edit": "Edited a file", "rename": "Renamed files", "file": "Filed downloads", "copy_in": "Copied files in",
         "dir_make": "Made a folder", "dir_move": "Moved or renamed a folder", "dir_delete": "Deleted a folder"}


def _said(data, ids: set, names: list, tags: list) -> None:
    """The files a History step is about, and the names and tags in it."""
    if isinstance(data, list):
        for x in data:
            _said(x, ids, names, tags)
        return
    if not isinstance(data, dict):
        return
    for k, v in data.items():
        if k in ("file_id", "copy", "id") and isinstance(v, int):
            ids.add(v)
        elif k == "ids" and isinstance(v, list):
            ids.update(i for i in v if isinstance(i, int))
        elif k == "keys" and isinstance(v, list):  # (duplicates kept: "12,15")
            ids.update(int(i) for key in v for i in str(key).split(",") if i.isdigit())
        elif k == "tag" and isinstance(v, str):
            tags.append(v)
        elif k == "name" and isinstance(v, str):
            names.append(v)
        elif k in ("named", "names") and isinstance(v, list):  # (a tag renamed; albums moved)
            (tags if k == "named" else names).extend(x for y in v for x in (y if isinstance(y, list) else [y]) if isinstance(x, str))
        if isinstance(v, (dict, list)):
            _said(v, ids, names, tags)


def _names_it(c, text: str) -> bool:
    """Is there the name of something Private in that, as a word?"""
    text = _fold(text).replace("\\", "/")
    for k, name in rules(c):
        short = os.path.basename(os.path.normpath(name)) if k == "folder" else _album(name).split(" / ")[-1] if k == "album" else name
        if short and re.search(rf"(?<!\w){re.escape(_fold(short))}(?!\w)", text):
            return True
    return False


def hides_op(c, kind: str, summary: str, data) -> str:
    """Is a History step about something Private: "name" (that folder, album or tag itself), "files" (pictures of it), or "" (no)?"""
    if kind in WHOLE:
        return ""
    ids, names, tags = set(), [], []
    if kind == "album_delete":  # (an "id" in there is an album's)
        for a in data["albums"]:
            names.append(a["name"])
            ids.update(f["file_id"] for f in a.get("files") or [])
    elif kind == "artist_delete":
        ids.update(i["file_id"] for i in data["items"])
    elif kind in ("artist", "character", "character_delete"):  # (an "id" in there is an artist's, or a character's)
        ids.update(data.get("files") or [])
        i, table = data["artist" if kind == "artist" else "character"], "artists" if kind == "artist" else "characters"
        if kind != "character_delete" and (hides(c, table, i) or not c.execute(f"SELECT 1 FROM main.{table} WHERE id=?", (i,)).fetchone()):
            return "name"  # (gone since: whether it was only in Private pictures can't be told any more)
    else:
        _said(data, ids, names, tags)
    for k, name in rules(c):
        if k == "tag" and any(_same(k, t, name) for t in tags) or k == "album" and kind.startswith("album") and any(_in(_album(x), _album(name), " / ") for x in names):
            return "name"
    if isinstance(data, dict):
        if kind in ("review", "characters") and isinstance(data.get("character"), int) \
                and not c.execute("SELECT 1 FROM main.characters WHERE id=?", (data["character"],)).fetchone():
            return "name"  # (as above: gone since)
        for key, table in (("album", "albums"), ("character", "characters")):
            if isinstance(data.get(key), int) and hides(c, table, data[key]):
                return "name"
        if kind == "album_move" and any(hides(c, "albums", x[0]) for x in data.get("names") or []):
            return "name"
        for f, r in (("folder", "rel"), ("from_folder", "from_rel"), ("to_folder", "to_rel")):
            if isinstance(data.get(f), int) and hides_dir(c, data[f], data.get(r) or ""):
                return "name"
        if kind in ("dir_make", "dir_move"):  # (a folder that has had another name since: it may be the Private one)
            f, r = ("folder", "rel") if kind == "dir_make" else ("to_folder", "to_rel")
            root = c.execute("SELECT path FROM main.folders WHERE id=?", (data.get(f),)).fetchone()
            if not root or not os.path.isdir(os.path.join(root[0], *str(data.get(r) or "").split("/"))):
                return "name"
    elif kind == "credits":
        from . import credits
        said = {credits.norm(w["artist"]) for it in data for w in (it.get("was"), it.get("to")) if w and w.get("artist")}
        if said and not said <= set(credits.name_map(c)):
            return "name"  # (an artist who's only in Private pictures, or in none any more)
    ids, n, known = sorted(ids), 0, 0
    for k in range(0, len(ids), 500):
        some = ids[k:k + 500]
        marks = ",".join("?" * len(some))
        if c.execute(f"SELECT 1 FROM temp.hidden WHERE file_id IN ({marks}) LIMIT 1", some).fetchone():
            return "files"
        n += len(some)
        known += c.execute(f"SELECT COUNT(*) FROM main.files WHERE id IN ({marks})", some).fetchone()[0]
    if n and not known:
        return "files"  # (its files are gone for good: whether they were Private can't be told any more)
    if not n and not tags and not (isinstance(data, dict) and any(k in data for k in ("album", "character", "folder", "from_folder", "to_folder"))) \
            and _names_it(c, "\n".join([summary, *names])):
        return "name"  # (nothing but its words to go by)
    return ""


def keeps(c, op) -> bool:
    """Is a History step (its row) kept out of sight? One made while what's Private was, isn't at once: you just made it, and
    its Undo has to work. Nor is one that changed a tag, an artist or an album everywhere, Private pictures among them."""
    why = hides_op(c, op["kind"], op["summary"], json.loads(op["data"]))
    if not why:
        return False
    import time
    return not (op["hidden"] and (why == "files" and op["kind"] in WIDE or time.time() - op["at"] < JUST_NOW))


def said(c, op) -> str:
    """What a step that isn't kept out of sight is called there: its summary, or without names where they may be Private ones."""
    why = hides_op(c, op["kind"], op["summary"], json.loads(op["data"]))
    if (not why or why == "files" and op["kind"] in WIDE) and not _names_it(c, op["summary"]):
        return op["summary"]
    return PLAIN.get(op["kind"], "Changed something")


def undone(db, op_id: int, result: dict) -> dict:
    """What an Undo is answered with, where what's Private is out of sight: no name of it, nor its files."""
    if db.hiding:
        with db.read() as c:
            op = c.execute("SELECT kind, summary, data FROM ops WHERE id=?", (int(op_id),)).fetchone()
            if op and "what" in result:
                result["what"] = said(c, op)
            if result.get("files"):
                result["files"] = [i for i in result["files"] if not hides_file(c, i)]
    return result


def seen(db, ids) -> int:
    """How many of these files whoever asked sees."""
    ids = {int(i) for i in ids}
    with db.as_asked():
        if not db.hiding:
            return len(ids)
        with db.read() as c:
            return len(ids - {r[0] for r in c.execute("SELECT file_id FROM temp.hidden")}) if db.hiding else len(ids)


def originals(c) -> set[str]:
    """The originals kept for undoing edits of Private pictures (their paths, as os.path.normcase has them)."""
    out = set()
    roots = {r[0]: r[1] for r in c.execute("SELECT id, path FROM main.folders")}
    for (data,) in c.execute("SELECT data FROM main.ops WHERE kind='edit' AND undone IS NULL").fetchall():
        d = json.loads(data)
        rel, i = d.get("backup_rel"), d.get("id")
        r = c.execute("SELECT folder_id FROM main.files WHERE id=?", (i,)).fetchone() if rel and isinstance(i, int) and hides_file(c, i) else None
        if r and r[0] in roots:
            out.add(os.path.normcase(os.path.join(roots[r[0]], *rel.split("/"))))
    return out


# ---------------------------------------------------------------- the list
def _known(c, kind: str, name: str) -> bool:
    if kind == "tag":
        return c.execute("SELECT 1 FROM main.tags WHERE name=? COLLATE NOCASE", (name,)).fetchone() is not None
    if kind == "album":  # (an album of files you put in it, or a name that such albums are in)
        return any(_in(_album(r[0]), _album(name), " / ") for r in c.execute("SELECT name FROM main.albums WHERE query IS NULL"))
    return bool(_folders(c, name))


def listing(lib) -> list[dict]:
    """What's Private: {kind, name, path, n, there}."""
    with lib.db.hide(False), lib.db.read() as c:
        return [{"kind": k, "name": os.path.basename(os.path.normpath(n)) or n if k == "folder" else n, "path": n if k == "folder" else None,
                 "n": count(c, k, n), "there": _known(c, k, n)} for k, n in rules(c)]


def named(c, kind, name=None, folder=None, rel=None) -> tuple[str, str]:
    """A folder ({folder: its id, rel} or {name: its path}), album or tag as the list has it. ValueError: no such thing."""
    if kind not in KINDS:
        raise ValueError("A folder, an album or a tag.")
    if kind == "folder" and folder is not None:
        root = c.execute("SELECT path FROM main.folders WHERE id=?", (int(folder),)).fetchone()
        if not root:
            raise ValueError("That folder isn't in the library.")
        rel = str(rel or "").replace("\\", "/").strip("/")
        if any(p in ("..", ".") for p in rel.split("/")):
            raise ValueError("That folder isn't in the library.")
        return kind, os.path.normpath(os.path.join(root[0], *rel.split("/"))) if rel else root[0]
    from .search import album_name
    name = album_name(name) if kind == "album" else str(name or "").strip()
    if not name:
        raise ValueError("Which one?")
    return kind, name


def change(lib, kind, on: bool, name=None, folder=None, rel=None, check: bool = False) -> dict:
    """Make it Private, or take it out again. check: only how many files that is. -> {kind, name, n}"""
    db = lib.db
    with db.hide(False):
        with db.read() as c:
            kind, name = named(c, kind, name, folder, rel)
            if on and not _known(c, kind, name):
                raise ValueError("A smart album or folder keeps no pictures of its own: make the tag, album or folder it looks for Private."
                                 if kind == "album" else f"There's no such {kind} in the library any more.")
            n = count(c, kind, name)
        if not check:
            with db.write() as c:
                if on:
                    add(c, kind, name)
                else:
                    c.executemany("DELETE FROM private WHERE kind=? AND name=?", [(k, x) for k, x in rules(c) if k == kind and _same(k, x, name)])
            refresh(db)
            db.user_change()
            lib.use.now()  # (what Model Librarian is told counts without them)
    return {"kind": kind, "name": name, "n": n}


def _same(kind: str, a: str, b: str) -> bool:
    if kind == "folder":
        return _path(a) == _path(b)
    if kind == "album":
        return _album(a) == _album(b)
    from .metadata import nocase
    return nocase(a) == nocase(b)  # (as the index has them: été and Été are two)


def among(kind: str, name: str, names) -> bool:
    """Is one of these tags or albums that Private one (or an album in it)?"""
    return any(_same(kind, n, name) if kind == "tag" else _in(_album(n), _album(name), " / ") for n in names)


def add(c, kind: str, name: str) -> bool:
    if any(k == kind and _same(k, n, name) for k, n in rules(c)):
        return False
    import time
    c.execute("INSERT INTO private (kind, name, at) VALUES (?, ?, ?)", (kind, name, time.time()))
    return True


def refresh(db) -> None:
    """Whether anything is Private: while nothing is, reading goes as it always did."""
    with db.hide(False), db.read() as c:
        db.private = c.execute("SELECT 1 FROM private LIMIT 1").fetchone() is not None


# ---------------------------------------------------------------- what's Private stays so under another name
def moved(c, src: str, dst: str) -> None:
    """A folder on disk, src, is dst now (or some folder in it is what's Private)."""
    for kind, name in rules(c):
        if kind == "folder" and _in(_path(name), _path(src), os.sep):
            new = os.path.normpath(dst + os.path.normpath(name)[len(os.path.normpath(src)):])
            c.execute("DELETE FROM private WHERE kind='folder' AND name=?", (name,))
            add(c, "folder", new)


def _renamed_to(c, old: str, new: str, seen: float) -> bool:
    """Is the folder new what the Private folder old, gone from the disk, is called now - not another one that a picture of it
    was put in? seen: when that picture was last seen in the old one. A folder that had pictures by then is another one,
    unless more of the old one's are in it than of its own."""
    others = 0
    for fid, rel in _folders(c, new):
        if not rel and c.execute("SELECT added FROM folders WHERE id=?", (fid,)).fetchone()[0] <= seen:
            return False  # (all of a library folder that was there already)
        where, args = ("AND rel>=? AND rel<?", (rel + "/", rel + "0")) if rel else ("", ())
        others += c.execute(f"SELECT COUNT(*) FROM files WHERE folder_id=? AND missing=0 AND MIN(first_seen, last_seen)<=? {where}", (fid, seen, *args)).fetchone()[0]
        # (one saved while a scan ran is "first seen" when it was made, after that scan began: the scan had it all the same)
    if not others:
        return True
    here = there = 0
    for fid, rel in _folders(c, old):
        root = os.path.normpath(c.execute("SELECT path FROM folders WHERE id=?", (fid,)).fetchone()[0])
        for (r,) in c.execute("SELECT rel FROM files WHERE folder_id=? AND missing<>2" + (" AND rel>=? AND rel<?" if rel else "") + " LIMIT 500",
                              (fid, rel + "/", rel + "0") if rel else (fid,)).fetchall():
            here += 1
            there += os.path.isfile(new + os.path.join(root, *r.split("/"))[len(old.rstrip(os.sep)):])
    return there * 2 >= here and there > others


def followed(c, src: str, dst: str, seen: float) -> None:
    """A file, src (last seen there then), was found at dst: where it's because its Private folder was renamed or moved in
    Explorer, the folder is Private under its new name too (or its pictures would come out of Private without a word)."""
    s, d = os.path.normpath(src), os.path.normpath(dst)
    for kind, name in rules(c):
        if kind != "folder":
            continue
        p = os.path.normpath(name)
        if not _in(_path(s), _path(p), os.sep) or _path(s) == _path(p):
            continue
        tail = s[len(p.rstrip(os.sep)):]
        if _in(_path(d), _path(p), os.sep):  # (only its capitals: the index goes by them)
            if not d.startswith(p):
                c.execute("DELETE FROM private WHERE kind='folder' AND name=?", (name,))
                add(c, "folder", d[:len(p)])
            continue
        if d.casefold().endswith(tail.casefold()) and not os.path.isdir(p):
            new = d[:-len(tail)]
            if new and not any(k == "folder" and _same(k, n, new) for k, n in rules(c)) and _renamed_to(c, p, new, seen):
                add(c, "folder", new)


def renamed(c, kind: str, names) -> list:
    """Albums or tags called something else now: [(before, after)] -> what to undo it with (put_back)."""
    out = []
    for before, after in names:
        mine = [n for k, n in rules(c) if k == kind and _same(k, n, before)]
        if not mine or _same(kind, before, after):
            continue
        for n in mine:
            c.execute("DELETE FROM private WHERE kind=? AND name=?", (kind, n))
        out.append([kind, mine[0], after, add(c, kind, after)])
    return out


def put_back(c, was) -> None:
    for kind, before, after, new in was or []:
        if new:
            c.executemany("DELETE FROM private WHERE kind=? AND name=?", [(k, n) for k, n in rules(c) if k == kind and _same(k, n, after)])
        add(c, kind, before)


def like(c, src: int, new: int | None) -> None:
    """A picture made here from another (an edited copy, a video's frame) is as Private as that one: in the Private albums
    and with the Private tags it has. (In its folder it is already.)"""
    if not new:
        return
    import time
    done = False
    for kind, name in rules(c):
        if kind == "tag":
            done = c.execute("INSERT OR IGNORE INTO file_tags (file_id, tag_id, source) SELECT ?, tag_id, 'user' FROM file_tags WHERE file_id=? AND removed=0"
                             " AND tag_id=(SELECT id FROM tags WHERE name=? COLLATE NOCASE)", (new, src, name)).rowcount > 0 or done
        elif kind == "album":
            for i, n in c.execute("SELECT id, name FROM albums WHERE query IS NULL").fetchall():
                if _in(_album(n), _album(name), " / "):
                    done = c.execute("INSERT OR IGNORE INTO album_files (album_id, file_id, added) SELECT album_id, ?, ? FROM album_files"
                                     " WHERE album_id=? AND file_id=? AND removed=0", (new, time.time(), i, src)).rowcount > 0 or done
    if done:
        from .metadata import refresh_search
        refresh_search(c, new)


def history(c, limit: int) -> list:
    """The last steps that aren't kept out of sight (on a connection of look())."""
    out = []
    for r in c.execute("SELECT id, at, kind, summary, undone, data, hidden FROM ops ORDER BY id DESC LIMIT ?", (LOOK,)).fetchall():
        if not keeps(c, r):
            out.append({**dict(r), "summary": said(c, r)})
            if len(out) >= limit:
                break
    return out
