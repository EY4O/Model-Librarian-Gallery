"""Finding your media: walk the folders you added, fingerprint new files, notice changes, moves and deletions.

Read-only: nothing in your folders is ever written. A rescan only stats files it already knows; a file is read
(its first and last 64 KB, and an image's header) only when it's new or changed. A file that moved or was
renamed is recognised by its fingerprint and keeps its record (so later its ratings, tags and characters).
A file that's gone is marked missing, not forgotten; a folder whose drive isn't there is marked offline and its
records are left alone.
"""
from __future__ import annotations

import filecmp
import functools
import hashlib
import os
import time

from . import pics, stacks
from .db import whole

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic", ".heif", ".tif", ".tiff", ".bmp", ".avif"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".m4v", ".avi", ".3gp", ".3g2"}
PAIRED = 3  # files.missing for the short video of a Live Photo: shown with its photo, not on its own (see pair_live)
LIVE_PHOTO = (".heic", ".heif", ".jpg", ".jpeg")  # the photo of a Live Photo, preferred in this order
LIVE_MAX = 20 * 1024 * 1024  # a Live Photo's video is a few seconds (a few MB): a bigger .MOV is a video of its own
CHUNK = 64 * 1024
BATCH = 400  # files written per transaction
REWRITE = 30  # seconds: a file back this soon under its name is the same one, saved again by a program that deletes it first
AT_ONCE = 5   # seconds: ... and this soon, another file of yours put under its name takes its place as if saved over it
PLAIN = {".bmp", ".tif", ".tiff", ".avi"}  # may be uncompressed: two scans with the same edges have the same fingerprint
APP_EXE = "Model Librarian Gallery.exe"  # a folder holding it is the Gallery itself (its own icons aren't media)


def kind_of(name: str) -> str | None:
    ext = os.path.splitext(name)[1].lower()
    return "image" if ext in IMAGE_EXTS else "video" if ext in VIDEO_EXTS else None


def mac_extra(path: str) -> bool:
    """The hidden ._name.png a Mac keeps beside name.png on a drive that isn't its own kind (most USB sticks and memory
    cards): what macOS knows about the file, not a picture. Told by how it starts, so a picture you named that way is
    still one; one that can't be read isn't known to be anything else."""
    if not os.path.basename(path).startswith("._"):
        return False
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\x00\x05\x16\x07"  # (AppleDouble)
    except OSError:
        return False


def fingerprint(path: str, size: int) -> str:
    """Size + first and last 64 KB: fast on a hard drive, and a match is the same file in practice."""
    h = hashlib.blake2b(str(size).encode(), digest_size=16)
    with open(path, "rb") as f:
        h.update(f.read(CHUNK))
        if size > 2 * CHUNK:
            f.seek(-CHUNK, os.SEEK_END)
            h.update(f.read(CHUNK))
    return h.hexdigest()


@functools.lru_cache(4096)
def _equal(a: str, b: str, *_as_they_were) -> bool:
    return filecmp.cmp(a, b, shallow=False)


def doubtful(name: str, size: int) -> bool:
    """Could another file have this one's fingerprint? One that may be uncompressed, or one of 64 to 128 KB (whose end
    isn't in it)."""
    return size > CHUNK and (size <= 2 * CHUNK or os.path.splitext(name)[1].lower() in PLAIN)


def same(a: str, b: str) -> bool:
    """Are these two files, whose fingerprints match, the same through and through? Only read whole where the fingerprint
    could be fooled (doubtful). There, one that can't be read isn't known to be the same."""
    st = []
    for p in (a, b):
        try:
            st.append(os.stat(p))
        except OSError:
            st.append(None)
    size = next((s.st_size for s in st if s), None)
    if not doubtful(a, 2 * CHUNK + 1 if size is None else size):
        return True
    if None in st or st[0].st_size != st[1].st_size:
        return False
    try:
        return _equal(a, b, st[0].st_mtime_ns, st[1].st_mtime_ns, size)
    except OSError:
        return False


def image_size(path: str) -> tuple[int | None, int | None]:
    """Width and height from the header (the pixels aren't decoded)."""
    try:
        with pics.open(path) as im:
            w, h = im.size
            if im.format == "PNG" and "exif" not in im.info:
                return w, h  # (asked for, Pillow would look for it after the picture: the whole of it decoded)
            orientation = (im.getexif() or {}).get(0x0112, 1)
            return (h, w) if orientation in (5, 6, 7, 8) else (w, h)  # shown turned by its EXIF orientation
    except Exception:
        return None, None


def skip_dir(name: str, skip_eagle: bool) -> bool:
    """Hidden and system folders, thumbnail caches, and (by default) Eagle libraries, which Eagle manages."""
    low = name.lower()
    return (name.startswith((".", "$")) or low in ("__pycache__", "system volume information", "@eadir")
            or (skip_eagle and low.endswith(".library")))


def is_empty_dir(path: str) -> bool:
    try:
        with os.scandir(path) as it:
            return next(it, None) is None
    except OSError:
        return False


def is_link(path: str) -> bool:
    """Is this folder a link to another one (a junction, a symbolic link)? What's in it is somewhere else, under its own
    name: followed, a file would be listed twice. A drive mounted in a folder isn't one."""
    if os.path.islink(path):
        return True
    if not os.path.isjunction(path):
        return False
    try:
        return "\\Volume{" not in os.readlink(path)
    except OSError:
        return True


def storable(name: str) -> bool:
    """Can the index keep this name? Windows allows half an emoji in one (a long title cut in the middle of it by a
    downloader, say), and Linux bytes that aren't text: those can't be written as text at all."""
    try:
        name.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def walk(root: str, skip_eagle: bool = True, empty: set | None = None, unnamed: list | None = None):
    """(full path, relative path with /, DirEntry) for every media file under root, without following links.
    empty: a set given here gets the folders inside root that have nothing in them at all; unnamed: a list, the files and
    folders left out because of a character in their name (storable)."""
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        try:
            with os.scandir(os.path.join(root, rel_dir) if rel_dir else root) as it:
                entries = list(it)
        except OSError:
            continue  # a folder we may not read: skipped, not fatal
        if empty is not None and rel_dir and not entries:
            empty.add(rel_dir)
        for e in entries:
            rel = f"{rel_dir}/{e.name}" if rel_dir else e.name
            if not storable(e.name):
                if unnamed is not None and (kind_of(e.name) or e.is_dir()) and not skip_dir(e.name, skip_eagle):
                    unnamed.append(rel)
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if e.is_junction() and is_link(e.path):  # (Windows calls a linked folder a folder)
                        continue
                    if not skip_dir(e.name, skip_eagle) and not os.path.isfile(os.path.join(e.path, APP_EXE)):  # the portable Gallery kept in a library
                        stack.append(rel)
                elif e.is_file(follow_symlinks=False) and kind_of(e.name) and not mac_extra(e.path):
                    yield e.path, rel, e
            except OSError:
                continue


