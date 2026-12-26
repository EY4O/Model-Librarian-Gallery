"""What made each file: the prompt, settings, models and workflow saved in it, read into the index.

Read in the background (newest first), once per file and again only when the file changes. The readers are
Model Librarian's (mlgallery/meta), so a file reads the same in both. The workflow itself is kept compressed
and only unpacked when you open it. A Gallery Info node's entry (`mlgallery`) adds tags, a rating and more.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import zlib

from . import log
from .later import Later, passing
from .meta import imagemeta, recipe_parse, videometa

MAX_READ = 96 * 1024 * 1024  # an image bigger than this isn't read for metadata (nothing generated is this big)
INFO_NODES = ("MLGalleryInfo",)  # the Gallery Info node's class, for the fallback in the `prompt` graph
CAPS = {"albums": 16, "tags": 64, "characters": 16}
TEXT_CAP, NOTE_CAP = 100, 2048


# ---------------------------------------------------------------- reading one file
def read_text(path: str, kind: str) -> dict:
    """The file's metadata key/values (PNG chunks, EXIF fields, video tags)."""
    if kind == "video":
        return videometa.read(path)["text"]
    if os.path.getsize(path) > MAX_READ:
        return {}
    with open(path, "rb") as f:
        return imagemeta.read(f.read())["text"]


def _split(v) -> list[str]:
    items = v if isinstance(v, list) else re.split(r"[,\n]", v) if isinstance(v, str) else []
    out, seen = [], set()
    for x in items:
        x = str(x).strip()[:TEXT_CAP] if isinstance(x, (str, int, float)) else ""
        if x and x.lower() not in seen:
            seen.add(x.lower())
            out.append(x)
    return out


def clean_info(raw) -> dict | None:
    """A Gallery Info entry, checked and capped (a stray wired string can't bloat the index)."""
    if not isinstance(raw, dict):
        return None
    out = {k: _split(raw.get(k))[:n] for k, n in CAPS.items()}
    out["project"] = str(raw.get("project") or "").strip()[:TEXT_CAP]
    r = raw.get("rating")
    try:
        r = int(r) if r not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        r = None
    out["rating"] = r if r and 1 <= r <= 5 else None
    fav = raw.get("favourite", raw.get("favorite"))
    out["favourite"] = fav is True or str(fav).lower() in ("true", "1", "yes")
    out["note"] = str(raw.get("note") or "").strip()[:NOTE_CAP]
    return out if any(out.values()) else None


def gallery_info(text: dict, graph) -> dict | None:
    """The `mlgallery` entry, or else the values typed into a Gallery Info node, from the `prompt` graph
    (the node may have been skipped as cached; wired-in values are only in the entry)."""
    raw = text.get("mlgallery")
    if raw:
        try:
            got = clean_info(recipe_parse._loads(raw))
            if got:
                return got
        except ValueError:
            pass
    if isinstance(graph, dict):
        for n in graph.values():
            if isinstance(n, dict) and n.get("class_type") in INFO_NODES:
                inputs = {k: v for k, v in (n.get("inputs") or {}).items() if not isinstance(v, list) or not recipe_parse._is_link(v)}
                return clean_info(inputs)
    return None


def _name(ref) -> str | None:
    if isinstance(ref, str):  # (some writers give a model as its name alone)
        ref = {"name": ref}
    if not isinstance(ref, dict):
        return None
    name = _text(ref.get("name")) or _text(ref.get("file"))
    return re.sub(r"\.(safetensors|ckpt|pt|pth|bin|gguf|sft)$", "", str(name).replace("\\", "/").split("/")[-1], flags=re.I) if name else None


_MADE = re.compile(r"\bSteps:\s*\d|\bNegative prompt:")  # what A1111 and Forge write in a JPEG's comment always has one of


_SETTINGS = re.compile(r"^\s*Steps:\s*\d+", re.M)
_RUN = re.compile(r"[\w /\-]{300,}")


def _short_runs(text: str) -> str:
    """The settings of an A1111 text without its very long runs of letters: the pattern that reads them (recipe_parse) tries every
    place in one as the start of a setting's name, and a run of 100,000 took a minute, with everything else waiting."""
    m = _SETTINGS.search(text) if "Steps:" in text and text.lstrip()[:1] != "{" else None
    return text[:m.start()] + _RUN.sub(lambda r: r.group()[:200], text[m.start():]) if m else text


