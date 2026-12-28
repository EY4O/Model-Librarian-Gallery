"""Thumbnails: WebP files in the data folder, named by the file's fingerprint (a moved file keeps its
thumbnail; two copies of one picture share one). The short side is the size asked for, so they fill square
tiles without being stretched. Videos get a poster frame from ffmpeg when it's there.

Made in the background, newest first (what you see first), and on demand for a tile that's on screen.
"""
from __future__ import annotations

import io
import math
import os
import shutil
import subprocess
import threading
import time

from . import log, pics, scan

BG = (27, 28, 33)  # transparent parts are shown on the grid's own colour
MAX_RATIO = 4      # a very long image is cropped to 4:1 around its middle, not shrunk to a sliver
ABSENT_WAIT = 300  # seconds before a file that wasn't there is tried again (a rescan marks it missing meanwhile)
VIEW_PX = 3840     # the long side of what the viewer shows for a picture the window can't show itself
SHARPER = (512, 768)  # the other sizes a tile may ask for, made as they're needed (server.thumb)
NOT_IN_BROWSER = (".heic", ".heif", ".tif", ".tiff")  # pictures Edge WebView2 can't show: the viewer gets display()


_N, _K = 32, 8
_COS = [[math.cos((2 * x + 1) * u * math.pi / (2 * _N)) for x in range(_N)] for u in range(_K)]


def phash(im) -> str:
    """A 64-bit fingerprint of what a picture looks like (perceptual hash: the lowest 8x8 frequencies of a 32x32
    grey copy, each above or below their median). The same picture saved again - another format, size or quality -
    lands within a few bits; different pictures are far apart. The DCT is done in two passes (rows, then columns)."""
    from PIL import Image
    g = im.convert("L").resize((_N, _N), Image.LANCZOS)
    px = g.tobytes()  # one byte per pixel
    rows = [[sum(_COS[u][x] * px[y * _N + x] for x in range(_N)) for u in range(_K)] for y in range(_N)]
    coef = [sum(_COS[v][y] * rows[y][u] for y in range(_N)) for v in range(_K) for u in range(_K)]
    med = sorted(coef[1:])[(len(coef) - 1) // 2]  # the first (the average brightness) left out of the median
    bits = 0
    for c in coef:
        bits = (bits << 1) | (c > med)
    return f"{bits:016x}"


def look(im) -> bytes:
    """What a picture looks like at a glance, for Find similar (similar.py): its colours as a 4 x 4 grid, each cell's
    average in CIE Lab, one byte for each of L, a and b (48 bytes). Pictures laid out alike in like colours are close."""
    from PIL import Image
    from .colors import lab
    small = im.convert("RGB").resize((4, 4), Image.BOX)
    out = bytearray()
    raw = small.tobytes()  # (RGB: 3 bytes a cell)
    for i in range(0, 48, 3):
        px = raw[i:i + 3]
        L, a, b = lab(px)
        out += bytes((max(0, min(255, round(L * 2.55))), max(0, min(255, round(a + 128))), max(0, min(255, round(b + 128)))))
    return bytes(out)


def key(row) -> str:
    """What a file's thumbnails are kept under: its fingerprint, so copies share them. One that may be uncompressed can have
    another picture's fingerprint (scan.PLAIN): its own."""
    if (row["size"] or 0) > scan.CHUNK and os.path.splitext(row["rel"])[1].lower() in scan.PLAIN:
        return f"{row['fp']}-{row['id']}-{int(row['mtime'] or 0)}"
    return row["fp"]


def cache_path(thumb_dir: str, fp: str, size: int) -> str:
    return os.path.join(thumb_dir, fp[:2], f"{fp}_{size}.webp")


def _fit(im, size: int):
    from PIL import Image
    w, h = im.size
    short = min(w, h)
    if short <= 0:
        raise ValueError("empty image")
    scale = min(1.0, size / short)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    im = im.resize((nw, nh), Image.LANCZOS) if scale < 1 else im
    # a panorama or a long strip: the middle part, at most MAX_RATIO long
    if nw > nh * MAX_RATIO:
        x = (nw - nh * MAX_RATIO) // 2
        im = im.crop((x, 0, x + nh * MAX_RATIO, nh))
    elif nh > nw * MAX_RATIO:
        y = (nh - nw * MAX_RATIO) // 2
        im = im.crop((0, y, nw, y + nw * MAX_RATIO))
    return im


def _flatten(im):
    from PIL import Image
    if im.mode.startswith("I"):  # a 16- or 32-bit grey scan: scaled down to 8 bits by its own range (clipped, it'd be white)
        im = im.convert("I")
        lo, hi = im.getextrema()
        span = max(1, hi - lo)
        return im.point(lambda v: (v - lo) * 255 / span).convert("L").convert("RGB")
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, BG)
        bg.paste(im, mask=im.split()[-1])
        return bg
    return im.convert("RGB")