def overlapping(existing: list[str], path: str) -> str | None:
    """The folder already added that this one is inside, or that's inside it (it would be indexed twice)."""
    def ways(p: str) -> set[str]:  # (as it's written, and where that really is: a link, a mapped drive)
        return {os.path.normcase(f(p)).rstrip("\\/") + os.sep for f in (os.path.abspath, os.path.realpath)}
    mine = ways(path)
    for other in existing:
        if any(p.startswith(o) or o.startswith(p) for o in ways(other) for p in mine):
            return other
    return None


def exists_exact(root: str, rel: str, cache: dict | None = None) -> bool:
    """Is this file there under this very name, capitals and all? Windows finds `photo.png` when it's `Photo.png` now
    (renamed in Explorer): that's the old name gone, not still there. `cache` (folder -> names) saves listing a big
    folder again for every file in it."""
    full = os.path.join(root, *rel.split("/"))
    if not os.path.isfile(full):
        return False
    d = root
    for part in rel.split("/"):
        names = cache.get(d) if cache is not None else None
        if names is None:
            try:
                names = set(os.listdir(d))
            except OSError:
                return False
            if cache is not None:
                cache[d] = names
        if part not in names:
            return False
        d = os.path.join(d, part)
    return True


def _there(root: str, rel: str, skip_eagle: bool, cache: dict | None = None) -> bool:
    """Is this file there now, where a walk would find it? (One the walk missed because it came back while the walk went
    on, from the Trash say, is; one in a folder the walk leaves out, an Eagle library, a link or the portable Gallery,
    isn't; nor is one whose name now has other capitals, or a Mac's own ._ file.)"""
    parts = rel.split("/")
    for k in range(1, len(parts)):
        d = os.path.join(root, *parts[:k])
        if skip_dir(parts[k - 1], skip_eagle) or os.path.isfile(os.path.join(d, APP_EXE)) or is_link(d):
            return False
    return exists_exact(root, rel, cache) and not mac_extra(os.path.join(root, *parts))


def _recased(root: str, rel: str, candidates: list | None, cache: dict) -> dict | None:
    """The record of a file renamed only in its capitals (photo.png -> Photo.png, or a folder sub -> Sub), found at
    `rel` now: one with the same name but for case that isn't there under its own any more. (Not one in the Trash.)"""
    for r in candidates or ():
        if r["rel"] != rel and r["missing"] != 2 and not exists_exact(root, r["rel"], cache):
            return r
    return None


@whole
def scan_folder(db, folder: dict, *, skip_eagle: bool = True, progress=None, stop=None, settle: bool = True) -> dict:
    """Bring the index up to date with one folder. -> counts. `progress(dict)` is called now and then;
    `stop()` returning True ends the walk early (then nothing is marked missing).
    A file whose name now holds another picture is decided last: if the old picture turns up elsewhere, it was moved and
    this one is new (or another known one: pictures renumbered, two names swapped), else it was edited. settle=False leaves those (counts["later"]) for index_files, once the other
    folders have been looked through too."""
    root, fid = folder["path"], folder["id"]
    now = time.time()
    counts = {"seen": 0, "added": 0, "changed": 0, "moved": 0, "missing": 0, "unchanged": 0, "errors": 0, "offline": False}


    def offline() -> dict:
        with db.write() as c:
            c.execute("UPDATE folders SET online=0 WHERE id=?", (fid,))
        counts["offline"] = True
        return counts
    if not os.path.isdir(root):
        return offline()

    with db.read() as c:
        known = {r["rel"]: r for r in c.execute(f"SELECT {_known()} FROM files WHERE folder_id=?", (fid,))}
    folded: dict[str, list] = {}  # (for a file renamed only in its capitals)
    for r in known.values():
        folded.setdefault(r["rel"].casefold(), []).append(r)
    names: dict = {}  # folder -> the names in it, as listed once
    seen: set[str] = set()
    empty: set[str] = set()
    unnamed: list[str] = []
    touched: list[int] = []
    pending: list[tuple] = []  # (op, args)
    took: set[int] = set()  # the records found elsewhere, moved, on the way
    later: list[tuple] = []  # (rel, its record if there's one, fingerprint): decided last, see _settle

    for full, rel, entry in walk(root, skip_eagle, empty, unnamed):
        if stop and stop():
            break
        seen.add(rel)
        counts["seen"] += 1
        try:
            st = entry.stat()
            old = known.get(rel)
            if old is None and (old := _recased(root, rel, folded.get(rel.casefold()), names)) and old["id"] not in took:
                pending.append(("recase", (fid, rel, old["id"])))
            _visit(db, fid, full, rel, st, old, now, touched, pending, counts, names, took, later)
        except OSError:
            counts["errors"] += 1
        if len(touched) + len(pending) >= BATCH:
            _flush(db, now, touched, pending)
            if progress:
                progress(dict(counts))
    _flush(db, now, touched, pending)
    if unnamed:
        counts["unnamed"] = len(unnamed)

    stopped = bool(stop and stop())
    if not os.path.isdir(root):  # (its drive was pulled out meanwhile: what the walk didn't find isn't gone, only away)
        return offline()
    if later and settle and not stopped:
        _settle(db, fid, root, later, now, counts, names, took)
    elif later:
        counts["later"] = [(x[0], x[2]) for x in later]
    if not stopped:
        _out_of_links(db, fid, root, known, now)
    # (the files it didn't find, looked for on the disk once more first, outside the write lock: a folder of thousands deleted takes a while)
    back = set() if stopped else {r["id"] for rel, r in known.items() if rel not in seen and r["missing"] in (0, PAIRED) and _there(root, rel, skip_eagle, names)}
    trashed = [] if stopped else _lost_trash(db, fid, root)
    if not os.path.isdir(root):
        return offline()
    with db.write() as c:
        if not stopped:  # only a full walk can say a file is gone
            gone = [(r["id"], rel) for rel, r in known.items() if rel not in seen and r["missing"] in (0, PAIRED) and r["id"] not in back]
            left = []
            for i, rel in gone:
                # a file moved or renamed since the walk began (found elsewhere by it, or by you in the Gallery) has another
                # folder or name by now: not gone. (Nor is one put in the Trash meanwhile, or put back.)
                cur = c.execute("SELECT folder_id, rel, missing FROM files WHERE id=?", (i,)).fetchone()
                if cur and cur["folder_id"] == fid and cur["rel"] == rel and cur["missing"] in (0, PAIRED):
                    c.execute("UPDATE files SET missing=1, gone=? WHERE id=?", (time.time(), i))
                    left.append(i)
            stacks.leave(c, left)
            counts["missing"] += len(left)
            _found_in_trash(c, fid, root, trashed)
            # the empty folders, as the disk has them now (and one made in the sidebar while the walk went on)
            had = {r[0] for r in c.execute("SELECT rel FROM dirs WHERE folder_id=?", (fid,))}
            empty |= {r for r in had - empty if is_empty_dir(os.path.join(root, *r.split("/")))}
            if had != empty:
                c.execute("DELETE FROM dirs WHERE folder_id=?", (fid,))
                c.executemany("INSERT INTO dirs (folder_id, rel) VALUES (?, ?)", [(fid, r) for r in sorted(empty)])
        pair_live(c, fid)
        n = c.execute("SELECT COUNT(*) FROM files WHERE folder_id=? AND missing=0", (fid,)).fetchone()[0]
        c.execute("UPDATE folders SET online=1, last_scan=?, file_count=? WHERE id=?", (now, n, fid))
    if progress:
        progress(dict(counts))
    return counts