def parse(path: str, kind: str) -> dict | None:
    """-> what made this file, or None when it holds no generation data."""
    return made(read_text(path, kind))


def made(text: dict) -> dict | None:
    """What a file's metadata says made it (parse, less the reading of the file)."""
    said = text.get("UserComment")
    if isinstance(said, str) and not text.get("parameters") and not _MADE.search(said) and not said.lstrip().startswith("{"):
        text = {k: v for k, v in text.items() if k != "UserComment"}  # (a photo's comment, "Screenshot" say: not a prompt)
    if not text:
        return None
    try:
        rec = recipe_parse.from_text({k: _short_runs(v) if isinstance(v, str) else v for k, v in text.items()})
    except recipe_parse.NoMetadata:
        info = gallery_info(text, None)
        return {"source": None, "info": info, "uses": [], "comfy": None} if info else None
    comfy = rec.get("comfy") or {}
    s = rec.get("settings") or {}
    uses = []
    # (every value below is made a string or a number: a writer that puts a list or an object where text goes
    # mustn't stop the file being stored)
    m = rec.get("model")
    m = m if isinstance(m, dict) else {"name": m} if isinstance(m, str) else None
    if _name(m):
        uses.append({"kind": _text(m.get("type")) or "checkpoint", "name": _name(m), "file": _text(m.get("file")), "hash": _text(m.get("hash"))})
    vae = rec.get("vae")
    vae = vae if isinstance(vae, dict) else {"name": vae} if isinstance(vae, str) else None
    if _name(vae):
        uses.append({"kind": "vae", "name": _name(vae), "file": _text(vae.get("file")), "hash": _text(vae.get("hash"))})
    loras = rec.get("loras")
    for l in loras if isinstance(loras, list) else []:
        if isinstance(l, dict) and _name(l):
            uses.append({"kind": "lora", "name": _name(l), "file": _text(l.get("file")), "hash": _text(l.get("hash")),
                         "strength": _num(l.get("weight")), "clip": _num(l.get("clip_weight"))})
    comfy = comfy if isinstance(comfy, dict) else {}
    s = s if isinstance(s, dict) else {}
    prompt = rec.get("prompt") if isinstance(rec.get("prompt"), dict) else {}
    graph = comfy.get("prompt")
    wf = comfy.get("workflow")
    nodes = len(wf.get("nodes") or []) if isinstance(wf, dict) else len(graph) if isinstance(graph, dict) else None
    return {
        "source": _text(rec.get("format")),
        "positive": _text(prompt.get("positive")) or "",
        "negative": _text(prompt.get("negative")) or "",
        "seed": _int(s.get("seed")), "steps": _int(s.get("steps")), "cfg": _num(s.get("cfg")),
        "sampler": _str(s.get("sampler") or s.get("sampler_raw")), "scheduler": _str(s.get("scheduler")),
        "width": _int(s.get("width")), "height": _int(s.get("height")), "denoise": _num(s.get("denoise")),
        "clip_skip": _int(s.get("clip_skip")),
        "model": _name(m), "nodes": nodes, "uses": uses,
        "comfy": {k: v for k, v in (("prompt", graph), ("workflow", wf)) if v} or None,
        "info": gallery_info(text, graph),
    }


def _num(v):
    try:
        f = float(v)
        return f if f == f and abs(f) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _int(v):
    if isinstance(v, (int, str)) and re.fullmatch(r"\s*[+-]?\d{1,19}\s*", str(v)):  # (a long seed: whole, not by way of a float, which drops its last digits)
        return int(v) if abs(int(v)) < 2 ** 63 else None
    f = _num(v)
    return int(f) if f is not None and abs(f) < 2 ** 63 else None


def _str(v):
    return str(v)[:200] if v not in (None, "") else None


def _text(v) -> str | None:
    """Text as text; a list of texts joined (a prompt in parts); anything else (an object, a number in a name) None."""
    if isinstance(v, str):
        return v or None
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return ", ".join(x for x in v if x) or None
    return None


# ---------------------------------------------------------------- the index
_WEIGHT = re.compile(r"^\((.*?)(?::\s*-?[\d.]+)?\)$|^\[(.*)\]$|^(.*?):\s*-?[\d.]+$")
_LORA_TAG = re.compile(r"<(?:lora|lyco|hypernet):[^>]*>", re.I)
MAX_PROMPT_TAGS = 60


