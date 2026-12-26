"""Videos: a strip of frames to scrub through on a tile, and Save this frame (both need ffmpeg).

- The strip: STRIP frames spread over the video, side by side in one WebP (made by one ffmpeg run the first time a
  tile is scrubbed, kept with the thumbnails). Moving across a video's tile shows the frame under the pointer.
- Save this frame: the frame the viewer is paused on, at full size, as a PNG beside the video ("name (frame 3.25s).png"),
  with the video's date (so it sits beside it in the grid) and its ComfyUI prompt and workflow, so the frame reads as
  the generation it came from. Undo sends it to the Trash.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import threading

from PIL import Image
from PIL.PngImagePlugin import PngInfo

from . import fileops, moves, pics, private, scan
from .db import whole
from .fileops import OpError
from .thumbs import _hidden, find_ffmpeg, key

STRIP = 12      # frames in a strip
STRIP_H = 160   # their height, in pixels (wide enough for a tile at any size the grid shows)
_MAKING = threading.BoundedSemaphore(2)  # (strips made at once: each is an ffmpeg run)


def strip_path(thumb_dir: str, fp: str) -> str:
    return os.path.join(thumb_dir, fp[:2], f"{fp}_strip.webp")


def make_strip(ffmpeg: str, path: str, duration: float, n: int = STRIP, height: int = STRIP_H) -> bytes:
    """n frames spread evenly over the video, side by side, as one WebP."""
    if not duration or duration <= 0:
        raise ValueError("no duration")
    rate = n / duration
    r = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-an",
                        "-vf", f"fps={rate:.6f},scale=-2:{height},tile={n}x1", "-frames:v", "1",
                        "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=120, **_hidden())
    if r.returncode or not r.stdout:
        raise ValueError(r.stderr.decode(errors="replace").strip()[:200] or "ffmpeg made no strip")
    with pics.open(io.BytesIO(r.stdout)) as im:
        im = im.convert("RGB")
        out = io.BytesIO()
        im.save(out, "WEBP", quality=72, method=4)
    return out.getvalue()


def strip(lib, fid: int) -> str | None:
    """The strip's file (made now if it isn't yet), or None: not a video, not reachable, no ffmpeg, no length."""
    with lib.db.read() as c:
        r = c.execute("SELECT id, rel, size, mtime, kind, fp, duration FROM files WHERE id=? AND missing=0", (int(fid),)).fetchone()
    if not r or r["kind"] != "video" or not r["fp"] or not r["duration"]:
        return None
    dest = strip_path(lib.thumbs.dir, key(r))
    if os.path.isfile(dest):
        return dest
    ffmpeg = find_ffmpeg(lib.settings.get("ffmpeg"))
    path = lib.file_path(fid)
    if not ffmpeg or not path or not os.path.isfile(path):
        return None
    with _MAKING:
        if os.path.isfile(dest):  # (made meanwhile, for the same tile asked twice)
            return dest
        try:
            data = make_strip(ffmpeg, path, float(r["duration"]))
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        tmp = dest + ".part"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, dest)
    return dest


def grab(ffmpeg: str, path: str, at: float) -> Image.Image:
    """The frame on show `at` seconds in, at full size: the last one that began by then, as a player shows it. (ffmpeg's
    own -ss gives the next one to begin, and none at all after the last began.) So: from a little before, each frame held
    until the next (the last one too), and what's there at that moment."""
    at = max(0.0, at)
    for back in (2.0, 30.0):  # (30: hardly a frame a second, or sound that goes on after the picture ends)
        start = max(0.0, at - back)
        r = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{start:.6f}", "-i", path, "-an",
                            "-vf", f"tpad=stop_mode=clone:stop_duration={back + 1:.0f},fps=1000,select='gte(t,{at - start:.6f})'",
                            "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=60, **_hidden())
        if r.stdout or not start:
            break
    if r.returncode or not r.stdout:
        raise OpError("ffmpeg couldn't take that frame" + (f": {r.stderr.decode(errors='replace').strip()[:160]}" if r.stderr else "."))
    im = pics.open(io.BytesIO(r.stdout))
    im.load()
    return im


@whole
def save_frame(lib, fid: int, at: float) -> dict:
    from . import metadata
    db = lib.db
    try:
        at = float(at)
    except (TypeError, ValueError):
        raise OpError("Which moment? (in seconds)")
    with db.read() as c:
        r = fileops._row(c, int(fid))
        extra = c.execute("SELECT kind, duration FROM files WHERE id=?", (int(fid),)).fetchone() if r else None
    if not r or r["missing"] or not r["online"]:
        raise OpError("That file isn't reachable right now.")
    if extra["kind"] != "video":
        raise OpError("Only a video has frames to save.")
    ffmpeg = find_ffmpeg(lib.settings.get("ffmpeg"))
    if not ffmpeg:
        raise OpError("Saving a frame needs ffmpeg: install it, or set its path in Settings.")
    if extra["duration"]:
        at = min(at, max(0.0, float(extra["duration"]) - 0.001))
    src = fileops._full(r["root"], r["rel"])
    im = grab(ffmpeg, src, at)
    meta = PngInfo()
    got = metadata.workflow(db, int(fid))
    if isinstance(got, dict):
        for key in ("prompt", "workflow"):
            if got.get(key):
                meta.add_text(key, json.dumps(got[key], separators=(",", ":")))
    parent = "/".join(r["rel"].split("/")[:-1])
    stem = os.path.splitext(r["name"])[0]
    tried: set = set()
    for _ in range(20):  # (a name taken meanwhile: the next free one, never over it)
        with db.read() as c:
            name = fileops._free_name(os.path.dirname(src), f"{stem} (frame {at:.2f}s).png", tried, fileops._held(c, r["folder_id"], parent))
        dest = os.path.join(os.path.dirname(src), name)
        im.save(dest + ".mlg-edit", "PNG", pnginfo=meta)
        try:
            moves.rename(dest + ".mlg-edit", dest)
            break
        except FileExistsError:
            os.remove(dest + ".mlg-edit")
    else:
        raise OpError("No free name for the frame.")
    st = os.stat(src)
    os.utime(dest, (st.st_atime, st.st_mtime))  # (beside the video in the grid)
    rel = f"{parent}/{name}" if parent else name
    scan.index_files(db, {"id": r["folder_id"], "path": r["root"]}, [rel])
    with db.write() as c:
        new = c.execute("SELECT id FROM files WHERE folder_id=? AND rel=?", (r["folder_id"], rel)).fetchone()
        private.like(c, r["id"], new and new[0])
        op = fileops.record(c, "edit", f"Saved a frame of {r['name']}", {"copy": new[0] if new else None})
    return {"op": op, "id": new[0] if new else None, "name": name}