def _in_trash(root: str):
    """The files in this folder's Trash, as files.trash_rel has them (not the originals kept for undoing edits)."""
    top = os.path.join(root, ".mlg-trash")
    for d, dirs, names in os.walk(top):
        if d == top:
            dirs[:] = [x for x in dirs if x != "edits"]
            continue
        for n in names:
            if kind_of(n) and storable(os.path.relpath(d, root) + n) and not mac_extra(os.path.join(d, n)):
                yield os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/")


def _lost_trash(db, fid: int, root: str) -> list[tuple]:
    """The files in this folder's Trash that the index doesn't have there: (where, its row's values, or None for one that
    can't be read). (Read before the write lock is taken: it's seldom any.)"""
    there = [t for t in _in_trash(root) if t.count("/") >= 2]
    if not there:
        return []
    with db.read() as c:
        have = {r[0] for r in c.execute("SELECT trash_rel FROM files WHERE folder_id=? AND missing=2", (fid,))}
    out = []
    for t in there:
        if t in have:
            continue
        full, name = os.path.join(root, *t.split("/")), t.rsplit("/", 1)[-1]
        try:
            st = os.stat(full)
            kind = kind_of(name)
            row = (name, os.path.splitext(name)[1].lower(), kind, st.st_size, st.st_mtime, fingerprint(full, st.st_size),
                   *(image_size(full) if kind == "image" else (None, None)))
        except OSError:
            row = None
        out.append((t, row))
    return out


def _found_in_trash(c, fid: int, root: str, trashed: list[tuple]) -> None:
    """A file in the Trash folder that the index has as gone (the Gallery was ended while it was being put there), or
    doesn't have at all (its folder was taken out of the library and added again): in the Trash after all, so it can be
    put back, or emptied."""
    from .dates import from_name
    from .metadata import search_name
    for t, row in trashed:
        if c.execute("SELECT 1 FROM files WHERE folder_id=? AND missing=2 AND trash_rel=?", (fid, t)).fetchone():
            continue
        rel = t.split("/", 2)[2]
        if c.execute("UPDATE files SET missing=2, trashed=?, trash_rel=? WHERE folder_id=? AND rel=? AND missing=1", (time.time(), t, fid, rel)).rowcount or not row:
            continue
        # (its own record, taken for still there by a scan that saw it just before it went: no second one)
        if not os.path.isfile(os.path.join(root, *rel.split("/"))) and c.execute(
                f"UPDATE files SET missing=2, trashed=?, trash_rel=? WHERE folder_id=? AND rel=? AND missing IN (0, {PAIRED}) AND fp=?",
                (time.time(), t, fid, rel, row[5])).rowcount:
            continue
        if c.execute("SELECT 1 FROM files WHERE folder_id=? AND rel=? COLLATE NOCASE", (fid, rel)).fetchone():
            rel = _free_rel(c, fid, rel)
        name, ext, kind, size, mtime, fp, w, h = row
        name, taken = rel.rsplit("/", 1)[-1], from_name(name, mtime)
        now = time.time()
        i = c.execute("INSERT INTO files (id, folder_id, rel, name, ext, kind, size, mtime, fp, width, height, first_seen, last_seen, taken, shot, missing, trashed, trash_rel)"
                      f" VALUES ({NEXT_ID},?,?,?,?,?,?,?,?,?,?,?,?,?,?,2,?,?)",
                      (fid, rel, name, ext, kind, size, mtime, fp, w, h, now, now, taken, taken or mtime, now, t)).lastrowid
        c.execute("INSERT INTO search (rowid, name, prompt, negative, models, tags) VALUES (?,?,'','','','')", (i, search_name(name)))


# a file's number is never given out again (History, and what's undone from it, goes by the number): one more than any so far
NEXT_ID = "(SELECT 1 + MAX(COALESCE((SELECT MAX(id) FROM files), 0), COALESCE((SELECT CAST(value AS INTEGER) FROM library_meta WHERE key='last_file'), 0)))"


def keep_last_id(c) -> None:
    """Called before files are forgotten: the highest number given out so far."""
    c.execute(f"INSERT OR REPLACE INTO library_meta (key, value) SELECT 'last_file', CAST({NEXT_ID} - 1 AS TEXT)")


def _free_rel(c, fid: int, rel: str) -> str:
    """rel with a name no record of the folder has: "name (2).png"..."""
    parent, name = rel.rsplit("/", 1) if "/" in rel else ("", rel)
    stem, ext = os.path.splitext(name)
    n = 2
    while True:
        free = f"{parent}/{stem} ({n}){ext}" if parent else f"{stem} ({n}){ext}"
        if not c.execute("SELECT 1 FROM files WHERE folder_id=? AND rel=? COLLATE NOCASE", (fid, free)).fetchone():
            return free
        n += 1


