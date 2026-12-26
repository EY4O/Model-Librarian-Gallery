"""Export: copies of the selected files in a folder you pick, as they are, or made smaller and/or in another format,
with what made them kept or taken out. The files in the library are only read.

- As they are (the original format, full size, metadata kept): the file itself is copied, byte for byte.
- Otherwise each picture is drawn again (turned as it's shown), made smaller to the longest side asked for (never
  larger), and saved as JPEG, PNG or WebP (or its own format). Keeping what made it carries the prompt and workflow
  across formats the way the readers find them: PNG text chunks; in a JPEG or WebP, A1111's parameters as the EXIF
  UserComment and ComfyUI's prompt and workflow as "prompt:" and "workflow:" in EXIF (as ComfyUI's own WebP saves
  do), with the camera's EXIF (the date taken and the like). A JPEG holds 64 KB of EXIF: a workflow too large for it
  is left out, and said so. Taking it out leaves only the colour profile.
- Videos are copied as they are. A name already taken in the folder gets a number, "name (2).jpg": nothing there
  is replaced. Each copy keeps the original's date.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import threading

from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo

from . import moves, pics

FORMATS = {"original": None, "jpeg": ("JPEG", ".jpg"), "png": ("PNG", ".png"), "webp": ("WEBP", ".webp")}
OWN = {".png": ("PNG", ".png"), ".jpg": ("JPEG", ".jpg"), ".jpeg": ("JPEG", ".jpeg"), ".webp": ("WEBP", ".webp")}  # others become PNG
JPEG_EXIF = 65_000  # what one JPEG APP1 segment holds, about
TEXT_KEYS = ("parameters", "prompt", "workflow", "Comment", "Description", "invokeai_metadata", "sd-metadata", "Software", "Source", "Title", "mlgallery")


class ExportError(Exception):
    pass


def _free(dest_dir: str, name: str, taken: set) -> str:
    stem, ext = os.path.splitext(name)
    n = 1
    while True:
        cand = name if n == 1 else f"{stem} ({n}){ext}"
        full = os.path.join(dest_dir, cand)
        if cand.casefold() not in taken and not os.path.exists(full):
            taken.add(cand.casefold())
            return full
        n += 1


def _copy(src: str, dest: str) -> None:
    """A plain copy, under its name only once it's whole."""
    tmp = dest + ".part"
    try:
        shutil.copy2(src, tmp)
        moves.rename(tmp, dest)
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def _ascii(text: str) -> str:
    """JSON in plain letters (an EXIF tag holds no others: they'd turn into question marks)."""
    if text.isascii():
        return text
    try:
        return json.dumps(json.loads(text))
    except ValueError:
        return text


def _texts(src: str) -> dict:
    """What made it, as text: {key: value} as the readers see it (imagemeta)."""
    from .meta import imagemeta
    try:
        with open(src, "rb") as f:
            got = imagemeta.read(f.read()).get("text") or {}
    except OSError:
        return {}
    out = {k: v for k, v in got.items() if isinstance(v, str) and v.strip()}
    if "UserComment" in out and "parameters" not in out:  # (an A1111 JPEG or WebP: its parameters)
        out["parameters"] = out.pop("UserComment")
    return out


def _save(im: Image.Image, fmt: str, dest: str, keep: bool, texts: dict, exif: Image.Exif | None, icc, quality: int) -> list[str]:
    """-> what couldn't be kept."""
    lost: list[str] = []
    extra = {"icc_profile": icc} if icc else {}
    if fmt == "PNG":
        meta = PngInfo() if keep else None
        if keep:
            for k in TEXT_KEYS:
                if texts.get(k):
                    meta.add_text(k, texts[k])
        if im.mode not in ("RGB", "RGBA", "L", "LA", "P"):
            im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
        im.save(dest, "PNG", pnginfo=meta, **({"exif": exif.tobytes()} if keep and exif is not None and len(exif) else {}), **extra)
        return lost
    ex = Image.Exif()
    if keep:
        if exif is not None:
            for k, v in exif.items():
                ex[k] = v
            sub = exif.get_ifd(0x8769)
            if sub:
                ex[0x8769] = dict(sub)
        if texts.get("parameters"):
            ifd = dict(ex.get_ifd(0x8769)) if 0x8769 in ex else {}
            ifd[0x9286] = b"UNICODE\0" + texts["parameters"].encode("utf-16-be")
            ex[0x8769] = ifd
        if texts.get("prompt"):
            ex[0x0110] = "prompt:" + _ascii(texts["prompt"])
        if texts.get("workflow"):
            ex[0x010F] = "workflow:" + _ascii(texts["workflow"])
        if texts.get("mlgallery", "").lstrip()[:1] == "{":  # (what a Gallery Info node said of it)
            ex[0x010D] = "mlgallery:" + _ascii(texts["mlgallery"])
        if fmt == "JPEG" and len(ex.tobytes()) > JPEG_EXIF:
            for tag, what in ((0x010F, "workflow"), (0x0110, "prompt"), (0x010D, "the Gallery Info node's rating and tags")):
                if tag in ex and len(ex.tobytes()) > JPEG_EXIF:
                    del ex[tag]
                    lost.append(what)
            if len(ex.tobytes()) > JPEG_EXIF:
                ex = Image.Exif()
                lost.append("EXIF")
    data = ex.tobytes() if keep and len(ex) else None
    if fmt == "JPEG":
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.save(dest, "JPEG", quality=quality, subsampling=0 if quality >= 90 else 2, optimize=True, **({"exif": data} if data else {}), **extra)
    else:  # WEBP
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
        im.save(dest, "WEBP", quality=quality, method=4, **({"exif": data} if data else {}), **extra)
    return lost


