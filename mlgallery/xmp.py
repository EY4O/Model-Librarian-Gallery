"""XMP sidecars (Settings, off unless you turn them on): what you've said about a file, written beside it as
"name.ext.xmp", where Lightroom, Bridge, digiKam, darktable and the like read it.

- What goes in: the rating (xmp:Rating; a rejected file -1, as Lightroom and Bridge mark one), your tags and the
  file's characters (dc:subject, and the characters as "Characters|name" in lr:hierarchicalSubject), your note
  (dc:description), and the favourite and pick in the Gallery's own namespace. The prompt and workflow stay in the
  file itself.
- When: a trigger notes each file whose rating, tags, flag, note or characters change (only while sidecars are on);
  a writer in the background writes those a moment later. Turning them on writes them for every file with
  something to say. Turning them off leaves the sidecars where they are.
- A sidecar another program wrote (darktable keeps its edits in one), or wrote into since, is added to, never replaced:
  your rating and note here take the place of its own, your tags join its keywords, and the rest stays. What the Gallery
  put in (xmp_written.wrote) is all it ever takes out again. The same goes for one the Gallery wrote that this index
  knows nothing of (from another PC, or an index since lost): its marks stay until you bring them in.
- Whoever wrote it, and whether they're on or not, a sidecar goes with its file when the Gallery moves or renames it, puts
  it in the Trash or back (go_with), and to the Recycle Bin with it when the Trash is emptied. In its folder, one the
  Gallery didn't write alone is never deleted.
- Read back: "Bring in from sidecars" takes the rating, tags and note from "name.ext.xmp" or "name.xmp" for files
  that have none of their own yet (pictures rated in Lightroom, say).
"""
from __future__ import annotations

import errno
import io
import json
import os
import re
import shutil
import threading
import time
import xml.etree.ElementTree as ET

from . import VERSION, log, metadata, moves
from .db import whole

RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
XMP = "http://ns.adobe.com/xap/1.0/"
DC = "http://purl.org/dc/elements/1.1/"
LR = "http://ns.adobe.com/lightroom/1.0/"
MLG = "urn:model-librarian-gallery:1.0/"
X = "adobe:ns:meta/"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
PREFIXES = {"x": X, "rdf": RDF, "xmp": XMP, "dc": DC, "lr": LR, "mlg": MLG}
OURS = {f"{{{XMP}}}Rating", f"{{{DC}}}subject", f"{{{DC}}}description", f"{{{LR}}}hierarchicalSubject"}  # (and every mlg:)
META_KEY = "xmp_sidecars"  # in library_meta while they're on: the triggers note changes only then
BATCH = 200
_moving = threading.RLock()  # (a sidecar isn't written while it's going somewhere)


def sidecar(path: str) -> str:
    return path + ".xmp"


# What XML can't hold at all: a sidecar with one in it isn't XML any more, and no program reads it. (Text pasted from Word has
# a vertical tab for its line breaks.)
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _plain(s: str) -> str:
    return _NOT_XML.sub("", re.sub("[\x0b\x0c]", "\n", s))


def facts(c, fid: int) -> dict:
    """What there is to say about a file (empty: nothing)."""
    m = c.execute("SELECT rating, favorite FROM marks WHERE file_id=?", (fid,)).fetchone()
    flag = c.execute("SELECT flag FROM flags WHERE file_id=?", (fid,)).fetchone()
    tags = [r[0] for r in c.execute("SELECT t.name FROM file_tags ft JOIN tags t ON t.id=ft.tag_id WHERE ft.file_id=? AND ft.removed=0 ORDER BY t.name COLLATE NOCASE", (fid,))]
    chars = [r[0] for r in c.execute("SELECT ch.name FROM file_characters fc JOIN characters ch ON ch.id=fc.character_id"
                                     " WHERE fc.file_id=? AND fc.state IN ('auto', 'confirmed') ORDER BY ch.name COLLATE NOCASE", (fid,))]
    note = c.execute("SELECT note FROM file_notes WHERE file_id=?", (fid,)).fetchone()
    out = {}
    rating = -1 if flag and flag[0] == -1 else (m[0] if m and m[0] else None)
    if rating:
        out["rating"] = rating
    if m and m[1]:
        out["favorite"] = True
    if flag and flag[0] == 1:
        out["picked"] = True
    for key, names in (("tags", tags), ("characters", chars)):
        names = [x for x in (_plain(n).strip() for n in names) if x]
        if names:
            out[key] = names
    if note and _plain(note[0]).strip():
        out["note"] = _plain(note[0])
    return out