# How a picture that moved away is told from a copy of it, when its name holds another picture by now. Windows: by the date
# the file was made (_born). A Mac has that date too, but a copy made in Finder is given the original's, and setting an older
# date modified takes it back; Linux doesn't say. There: by the disk's own number for the file, which stays with it as it's
# renamed or moved on its disk, and which a copy never has.
NUMBERS = os.name != "nt"


def _known() -> str:
    """The columns _visit wants."""
    return f"id, rel, size, mtime, missing, fp, gone, trash_rel, first_seen, {_number_of('files.id')} AS number"


def _number_of(col: str) -> str:
    return f"(SELECT number FROM disk_numbers WHERE file_id={col})" if NUMBERS else "NULL"


def _number(st, full: str) -> int | None:
    if not NUMBERS:
        return None
    n = st.st_ino or os.stat(full).st_ino
    return n & 0x7FFFFFFFFFFFFFFF or None  # (SQLite's whole numbers are signed)


def _born(st) -> float:
    """When this very file was made (Windows): kept when it's renamed or moved on its drive; a copy, or one saved anew, has its
    own. Except that Windows gives a file made within 15 seconds of another leaving that name the other one's date, on
    drives that keep short names (C:, as a rule): see _replaced."""
    return getattr(st, "st_birthtime", st.st_ctime)


def _settle(db, fid, root, later, now, counts, names, took, here=(), displaced: set | None = None) -> None:
    """The files under a known name that hold another picture now, and the new ones holding a picture whose own name holds
    another, once the rest has been looked at (see scan_folder). Marks go with the picture: a few renumbered, or two
    swapped, each keep their own. here: the pictures put off in the other folders; displaced: the records that lost their
    name to another picture on the way, there too."""
    touched, pending = [], []
    fps, known = sorted({x[2] for x in later}), set()
    with db.read() as c:
        for k in range(0, len(fps), 500):
            known |= {r[0] for r in c.execute(f"SELECT DISTINCT fp FROM files WHERE fp IN ({','.join('?' * len(fps[k:k + 500]))})", fps[k:k + 500])}
    here = {x[2] for x in later} | set(here)
    shifted: set[int] = set()  # the records given another name on the way
    displaced = set() if displaced is None else displaced
    for rel, old, fp in later:
        full = os.path.join(root, *rel.split("/"))
        if old is None or old["id"] in shifted:  # (whichever has that name by now)
            with db.read() as c:
                old = c.execute(f"SELECT {_known()} FROM files WHERE folder_id=? AND rel=?", (fid, rel)).fetchone()
        try:
            got = _visit(db, fid, full, rel, os.stat(full), old, now, touched, pending, counts, names, took,
                         chain=(fp in known, here, displaced))
        except OSError:
            counts["errors"] += 1
            continue
        if got:
            shifted |= {got, old["id"]} if old else {got}
        if got or len(touched) + len(pending) >= BATCH:
            _flush(db, now, touched, pending)
    _flush(db, now, touched, pending)


def _visit(db, fid, full, rel, st, old, now, touched, pending, counts, names, took: set, later: list | None = None,
           chain: tuple[bool, set, set] | None = None) -> int | None:
    """One file found on disk: unchanged, changed, moved here from elsewhere, or new (or put off: later).
    chain (from _settle): whether the index knows this picture at all, the pictures of all those put off, and the records
    that lost their name on the way.
    -> the record moved here, if one was"""
    size, mtime, number = st.st_size, st.st_mtime, _number(st, full)
    if old and old["id"] in took:  # (that one was found elsewhere: moved there, and this is another under its old name)
        old = None
    # (a file under the name of one that's still in the Trash: another one, however alike)
    trashed = bool(old and old["missing"] == 2 and old["trash_rel"] and os.path.isfile(os.path.join(full[:-len(rel)], *old["trash_rel"].split("/"))))
    if old and not trashed and old["size"] == size and abs(old["mtime"] - mtime) < 1e-6:
        counts["unchanged"] += 1
        if old["missing"] and old["missing"] != PAIRED:  # it's back (a drive plugged in again): no longer missing
            touched.append(old["id"])
        if number and old["number"] != number:
            pending.append(("number", (number, fid, rel)))
        return
    fp = fingerprint(full, size)
    another = bool(old and not old["missing"] and old["fp"] and old["fp"] != fp)
    if later is not None and (another or old and old["missing"] == 1 and old["fp"] and old["fp"] != fp):  # (gone: its own picture may turn up yet)
        later.append((rel, old, fp))  # (another picture: saved over, or the old one was moved away)
        return
    name = os.path.basename(rel)
    ext = os.path.splitext(name)[1].lower()
    kind = kind_of(name)
    w, h = image_size(full) if kind == "image" else (None, None)
    if old and (old["missing"] == 2 or old["missing"] == 1 and old["fp"] != fp
                and (now - (old["gone"] or 0) > REWRITE or _another_known(db, fp, size, pending, names, _born(st), number, old, now, chain[2] if chain else frozenset()))):
        # a new file where one in the Trash was, or one that's gone: that one keeps its ratings and tags under a free name, this one is new
        pending.append(("evict", (fid, old["id"], rel)))
        old = None
    if another and chain and chain[0]:
        r = _shifted_from(db, fp, size, pending, names, _born(st), number, old)
        if r and not _saved_over(db, old, r, names, chain[1], chain[2]):  # (another picture of yours is here: the one that was is gone, unless it turns up)
            chain[2].add(old["id"])
            pending.append(("displace", (fid, old["id"], rel, now)))
            pending.append(("move", (fid, rel, name, ext, size, mtime, now, r["id"])))
            if number:
                pending.append(("number", (number, fid, rel)))
            counts["moved"] += 1
            return r["id"]
    if old:
        pending.append(("change", (size, mtime, fp, w, h, now, old["id"])))
        if number:
            pending.append(("number", (number, fid, rel)))
        counts["changed"] += 1
        return
    moved = _moved_from(db, fp, size, pending, names, _born(st), number)
    if not moved and later is not None and _displaced(db, fp, size):
        later.append((rel, None, fp))  # (its own name holds another picture: renumbered, or a copy of one edited since)
        return
    if not moved and chain and chain[0]:
        r = _shifted_from(db, fp, size, pending, names, _born(st), number, None)
        moved = r and r["id"]
    if moved:
        took.add(moved)
        pending.append(("move", (fid, rel, name, ext, size, mtime, now, moved)))
        counts["moved"] += 1
    else:
        from .dates import from_name
        taken = from_name(name, mtime)
        first = max(now, _born(st)) if _born(st) < now + 86400 else now  # (one made while this ran: known since it was made, not before; see _moved_from)
        pending.append(("insert", (fid, rel, name, ext, kind, size, mtime, fp, w, h, first, now, taken, taken or mtime)))
        counts["added"] += 1
    if number:
        pending.append(("number", (number, fid, rel)))
    return moved