def prompt_tags(text: str) -> list[str]:
    """'a lighthouse, (paper cut:1.2), BREAK, <lora:x:1>' -> ['a lighthouse', 'paper cut']: the prompt's comma-separated
    parts, weights and brackets removed, lower case, for statistics."""
    out, seen = [], set()
    for part in re.split(r"[,\n|]|\bBREAK\b", _LORA_TAG.sub(",", text or "")):
        # an escaped bracket is part of the words ("artist \(style\)"): kept aside while weights come off
        t = part.strip().replace("\\(", "\x01").replace("\\)", "\x02").replace("\\[", "\x03").replace("\\]", "\x04")
        for _ in range(3):  # ((nested:1.1)) and the like
            m = _WEIGHT.match(t)
            if not m:
                break
            t = next(g for g in m.groups() if g is not None).strip()
        t = re.sub(r"[()\[\]{}]", "", t)
        t = t.replace("\x01", "(").replace("\x02", ")").replace("\x03", "[").replace("\x04", "]")
        t = re.sub(r"\s+", " ", t.replace("_", " ")).strip(" .;:").lower()
        if 1 < len(t) <= 60 and t not in seen:
            seen.add(t)
            out.append(t)
        if len(out) >= MAX_PROMPT_TAGS:
            break
    return out


def nocase(name) -> str:
    """A name as the index compares them (NOCASE): only a to z alike in capitals, so été and Été are two tags."""
    return "".join(ch.lower() if ch.isascii() else ch for ch in str(name))


def tag_id(c, name: str) -> int:
    c.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (name,))
    return c.execute("SELECT id FROM tags WHERE name=? COLLATE NOCASE", (name,)).fetchone()[0]


def search_name(name: str) -> str:
    return re.sub(r"[_\-.]+", " ", name)  # sample_00042_png.png finds "sample 00042"


def refresh_search(c, file_id: int) -> None:
    """The file's row in the search index, from what's in the tables now."""
    f = c.execute("SELECT name FROM files WHERE id=?", (file_id,)).fetchone()
    if not f:
        return
    g = c.execute("SELECT positive, negative FROM generations WHERE file_id=?", (file_id,)).fetchone()
    models = " ".join(r[0] for r in c.execute("SELECT DISTINCT name FROM uses WHERE file_id=?", (file_id,)))
    tags = " ".join(r[0] for r in c.execute("SELECT t.name FROM file_tags ft JOIN tags t ON t.id=ft.tag_id WHERE ft.file_id=? AND ft.removed=0", (file_id,)))
    name = search_name(f["name"])
    c.execute("DELETE FROM search WHERE rowid=?", (file_id,))
    c.execute("INSERT INTO search (rowid, name, prompt, negative, models, tags) VALUES (?,?,?,?,?,?)",
              (file_id, name, g["positive"] if g else "", g["negative"] if g else "", models, tags))