def _bag(parent, tag: str, items: list[str], kind: str = "Bag") -> None:
    el = ET.SubElement(parent, tag)
    bag = ET.SubElement(el, f"{{{RDF}}}{kind}")
    for it in items:
        li = ET.SubElement(bag, f"{{{RDF}}}li")
        li.text = it
        if kind == "Alt":
            li.set(XML_LANG, "x-default")


def _theirs(data: bytes) -> tuple[ET.Element, dict]:
    """A sidecar's tree, and the prefixes it uses (so they're written back the same)."""
    prefixes = {}
    for ev, (prefix, uri) in ET.iterparse(io.BytesIO(data), events=("start-ns",)):
        prefixes.setdefault(prefix, uri)
    return ET.fromstring(data), prefixes


def said(f: dict) -> dict:
    """What a sidecar with these facts has of ours: {rating, subjects, tree, note, mlg} (kept as xmp_written.wrote)."""
    out = {"mlg": [k for k, on in (("Favorite", f.get("favorite")), ("Picked", f.get("picked"))) if on], "rating": f.get("rating"), "subjects": list(dict.fromkeys((f.get("tags") or []) + (f.get("characters") or []))),
           "tree": [f"Characters|{n}" for n in f.get("characters") or []], "note": f.get("note")}
    return {k: v for k, v in out.items() if v or k == "mlg"}  # (mlg missing: from before 1.35.6, when it wasn't kept - all ours)


ALL = {"rating": ..., "subjects": ..., "tree": ..., "note": ...}  # (everything in those fields was the Gallery's: sidecars from before 1.35.4)


def _rating(d) -> str | None:
    r = d.get(f"{{{XMP}}}Rating")
    if r is None:
        el = d.find(f"{{{XMP}}}Rating")
        r = el.text if el is not None else None
    return r


def _items(d, tag: str) -> list[str]:
    el = d.find(tag)
    return [li.text.strip() for li in el.iter(f"{{{RDF}}}li") if li.text and li.text.strip()] if el is not None else []


def _same(a, b) -> bool:
    """The same text, once read back (XML makes every line break a plain one)."""
    a, b = (str(x).replace("\r\n", "\n").replace("\r", "\n").strip() for x in (a, b))
    return a == b


def _drop(descs, tag: str) -> None:
    for d in descs:
        d.attrib.pop(tag, None)
        for child in d.findall(tag):
            d.remove(child)