# when a file was last known to be where its record says (f: it; d: its folder)
SEEN = "MIN(MAX(f.last_seen, COALESCE(d.last_scan, 0)), CASE WHEN f.missing=1 THEN COALESCE(f.gone, 9e9) ELSE 9e9 END)"


def _private_folder(c, i: int, fid: int, rel: str) -> None:
    """A file found under another name: if that's its Private folder renamed in Explorer, the folder stays Private."""
    from . import private
    was = c.execute(f"SELECT d.path, f.rel, {SEEN} FROM files f JOIN folders d ON d.id=f.folder_id WHERE f.id=?", (i,)).fetchone()
    now = c.execute("SELECT path FROM folders WHERE id=?", (fid,)).fetchone()
    if was and now:
        private.followed(c, os.path.join(was[0], *was[1].split("/")), os.path.join(now[0], *rel.split("/")), was[2])


def _private_copy(c, i: int) -> None:
    """A file that's new here: where it's one of a Private library folder that isn't there any more (renamed in Explorer and
    added anew, say), this one is Private too."""
    from . import private
    new = c.execute("SELECT f.fp, f.size, f.rel, f.folder_id, d.path FROM files f JOIN folders d ON d.id=f.folder_id WHERE f.id=?", (i,)).fetchone()
    for r in c.execute(f"SELECT d.path, f.rel, {SEEN} FROM files f JOIN folders d ON d.id=f.folder_id WHERE f.fp=? AND f.size=? AND f.folder_id<>? AND f.missing<>2 LIMIT 20",
                       (new["fp"], new["size"], new["folder_id"])).fetchall() if new and new["fp"] else ():
        if not os.path.isdir(r[0]):
            private.followed(c, os.path.join(r[0], *r[1].split("/")), os.path.join(new["path"], *new["rel"].split("/")), r[2])


def _flush(db, now, touched: list, pending: list) -> None:
    if not touched and not pending:
        return
    from .metadata import refresh_search, search_name
    fresh = set()  # the names another picture had until now
    with db.write() as c:
        if touched:
            # back where it was: no longer missing (a file in the Trash brought back by hand leaves the Trash too)
            c.executemany("UPDATE files SET last_seen=?, missing=0, trashed=NULL, trash_rel=NULL WHERE id=?", [(now, i) for i in touched])
        for op, args in pending:
            if op == "evict":
                fid, oid, rel = args
                free = _free_rel(c, fid, rel)
                c.execute("UPDATE files SET rel=?, name=? WHERE id=?", (free, free.rsplit("/", 1)[-1], oid))
                refresh_search(c, oid)
                fresh.add((fid, rel))
            elif op == "displace":  # another known picture has its name now, and its own is nowhere: gone, its marks kept
                fid, oid, rel, at = args
                free = _free_rel(c, fid, rel)
                c.execute("UPDATE files SET rel=?, name=?, missing=1, gone=? WHERE id=?", (free, free.rsplit("/", 1)[-1], at, oid))
                stacks.leave(c, [oid])
                refresh_search(c, oid)
            elif op == "insert":
                # (the folder watcher and an import or a rescan may both find a new file at once: whichever comes second leaves it be)
                cur = c.execute("INSERT INTO files (id, folder_id, rel, name, ext, kind, size, mtime, fp, width, height, first_seen, last_seen, taken, shot)"
                                f" VALUES ({NEXT_ID},?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT (folder_id, rel) DO NOTHING", args)
                if cur.rowcount:  # findable by its name at once; reading its metadata fills in the rest
                    c.execute("INSERT INTO search (rowid, name, prompt, negative, models, tags) VALUES (?,?,'','','','')", (cur.lastrowid, search_name(args[2])))
                    if (args[0], args[1]) in fresh:  # (the sidecar there says what the other one was: looked at by the writer, xmp.py)
                        c.execute("INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT ? WHERE EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars')", (cur.lastrowid,))
                    if db.private:
                        _private_copy(c, cur.lastrowid)
            elif op == "recase":  # the same file, its name (or a folder's) now with other capitals
                fid, rel, oid = args
                if c.execute("SELECT 1 FROM files WHERE folder_id=? AND rel=? AND id<>?", (fid, rel, oid)).fetchone():
                    continue
                if db.private:
                    _private_folder(c, oid, fid, rel)
                c.execute("UPDATE files SET rel=?, name=? WHERE id=?", (rel, rel.rsplit("/", 1)[-1], oid))
                refresh_search(c, oid)
            elif op == "change":
                c.execute("UPDATE files SET size=?, mtime=?, fp=?, width=?, height=?, last_seen=?, missing=0, thumb=0, meta=0, phash=NULL, look=NULL, colors=0,"
                          " dated=0, credited=0, trashed=NULL, trash_rel=NULL WHERE id=? AND missing<>2", args)  # (put in the Trash since it was seen: it stays there)
                c.execute("DELETE FROM colors WHERE file_id=?", (args[-1],))  # another picture now: its colours are worked out again
            elif op == "move":
                if c.execute("SELECT 1 FROM files WHERE folder_id=? AND rel=? AND id<>?", (args[0], args[1], args[-1])).fetchone():
                    continue  # indexed there meanwhile (by the folder watcher): that record stands
                if db.private:
                    _private_folder(c, args[-1], args[0], args[1])
                c.execute("UPDATE files SET folder_id=?, rel=?, name=?, ext=?, size=?, mtime=?, last_seen=?, missing=0, meta=0, dated=0, credited=0 WHERE id=?", args)
                refresh_search(c, args[-1])
            elif op == "number":  # (whichever record has that name by now)
                c.execute("INSERT OR REPLACE INTO disk_numbers (number, file_id) SELECT ?, id FROM files WHERE folder_id=? AND rel=?", args)
    touched.clear()
    pending.clear()


