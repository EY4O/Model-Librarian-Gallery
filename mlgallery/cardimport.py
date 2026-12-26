"""Import from a camera card, or a phone or camera that shows up as a drive (its DCIM folder), or any folder.

- Cards are found by their DCIM folder on the removable drives (Windows); any other folder can be picked instead.
  A phone that only shows up as a portable device (MTP, as most do over USB, and every iPhone) has no drive letter:
  copy its pictures to a folder first, or use its card.
- What's on it is copied into one of your library folders, laid out by the day (or month) each was taken
  ("2026/2026-12-18"), its date from EXIF or the recorded date, else from its name or the file's own date.
- What the library already has (the same file, by fingerprint, anywhere in it) isn't copied again, so a card can be
  imported again after more shots. A name taken in the folder gets a number; nothing there is replaced.
- Each copy is checked against the original before it counts. Nothing on the card is changed or deleted.
- What couldn't be read, shots of kinds the Gallery doesn't show (raw files, a camcorder's .MTS), and ones in hidden
  folders or empty, are said: the card isn't to be wiped believing it's all here.
"""
from __future__ import annotations

import json
import os
import threading
import time

from . import dates, fileops, log, moves, scan
from .config import write_atomic
from .db import whole
from .thumbs import find_ffmpeg

LAYOUTS = {"day": "%Y/%Y-%m-%d", "month": "%Y/%Y-%m", "none": ""}
SKIP_DIRS = {".thumbnails", ".trashed", ".trash", ".trashes", ".globaltrash", ".spotlight-v100", ".fseventsd", "$recycle.bin", "system volume information",
             ".mlg-trash"}


# what cameras and phones save that the Gallery doesn't show, so an import leaves behind
OTHER = {".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".dng", ".raf", ".orf", ".ori", ".rw2", ".rwl", ".pef", ".srw", ".x3f", ".3fr",
         ".fff", ".iiq", ".erf", ".mrw", ".gpr", ".mts", ".m2ts", ".mpg", ".mpeg", ".mxf", ".braw", ".r3d", ".insv", ".insp", ".360", ".wmv", ".jxl", ".hif",
         ".wav", ".mp3", ".m4a", ".aac", ".amr", ".jfif", ".jpe", ".mpo", ".heics", ".jp2", ".psd", ".mod", ".tod", ".vob"}


class ImportError_(Exception):
    pass


def _removable_drives() -> list[str]:
    if "MLG_CARD_ROOTS" in os.environ:  # (these instead of the PC's own: the tests)
        return [p for p in os.environ["MLG_CARD_ROOTS"].split(os.pathsep) if p]
    if os.name != "nt":
        roots = []
        for base in ("/Volumes", "/media", "/run/media"):
            if os.path.isdir(base):
                for n in os.listdir(base):
                    p = os.path.join(base, n)
                    roots += [p] + ([os.path.join(p, m) for m in os.listdir(p)] if base != "/Volumes" and os.path.isdir(p) else [])
        return roots
    import ctypes
    k32 = ctypes.windll.kernel32
    mask = k32.GetLogicalDrives()
    out = []
    for i in range(26):
        if mask & (1 << i):
            root = f"{chr(65 + i)}:\\"
            if k32.GetDriveTypeW(ctypes.c_wchar_p(root)) == 2:  # DRIVE_REMOVABLE (a card reader, a camera, a phone as a drive)
                out.append(root)
    return out


def _label(root: str) -> str:
    if os.name != "nt":
        return os.path.basename(root.rstrip("/")) or root
    import ctypes
    buf = ctypes.create_unicode_buffer(261)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(root), buf, 261, None, None, None, None, 0)
    return buf.value if ok and buf.value else "Removable drive"


_seen = {"at": 0.0, "cards": []}


def cards(fresh: bool = False) -> list[dict]:
    """The cards in now: [{path (its DCIM), drive, label}] (looked for at most every 3 s)."""
    if not fresh and time.time() - _seen["at"] < 3:
        return _seen["cards"]
    out = []
    try:
        for root in _removable_drives():
            dcim = os.path.join(root, "DCIM")
            if os.path.isdir(dcim):
                out.append({"path": dcim, "drive": root, "label": _label(root)})
    except OSError:
        pass
    _seen.update(at=time.time(), cards=out)
    return out