def _profile(im) -> bytes | None:
    """Its colour profile, when it still fits what _flatten makes of it (an iPhone's P3; not a printer's CMYK)."""
    return im.info.get("icc_profile") if im.mode in ("RGB", "RGBA", "P") else None


def image_thumb(path: str, size: int) -> bytes:
    from PIL import ImageOps
    with pics.open(path) as im:
        im.seek(0)  # an animation: its first frame
        im.draft("RGB", (size * 2, size * 2))  # JPEG: decode at a smaller scale (much faster)
        with pics.room(im):
            im = ImageOps.exif_transpose(im)
            im = _fit(_flatten(im), size)
    out = io.BytesIO()
    im.save(out, "WEBP", quality=80, method=4)
    return out.getvalue()


def jpeg_copy(path: str) -> bytes:
    """A HEIC or TIFF as a full-size JPEG, for a phone's photos (which may not take the file itself): turned upright,
    its colour profile and its EXIF (when it was taken, where) kept."""
    from PIL import Image, ImageOps
    with pics.open(path) as im, pics.room(im):
        im.seek(0)
        src, icc = im.getexif(), _profile(im)  # (read first: turned upright, a TIFF has none left)
        im = _flatten(ImageOps.exif_transpose(im))
    # what describes the picture, not how a TIFF lays it out; upright now, so no orientation (it'd be turned twice)
    exif = Image.Exif()
    for tag in (0x010E, 0x010F, 0x0110, 0x0131, 0x0132, 0x013B, 0x8298):  # description, make, model, software, date, artist, copyright
        if tag in src:
            exif[tag] = src[tag]
    for ifd in (0x8769, 0x8825):  # when it was taken and how, where
        exif.get_ifd(ifd).update({k: v for k, v in src.get_ifd(ifd).items() if k not in (0x927C, 0xA005)})  # (no maker note, no pointer)
    out = io.BytesIO()
    try:
        im.save(out, "JPEG", quality=92, exif=exif.tobytes(), icc_profile=icc)
    except ValueError:  # (more than a JPEG's EXIF holds: the picture without it)
        out = io.BytesIO()
        im.save(out, "JPEG", quality=92, icc_profile=icc)
    return out.getvalue()


def find_ffmpeg(configured: str = "") -> str | None:
    """The ffmpeg set in Settings, else the portable package's own (MLG_FFMPEG), else the one on PATH."""
    for p in (configured, os.environ.get("MLG_FFMPEG", "")):
        if p and os.path.isfile(p):
            return p
    return shutil.which("ffmpeg")