@whole
def index_files(db, folder: dict, rels: list[str], *, skip_eagle: bool = True, settle: bool = True, here=(), displaced: set | None = None) -> dict:
    """Bring just these files (paths inside the folder, with /) up to date: what the folder watcher does
    when something changes, instead of walking the whole folder. A path that's gone is marked missing. settle: see scan_folder;
    here: the pictures put off with these, in every folder (their fingerprints); displaced: one set for all those calls."""
    root, fid = folder["path"], folder["id"]
    now = time.time()
    counts = {"seen": 0, "added": 0, "changed": 0, "moved": 0, "missing": 0, "unchanged": 0, "errors": 0, "offline": False}
    rels = [r for r in dict.fromkeys(rels) if kind_of(r) and storable(r) and not any(skip_dir(p, skip_eagle) for p in r.split("/")[:-1])]
    app_dirs: dict[str, bool] = {}

    def in_app(rel: str) -> bool:  # inside the portable Gallery kept in a library (its own icons, an update being unpacked), or a link
        parts = rel.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            d = "/".join(parts[:i])
            if d not in app_dirs:
                at = os.path.join(root, *parts[:i])
                app_dirs[d] = os.path.isfile(os.path.join(at, APP_EXE)) or is_link(at)
            if app_dirs[d]:
                return True
        return False
    rels = [r for r in rels if not in_app(r)]
    if not rels:
        return counts
    touched: list[int] = []
    pending: list[tuple] = []
    took: set[int] = set()
    later: list[tuple] = []
    for i in range(0, len(rels), 500):
        part = rels[i:i + 500]
        with db.read() as c:
            rows = c.execute(f"SELECT {_known()} FROM files WHERE folder_id=? AND rel COLLATE NOCASE IN ({','.join('?' * len(part))})",
                             (fid, *part)).fetchall()
        known = {r["rel"]: r for r in rows}
        folded: dict[str, list] = {}
        for r in rows:
            folded.setdefault(r["rel"].casefold(), []).append(r)
        names: dict = {}
        gone = []
        for rel in part:
            full = os.path.join(root, *rel.split("/"))
            try:
                st = os.stat(full)
                if not exists_exact(root, rel, names) or mac_extra(full):  # (there only with other capitals: this name is gone)
                    raise FileNotFoundError(full)
            except OSError:
                if rel in known and known[rel]["missing"] in (0, PAIRED):
                    gone.append((known[rel]["id"], rel))
                continue
            counts["seen"] += 1
            try:
                old = known.get(rel)
                if old is None and (old := _recased(root, rel, folded.get(rel.casefold()), names)) and old["id"] not in took:
                    pending.append(("recase", (fid, rel, old["id"])))
                _visit(db, fid, full, rel, st, old, now, touched, pending, counts, names, took, later)
            except OSError:
                counts["errors"] += 1
        _flush(db, now, touched, pending)
        if gone and os.path.isdir(root):  # (its whole folder not there: a drive pulled out, seen to by the next scan)
            with db.write() as c:  # still gone, and not put in the Trash meanwhile (its move is what we saw)
                for g, rel in gone:
                    if not exists_exact(root, rel) or mac_extra(os.path.join(root, *rel.split("/"))):  # (and still at that name: not one just given other capitals)
                        n = c.execute(f"UPDATE files SET missing=1, gone=? WHERE id=? AND rel=? AND missing IN (0, {PAIRED})", (time.time(), g, rel)).rowcount
                        if n:
                            stacks.leave(c, [g])
                        counts["missing"] += n
    if later and settle:
        _settle(db, fid, root, later, now, counts, {}, took, here, displaced)
    elif later:
        counts["later"] = [(x[0], x[2]) for x in later]
    with db.write() as c:
        pair_live(c, fid)
        n = c.execute("SELECT COUNT(*) FROM files WHERE folder_id=? AND missing=0", (fid,)).fetchone()[0]
        c.execute("UPDATE folders SET file_count=? WHERE id=?", (n, fid))
    return counts


def _like(db, fp: str, size: int) -> list:
    """The records with this fingerprint, and where they'd be."""
    with db.read() as c:
        return c.execute("SELECT f.id, f.rel, f.missing, f.size, f.mtime, f.fp, f.first_seen, d.path, d.online,"
                         f" {_number_of('f.id')} AS number FROM files f JOIN folders d ON d.id=f.folder_id WHERE f.fp=? AND f.size=?",
                         (fp, size)).fetchall()


def _now_there(r) -> tuple[str, int] | None:
    """Another picture under this record's name by now: its fingerprint and size. (None: its own, or nothing)"""
    full = os.path.join(r["path"], *r["rel"].split("/"))
    try:
        st = os.stat(full)
        if r["missing"] or st.st_size == r["size"] and abs(st.st_mtime - r["mtime"]) < 1e-6:
            return None
        fp = fingerprint(full, st.st_size)
        return (fp, st.st_size) if fp != r["fp"] else None
    except OSError:
        return None


def _displaced(db, fp: str, size: int) -> bool:
    return any(_now_there(r) for r in _like(db, fp, size))


def _shifted_from(db, fp: str, size: int, pending: list, names: dict, born: float, number: int | None, old) -> dict | None:
    """The record whose picture is now here, under another one's name (old) or a new one: one that's gone from its own
    place, or whose place holds, in its turn, a known picture that isn't in its own (renumbered: each took the next one's
    name). Not one that was only copied here: that copy was made since, or its number is another."""
    but = old["id"] if old else None
    rows = _like(db, fp, size)
    i = _moved_from(db, fp, size, pending, names, born, number, but)
    if i:
        return next((r for r in rows if r["id"] == i), None)
    claimed = {args[-1] for op, args in pending if op in ("move", "change")}
    for r in rows:
        if r["id"] == but or r["id"] in claimed or r["missing"] or not r["online"]:
            continue
        # (Windows gives a file the date of the one that had its name seconds before: that one's counts too)
        if number != r["number"] if NUMBERS else born > max(r["first_seen"], old["first_seen"] if old else 0):
            continue
        there = _now_there(r)
        if there and any(x["id"] != r["id"] and (x["missing"] == 1 or x["online"] and not x["missing"]
                         and (_now_there(x) or os.path.isdir(x["path"]) and not exists_exact(x["path"], x["rel"], names)))
                         for x in _like(db, *there)):
            return r
    return None