def store(c, file_id: int, got: dict | None) -> int:
    """Write what was read for one file (inside a write transaction). -> its meta state."""
    c.execute("DELETE FROM generations WHERE file_id=?", (file_id,))
    c.execute("DELETE FROM uses WHERE file_id=?", (file_id,))
    c.execute("DELETE FROM prompt_tags WHERE file_id=?", (file_id,))
    # workflow tags are re-derived; ones you removed stay removed, yours are untouched
    c.execute("DELETE FROM file_tags WHERE file_id=? AND source='workflow' AND removed=0", (file_id,))
    c.execute("DELETE FROM album_files WHERE file_id=? AND source='workflow' AND removed=0", (file_id,))
    state = 2
    if got:
        state = 1 if got.get("source") else 2
        blob = zlib.compress(json.dumps(got["comfy"], separators=(",", ":")).encode("utf-8"), 6) if got.get("comfy") else None
        info = got.get("info")
        c.execute("INSERT INTO generations (file_id, source, positive, negative, seed, steps, cfg, sampler, scheduler, width, height, denoise,"
                  " clip_skip, model, nodes, workflow, info) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (file_id, got.get("source"), got.get("positive"), got.get("negative"), got.get("seed"), got.get("steps"), got.get("cfg"),
                   got.get("sampler"), got.get("scheduler"), got.get("width"), got.get("height"), got.get("denoise"), got.get("clip_skip"),
                   got.get("model"), got.get("nodes"), blob, json.dumps(info) if info else None))
        c.executemany("INSERT INTO uses (file_id, kind, name, file, hash, strength, clip) VALUES (?,?,?,?,?,?,?)",
                      [(file_id, u["kind"], u["name"], u.get("file"), u.get("hash"), u.get("strength"), u.get("clip")) for u in got["uses"]])
        c.executemany("INSERT INTO prompt_tags (file_id, tag) VALUES (?, ?)", [(file_id, t) for t in prompt_tags(got.get("positive"))])
        if info:
            for t in info.get("tags") or []:
                c.execute("INSERT OR IGNORE INTO file_tags (file_id, tag_id, source) VALUES (?,?, 'workflow')", (file_id, tag_id(c, t)))
            for a in info.get("albums") or []:
                from .bulk import album_id
                aid = album_id(c, a)
                if aid:  # (none for a smart album of that name: its search decides)
                    c.execute("INSERT OR IGNORE INTO album_files (album_id, file_id, source, added) VALUES (?, ?, 'workflow', ?)", (aid, file_id, time.time()))
            m = c.execute("SELECT source FROM marks WHERE file_id=?", (file_id,)).fetchone()
            if (not m or m["source"] == "workflow") and (info.get("rating") or info.get("favourite")):  # yours win
                c.execute("INSERT OR REPLACE INTO marks (file_id, rating, favorite, source, updated) VALUES (?,?,?, 'workflow', ?)",
                          (file_id, info.get("rating"), int(bool(info.get("favourite"))), time.time()))
    c.execute("UPDATE files SET meta=? WHERE id=?", (state, file_id))
    refresh_search(c, file_id)
    from . import characters
    characters.match_file(c, file_id)
    return state


def backfill_prompt_tags(db) -> int:
    """Prompt tags for files read before they existed (from the stored prompt: no file is read again)."""
    with db.read() as c:
        rows = c.execute("SELECT g.file_id, g.positive FROM generations g WHERE COALESCE(g.positive, '') <> ''"
                         " AND NOT EXISTS (SELECT 1 FROM prompt_tags p WHERE p.file_id = g.file_id)").fetchall()
    for i in range(0, len(rows), 500):
        with db.write() as c:
            c.executemany("INSERT INTO prompt_tags (file_id, tag) VALUES (?, ?)",
                          [(r["file_id"], t) for r in rows[i:i + 500] for t in prompt_tags(r["positive"])])
    return len(rows)


PARSER = "3"  # raised when recipe_parse.py understands workflows it didn't: those already in the index are read again


def reread_stored(db, stop=None) -> int:
    """ComfyUI workflows read before the parser knew their nodes, read again from the copy in the index (no file is
    opened, so a drive that's off doesn't matter), the newest first. It goes on where it was when the Gallery closed. -> how many changed."""
    keys = ("positive", "negative", "seed", "steps", "cfg", "sampler", "scheduler", "width", "height", "denoise", "clip_skip", "model")
    with db.read() as c:
        r = c.execute("SELECT value FROM library_meta WHERE key='parser'").fetchone()
        at = str(r[0]) if r else ""
        if at == PARSER:
            return 0
        below = int(at.split("@")[1]) if at.startswith(PARSER + "@") else 2 ** 62
    changed = 0
    while True:
        with db.read() as c:
            rows = c.execute("SELECT g.*, f.fp FROM generations g JOIN files f ON f.id=g.file_id WHERE g.source='comfyui' AND g.workflow IS NOT NULL"
                             " AND f.meta=1 AND g.file_id < ? ORDER BY g.file_id DESC LIMIT 50", (below,)).fetchall()
            uses = {r["file_id"]: [tuple(u) for u in c.execute("SELECT kind, name, file, hash, strength, clip FROM uses WHERE file_id=? ORDER BY rowid", (r["file_id"],))]
                    for r in rows}
        new = []
        for r in rows:
            try:
                comfy = json.loads(zlib.decompress(r["workflow"]))
                got = made({k: json.dumps(v) for k, v in comfy.items()})
                if not got or got.get("source") != "comfyui":
                    continue
                got["comfy"], got["info"] = comfy, json.loads(r["info"]) if r["info"] else None  # (what the file itself said: as it was read)
                now = [(u["kind"], u["name"], u.get("file"), u.get("hash"), u.get("strength"), u.get("clip")) for u in got["uses"]]
                if now != uses[r["file_id"]] or any((got.get(k) or None) != (r[k] or None) for k in keys):
                    new.append((r["file_id"], r["fp"], got))
            except Exception:  # (one that can't be: as it was)
                log.oops("Working out a prompt again")
                continue
        if rows:
            below = rows[-1]["file_id"]
        with db.write() as c:
            for fid, fp, got in new:
                if c.execute("SELECT 1 FROM files WHERE id=? AND meta=1 AND fp IS ?", (fid, fp)).fetchone():  # (not one that has changed meanwhile)
                    store(c, fid, got)
                    changed += 1
            c.execute("INSERT OR REPLACE INTO library_meta (key, value) VALUES ('parser', ?)", (f"{PARSER}@{below}" if rows else PARSER,))
        if not rows:
            break
        if stop and stop.wait(0.02):  # (closing; and room for everything else meanwhile)
            return changed
    if changed:
        from . import stacks
        stacks.soon(db)
    return changed