def video_probe(ffmpeg: str, path: str) -> dict:
    """Width, height and duration from ffprobe (next to ffmpeg), or {} without it."""
    probe = os.path.join(os.path.dirname(ffmpeg), "ffprobe" + (os.path.splitext(ffmpeg)[1] or (".exe" if os.name == "nt" else "")))  # (its own kind: ffmpeg.exe, ffprobe.exe)
    if not os.path.isfile(probe):
        probe = shutil.which("ffprobe")
    if not probe:
        return {}
    try:
        r = subprocess.run([probe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                            "-of", "default=noprint_wrappers=1", path], capture_output=True, timeout=30, **_hidden())
        out = dict(line.split("=", 1) for line in r.stdout.decode(errors="replace").splitlines() if "=" in line)
        return {"width": int(out["width"]) if out.get("width", "").isdigit() else None,
                "height": int(out["height"]) if out.get("height", "").isdigit() else None,
                "duration": float(out["duration"]) if _num(out.get("duration")) else None}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def _num(v) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def _hidden() -> dict:
    """No console window flashing up for each video (Windows)."""
    return {"creationflags": 0x08000000} if os.name == "nt" else {}


def video_thumb(ffmpeg: str, path: str, size: int, at: float = 1.0) -> bytes:
    """A frame `at` seconds in (or the first one for a very short clip), as a WebP thumbnail."""
    for t in (at, 0.0):
        r = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1",
                            "-vf", f"scale='if(lt(iw,ih),{size},-2)':'if(lt(iw,ih),-2,{size})'", "-f", "image2pipe", "-vcodec", "png", "-"],
                           capture_output=True, timeout=60, **_hidden())
        if r.returncode == 0 and r.stdout:
            with pics.open(io.BytesIO(r.stdout)) as im:
                im = _fit(_flatten(im), size)
            out = io.BytesIO()
            im.save(out, "WEBP", quality=80, method=4)
            return out.getvalue()
    raise ValueError("ffmpeg made no frame")