def render(f: dict, existing: bytes | None = None, wrote: dict | None = None, beside: bool = True) -> bytes:
    """The sidecar: ours alone, or `existing` with ours added: a rating or note of ours takes the place of the one there,
    our tags join the keywords there, and of what's there only what we put in earlier (wrote: said(), as it was then) is
    ever taken out. A rating or note changed there since (in Lightroom, say) and not here stays as it is there (beside:
    `existing` is the one we wrote, not one that was waiting where the file was moved to). ValueError: `existing` isn't XMP we can
    read."""
    prefixes = dict(PREFIXES)
    if existing:
        root, theirs = _theirs(existing)
        for p, uri in theirs.items():
            if p and not p.startswith("ns") and uri not in prefixes.values() and p not in prefixes:
                prefixes[p] = uri
        rdf = root if root.tag == f"{{{RDF}}}RDF" else root.find(f"{{{RDF}}}RDF")
        if rdf is None:
            raise ValueError("not XMP")
        descs = rdf.findall(f"{{{RDF}}}Description")
        for tag in {x for d in descs for x in (*d.attrib, *(ch.tag for ch in d)) if x.startswith(f"{{{MLG}}}")}:
            name = tag[len(MLG) + 2:]
            if "mlg" not in (wrote or {}) or name in wrote["mlg"] or name in said(f)["mlg"]:
                _drop(descs, tag)
        desc = descs[0] if descs else ET.SubElement(rdf, f"{{{RDF}}}Description", {f"{{{RDF}}}about": ""})
        old, now = wrote or {}, said(f)

        def were_ours(field: str, there: str) -> bool:
            return old.get(field) is ... or old.get(field) is not None and _same(old[field], there)

        def newer_there(field: str, there) -> bool:
            return beside and there is not None and field in old and old[field] is not ... and field in now and _same(old[field], now[field]) and not _same(old[field], there)
        theirs_now = next((r for r in map(_rating, descs) if r is not None), None)
        if newer_there("rating", theirs_now):
            f = {k: v for k, v in f.items() if k != "rating"}
        elif now.get("rating") or theirs_now is not None and were_ours("rating", theirs_now):
            _drop(descs, f"{{{XMP}}}Rating")
        note = next((x[0] for x in (_items(d, f"{{{DC}}}description") for d in descs) if x), None)
        if newer_there("note", note):
            f = {k: v for k, v in f.items() if k != "note"}
        elif now.get("note") or note is not None and were_ours("note", note):
            _drop(descs, f"{{{DC}}}description")
        for field, tag in (("subjects", f"{{{DC}}}subject"), ("tree", f"{{{LR}}}hierarchicalSubject")):
            there = [x for d in descs for x in _items(d, tag)]
            ours = there if old.get(field) is ... else old.get(field) or []
            keep = [x for x in there if x not in ours]
            merged = list(dict.fromkeys(keep + (now.get(field) or [])))
            if merged != there:
                _drop(descs, tag)
                if merged:
                    _bag(desc, tag, merged)
    else:
        root = ET.Element(f"{{{X}}}xmpmeta", {f"{{{X}}}xmptk": f"Model Librarian Gallery {VERSION}"})
        rdf = ET.SubElement(root, f"{{{RDF}}}RDF")
        desc = ET.SubElement(rdf, f"{{{RDF}}}Description", {f"{{{RDF}}}about": ""})
    if f.get("rating"):
        desc.set(f"{{{XMP}}}Rating", str(f["rating"]))
    if f.get("favorite"):
        desc.set(f"{{{MLG}}}Favorite", "True")
    if f.get("picked"):
        desc.set(f"{{{MLG}}}Picked", "True")
    if not existing:
        for field, tag in (("subjects", f"{{{DC}}}subject"), ("tree", f"{{{LR}}}hierarchicalSubject")):
            if said(f).get(field):
                _bag(desc, tag, said(f)[field])
    if f.get("note"):
        _bag(desc, f"{{{DC}}}description", [f["note"]], "Alt")
    for p, uri in prefixes.items():
        ET.register_namespace(p, uri)
    ET.indent(root, space=" ")
    body = ET.tostring(root, encoding="unicode")
    return ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n' + body + '\n<?xpacket end="w"?>\n').encode("utf-8")


TOOLKIT = b'x:xmptk="Model Librarian Gallery'


def _readable(data: bytes) -> bool:
    try:
        ET.fromstring(data)
        return True
    except ET.ParseError:
        return False


def is_ours(data: bytes) -> bool:
    """The Gallery's alone: written by it (its own toolkit line), and nothing in it another program has put there since."""
    if TOOLKIT not in data[:600]:
        return False
    try:
        rdf = ET.fromstring(data).find(f"{{{RDF}}}RDF")
    except ET.ParseError:
        return False
    if rdf is None or len(rdf) != 1:
        return False

    def known(k: str) -> bool:
        return k in OURS or k.startswith(f"{{{MLG}}}") or k == f"{{{RDF}}}about"
    return all(known(k) for k in rdf[0].attrib) and all(known(ch.tag) for ch in rdf[0])


