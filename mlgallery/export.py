"""Export: copies of the selected files in a folder you pick, as they are, or made smaller and/or in another format,
with what made them kept or taken out. The files in the library are only read.

- As they are (the original format, full size, metadata kept): the file itself is copied, byte for byte.
- Otherwise each picture is drawn again (turned as it's shown), made smaller to the longest side asked for (never
  larger), and saved as JPEG, PNG or WebP (or its own format). Keeping what made it carries the prompt and workflow
  across formats the way the readers find them: PNG text chunks; in a JPEG or WebP, A1111's parameters as the EXIF
  UserComment and ComfyUI's prompt and workflow as "prompt:" and "workflow:" in EXIF (as ComfyUI's own WebP saves
  do), with the camera's EXIF (the date taken, the place and the like) and XMP (ratings, keywords). A JPEG holds 64 KB of EXIF: a workflow too large for it
  is left out, and said so. Taking it out leaves only the colour profile.
- See-through parts are white in a JPEG, which has none. A 16-bit grey picture is scaled to 8 bits by its own range
  where the format holds no more (a JPEG or WebP): cut off, it'd be white.
- Videos and animated pictures are copied as they are, with what made them still in them: said so when it was to be
  taken out. A name already taken in the folder gets a number, "name (2).jpg": nothing there
  is replaced. Each copy keeps the original's date.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import threading

from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo

from . import edit, moves, pics

FORMATS = {"original": None, "jpeg": ("JPEG", ".jpg"), "png": ("PNG", ".png"), "webp": ("WEBP", ".webp")}
OWN = {".png": ("PNG", ".png"), ".jpg": ("JPEG", ".jpg"), ".jpeg": ("JPEG", ".jpeg"), ".webp": ("WEBP", ".webp")}  # others become PNG
JPEG_EXIF = 65_000  # what one JPEG APP1 segment holds, about
WEBP_SIDE = 16383  # pixels: the longest a WebP can be
SUB_EXIF, SUB_GPS = 0x8769, 0x8825  # when it was taken and how, where: blocks of their own in the EXIF
# how a file lays its picture out, and what's carried another way (XMP, the colour profile): not the copy's
LAYOUT = {0x00FE, 0x0100, 0x0101, 0x0102, 0x0103, 0x0106, 0x010A, 0x0111, 0x0115, 0x0116, 0x0117, 0x011C, 0x013D, 0x0140, 0x0142, 0x0143, 0x0144, 0x0145,
          0x014A, 0x0152, 0x0153, 0x015B, 0x0201, 0x0202, 0x02BC, 0x83BB, 0x8649, 0x8773}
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


def _exif(im) -> Image.Exif:
    """The picture's EXIF for a copy of it, upright: read while it's open (a TIFF's is read from the file)."""
    src, out = im.getexif(), Image.Exif()
    for tag, value in src.items():
        if tag not in LAYOUT and tag not in (SUB_EXIF, SUB_GPS):
            out[tag] = 1 if tag == 0x0112 else value  # (turned already)
    for tag in (SUB_EXIF, SUB_GPS):
        sub = {k: v for k, v in src.get_ifd(tag).items() if k != 0xA005}  # (that one's a place in the old file)
        if sub:
            out[tag] = sub
    return out


def _ready(im: Image.Image, fmt: str, long_edge: int | None, icc) -> tuple[Image.Image, bytes | None]:
    """The picture as the format holds it, no larger than long_edge -> (it, its colour profile when that still fits)."""
    grey16 = im.mode.startswith("I")
    if grey16:
        im = im.convert("I")
        lo, hi = im.getextrema()  # (its own range, before a resize overshoots it)
    elif im.mode == "CMYK":  # (a printer's colours: to the screen's, by its profile when it has one)
        im, icc = _screen(im, icc), None
    elif im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        im = im.convert("RGBA")
    elif im.mode not in ("RGB", "L") and not (fmt == "PNG" and im.mode in ("P", "1") and not (long_edge and max(im.size) > long_edge)):
        im = im.convert("RGB")  # (a palette, made smaller, would be jagged)
    if long_edge and max(im.size) > long_edge:
        scale = long_edge / max(im.size)
        im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.LANCZOS)
    if grey16 and fmt != "PNG":
        im = im.point(lambda v: (v - lo) * 255 / max(1, hi - lo)).convert("L")
    elif grey16:
        im = im.convert("I;16")
    if fmt == "JPEG" and im.mode == "RGBA":
        paper = Image.new("RGB", im.size, "white")
        paper.paste(im, mask=im.getchannel("A"))
        im = paper
    if fmt == "WEBP":
        if max(im.size) > WEBP_SIDE:
            raise ExportError(f"it's {im.width:,} x {im.height:,} pixels, and a WebP holds {WEBP_SIDE:,} a side at the most: export it as PNG, or smaller")
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGB")
    if icc and im.mode in ("RGB", "RGBA") and icc[16:20] == b"GRAY":  # (it was grey: that profile isn't for colours)
        icc = None
    im.info = {k: v for k, v in im.info.items() if k == "transparency"}  # (nothing of the original's goes along by itself)
    return im, icc


