"""Run through a workflow: pictures you pick, each put through a ComfyUI workflow that starts from a picture (an upscale, an
image to video, an image to image).

The workflows are the ones you've used: the graphs saved in your newest pictures and videos that load an image. Each picture
is copied into ComfyUI's input folder (its own /upload/image, into model-librarian-gallery) and the graph is queued with it in
place of the one it had, by ComfyUI's own /prompt. What comes out arrives in the library as ComfyUI saves it.
"""
from __future__ import annotations

import copy
import json
import os
import random
import re
import time
import zlib

from . import comfy

MOST = 50               # pictures at a time
LOOK, SECONDS = 5000, 4  # the newest files looked through for workflows, and for how long at the most
SHOWN = 40
SUB = "model-librarian-gallery"
PLAIN = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".bmp": "image/bmp", ".gif": "image/gif"}  # (sent as they are; the others as a PNG)
PICTURE = re.compile(r"\.(png|jpe?g|webp|bmp|gif|tiff?|avif|heic)(\s*\[(input|output|temp)\])?$", re.I)
KINDS = (("video", re.compile(r"video|animatediff|savewebm|svd_", re.I)), ("upscale", re.compile(r"upscal", re.I)), ("inpaint", re.compile(r"inpaint", re.I)),
         ("controlnet", re.compile(r"controlnet", re.I)))


def loaders(prompt) -> list[dict]:
    """The nodes that load a picture by its name: [{id, title, image}]."""
    out = []
    for nid, n in prompt.items() if isinstance(prompt, dict) else ():
        cls, inputs = (n.get("class_type"), n.get("inputs")) if isinstance(n, dict) else (None, None)
        image = inputs.get("image") if isinstance(inputs, dict) else None
        if isinstance(cls, str) and "loadimage" in cls.lower() and isinstance(image, str) and PICTURE.search(image):
            title = (n.get("_meta") or {}).get("title") if isinstance(n.get("_meta"), dict) else None
            out.append({"id": str(nid), "title": title if isinstance(title, str) and title.strip() else cls, "image": image})
    return out


def kind_of(prompt: dict) -> str:
    names = " ".join(str(n.get("class_type")) for n in prompt.values() if isinstance(n, dict))
    return next((k for k, rx in KINDS if rx.search(names)), "image")


def _shape(prompt: dict) -> tuple:
    """What tells one workflow from another: its nodes, whatever their settings."""
    return tuple(sorted(str(n.get("class_type")) for n in prompt.values() if isinstance(n, dict)))


def workflows(db, budget: float = SECONDS) -> dict:
    """{workflows: [{file_id, name, kind, nodes, model, text, n, last, loaders, seeds}], looked, all}: each once, as it was used
    last, the newest first; n is how many of the files looked at were made with it."""
    end, seen, looked = time.monotonic() + budget, {}, 0
    with db.read() as c:
        rows = c.execute("SELECT f.id FROM files f JOIN generations g ON g.file_id=f.id WHERE f.missing=0 AND g.workflow IS NOT NULL"
                         " ORDER BY f.mtime DESC LIMIT ?", (LOOK + 1,)).fetchall()
        for r in rows[:LOOK]:
            if time.monotonic() > end:
                break
            looked += 1
            g = c.execute("SELECT f.name, f.mtime, g.workflow, g.model, g.positive FROM files f JOIN generations g ON g.file_id=f.id WHERE f.id=?", r).fetchone()
            try:
                raw = zlib.decompress(g["workflow"])
                prompt = json.loads(raw).get("prompt") if b"loadimage" in raw.lower() else None
            except (zlib.error, ValueError, TypeError, AttributeError):
                continue
            where = loaders(prompt)
            if not where:
                continue
            k = _shape(prompt)
            if k in seen:
                seen[k]["n"] += 1
                continue
            seen[k] = {"file_id": r[0], "name": g["name"], "kind": kind_of(prompt), "nodes": len(prompt), "model": g["model"], "text": (g["positive"] or "")[:200],
                       "n": 1, "last": g["mtime"], "loaders": where, "seeds": len(comfy.seed_inputs(prompt))}
    return {"workflows": list(seen.values())[:SHOWN], "looked": looked, "all": looked == len(rows)}