def only(data: bytes, wrote: dict) -> bool:
    """Whether everything a sidecar of ours says is what we put there (wrote): it can be written anew, or go. Not so for
    one this index has no record of, or whose rating or keywords were changed since."""
    for d in ET.fromstring(data).iter(f"{{{RDF}}}Description"):
        rating, note = _rating(d), _items(d, f"{{{DC}}}description")
        for field, there in (("rating", [rating] if rating is not None else []), ("note", note),
                             ("subjects", _items(d, f"{{{DC}}}subject")), ("tree", _items(d, f"{{{LR}}}hierarchicalSubject"))):
            ours = wrote.get(field)
            if ours is not ... and not all(any(_same(x, o) for o in (ours if isinstance(ours, list) else [ours])) for x in there):
                return False
        mlg = [x[len(MLG) + 2:] for x in (*d.attrib, *(ch.tag for ch in d)) if x.startswith(f"{{{MLG}}}")]
        if "mlg" in wrote and any(x not in wrote["mlg"] for x in mlg):
            return False
    return True


def read(path: str) -> dict:
    """What a sidecar says: {rating, tags, note} (what's there of them). Looks for name.ext.xmp, then name.xmp."""
    for p in (sidecar(path), os.path.splitext(path)[0] + ".xmp"):
        try:
            with open(p, "rb") as fh:
                data = fh.read(4 * 1024 * 1024)
            root = ET.fromstring(data)
        except (OSError, ET.ParseError):
            continue
        out: dict = {}
        for d in root.iter(f"{{{RDF}}}Description"):
            r = _rating(d)
            try:
                if r is not None and -1 <= int(float(r)) <= 5:
                    out.setdefault("rating", int(float(r)))
            except ValueError:
                pass
            subj = d.find(f"{{{DC}}}subject")
            if subj is not None:
                out.setdefault("tags", [li.text.strip() for li in subj.iter(f"{{{RDF}}}li") if li.text and li.text.strip()])
            desc = d.find(f"{{{DC}}}description")
            if desc is not None:
                lis = [li.text for li in desc.iter(f"{{{RDF}}}li") if li.text and li.text.strip()]
                if lis:
                    out.setdefault("note", lis[0])
        if out:
            return out
    return {}


def _write_atomic(path: str, data: bytes) -> None:
    tmp = path + ".part"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def _follow(old: str, new: str) -> None:
    """A sidecar goes where its file went, to another drive too."""
    try:
        os.replace(old, new)
    except OSError as ex:
        if ex.errno != errno.EXDEV and getattr(ex, "winerror", None) != 17:
            raise
        shutil.copy2(old, new + ".part")
        os.replace(new + ".part", new)
        os.remove(old)