def _screen(im: Image.Image, icc) -> Image.Image:
    if icc:
        from PIL import ImageCms
        with contextlib.suppress(ImageCms.PyCMSError, OSError):  # (a broken profile: the plain way)
            return ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"), outputMode="RGB")
    return im.convert("RGB")


def _save(im: Image.Image, fmt: str, dest: str, keep: bool, texts: dict, exif: Image.Exif, xmp, comment, icc, quality: int, lossless: bool) -> list[str]:
    """-> what couldn't be kept."""
    lost: list[str] = []
    extra = {"icc_profile": icc} if icc else {}
    if isinstance(xmp, str):
        xmp = xmp.encode("utf-8")
    if fmt == "PNG":
        meta = PngInfo() if keep else None
        if keep:
            for k in TEXT_KEYS:
                if texts.get(k):
                    meta.add_text(k, texts[k])
            if xmp:
                meta.add_itxt("XML:com.adobe.xmp", xmp.decode("utf-8", "replace"))
        im.save(dest, "PNG", pnginfo=meta, **({"exif": exif.tobytes()} if keep and len(exif) else {}), **extra)
        return lost
    ex = Image.Exif()
    if keep:
        for k, v in exif.items():
            ex[k] = v
        if texts.get("parameters"):
            ex[SUB_EXIF] = {**(exif.get(SUB_EXIF) or {}), 0x9286: b"UNICODE\0" + texts["parameters"].encode("utf-16-be")}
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
        if xmp and fmt == "JPEG" and len(xmp) > JPEG_EXIF:
            lost.append("XMP")
        elif xmp:
            extra["xmp"] = xmp
        if comment and fmt == "JPEG":
            if len(comment.encode("utf-8", "replace") if isinstance(comment, str) else comment) <= JPEG_EXIF:
                extra["comment"] = comment
            else:
                lost.append("comment")
    data = ex.tobytes() if keep and len(ex) else None
    if fmt == "JPEG":
        im.save(dest, "JPEG", quality=quality, subsampling=0 if quality >= 90 else 2, optimize=True, **({"exif": data} if data else {}), **extra)
    else:  # WEBP
        im.save(dest, "WEBP", **({"lossless": True, "exact": True} if lossless else {"quality": quality, "method": 4}), **({"exif": data} if data else {}), **extra)
    return lost


def one(src: str, kind: str, dest_dir: str, fmt: str = "original", long_edge: int | None = None, keep: bool = True,
        quality: int = 92, taken: set | None = None) -> dict:
    """Export one file. -> {"path": written, "lost": [what couldn't be kept], "asis": copied as it is though more was asked}"""
    taken = taken if taken is not None else set()
    os.makedirs(dest_dir, exist_ok=True)
    name = os.path.basename(src)
    ext = os.path.splitext(name)[1].lower()
    plain = kind == "video" or (fmt == "original" and not long_edge and keep)
    if plain:
        dest = _free(dest_dir, name, taken)
        _copy(src, dest)
        return {"path": dest, "lost": [], "asis": not keep}
    target = FORMATS.get(fmt) or OWN.get(ext, ("PNG", ".png"))
    with pics.open(src) as im, pics.room(im):
        if pics.animated(im):  # (an animation: copied as it is, all its frames; nothing else is offered)
            dest = _free(dest_dir, name, taken)
            _copy(src, dest)
            return {"path": dest, "lost": [], "asis": True}
        # nothing to change but how hard it's squeezed: the file itself does, unless a new one comes out smaller
        same = keep and im.format == target[0] and not (long_edge and max(im.size) > long_edge) and im.getexif().get(0x0112, 1) == 1
        if same and (fmt == "original" or edit._deep(im)):  # (16 bits a colour would come out as 8)
            dest = _free(dest_dir, name, taken)
            _copy(src, dest)
            return {"path": dest, "lost": [], "asis": False}
        icc, xmp, comment = im.info.get("icc_profile"), im.info.get("xmp") or im.info.get("XML:com.adobe.xmp"), im.info.get("comment")
        exif = _exif(im)
        out, icc = _ready(ImageOps.exif_transpose(im), target[0], long_edge, icc)
        out.load()
    dest = _free(dest_dir, os.path.splitext(name)[0] + target[1], taken)
    texts = _texts(src) if keep else {}
    tmp = dest + ".part"
    try:
        lost = _save(out, target[0], tmp, keep, texts, exif, xmp, comment, icc, quality, fmt == "original" and pics.lossless(src))
        if same and os.path.getsize(tmp) >= os.path.getsize(src):
            shutil.copyfile(src, tmp)
            lost = []
        os.replace(tmp, dest)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    st = os.stat(src)
    os.utime(dest, (st.st_atime, st.st_mtime))
    return {"path": dest, "lost": lost, "asis": False}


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
            self.state = {"state": "running", "done": 0, "total": len(files), "written": 0, "failed": [], "lost": 0, "asis": 0, "keep": bool(keep), "dest": dest_dir}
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
                    self.state["asis"] += 1 if r["asis"] else 0
        with self.lock:
            self.state["state"] = "stopped" if self._stop.is_set() else "done"