class Thumbnails:
    """Makes thumbnails in the background (a few at a time, newest files first) and on demand."""

    def __init__(self, db, thumb_dir: str, settings):
        self.db, self.dir, self.settings = db, thumb_dir, settings
        self._claimed: set[int] = set()
        self._absent: dict[int, float] = {}  # files that weren't there when tried -> when to try again
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.made = 0
        self.failed = 0

    # ---------------------------------------------------------------- one file
    def make(self, row, size: int | None = None) -> int:
        """Make the thumbnail for a files row (at the thumbnail size, or this one). -> its thumb state (1 made,
        -1 failed, -2 a video without ffmpeg, -3 a picture over the size opened (pics.LIMIT))."""
        size = size or int(self.settings.get("thumb_size"))
        dest = cache_path(self.dir, key(row), size)
        if os.path.isfile(dest):
            return 1
        keys = row.keys()
        rel = row["trash_rel"] if "missing" in keys and row["missing"] == 2 and row["trash_rel"] else row["rel"]
        full = os.path.join(row["path"], *rel.split("/"))
        if not os.path.isfile(full):
            return 0  # moved or put in the Trash meanwhile: made when it's next asked for, not marked failed
        extra = {}
        try:
            if row["kind"] == "video":
                ffmpeg = find_ffmpeg(self.settings.get("ffmpeg"))
                if not ffmpeg:
                    return -2
                extra = video_probe(ffmpeg, full)
                dur = extra.get("duration") or 0
                data = video_thumb(ffmpeg, full, size, at=min(1.0, dur / 3) if dur else 1.0)
            else:
                data = image_thumb(full, size)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + f".{threading.get_ident()}.tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, dest)
        except pics.TooBig:
            return -3
        except Exception:
            log.oops("Making a thumbnail")
            return -1
        finally:
            if extra:
                with self.db.write() as c:
                    c.execute("UPDATE files SET width=COALESCE(?, width), height=COALESCE(?, height), duration=COALESCE(?, duration) WHERE id=?",
                              (extra.get("width"), extra.get("height"), extra.get("duration"), row["id"]))
        return 1

    def get(self, file_id: int, size: int | None = None) -> str | None:
        """The thumbnail file for a file id, made now if it isn't yet. None if it can't be made
        (one that failed before isn't tried again on every scroll: the next start, or a rescan of a changed file, tries again).
        A size other than the thumbnail size (sharper tiles, made as they're asked for) leaves the file's state alone."""
        row = self._row(file_id)
        if not row or not row["fp"] or row["thumb"] < 0:
            return None
        if size and size != int(self.settings.get("thumb_size")):
            dest = cache_path(self.dir, key(row), size)
            return dest if os.path.isfile(dest) or self.make(row, size) == 1 else None
        size = int(self.settings.get("thumb_size"))
        dest = cache_path(self.dir, key(row), size)
        if os.path.isfile(dest):
            if row["thumb"] != 1:  # another file (a copy) made it: this one has it too now
                self._record([(1, row["id"])])
            return dest
        state = self.make(row)
        self._record([(state, row["id"])])
        return dest if state == 1 else None

    def display(self, file_id: int) -> str | None:
        """For a picture the window can't show itself (HEIC, TIFF): a large JPEG of it to show instead, made once
        and kept with the thumbnails (by fingerprint, so an edited file gets a new one)."""
        row = self._row(file_id)
        if not row or not row["fp"]:
            return None
        dest = os.path.join(self.dir, row["fp"][:2], f"{key(row)}_view.jpg")
        for made in (dest, dest[:-4] + ".webp"):  # (a WebP before 1.38.3: a JPEG is made ten times as fast)
            if os.path.isfile(made):
                return made
        rel = row["trash_rel"] if row["missing"] == 2 and row["trash_rel"] else row["rel"]
        try:
            from PIL import Image, ImageOps
            with pics.open(os.path.join(row["path"], *rel.split("/"))) as im, pics.room(im):
                im.seek(0)
                icc = _profile(im)
                im = _flatten(ImageOps.exif_transpose(im))
                im.thumbnail((VIEW_PX, VIEW_PX), Image.LANCZOS)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + f".{threading.get_ident()}.tmp"
            im.save(tmp, "JPEG", quality=92, icc_profile=icc)
            os.replace(tmp, dest)
        except Exception:
            log.oops("Making a picture the window can show")
            return None
        return dest

    def _row(self, file_id: int):
        with self.db.read() as c:
            return c.execute("SELECT f.id, f.rel, f.kind, f.fp, f.size, f.mtime, f.thumb, f.missing, f.trash_rel, d.path FROM files f JOIN folders d ON d.id=f.folder_id WHERE f.id=?",
                             (file_id,)).fetchone()

    def _record(self, results: list[tuple[int, int]]) -> None:
        results = [r for r in results if r[0] != 0]  # (0: the file wasn't there; nothing to write, and a write makes every cached count stale)
        if not results:
            return
        with self.db.write() as c:
            c.executemany("UPDATE files SET thumb=? WHERE id=?", results)
        self._fingerprint([fid for state, fid in results if state == 1])
        for state, _ in results:
            if state == 1:
                self.made += 1
            elif state in (-1, -3):
                self.failed += 1

    # ---------------------------------------------------------------- the background
    def start(self) -> None:
        with self.db.write() as c:
            # one more try for what failed last time: a file still syncing (OneDrive) or locked then is fine now,
            # and a truly broken one just fails again, once per start
            c.execute("UPDATE files SET thumb=0 WHERE thumb=-1")
            if find_ffmpeg(self.settings.get("ffmpeg")):  # ffmpeg installed since: the videos waiting for it get their posters
                c.execute("UPDATE files SET thumb=0 WHERE thumb=-2")
        n = max(1, int(self.settings.get("thumb_workers")))
        for i in range(n):
            t = threading.Thread(target=self._work, name=f"thumbs-{i}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def nudge(self) -> None:
        """New files are in the index: get on with them."""
        self._wake.set()

    def _next(self, limit: int = 16) -> list:
        with self._lock:
            now = time.time()
            for i in [i for i, until in self._absent.items() if until <= now]:
                del self._absent[i]
            with self.db.read() as c:
                rows = c.execute("SELECT f.id, f.rel, f.kind, f.fp, f.size, f.mtime, d.path FROM files f JOIN folders d ON d.id=f.folder_id"
                                 " WHERE f.thumb=0 AND f.missing=0 AND d.online=1 AND f.fp IS NOT NULL ORDER BY f.mtime DESC LIMIT ?",
                                 (limit + len(self._claimed) + len(self._absent),)).fetchall()
            mine = [r for r in rows if r["id"] not in self._claimed and r["id"] not in self._absent][:limit]
            self._claimed.update(r["id"] for r in mine)
            return mine

    def _work(self) -> None:
        while not self._stop.is_set():
            rows = self._next()
            if not rows:
                self._wake.wait(5)
                self._wake.clear()
                continue
            results = []
            for r in rows:
                if self._stop.is_set():
                    break
                state = self.make(r)
                if state == 0:  # not there (deleted while the Gallery was closed, say): left till a scan says it's gone, not tried again at once
                    with self._lock:
                        self._absent[r["id"]] = time.time() + ABSENT_WAIT
                results.append((state, r["id"]))
                if len(results) >= 8:
                    self._record(results)
                    results = []
            self._record(results)
            with self._lock:
                self._claimed.difference_update(r["id"] for r in rows)
            time.sleep(0)

    def _fingerprint(self, ids: list[int]) -> None:
        """The picture fingerprint and the colour set of files whose thumbnail exists (read from the small
        thumbnail: quick). A file brought in from Eagle already has Eagle's colours."""
        if not ids:
            return
        from . import colors
        size = int(self.settings.get("thumb_size"))
        with self.db.read() as c:
            rows = c.execute(f"SELECT id, rel, fp, size, mtime, phash, look, colors FROM files WHERE id IN ({','.join('?' * len(ids))})"
                             " AND (phash IS NULL OR look IS NULL OR colors=0)", ids).fetchall()
        hashes, looks, sets = [], [], []
        for r in rows:
            try:
                with pics.open(cache_path(self.dir, key(r), size)) as im:
                    if r["phash"] is None:
                        hashes.append((phash(im), r["id"], r["fp"]))
                    if r["look"] is None:
                        looks.append((look(im), r["id"], r["fp"]))
                    if not r["colors"]:
                        sets.append((r["id"], r["fp"], colors.palette(im)))
            except (OSError, ValueError):
                continue
        if hashes or looks or sets:
            with self.db.write() as c:
                # only for the picture they were worked out from: a file that changed meanwhile gets its own
                c.executemany("UPDATE files SET phash=? WHERE id=? AND fp=?", hashes)
                c.executemany("UPDATE files SET look=? WHERE id=? AND fp=?", looks)
                for fid, fp, pal in sets:
                    if c.execute("SELECT 1 FROM files WHERE id=? AND fp=?", (fid, fp)).fetchone():
                        colors.store(c, fid, pal)

    def backfill_fingerprints(self) -> None:
        """Fingerprints, looks and colour sets for files that had thumbnails before those existed."""
        todo = "thumb=1 AND (phash IS NULL OR look IS NULL OR colors=0) AND missing=0"
        while not self._stop.is_set():
            with self.db.read() as c:
                ids = [r[0] for r in c.execute(f"SELECT id FROM files WHERE {todo} LIMIT 200")]
            if not ids:
                return
            before = len(ids)
            self._fingerprint(ids)
            with self.db.read() as c:
                left = c.execute(f"SELECT COUNT(*) FROM files WHERE id IN ({','.join('?' * len(ids))}) AND {todo}", ids).fetchone()[0]
            if left == before:  # thumbnails gone from the cache: they'll get one when the thumbnail is made again
                with self.db.write() as c:
                    c.executemany("UPDATE files SET thumb=0 WHERE id=?", [(i,) for i in ids])
                return

    def pending(self) -> int:
        with self.db.read() as c:
            return c.execute("SELECT COUNT(*) FROM files f JOIN folders d ON d.id=f.folder_id WHERE f.thumb=0 AND f.missing=0 AND d.online=1").fetchone()[0]