class Writer:
    """Writes the sidecars of files noted in xmp_dirty, in the background, while they're on."""

    def __init__(self, db, settings, where):
        self.db, self.settings, self.where = db, settings, where  # where(file_id) -> its path now, or None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self.written = 0
        self.failed = 0
        self._again: dict[int, tuple[float, float]] = {}  # a file whose sidecar couldn't be written -> (when to try again, how long it waited)

    def start(self) -> None:
        threading.Thread(target=self._work, name="xmp", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        self._wake.set()

    def on(self) -> bool:
        return bool(self.settings.get("xmp_sidecars"))

    def sync(self) -> None:
        """The triggers' switch follows the setting; turned on, every file with something to say is noted."""
        on = self.on()
        with self.db.read() as c:
            was = c.execute("SELECT 1 FROM library_meta WHERE key=?", (META_KEY,)).fetchone() is not None
        if on and not was:
            with self.db.write() as c:
                c.execute("INSERT OR REPLACE INTO library_meta (key, value) VALUES (?, '1')", (META_KEY,))
                c.execute("""INSERT OR IGNORE INTO xmp_dirty (file_id)
                    SELECT file_id FROM marks WHERE rating IS NOT NULL OR favorite=1
                    UNION SELECT file_id FROM flags UNION SELECT file_id FROM file_tags WHERE removed=0
                    UNION SELECT file_id FROM file_notes UNION SELECT file_id FROM file_characters WHERE state IN ('auto', 'confirmed')
                    UNION SELECT file_id FROM xmp_written""")
        elif not on and was:
            with self.db.write() as c:
                c.execute("DELETE FROM library_meta WHERE key=?", (META_KEY,))
                c.execute("DELETE FROM xmp_dirty")

    def _work(self) -> None:
        while not self._stop.is_set():
            try:
                self.sync()
                while self.on() and not self._stop.is_set() and self.step():
                    pass
            except Exception:  # (never the end of the writer: the next wake tries again)
                log.oops("Writing the sidecars")
            self._wake.wait(2 if self.on() else 30)  # (on: a look at the small table every 2 s; a burst of changes, written together)
            self._wake.clear()

    def step(self) -> bool:
        """Write one batch. -> whether there was one."""
        with self.db.read() as c:
            gone = c.execute("SELECT path FROM xmp_gone LIMIT ?", (BATCH,)).fetchall()
            now, ids = time.monotonic(), []
            for (fid,) in c.execute("SELECT file_id FROM xmp_dirty"):
                if self._again.get(fid, (0, 0))[0] <= now:
                    ids.append(fid)
                    if len(ids) == BATCH:
                        break
            todo = []
            for fid in ids:
                prev = c.execute("SELECT path, created, wrote FROM xmp_written WHERE file_id=?", (fid,)).fetchone()
                todo.append((fid, facts(c, fid), prev))
        for (path,) in gone:  # (the file emptied from the Trash: our own sidecar goes to the Recycle Bin after it)
            try:
                with open(path, "rb") as fh:
                    ours = is_ours(fh.read())
                if ours:
                    from send2trash import send2trash
                    send2trash(path)
            except Exception:  # (OSError, or send2trash's own)
                pass
        done = []
        for k in range(len(todo)):
            fid, f, prev = todo[k]
            with _moving:
                taken = self._take_over(fid, prev)
                if taken:  # (whose it was may come later in this batch)
                    prev, (whose, theirs) = taken
                    todo[k + 1:] = [(i, g, theirs if i == whose else p) for i, g, p in todo[k + 1:]]
                done.append((fid, self._one(fid, f, prev)))
        with self.db.write() as c:
            if gone:
                c.executemany("DELETE FROM xmp_gone WHERE path=?", gone)
            for (fid, rec), (_, f, _) in zip(done, todo):
                if rec == "again":  # (in use, or the folder can't be written to just now: a minute, then longer, up to an hour)
                    waited = min(3600, 2 * self._again.get(fid, (0, 30))[1])
                    self._again[fid] = (time.monotonic() + waited, waited)
                    continue
                self._again.pop(fid, None)
                if facts(c, fid) == f:  # (else it changed while this was written: written again next)
                    c.execute("DELETE FROM xmp_dirty WHERE file_id=?", (fid,))
                if rec is None:
                    continue
                if rec == "forget":
                    c.execute("DELETE FROM xmp_written WHERE file_id=?", (fid,))
                else:
                    c.execute("INSERT OR REPLACE INTO xmp_written (file_id, path, created, wrote) VALUES (?, ?, ?, ?)", (fid, rec[0], int(rec[1]), json.dumps(said(f))))
        return bool(gone or ids)

    def _take_over(self, fid: int, prev):
        """The sidecar beside a file is one written for another: the two files changed names, or that one moved away without
        it. It's this file's from now on, with what it says there known to be ours, and the other gets this one's old one.
        -> (what's known of this file's sidecar now, (the other file, what's known of its)), or None"""
        path = self.where(fid)
        dest = path and sidecar(path)
        if not dest or prev and prev[0] == dest or not os.path.isfile(dest):
            return None
        with self.db.read() as c:
            r = c.execute("SELECT file_id, created, wrote FROM xmp_written WHERE path=? AND file_id<>?", (dest, fid)).fetchone()
        if not r:
            return None
        with self.db.write() as c:
            c.execute("INSERT OR REPLACE INTO xmp_written (file_id, path, created, wrote) VALUES (?, ?, ?, ?)", (fid, dest, r["created"], r["wrote"]))
            if prev:
                c.execute("UPDATE xmp_written SET path=?, created=?, wrote=? WHERE file_id=?", (*prev, r["file_id"]))
            else:
                c.execute("DELETE FROM xmp_written WHERE file_id=?", (r["file_id"],))
        return (dest, r["created"], r["wrote"]), (r["file_id"], tuple(prev) if prev else None)

    def _one(self, fid: int, f: dict, prev):
        """-> (path, created) to remember, "forget", "again" (it couldn't be written now), or None (as it was)."""
        if not f and not prev:
            return None  # (nothing to say, and nothing of ours there: whatever is beside it isn't touched)
        path = self.where(fid)
        if not path:
            return None  # (a drive away: written when something changes again)
        dest = sidecar(path)
        created = bool(prev and prev[1])
        wrote = {"mlg": []} if not prev else ALL if prev[2] is None else json.loads(prev[2])
        beside = bool(prev) and (prev[0] == dest or not os.path.exists(dest))
        try:
            if prev and prev[0] != dest and os.path.isfile(prev[0]) and not os.path.exists(dest):
                _follow(prev[0], dest)  # (the file moved, was renamed or went to the Trash: its sidecar goes with it)
            existing = None
            if os.path.isfile(dest):
                with open(dest, "rb") as fh:
                    existing = fh.read()
            if not f:
                if existing is None:
                    return "forget" if prev else None
                if is_ours(existing) and only(existing, wrote):
                    os.remove(dest)  # (nothing to say any more, and it was only ever ours)
                    return "forget"
                if any(wrote.values()):
                    _write_atomic(dest, render(f, existing, wrote))  # (someone else's: only what we put in taken out)
                return (dest, False)
            if existing is not None and created and TOOLKIT in existing[:600] and not _readable(existing):
                existing = None  # (ours, spoilt by a character XML can't hold, before 1.45.2: written anew)
            if existing is not None and not (is_ours(existing) and only(existing, wrote)):
                try:
                    data = render(f, existing, wrote, beside)
                except (ValueError, ET.ParseError):
                    self.failed += 1
                    return None  # (one we can't read: left alone)
                _write_atomic(dest, data)
                self.written += 1
                return (dest, False)
            _write_atomic(dest, render(f))
            self.written += 1
            return (dest, created or existing is None or is_ours(existing))
        except OSError:
            self.failed += 1
            return "again"
        except (ValueError, ET.ParseError):
            self.failed += 1
            return None


def _about_another(path: str, wrote: str | None) -> bool:
    try:
        with open(path, "rb") as fh:
            data = fh.read(4 * 1024 * 1024)
        return is_ours(data) and only(data, ALL if wrote is None else json.loads(wrote))
    except (OSError, ET.ParseError, ValueError):
        return False


def beside(path: str, but=()) -> list[str]:
    """The sidecars a file has: name.ext.xmp (darktable, digiKam, the Gallery), and Lightroom's name.xmp unless another file of
    that name is there too (a RAW, say: it's that one's). but: names that don't count (the file's own, a Live Photo's video's)."""
    out = [sidecar(path)] if os.path.isfile(sidecar(path)) else []
    stem = os.path.splitext(path)[0] + ".xmp"
    if os.path.isfile(stem) and not _of_that_name(path, but):
        out.append(stem)
    return out


def _of_that_name(path: str, but=()) -> bool:
    own = {os.path.normcase(p) for p in (path, *but)}
    stem = os.path.normcase(os.path.splitext(os.path.basename(path))[0])
    try:
        with os.scandir(os.path.dirname(path)) as it:
            return any(os.path.normcase(os.path.splitext(e.name)[0]) == stem and not e.name.lower().endswith(".xmp")
                       and os.path.normcase(e.path) not in own for e in it)
    except OSError:
        return True


def go_with(db, group: list[tuple[int, str, str]], wait) -> None:
    """The sidecars of files the Gallery has just moved, renamed, put in the Trash or put back go with them, whoever wrote
    them: group is one picture (and its Live Photo's video), as (id, where it was, where it is). Never over another one:
    that one stays, and so does this. (What isn't there any more, or in use for long, stays too.)"""
    news = [new for _, _, new in group]
    went = []
    with _moving:
        for fid, old, new in group:
            for at in beside(old, news):  # (a name in news: another of these files, there since)
                to = sidecar(new) if at == sidecar(old) else os.path.splitext(new)[0] + ".xmp"
                if at == to or os.path.exists(to) and not moves.same_file(at, to) or at != sidecar(old) and _of_that_name(new, news):
                    continue
                try:
                    wait(_follow, at, to)
                except OSError as ex:
                    log.oops("Moving a sidecar with its picture", ex)
                    continue
                went.append((to, fid, at))
        if went:
            with db.write() as c:
                c.executemany("UPDATE xmp_written SET path=? WHERE file_id=? AND path=?", went)


@whole
def bring_in(lib) -> dict:
    """The rating, tags and note from each file's sidecar, for files with none of their own yet. -> counts."""
    import time
    from . import characters as chars, metadata
    with lib.db.read() as c:
        rows = c.execute("""SELECT f.id, f.rel, d.path,
                (SELECT rating FROM marks WHERE file_id=f.id) AS rating, EXISTS (SELECT 1 FROM flags WHERE file_id=f.id) AS flagged,
                EXISTS (SELECT 1 FROM file_tags WHERE file_id=f.id AND removed=0 AND source='user') AS tagged,
                EXISTS (SELECT 1 FROM file_notes WHERE file_id=f.id) AS noted
            FROM files f JOIN folders d ON d.id=f.folder_id WHERE f.missing=0""").fetchall()
        written = {os.path.normcase(r["path"]): r for r in c.execute("SELECT file_id, path, wrote FROM xmp_written")}
    found = []
    for r in rows:
        path = os.path.join(r["path"], *r["rel"].split("/"))
        if not (os.path.isfile(sidecar(path)) or os.path.isfile(os.path.splitext(path)[0] + ".xmp")):
            continue
        w = written.get(os.path.normcase(sidecar(path)))
        if w and w["file_id"] != r["id"] and _about_another(sidecar(path), w["wrote"]):
            continue  # (what the Gallery wrote of another picture, that had this name before)
        got = read(path)
        if got:
            found.append((r, got))
    out = {"read": len(found), "rated": 0, "tagged": 0, "noted": 0}
    with lib.db.write() as c:
        for r, got in found:
            fid = r["id"]
            rating = got.get("rating")
            if rating and not r["rating"] and not r["flagged"]:
                if rating == -1:
                    c.execute("INSERT OR REPLACE INTO flags (file_id, flag, at) VALUES (?, -1, ?)", (fid, time.time()))
                else:
                    fav = c.execute("SELECT favorite FROM marks WHERE file_id=?", (fid,)).fetchone()
                    c.execute("INSERT OR REPLACE INTO marks (file_id, rating, favorite, source, updated) VALUES (?,?,?, 'user', ?)",
                              (fid, rating, fav[0] if fav else 0, time.time()))
                out["rated"] += 1
            if got.get("tags") and not r["tagged"]:
                added = False
                for name in got["tags"][:200]:
                    tid = metadata.tag_id(c, name[:200])
                    had = c.execute("SELECT removed FROM file_tags WHERE file_id=? AND tag_id=?", (fid, tid)).fetchone()
                    if had is None:
                        c.execute("INSERT INTO file_tags (file_id, tag_id, source) VALUES (?, ?, 'user')", (fid, tid))
                        added = True
                if added:
                    metadata.refresh_search(c, fid)
                    chars.match_file(c, fid)
                    out["tagged"] += 1
            if got.get("note") and not r["noted"]:
                c.execute("INSERT INTO file_notes (file_id, note, source) VALUES (?, ?, 'user')", (fid, got["note"][:metadata.NOTE_MAX]))
                out["noted"] += 1
    return out
