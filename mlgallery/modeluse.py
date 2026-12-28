"""What your pictures say about each model, for Model Librarian: `gallery_use.json` in its data folder, which it shows on
a model's card ("In 340 of your pictures, usually at 0.7") and before a model is archived or deleted.

Counts only: how many pictures, when the newest was made, and the strengths with their average rating. No picture names,
folders, prompts, tags or characters. Several libraries on this PC are counted together: each one's own counts are kept
in this PC's own folder (model_use), as only the open one can be counted. Settings turns it off, and the file goes.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import threading
import time

from . import VERSION, fileops, log
from .config import write_atomic
from .mllink import stem

FILE = "gallery_use.json"
PARTS = "model_use"
AT_MOST = 600   # seconds between two times it's written
LOOK = 15
STRENGTHS = 5
KINDS = {"checkpoint": "checkpoint", "unet": "checkpoint", "lora": "lora"}


def count(db) -> dict:
    """{kind: {key: {"n", "last", "s": {strength: [pictures, rated, sum of ratings]}}}} of the library's own pictures (not
    those in the Trash or gone; those on a drive that isn't connected do count)."""
    out: dict = {"checkpoint": {}, "lora": {}}
    uses = "FROM uses u JOIN files f ON f.id=u.file_id WHERE f.missing=0 AND u.kind IN ('checkpoint', 'unet', 'lora')"
    with db.hide(), db.read() as c:  # (never what's Private, shown or not)
        for r in c.execute(f"SELECT u.kind, COALESCE(u.file, u.name) AS file, COUNT(DISTINCT u.file_id) AS n, MAX(f.shot) AS last {uses} GROUP BY u.kind, 2"):
            key = stem(r["file"]).lower()
            if key:
                m = out[KINDS[r["kind"]]].setdefault(key, {"n": 0, "last": 0, "s": {}})
                m["n"] += r["n"]
                m["last"] = max(m["last"], int(r["last"] or 0))
        for r in c.execute("SELECT kind, file, s, COUNT(*) AS n, COUNT(m.rating) AS rated, SUM(m.rating) AS sum FROM"
                           f" (SELECT DISTINCT u.kind, COALESCE(u.file, u.name) AS file, u.file_id, ROUND(u.strength, 2) AS s {uses} AND u.strength IS NOT NULL) x"
                           " LEFT JOIN marks m ON m.file_id=x.file_id GROUP BY kind, file, s"):
            m = out[KINDS[r["kind"]]].get(stem(r["file"]).lower())
            if m:
                row = m["s"].setdefault(f"{r['s']:g}", [0, 0, 0])
                for i, v in enumerate((r["n"], r["rated"], r["sum"] or 0)):
                    row[i] += v
    return out


def together(parts: list[dict]) -> dict:
    """Several libraries' counts as gallery_use.json has them."""
    out: dict = {"lora": {}, "checkpoint": {}}
    for part in parts:
        for kind, models in out.items():
            for key, m in (part.get(kind) or {}).items():
                t = models.setdefault(key, {"n": 0, "last": 0, "s": {}})
                t["n"] += m["n"]
                t["last"] = max(t["last"], m["last"])
                for s, row in m["s"].items():
                    t["s"][s] = [a + b for a, b in zip(t["s"].get(s, (0, 0, 0)), row)]
    for models in out.values():
        for m in models.values():
            rows = sorted(m["s"].items(), key=lambda x: (-x[1][0], float(x[0])))[:STRENGTHS]
            m["s"] = [[float(s), n, round(total / rated, 1) if rated else None] for s, (n, rated, total) in rows]
    return out