def one(src: str, kind: str, dest_dir: str, fmt: str = "original", long_edge: int | None = None, keep: bool = True,
        quality: int = 92, taken: set | None = None) -> dict:
    """Export one file. -> {"path": written, "lost": [what couldn't be kept]}"""
    taken = taken if taken is not None else set()
    os.makedirs(dest_dir, exist_ok=True)
    name = os.path.basename(src)
    ext = os.path.splitext(name)[1].lower()
    plain = kind == "video" or (fmt == "original" and not long_edge and keep)
    if plain:
        dest = _free(dest_dir, name, taken)
        _copy(src, dest)
        return {"path": dest, "lost": []}
    target = FORMATS.get(fmt) or OWN.get(ext, ("PNG", ".png"))
    with pics.open(src) as im, pics.room(im):
        if pics.animated(im):  # (an animation: copied as it is, all its frames; nothing else is offered)
            dest = _free(dest_dir, name, taken)
            _copy(src, dest)
            return {"path": dest, "lost": ["the changes (an animated picture is copied as it is)"]}
        dest = _free(dest_dir, os.path.splitext(name)[0] + target[1], taken)
        icc = im.info.get("icc_profile")
        exif = im.getexif()
        out = ImageOps.exif_transpose(im)
        if 0x0112 in exif:
            exif[0x0112] = 1  # (turned already)
        if long_edge and max(out.size) > long_edge:
            scale = long_edge / max(out.size)
            out = out.resize((max(1, round(out.width * scale)), max(1, round(out.height * scale))), Image.LANCZOS)
        out.load()
    texts = _texts(src) if keep else {}
    tmp = dest + ".part"
    try:
        lost = _save(out, target[0], tmp, keep, texts, exif if keep else None, icc, quality)
        os.replace(tmp, dest)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    st = os.stat(src)
    os.utime(dest, (st.st_atime, st.st_mtime))
    return {"path": dest, "lost": lost}


class Job:
    """One export at a time, in the background; the window asks how it's going."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state: dict = {"state": "idle"}
        self._stop = threading.Event()
        self.showing = False  # was what's Private showing when it began?

    def status(self) -> dict:
        with self.lock:
            return dict(self.state, failed=list(self.state.get("failed", [])))

    def stop(self) -> None:
        self._stop.set()

    def busy(self) -> str | None:
        with self.lock:
            s = self.state
            return f"An export is running ({s['done']:,} of {s['total']:,} files)." if s.get("state") == "running" else None

    def start(self, files: list[dict], dest_dir: str, fmt: str, long_edge: int | None, keep: bool, quality: int) -> dict:
        if fmt not in FORMATS:
            raise ExportError("Export as the original, JPEG, PNG or WebP.")
        if long_edge is not None and not 64 <= int(long_edge) <= 16384:
            raise ExportError("The longest side is 64 to 16384 pixels.")
        if not 40 <= int(quality) <= 100:
            raise ExportError("The quality is 40 to 100.")
        if not dest_dir or not os.path.isabs(dest_dir):
            raise ExportError("Pick the folder to export to.")
        try:
            os.makedirs(dest_dir, exist_ok=True)
        except OSError as ex:
            raise ExportError(f"Can't make that folder: {ex.strerror or ex}")
        if not files:
            raise ExportError("Nothing selected.")
        with self.lock:
            if self.state.get("state") == "running":
                raise ExportError("An export is running: wait for it, or stop it.")
            self._stop.clear()
            self.state = {"state": "running", "done": 0, "total": len(files), "written": 0, "failed": [], "lost": 0, "dest": dest_dir}
        threading.Thread(target=self._run, args=(files, dest_dir, fmt, long_edge and int(long_edge), keep, int(quality)), name="export", daemon=True).start()
        return self.status()

    def _run(self, files, dest_dir, fmt, long_edge, keep, quality) -> None:
        taken: set = set()
        for f in files:
            if self._stop.is_set():
                break
            err = None
            try:
                if not os.path.isfile(f["path"]):
                    raise ExportError("It isn't there (a drive away?)")
                r = one(f["path"], f["kind"], dest_dir, fmt, long_edge, keep, quality, taken)
            except (OSError, ValueError, ExportError, Image.DecompressionBombError) as ex:
                err = str(ex) or ex.__class__.__name__
            except Exception as ex:  # (a picture Pillow can't read: that one, not the rest)
                err = f"{ex.__class__.__name__}: {ex}"
            with self.lock:
                self.state["done"] += 1
                if err:
                    self.state["failed"].append({"name": f["name"], "error": err})
                else:
                    self.state["written"] += 1
                    self.state["lost"] += 1 if r["lost"] else 0
        with self.lock:
            self.state["state"] = "stopped" if self._stop.is_set() else "done"