def _another_known(db, fp: str, size: int, pending: list, names: dict, born: float, number: int | None, old, now: float, displaced: set = frozenset()) -> bool:
    """A file under the name of one that went a moment ago (old): is it another picture you know, that left its own place for
    this one (one deleted, and the next given its number), not the old one saved anew?"""
    r = _shifted_from(db, fp, size, pending, names, born, number, old)
    return bool(r) and not (now - (old["gone"] or 0) <= AT_ONCE and _saved_over(db, old, r, names, displaced=displaced))


def _saved_over(db, old, r, names: dict, here: set = frozenset(), displaced: set = frozenset()) -> bool:
    """Was the picture here replaced by a file saved beside it a moment before, as many programs save, or by a better
    version put in its place? Then it's still the one you marked. Only where the other has nothing of yours and is gone from
    its own place, and the picture that was here isn't under another name now (here: the pictures that changed names with it).
    Not one that only lost its place to the next in a row given new numbers (displaced): it's a neighbour, moved up by one."""
    if old["fp"] in here or r["id"] in displaced or not r["missing"] and exists_exact(r["path"], r["rel"], names):
        return False
    from . import yours
    with db.read() as c:
        got = yours.of(c, [old["id"], r["id"]])
    return old["id"] in got and r["id"] not in got


def _out_of_links(db, fid: int, root: str, known: dict, now: float) -> None:
    """A picture that was in the library twice, once through a link to its folder (they were gone through until 1.35.7):
    what you said of the one behind the link goes to the real one, if that has nothing of yours."""
    links: dict[str, bool] = {}

    def through(rel: str) -> bool:
        parts = rel.split("/")[:-1]
        for k in range(1, len(parts) + 1):
            d = "/".join(parts[:k])
            if d not in links:
                links[d] = is_link(os.path.join(root, *parts[:k]))
            if links[d]:
                return True
        return False
    mine = [(r["id"], os.path.realpath(os.path.join(root, *rel.split("/")))) for rel, r in known.items() if r["missing"] in (0, 1) and through(rel)]
    if not mine:
        return
    from . import yours
    from .metadata import refresh_search
    with db.write() as c:
        folders = [(r["id"], os.path.realpath(r["path"])) for r in c.execute("SELECT id, path FROM folders")]
        had = yours.of(c, [i for i, _ in mine])
        for i, real in mine:
            if i not in had or not os.path.isfile(real):
                continue
            for other, at in folders:
                if not os.path.normcase(real).startswith(os.path.normcase(at).rstrip("\\/") + os.sep):
                    continue
                rel = os.path.relpath(real, at).replace(os.sep, "/")
                r = c.execute("SELECT f.id FROM files f JOIN files m ON m.id=? WHERE f.folder_id=? AND f.rel=? AND f.missing=0 AND f.id<>m.id AND f.fp=m.fp",
                              (i, other, rel)).fetchone()
                if r and not yours.of(c, [r[0]]):  # (the two change places: the real one's record goes, as a link's does)
                    was = c.execute("SELECT folder_id, rel, name FROM files WHERE id=?", (i,)).fetchone()
                    c.execute("UPDATE files SET rel=? WHERE id=?", (f"{rel}\n", r[0]))
                    c.execute("UPDATE files SET folder_id=?, rel=?, name=?, missing=0, gone=NULL WHERE id=?", (other, rel, rel.rsplit("/", 1)[-1], i))
                    c.execute("UPDATE files SET folder_id=?, rel=?, name=?, missing=1, gone=? WHERE id=?", (was["folder_id"], was["rel"], was["name"], now, r[0]))
                    stacks.leave(c, [r[0]])
                    refresh_search(c, i)
                    refresh_search(c, r[0])
                break


def _moved_from(db, fp: str, size: int, pending: list, names: dict | None = None, born: float | None = None,
                number: int | None = None, but: int | None = None) -> int | None:
    """A known file with this fingerprint that isn't where it was any more (moved or renamed): its id. born: when the
    file found was made. One from before that record, with another file under the record's name by now, is the record's own.
    number: the disk's for it, which says so instead where there is one (NUMBERS). but: not this one."""
    claimed = {args[-1] for op, args in pending if op in ("move", "change")}  # (its record is spoken for)
    for r in _like(db, fp, size):
        if r["id"] == but or r["id"] in claimed or r["missing"] in (2, PAIRED):  # in the Trash, or a Live Photo's video: still there, not moved
            continue
        if r["missing"]:
            return r["id"]
        if r["online"] and not exists_exact(r["path"], r["rel"], names) and os.path.isdir(r["path"]):  # (on a drive that's away it's still there: this is a copy)
            return r["id"]
        if (number == r["number"] and _replaced(r, number=number)) if number else (born is not None and born <= r["first_seen"] and _replaced(r, born)):
            return r["id"]
    return None