def _load(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def part_of(home: str, data: str) -> str:
    """Where a library's own counts are kept on this PC."""
    me = os.path.normcase(os.path.abspath(data))
    return os.path.join(home, PARTS, hashlib.sha256(me.encode("utf-8")).hexdigest()[:16] + ".json")


class ModelUse:
    def __init__(self, lib):
        self.lib = lib
        self.wake = threading.Event()
        self._lock = threading.Lock()
        self._counted: int | None = None   # the index's version when it was last counted
        self._at: float | None = None
        self._dir: str | None = None
        self._must = False                 # something that can't wait, until it's written
        self._away = (0, 0)                # what was Private when it was last counted

    def _part(self) -> str:
        return part_of(self.lib.home, self.lib.data_dir)

    def _others(self) -> list[dict]:
        """The other libraries' counts. One whose index is gone is forgotten; one on a drive that isn't here isn't."""
        folder, out = os.path.join(self.lib.home, PARTS), []
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            p = os.path.join(folder, name)
            if not name.endswith(".json") or p == self._part():
                continue
            d = _load(p)
            data = d.get("data") if d else None
            if not isinstance(data, str) or not isinstance(d.get("models"), dict):
                continue
            if os.path.exists(os.path.splitdrive(data)[0] + os.sep) and not os.path.isfile(os.path.join(data, "library.db")):
                fileops.remove(p)
                continue
            out.append(d["models"])
        return out

    @staticmethod
    def _gone(folder) -> bool:
        """The file taken out of a data folder of Model Librarian's -> whether there was one."""
        try:
            if isinstance(folder, str) and os.path.isfile(os.path.join(folder, FILE)):
                fileops.remove(os.path.join(folder, FILE))
                return True
        except OSError:
            pass  # (a drive that went)
        return False

    def now(self) -> None:
        """Something that can't wait (a picture made Private, the setting): written at the next moment."""
        self._must = True
        self.wake.set()

    def _hidden(self) -> tuple:
        """What's Private, as (how many files, the sum of their ids): another one, and other pictures are."""
        if not self.lib.db.private:
            return 0, 0
        with self.lib.db.hide(), self.lib.db.read() as c:
            return tuple(c.execute("SELECT COUNT(*), COALESCE(SUM(file_id), 0) FROM temp.hidden").fetchone()) if self.lib.db.hiding else (0, 0)

    def write(self) -> bool:
        """Counts and writes it, when something changed since -> whether the file did."""
        with self._lock:
            d = self.lib.models.data_dir()
            self.lib.settings.fresh()  # (turned off in another Gallery on this PC)
            if not self.lib.settings.get("model_use"):
                self._counted, gone = None, False
                for p in glob.glob(os.path.join(glob.escape(os.path.join(self.lib.home, PARTS)), "*.json")):
                    part = _load(p) or {}
                    was_in = part.get("dir")  # (Model Librarian's folder may have been another one then)
                    gone = self._gone(was_in) or gone
                    if isinstance(was_in, str) and (os.path.isfile(os.path.join(was_in, FILE)) or not os.path.isdir(was_in)):
                        if "models" in part:  # (in use, or its drive is away: tried again until it's gone)
                            write_atomic(p, json.dumps({"dir": was_in}).encode("utf-8"))
                        continue
                    fileops.remove(p)
                self._must = False
                return self._gone(d) or gone
            if not d:
                return False
            path = os.path.join(d, FILE)
            version = self.lib.db.version
            must = self._must
            if version == self._counted and d == self._dir and not must:
                return False
            if self.lib.meta.pending() and not must:  # (still being read: a count now would say too little)
                return False
            self._must = False  # (asked again from here on: written again)
            try:
                return self._write(d, path, version)
            except BaseException:
                self._must = must or self._must
                raise

    def _write(self, d: str, path: str, version: int) -> bool:
        away = self._hidden()
        mine = count(self.lib.db)
        was_in = (_load(self._part()) or {}).get("dir")
        if isinstance(was_in, str) and os.path.normcase(was_in) != os.path.normcase(d):
            self._gone(was_in)  # (its counts would stay as they were for good)
        part = json.dumps({"data": self.lib.data_dir, "dir": d, "models": mine}, separators=(",", ":")).encode("utf-8")
        os.makedirs(os.path.dirname(self._part()), exist_ok=True)
        write_atomic(self._part(), part)
        models = together([mine, *self._others()])
        self._counted, self._dir, self._away = version, d, away
        was = _load(path)
        if not any(models.values()):  # (nothing made with a model here: nothing to say about any)
            if was is not None:
                fileops.remove(path)
            return was is not None
        if was and was.get("v") == 1 and was.get("models") == models:
            return False
        write_atomic(path, json.dumps({"v": 1, "at": int(time.time()), "gallery": VERSION, "models": models}, separators=(",", ":")).encode("utf-8"))
        return True

    def loop(self, stop: threading.Event) -> None:
        """While the Gallery is open: kept up to date, at most every ten minutes."""
        looked, failed = None, None
        while not stop.is_set():
            self.wake.wait(LOOK)
            self.wake.clear()
            if stop.is_set():
                return
            try:
                if failed is not None and time.monotonic() - failed < 60:
                    continue
                version = self.lib.db.version
                if self._counted is not None and version != looked:  # (a picture tagged, moved or put in an album that's Private: at once)
                    self._must, looked = self._must or self._hidden() != self._away, version
                if not self._must and self._at is not None and time.monotonic() - self._at < AT_MOST:
                    continue
                if self.write():
                    self._at = time.monotonic()
                failed = None
            except Exception:
                log.oops("Telling Model Librarian what your pictures use")
                self._at = failed = time.monotonic()