def media(src: str, unread: list | None = None, other: dict | None = None, skipped: dict | None = None) -> list[tuple[str, int, float]]:
    """The pictures and videos under src: [(path, size, mtime)], in name order. unread: a list given here gets what
    couldn't be looked at ({name, error}); other: a dict, how many there are of each kind the Gallery doesn't show;
    skipped: a dict, how many pictures and videos are in hidden folders, and are empty."""
    out = []

    def skip(why: str) -> None:
        if skipped is not None:
            skipped[why] = skipped.get(why, 0) + 1

    def bad(ex: OSError, path: str) -> None:
        if unread is not None:
            unread.append({"name": os.path.basename(path) or path, "error": ex.strerror or str(ex)})
    for d, dirs, names in os.walk(src, onerror=lambda ex: bad(ex, ex.filename or src)):
        dirs[:] = sorted(x for x in dirs if x.lower() not in SKIP_DIRS)
        hidden = any(x.startswith(".") for x in os.path.relpath(d, src).split(os.sep) if x != ".")
        for n in sorted(names):
            if scan.mac_extra(os.path.join(d, n)):
                continue
            if not scan.kind_of(n):
                ext = os.path.splitext(n)[1].lower()
                if other is not None and ext in OTHER:
                    other[ext] = other.get(ext, 0) + 1
                continue
            if hidden:
                skip("hidden")
                continue
            p = os.path.join(d, n)
            try:
                st = os.stat(p)
            except OSError as ex:
                bad(ex, p)
                continue
            if st.st_size:
                out.append((p, st.st_size, st.st_mtime))
            else:
                skip("empty")
    return out


@whole
def plan(db, settings, src: str, layout: str, limit: int | None = None) -> dict:
    """What an import would do: {items: [{path, size, mtime, sub, fp}], count, size, already, example, unread: [{name, error}], other: {".cr3": n}, skipped: {"hidden": n, "empty": n}}."""
    if layout not in LAYOUTS:
        raise ImportError_("Lay them out by day, by month, or all in one folder.")
    if not src or not os.path.isdir(src):
        raise ImportError_("That card or folder isn't there (taken out?).")
    unread, other, skipped = [], {}, {}
    found = media(src, unread, other, skipped)
    fps = []
    for p, size, _ in found:
        try:
            fps.append(scan.fingerprint(p, size))
        except OSError as ex:
            fps.append(None)
            unread.append({"name": os.path.basename(p), "error": ex.strerror or str(ex)})
    if not os.path.isdir(src):
        raise ImportError_("That card or folder went away while it was being looked through. Put it back in and try again.")
    have: dict[str, list[str]] = {}  # fingerprint -> where the files with it are
    with db.read() as c:
        wanted = [f for f in fps if f]
        for k in range(0, len(wanted), 500):
            part = wanted[k:k + 500]
            for r in c.execute("SELECT f.fp, f.rel, f.missing, f.trash_rel, d.path FROM files f JOIN folders d ON d.id=f.folder_id"
                               f" WHERE f.missing IN (0, 2, {scan.PAIRED}) AND f.fp IN ({','.join('?' * len(part))})", part):
                have.setdefault(r["fp"], []).append(os.path.join(r["path"], *(r["trash_rel"] if r["missing"] == 2 and r["trash_rel"] else r["rel"]).split("/")))
    ffmpeg = find_ffmpeg(settings.get("ffmpeg"))
    items, already = [], 0
    for (p, size, mtime), fp in zip(found, fps):
        if fp is None:
            continue
        if any(scan.same(p, q) for q in have.get(fp, ())):
            already += 1
            continue
        have.setdefault(fp, []).append(p)  # (the same shot twice on the card: once)
        sub = ""
        if LAYOUTS[layout]:
            name = os.path.basename(p)
            when = dates.taken(p, scan.kind_of(name), dates.from_name(name, mtime), ffmpeg) or mtime
            sub = time.strftime(LAYOUTS[layout], time.localtime(when))
        items.append({"path": p, "size": size, "mtime": mtime, "sub": sub, "fp": fp})
        if limit and len(items) >= limit:
            break
    return {"items": items, "count": len(items), "size": sum(i["size"] for i in items), "already": already, "unread": unread, "other": other, "skipped": skipped,
            "example": (items[0]["sub"] + "/" if items and items[0]["sub"] else "") + os.path.basename(items[0]["path"]) if items else None}


def _copy_checked(src: str, dest_dir: str, name: str, size: int, fp: str, on_part=lambda path: None) -> str | None:
    """Copy src into dest_dir as name (or "name (2)"...), checked. -> the name it got, or None: the same file's there.
    on_part(path): the unfinished file it's about to write."""
    os.makedirs(dest_dir, exist_ok=True)
    stem, ext = os.path.splitext(name)
    for n in range(1, 1000):
        cand = name if n == 1 else f"{stem} ({n}){ext}"
        dest = os.path.join(dest_dir, cand)
        if os.path.exists(dest):
            try:
                if os.path.getsize(dest) == size and scan.fingerprint(dest, size) == fp and scan.same(src, dest):
                    return None  # (there already, from an import the library hasn't indexed yet)
            except OSError:
                pass
            continue
        tmp = dest + ".mlg-part"
        on_part(tmp)
        if not fileops.copy_checked(src, tmp):
            raise OSError(f"the copy of {name} didn't match the original")
        try:
            moves.rename(tmp, dest)  # (never over a file that appeared meanwhile)
        except FileExistsError:
            fileops.remove(tmp)
            continue
        return cand
    raise OSError(f"no free name for {name}")