@whole
def to_copies(db, after: float = 60) -> int:
    """What you said of a picture that's gone (deleted, or copied elsewhere and then deleted, as Windows moves a file to
    another drive) is said of the same picture still in the library too, if that has nothing of yours. The one gone keeps
    its own, for if it comes back, and is only gone by once (what you take off the copy stays off). One you'd rejected
    says nothing of the copy you kept. after: seconds since it went, for one that's only on its way to another name. -> how many"""
    from . import yours
    from .metadata import refresh_search
    done, private = 0, set()
    if db.private:
        with db.hide(), db.read() as c:
            private = {r[0] for r in c.execute("SELECT file_id FROM temp.hidden")} if db.hiding else set()
    with db.read() as c:
        gone = c.execute("SELECT f.id, f.rel, f.fp, f.size, d.path FROM files f JOIN folders d ON d.id=f.folder_id WHERE f.missing=1 AND d.online=1"
                         " AND f.fp IS NOT NULL AND COALESCE(f.gone, 0)<=? AND EXISTS (SELECT 1 FROM files g WHERE g.fp=f.fp AND g.size=f.size AND g.missing=0)"
                         " AND f.id NOT IN (SELECT file_id FROM flags WHERE flag=-1) AND NOT EXISTS (SELECT 1 FROM library_meta WHERE key='given:' || f.id)"
                         f" AND f.id IN ({' UNION '.join(yours.PARTS.values())}) ORDER BY f.gone DESC", (time.time() - after,)).fetchall()
        back = c.execute("SELECT key FROM library_meta WHERE key LIKE 'given:%' AND CAST(substr(key, 7) AS INTEGER) NOT IN (SELECT id FROM files WHERE missing=1)").fetchall()
    if back:  # (there again: gone by anew if it goes once more)
        with db.write() as c:
            c.executemany("DELETE FROM library_meta WHERE key=?", back)
    for r in gone:
        with db.read() as c:
            copies = c.execute("SELECT g.id, g.folder_id, g.rel, d.path FROM files g JOIN folders d ON d.id=g.folder_id"
                               " WHERE g.fp=? AND g.size=? AND g.missing=0 AND d.online=1 ORDER BY g.first_seen DESC, g.id DESC", (r["fp"], r["size"])).fetchall()
            theirs = yours.of(c, [g["id"] for g in copies])
            # (what was said of a Private one doesn't come out of Private)
            copies = [g for g in copies if g["id"] not in theirs and (r["id"] not in private or g["id"] in private)]
        if os.path.isfile(os.path.join(r["path"], *r["rel"].split("/"))):  # (back again: a scan will say so)
            continue
        for g in copies:
            full = os.path.join(g["path"], *g["rel"].split("/"))
            try:
                st = os.stat(full)
                if st.st_size != r["size"] or fingerprint(full, st.st_size) != r["fp"]:
                    continue
            except OSError:
                continue
            with db.write() as c:
                if yours.of(c, [g["id"]]) or not c.execute("SELECT 1 FROM files a, files b WHERE a.id=? AND a.missing=1 AND b.id=? AND b.missing=0", (r["id"], g["id"])).fetchone():
                    continue  # (meanwhile)
                for table, cols in SAID.items():
                    c.execute(f"INSERT OR REPLACE INTO {table} (file_id, {cols}) SELECT ?, {cols} FROM {table} WHERE file_id=?"
                              + (" AND src='user'" if table == "credits" else ""), (g["id"], r["id"]))
                c.execute("INSERT OR REPLACE INTO library_meta (key, value) VALUES (?, '1')", (f"given:{r['id']}",))
                refresh_search(c, g["id"])
            done += 1
            break
    return done


# what's said of a picture, by table (all of it: a workflow's tag you took off is off the copy too)
SAID = {"marks": "rating, favorite, source, updated", "flags": "flag, at", "file_tags": "tag_id, source, removed", "file_notes": "note, source",
        "album_files": "album_id, source, removed, added", "file_characters": "character_id, state, source, at", "credits": "src, artist, site, post, url"}


def _replaced(r, born: float = 0, number: int | None = None) -> bool:
    """Is another file where this record's was: made since, with another picture? (ComfyUI starting again at 00001, say.)
    born: when the file found elsewhere with this record's picture was made. The one here made at that very moment too is
    no older one: it was given that date with the name (_born), as a copy never is. number: the disk's for the file found, where it goes by that."""
    full = os.path.join(r["path"], *r["rel"].split("/"))
    try:
        st = os.stat(full)
        if st.st_size == r["size"] and abs(st.st_mtime - r["mtime"]) < 1e-6:
            return False
        if _number(st, full) == number if number else _born(st) <= r["first_seen"] and _born(st) != born:
            return False
        return fingerprint(full, st.st_size) != r["fp"]
    except OSError:
        return False


def pair_live(c, folders=None) -> int:
    """Live Photos, in a photo library: a photo (HEIC or JPEG) with a short .MOV of the same name beside it is one
    item. The video is kept out of the grid (missing = PAIRED) and the photo points at it (files.motion), so it plays
    on hover and goes wherever the photo goes. Two photos of one name (IMG_1.HEIC and an exported IMG_1.JPG): the
    pair there is stays, else the HEIC. A video too big to be a Live Photo's, or any library that isn't for photos,
    keeps its .MOVs as videos of their own. Run after scans and file operations, for the folders they touched
    (None: all of them); -> how many pairs there are there now."""
    if folders is not None:
        folders = sorted({int(f) for f in ([folders] if isinstance(folders, int) else folders)})
        if not folders:
            return 0
    scope = f"AND folder_id IN ({','.join('?' * len(folders))})" if folders is not None else ""
    args = tuple(folders or ())
    kind = c.execute("SELECT value FROM library_meta WHERE key='kind'").fetchone()
    live = bool(kind) and "photos" in kind[0].split(",")
    movs = c.execute(f"SELECT id, folder_id, rel, missing, size FROM files WHERE ext = '.mov'"
                     f" AND missing IN (0, {PAIRED}) {scope}", args).fetchall()
    pairs: dict[int, int] = {}
    for m in movs if live else ():
        if (m["size"] or 0) > LIVE_MAX:
            continue
        stem = os.path.splitext(m["rel"])[0]
        names = [stem + e for x in LIVE_PHOTO for e in (x, x.upper())]
        rows = c.execute(f"SELECT id, ext, motion FROM files WHERE folder_id=? AND rel IN ({','.join('?' * len(names))}) AND missing=0",
                         (m["folder_id"], *names)).fetchall()
        rows = [r for r in rows if r["id"] not in pairs]
        if rows:
            best = min(rows, key=lambda r: (r["motion"] != m["id"], LIVE_PHOTO.index(r["ext"]) if r["ext"] in LIVE_PHOTO else 9, r["id"]))
            pairs[best["id"]] = m["id"]
    paired_movs = set(pairs.values())
    c.executemany(f"UPDATE files SET missing={PAIRED} WHERE id=?", [(m["id"],) for m in movs if m["id"] in paired_movs and m["missing"] != PAIRED])
    c.executemany("UPDATE files SET missing=0 WHERE id=?", [(m["id"],) for m in movs if m["id"] not in paired_movs and m["missing"] == PAIRED])
    # (a photo in the Trash keeps its video: it goes back, or to the Recycle Bin, with it)
    had = {r["id"]: r["motion"] for r in c.execute(f"SELECT id, motion FROM files WHERE motion IS NOT NULL AND missing=0 {scope}", args)}
    c.executemany("UPDATE files SET motion=? WHERE id=?", [(v, k) for k, v in pairs.items() if had.get(k) != v])
    c.executemany("UPDATE files SET motion=NULL WHERE id=?", [(k,) for k in had if k not in pairs])
    return len(pairs)
