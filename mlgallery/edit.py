"""Light edits from the viewer: flip, rotate, crop.

What a file carries is kept: PNG text chunks (ComfyUI's prompt and workflow, A1111's parameters), EXIF and XMP
(where ComfyUI's WebP and JPEG saves put theirs), the colour profile - and so is its date, so it stays where it
is in the grid. Saving over the file keeps the original in the folder's .mlg-trash/edits, so Undo puts it back;
"Save as copy" writes "name (edited).ext" beside it and leaves the original alone.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import time

from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo
from PIL.TiffImagePlugin import ImageFileDirectory_v2

from . import fileops, inuse, moves, pics, private, scan
from .db import whole
from .fileops import OpError

EDITABLE = {".png", ".jpg", ".jpeg", ".webp", ".heic", ".heif", ".tif", ".tiff"}
# what a TIFF's tags say of the picture: description, make, model, software, date, artist, copyright; its resolution; XMP, IPTC, Photoshop's
TIFF_KEEP = (0x010E, 0x010F, 0x0110, 0x0131, 0x0132, 0x013B, 0x8298, 0x011A, 0x011B, 0x0128, 0x02BC, 0x83BB, 0x8649)
ROTATE = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}  # clockwise, as shown


def _deep(im) -> bool:
    """Does the file hold more than 8 bits a colour, which Pillow opens (and would save) as 8? (A grey one of 16 keeps them.)"""
    if im.mode not in ("RGB", "RGBA", "RGBX", "LA", "CMYK"):
        return False
    if im.format == "PNG":
        try:
            with open(im.filename, "rb") as f:
                head = f.read(26)
            return head[12:16] == b"IHDR" and head[24] == 16
        except (OSError, IndexError, TypeError, AttributeError):
            return False
    if im.format == "TIFF":
        bits = im.tag_v2.get(258) or 8
        return max(bits if isinstance(bits, tuple) else (bits,)) > 8
    return False


def _edited(src: str, rotate: int, flip: bool, crop, of=None) -> tuple[Image.Image, dict, str]:
    """The picture as the viewer showed it (EXIF orientation applied), flipped, then turned clockwise, then cropped.
    `of`: the size the crop was measured on (the viewer's picture, turned): scaled to the real one, so a crop
    made on a preview (HEIC, TIFF) or on a picture saved smaller meanwhile lands in the same place."""
    with pics.open(src) as im, pics.room(im):
        if pics.animated(im):
            raise OpError("Animated pictures can't be edited here.")
        info, fmt = dict(im.info), "JPEG" if im.format == "MPO" else im.format
        info["deep"] = _deep(im)
        info["lossless"] = fmt == "WEBP" and pics.lossless(src)
        exif = im.getexif()
        if fmt == "TIFF":  # (read while it's open)
            info["tiff"] = {t: (im.tag_v2[t], im.tag_v2.tagtype.get(t)) for t in TIFF_KEEP if t in im.tag_v2}
            info["subs"] = {t: {k: v for k, v in exif.get_ifd(t).items() if k != 0xA005} for t in (0x8769, 0x8825)}  # when it was taken and how, where (A005: a place in the old file)
        out = ImageOps.exif_transpose(im)
        if flip:
            out = ImageOps.mirror(out)
        if rotate:
            out = out.transpose(ROTATE[rotate])
        if crop:
            crop = [float(v) for v in crop]
            if of and float(of[0]) > 0 and float(of[1]) > 0:
                sx, sy = out.width / float(of[0]), out.height / float(of[1])
                crop = [crop[0] * sx, crop[1] * sy, crop[2] * sx, crop[3] * sy]
            x, y, w, h = (int(round(v)) for v in crop)
            x, y = max(0, min(x, out.width - 1)), max(0, min(y, out.height - 1))
            w, h = max(1, min(w, out.width - x)), max(1, min(h, out.height - y))
            out = out.crop((x, y, x + w, y + h))
        out.load()
    if 0x0112 in exif:
        exif[0x0112] = 1  # turned already: the orientation tag would turn it again
    info["exif_obj"] = exif
    return out, info, fmt


def _save(im: Image.Image, info: dict, fmt: str, dest: str) -> None:
    exif = info["exif_obj"]
    extra = {"icc_profile": info["icc_profile"]} if info.get("icc_profile") else {}
    if fmt == "PNG":
        meta = PngInfo()
        for k, v in info.items():
            if isinstance(v, str) and k not in ("exif_obj",):
                meta.add_text(k, v)  # tEXt, or iTXt for text outside Latin-1
        im.save(dest, "PNG", pnginfo=meta, exif=exif.tobytes() if len(exif) else None, **extra)
    elif fmt == "JPEG":
        if im.mode not in ("RGB", "L", "CMYK"):  # (a printer's colours stay so, with their profile)
            im = im.convert("RGB")
        if info.get("xmp") and len(info["xmp"]) < 65000:  # (one block of it is all a JPEG holds)
            extra["xmp"] = info["xmp"]
        im.save(dest, "JPEG", quality=95, subsampling=0, exif=exif.tobytes() if len(exif) else b"", **extra)
    elif fmt == "WEBP":
        kw = {"exif": exif.tobytes()} if len(exif) else {}
        if info.get("xmp"):
            kw["xmp"] = info["xmp"]
        im.save(dest, "WEBP", **({"lossless": True, "exact": True} if info["lossless"] else {"quality": 95, "method": 4}), **kw, **extra)
    elif fmt == "HEIF":  # an iPhone photo stays one (pillow-heif)
        kw = {"exif": exif.tobytes()} if len(exif) else {}
        if info.get("xmp"):
            kw["xmp"] = info["xmp"]
        im.save(dest, "HEIF", quality=95, **kw, **extra)
    elif fmt == "TIFF":  # a scan stays lossless; its own layout tags (size, strips) are the new picture's, what describes it carries over
        kept = ImageFileDirectory_v2()
        for tag, (value, kind) in info["tiff"].items():
            if kind is not None:
                kept.tagtype[tag] = kind
            kept[tag] = value
        subs = {t: v for t, v in info["subs"].items() if v}
        for tag, sub in subs.items():
            kept[tag] = sub
        # libtiff (which compresses) can't write the blocks that hold the date taken and the place: with one, uncompressed
        comp = info.get("compression") if not subs and info.get("compression") not in (None, "raw") else None
        im.save(dest, "TIFF", compression=comp or "raw", tiffinfo=kept, **extra)
    else:
        raise OpError("Only PNG, JPEG, WebP, HEIC and TIFF pictures can be edited here.")


def _save_to(im: Image.Image, info: dict, fmt: str, dest: str) -> None:
    """_save, with nothing left of it when it doesn't work out."""
    try:
        _save(im, info, fmt, dest)
    except Exception as ex:
        with contextlib.suppress(OSError):
            os.remove(dest)
        if isinstance(ex, OSError):
            raise OpError(f"The edited picture couldn't be saved: {ex.strerror or ex}. The original is as it was.")
        raise


def _refresh(db, fid: int, path: str) -> str:
    """The index follows the new bytes: a new fingerprint (-> it), so a new thumbnail; metadata read again."""
    size = os.path.getsize(path)
    fp = scan.fingerprint(path, size)
    with pics.open(path) as im:
        w, h = im.size
    with db.write() as c:
        c.execute("UPDATE files SET size=?, fp=?, width=?, height=?, thumb=0, meta=0, phash=NULL, look=NULL, colors=0 WHERE id=?",
                  (size, fp, w, h, fid))
        c.execute("DELETE FROM colors WHERE file_id=?", (fid,))  # cropped: its colours are worked out again
    return fp


@whole
def apply(db, fid: int, rotate=0, flip=False, crop=None, copy=False, of=None) -> dict:
    rotate = int(rotate or 0) % 360
    if rotate % 90:
        raise OpError("Turns go in quarters.")
    if crop is not None and (not isinstance(crop, (list, tuple)) or len(crop) != 4):
        raise OpError("A crop is [x, y, width, height].")
    if not rotate and not flip and not crop:
        raise OpError("Nothing to save: flip, rotate or crop it first.")
    with db.read() as c:
        r = fileops._row(c, int(fid))
    if not r or r["missing"] or not r["online"]:
        raise OpError("That file isn't reachable right now.")
    src = fileops._full(r["root"], r["rel"])
    if os.path.splitext(src)[1].lower() not in EDITABLE:
        raise OpError("Only PNG, JPEG, WebP, HEIC and TIFF pictures can be edited here.")
    st = os.stat(src)
    if of is not None and (not isinstance(of, (list, tuple)) or len(of) != 2):
        raise OpError("A crop's size is [width, height].")
    if not copy and not os.access(src, os.W_OK):
        raise OpError(f"{r['name']} is read-only: save an edited copy instead, or take Read-only off in its Properties in Explorer.")
    try:
        im, info, fmt = _edited(src, rotate, bool(flip), crop, of)
    except pics.TooBig as ex:
        raise OpError(str(ex))
    if info["deep"] and not copy:
        raise OpError(f"{r['name']} has 16 bits a colour, and an edit here is saved with 8: save it as a copy instead, and this one stays as it is.")
    folder = {"id": r["folder_id"], "path": r["root"]}
    if copy:
        parent = "/".join(r["rel"].split("/")[:-1])
        stem, ext = os.path.splitext(r["name"])
        tried: set = set()  # (_free_name adds each name it gives)
        for _ in range(20):  # (a name taken while it was saved, by a new generation say: the next free one, never over it)
            with db.read() as c:
                name = fileops._free_name(os.path.dirname(src), f"{stem} (edited){ext}", tried, fileops._held(c, r["folder_id"], parent))
            dest = os.path.join(os.path.dirname(src), name)
            _save_to(im, info, fmt, dest + ".mlg-edit")
            try:
                moves.rename(dest + ".mlg-edit", dest)
                break
            except FileExistsError:
                os.remove(dest + ".mlg-edit")
        else:
            raise OpError("No free name for the edited copy.")
        os.utime(dest, (st.st_atime, st.st_mtime))  # beside the original in the grid
        rel = f"{parent}/{name}" if parent else name
        scan.index_files(db, folder, [rel])
        with db.write() as c:
            new = c.execute("SELECT id FROM files WHERE folder_id=? AND rel=?", (r["folder_id"], rel)).fetchone()
            private.like(c, r["id"], new and new[0])
            op = fileops.record(c, "edit", f"Saved an edited copy of {r['name']}", {"copy": new[0] if new else None})
        return {"op": op, "id": new[0] if new else None, "name": name}
    stamp = time.strftime('%Y%m%d-%H%M%S')
    for n in range(1, 1000):  # (a second edit within the same second: its own folder, not the first one's original overwritten)
        backup_rel = fileops.trash_rel(r["root"], f"{fileops.TRASH}/edits/{stamp}{'' if n == 1 else f'-{n}'}", r["rel"], r["id"])
        backup = fileops._full(r["root"], backup_rel)
        if not os.path.exists(backup):
            break
    os.makedirs(os.path.dirname(backup), exist_ok=True)
    new = src + ".mlg-edit"
    if len(new) > fileops.LONGEST:
        new = os.path.join(os.path.dirname(src), f"{r['id']}.mlg-edit")
    try:  # (the disk full, say: neither half of it stays behind)
        shutil.copy2(src, backup)
        _save_to(im, info, fmt, new)
    except Exception as ex:
        with contextlib.suppress(OSError):
            fileops.remove(backup)
        fileops._tidy_trash(r["root"], backup_rel)
        if isinstance(ex, OSError):
            raise OpError(f"{r['name']} couldn't be saved: {ex.strerror or ex}. It's as it was.")
        raise
    try:
        inuse.Patience(denied=True)(_over, src, new)
    except OSError as ex:  # (nothing changed: neither the edit nor the copy kept for undoing it stays behind)
        fileops.remove(new)
        fileops.remove(backup)
        fileops._tidy_trash(r["root"], backup_rel)
        raise OpError(f"Windows wouldn't replace {r['name']} (is it open in another program?): {ex.strerror or ex}")
    os.utime(src, (st.st_atime, st.st_mtime))
    fp = _refresh(db, r["id"], src)
    with db.write() as c:
        op = fileops.record(c, "edit", f"Edited {r['name']}", {"id": r["id"], "rel": r["rel"], "backup_rel": backup_rel, "fp": fp})
    return {"op": op, "id": r["id"], "name": r["name"]}


def _over(src: str, new: str) -> None:
    os.replace(new, src)  # (src first: it's the one that may be in use)


@whole
def undo(db, data: dict) -> dict:
    if data.get("copy") is not None:  # the copy goes to the Trash
        res = fileops.trash(db, [data["copy"]])
        if res["op"]:
            with db.write() as c:
                c.execute("DELETE FROM ops WHERE id=?", (res["op"],))  # the undo itself isn't a new step
        return {"undone": res["trashed"], "failed": [f["id"] for f in res["failed"]]}
    with db.read() as c:
        r = fileops._row(c, data["id"])
    if not r or r["rel"] != data["rel"] or r["missing"]:
        return {"undone": 0, "failed": [data["id"]]}  # moved or deleted since: left alone
    src, backup = fileops._full(r["root"], r["rel"]), fileops._full(r["root"], data["backup_rel"])
    if not os.path.isfile(backup):
        raise OpError("The original isn't kept any more, so this edit can't be undone.")
    st = os.stat(src)
    if data.get("fp") and scan.fingerprint(src, st.st_size) != data["fp"]:  # (edited again since: that work would be lost)
        raise OpError(f"{r['name']} was changed again after this edit, here or in another program: undoing it would lose that. Undo the later edit first."
                      f" The original is kept in {fileops.TRASH}\\edits, in its library folder.")
    try:
        inuse.Patience(denied=True)(_over, src, backup)
    except OSError as ex:
        raise OpError(f"Windows wouldn't replace {r['name']} (is it open in another program?): {ex.strerror or ex}")
    os.utime(src, (st.st_atime, st.st_mtime))
    fileops._tidy_trash(r["root"], data["backup_rel"])
    _refresh(db, r["id"], src)
    return {"undone": 1, "failed": []}