class Job:
    """One import at a time, in the background; the window asks how it's going."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state: dict = {"state": "idle"}
        self._stop = threading.Event()
        self._note = None  # where it's written down how far this one is, till it ends (import.json in the data folder)

    def busy(self) -> str | None:
        """What to say to whoever is about to end the Gallery, while one runs."""
        with self.lock:
            s = self.state
            if s.get("state") not in ("planning", "running"):
                return None
            return f"An import is running ({s['done']:,} of {s['total']:,} files)." if s.get("total") else "An import is running."

    def was_cut_short(self, data_dir: str) -> None:
        """An import that the Gallery ended in the middle of (closed, or the PC went off): its half-written file goes, and the
        window says how far it came, until it's been said (stop())."""
        self._note = os.path.join(data_dir, "import.json")
        try:
            with open(self._note, encoding="utf-8") as f:
                was = json.load(f)
            part = was.get("part")
            if isinstance(part, str) and part.endswith(".mlg-part") and os.path.isfile(part):
                fileops.remove(part)
            with self.lock:
                self.state = {"state": "cut", "failed": [], **{k: was[k] for k in ("src", "dest", "done", "total")}}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as ex:
            log.oops("Reading how far an import came", ex)
            self._write_down(None)

    def _write_down(self, part: str | None) -> None:
        if not self._note:
            return
        try:
            if part is None:
                if os.path.exists(self._note):
                    os.remove(self._note)
            else:
                with self.lock:
                    now = {k: self.state.get(k) for k in ("src", "dest", "done", "total")}
                write_atomic(self._note, json.dumps({**now, "part": part}).encode())
        except OSError as ex:
            log.oops("Writing down how far an import is", ex)

    def status(self) -> dict:
        with self.lock:
            return dict(self.state, failed=list(self.state.get("failed", [])))

    def stop(self) -> None:
        self._stop.set()
        with self.lock:
            told = self.state.get("state") == "cut"
            if told:
                self.state = {"state": "idle"}
        if told:
            self._write_down(None)

    def start(self, lib, src: str, folder_id: int, layout: str) -> dict:
        folder = next((f for f in lib.folders() if f["id"] == int(folder_id)), None)
        if not folder:
            raise ImportError_("Which of your library folders should they go in?")
        if not folder.get("online", True) or not os.path.isdir(folder["path"]):
            raise ImportError_(f"{folder['path']} isn't reachable right now.")
        if os.path.normcase(os.path.abspath(src)).startswith(os.path.normcase(os.path.abspath(folder["path"])) + os.sep):
            raise ImportError_("That folder is inside the library folder already.")
        with self.lock:
            if self.state.get("state") in ("planning", "running"):
                raise ImportError_("An import is running: wait for it, or stop it.")
            self._stop.clear()
            self._note = os.path.join(lib.data_dir, "import.json")
            self.state = {"state": "planning", "done": 0, "total": 0, "copied": 0, "already": 0, "failed": [], "dest": folder["path"], "src": src}
        threading.Thread(target=self._run, args=(lib, src, folder, layout), name="import", daemon=True).start()
        return self.status()

    def _run(self, lib, src, folder, layout) -> None:
        try:
            self._import(lib, src, folder, layout)
        except Exception as ex:  # (the index couldn't be written, say: said, and not left as if it were still running)
            log.oops("Importing", ex)
            with self.lock:
                self.state.update(state="failed", error=str(ex) or type(ex).__name__)
            self._write_down(None)

    def _import(self, lib, src, folder, layout) -> None:
        try:
            p = plan(lib.db, lib.settings, src, layout)
        except (ImportError_, OSError) as ex:
            with self.lock:
                self.state.update(state="failed", error=str(ex))
            return
        with self.lock:
            self.state.update(state="running", total=p["count"], already=p["already"], failed=list(p["unread"]), other=p["other"], skipped=p["skipped"])
        rels: list[str] = []

        def index():
            if rels:
                scan.index_files(lib.db, folder, list(rels))
                rels.clear()
        for it in p["items"]:
            if self._stop.is_set():
                break
            name = os.path.basename(it["path"])
            err = got = None
            try:
                got = _copy_checked(it["path"], os.path.join(folder["path"], *it["sub"].split("/")) if it["sub"] else folder["path"], name, it["size"], it["fp"], self._write_down)
            except OSError as ex:
                err = str(ex.strerror or ex) if isinstance(ex, OSError) and ex.strerror else str(ex)
            with self.lock:
                self.state["done"] += 1
                if err:
                    self.state["failed"].append({"name": name, "error": err})
                elif got:
                    self.state["copied"] += 1
                else:
                    self.state["already"] += 1
            if got:
                rels.append(f"{it['sub']}/{got}" if it["sub"] else got)
                if len(rels) >= 50:
                    index()  # (they show up as they come in)
        self._write_down(None)
        try:
            index()
        except Exception as ex:  # (indexed later by the watcher or a rescan anyway)
            log.oops("Taking in an import", ex)
            with self.lock:
                self.state["failed"].append({"name": "", "error": f"indexing: {ex}"})
        with self.lock:
            self.state["state"] = "stopped" if self._stop.is_set() else "done"