def _swap(workflow, nid: str, key: str, was, now) -> None:
    """The same change in the workflow as you see it, so that a picture made by it opens in ComfyUI as it was made. ComfyUI
    0.49 saves a node's settings by name too (widgets_values_named) and opens those: changed where they're there."""
    for n in workflow.get("nodes") or [] if isinstance(workflow, dict) else ():
        if not isinstance(n, dict) or str(n.get("id")) != nid:
            continue
        for where in ("widgets_values", "widgets_values_named"):
            v = n.get(where)
            if isinstance(v, list):
                n[where] = [now if type(x) is type(was) and x == was else x for x in v]
            elif isinstance(v, dict) and type(v.get(key)) is type(was) and v[key] == was:
                v[key] = now


def prepare(got: dict, node: str, image: str, seeds: str = "new", rnd=None) -> tuple[dict, dict | None]:
    """The graph with that picture in the node, and new seeds unless they're to be kept -> (prompt, workflow)."""
    prompt, workflow = copy.deepcopy(got["prompt"]), copy.deepcopy(got.get("workflow"))
    at = next((x for x in loaders(prompt) if x["id"] == node), None)
    if not at:
        raise comfy.ComfyError("That workflow doesn't load a picture there.")
    inputs = prompt[node]["inputs"]
    inputs["image"] = image
    _swap(workflow, node, "image", at["image"], image)
    if seeds == "new":
        rnd = rnd or random.SystemRandom()
        for nid, key, v in comfy.seed_inputs(prompt):
            prompt[nid]["inputs"][key] = new = rnd.randint(0, comfy.SEED_MAX)
            _swap(workflow, nid, key, v, new)
    return prompt, workflow


def picture(path: str) -> tuple[bytes, str, str]:
    """What's sent for a file -> (its bytes, name, type): the file itself, or a PNG of one ComfyUI may not open (HEIC, AVIF, TIFF)."""
    stem, ext = os.path.splitext(os.path.basename(path))
    if ext.lower() in PLAIN:
        with open(path, "rb") as f:
            return f.read(), stem + ext, PLAIN[ext.lower()]
    from . import clip
    return dict(clip.as_image(path))["PNG"], stem + ".png", "image/png"


async def _upload(s, base: str, data: bytes, name: str, mime: str) -> str:
    """Into ComfyUI's input folder -> what a LoadImage node calls it. (Another picture of that name there: ComfyUI gives this
    one a number; the same picture: it's used as it is.)"""
    import aiohttp
    form = aiohttp.FormData(quote_fields=False)
    form.add_field("image", data, filename=re.sub(r'["\r\n]', "_", name), content_type=mime)
    form.add_field("type", "input")
    form.add_field("subfolder", SUB)
    async with s.post(base + "/upload/image", data=form) as r:
        got = await r.json(content_type=None) if r.content_type == "application/json" else None
        if r.status == 413:
            raise comfy.ComfyError(f"{name} is larger than ComfyUI takes (its --max-upload-size).")
        if r.status >= 400 or not isinstance(got, dict) or not got.get("name"):
            raise comfy.ComfyError(f"ComfyUI didn't take the picture {name}: it said {r.status}")
    return "/".join(x for x in (got.get("subfolder"), got["name"]) if x)


async def run(url: str, got: dict, node: str, paths: list[str], seeds: str = "new") -> list[str]:
    """Each picture sent and queued, in turn: when ComfyUI won't take one, those before it are queued, and it's said how many."""
    import aiohttp
    import asyncio
    base = (url or "").rstrip("/")
    if not re.match(r"^https?://[^/\s]+", base):
        raise comfy.ComfyError("Set ComfyUI's address in Settings first (e.g. http://127.0.0.1:8188).")
    ids: list[str] = []

    def before() -> str:
        return f" {len(ids)} of {len(paths)} were queued before it." if ids else ""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as s:
            for p in paths:
                try:
                    data, name, mime = await asyncio.to_thread(picture, p)
                except (OSError, ValueError) as ex:
                    raise comfy.ComfyError(f"{os.path.basename(p)} couldn't be read ({ex}).")
                prompt, workflow = prepare(got, node, await _upload(s, base, data, name, mime), seeds)
                ids += await comfy.queue(url, [prompt], workflow)
    except aiohttp.ClientConnectorError:
        raise comfy.ComfyError(f"ComfyUI isn't running at {base} (or the address in Settings is wrong).{before()}")
    except (aiohttp.ClientError, TimeoutError) as ex:
        raise comfy.ComfyError(f"Couldn't reach ComfyUI at {base}: {ex}.{before()}")
    except comfy.ComfyError as ex:
        raise comfy.ComfyError(f"{str(ex).rstrip('.')}.{before()}") from None
    return ids