def workflow(db, file_id: int) -> dict | None:
    with db.read() as c:
        r = c.execute("SELECT workflow FROM generations WHERE file_id=?", (file_id,)).fetchone()
    return json.loads(zlib.decompress(r[0])) if r and r[0] else None


class MetaReader:
    """Reads new and changed files' metadata in the background, newest first."""

    def __init__(self, db):
        self.db = db
        self._wake = threading.Event()
        self._stop = threading.Event()
        self.read = 0
        self.failed = 0
        self._later = Later()

    def start(self) -> None:
        with self.db.write() as c:  # one more try for what couldn't be read last time, as thumbnails get: a drive that dropped out, a file locked
            c.execute("UPDATE files SET meta=0 WHERE meta=-1")
        threading.Thread(target=self._work, name="metadata", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def nudge(self) -> None:
        self._wake.set()

    def pending(self) -> int:
        with self.db.read() as c:
            return c.execute("SELECT COUNT(*) FROM files f JOIN folders d ON d.id=f.folder_id WHERE f.meta=0 AND f.missing=0 AND d.online=1" + self._later.leave_out()).fetchone()[0]

    def read_one(self, row) -> int:
        path = os.path.join(row["path"], row["rel"])
        try:
            got = parse(path, row["kind"])
            ok = True
        except Exception as ex:  # a file we can't read: marked, not fatal
            if (passing(ex) or not os.path.exists(path)) and self._later.again(row["id"], path):
                return 0  # (its drive gone, or locked: read when it's back, not marked as holding nothing)
            got, ok = None, False
            log.oops("Reading what made a file", ex)
        self._later.done(row["id"])
        if ok:
            try:
                with self.db.write() as c:
                    if "fp" in row.keys() and c.execute("SELECT 1 FROM files WHERE id=? AND fp IS NOT ?", (row["id"], row["fp"])).fetchone():
                        return 0  # (another picture there since it was read: that one is read next)
                    return store(c, row["id"], got)
            except Exception:  # what was read couldn't be stored: marked like a file we can't read (rolled back whole)
                log.oops("Storing what made a file")
        with self.db.write() as c:
            c.execute("UPDATE files SET meta=-1 WHERE id=?", (row["id"],))
            refresh_search(c, row["id"])  # unreadable, but still found by its name
            self.failed += 1
            return -1

    def _work(self) -> None:
        busy = False
        while not self._stop.is_set():
            with self.db.read() as c:
                rows = c.execute("SELECT f.id, f.rel, f.kind, f.fp, d.path FROM files f JOIN folders d ON d.id=f.folder_id"
                                 f" WHERE f.meta=0 AND f.missing=0 AND d.online=1{self._later.leave_out()} ORDER BY f.mtime DESC LIMIT 32").fetchall()
            if not rows:
                if busy:  # (all read: what made them is in the index now, so it's measured again if it has grown a lot,
                    busy = False  # and the batches are worked out again)
                    try:
                        self.db.analyze_if_grown()
                    except Exception:
                        log.oops("After reading what made the files")
                    from . import stacks
                    stacks.soon(self.db)
                self._wake.wait(5)
                self._wake.clear()
                continue
            busy = True
            for r in rows:
                if self._stop.is_set():
                    return
                try:
                    self.read_one(r)
                except Exception:  # (the database busy, say): this file waits for the next pass, the reader goes on
                    log.oops("Reading what made the files")
                    self._stop.wait(1)
                self.read += 1
