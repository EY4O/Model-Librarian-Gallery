"""Working with ComfyUI and Model Librarian: open a file's workflow in ComfyUI, save what made it as a recipe.

* Open in ComfyUI sends the workflow to Model Librarian's route in a running ComfyUI (the address is in
  Settings); Model Librarian opens it in a new tab there. Nothing is queued.
* Save as recipe writes the recipe (Model Librarian's recipe/1 format) and a 512 px picture into Model
  Librarian's recipe folder (recipes.py), where its Recipes tab finds it.
* Open in Model Librarian sends a recipe to the same route (Model Librarian 1.29.0 or newer), which opens it in its
  Recipes tab there, to download what's missing and fill the workflow.
* Queue variations puts a file's graph back in ComfyUI's queue (its /prompt) with new seeds, a few at a time; the
  pictures come into the library as ComfyUI saves them.
"""
from __future__ import annotations

import os
import re

from .meta import recipe_parse


class ComfyError(Exception):
    pass


async def _answer(r, base: str) -> dict:
    """What Model Librarian's route in ComfyUI answered; ComfyError when it isn't that (another program there, a proxy's page)."""
    try:
        data = await r.json(content_type=None)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ComfyError(f"What answers at {base} isn't ComfyUI with Model Librarian (it said {r.status}): is the address in Settings right?")
    return data


async def open_in_comfy(url: str, workflow: dict | None, prompt: dict | None, name: str) -> dict:
    import aiohttp
    base = (url or "").rstrip("/")
    if not re.match(r"^https?://[^/\s]+", base):
        raise ComfyError("Set ComfyUI's address in Settings first (e.g. http://127.0.0.1:8188).")
    body = {"name": name}
    if workflow and isinstance(workflow.get("nodes"), list):
        body["workflow"] = workflow
    elif prompt:
        body["prompt"] = prompt
    else:
        raise ComfyError("This file has no workflow to open.")
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
            async with s.post(base + "/sm-fetcher/gallery/open", json=body) as r:
                if r.status == 404:
                    raise ComfyError("ComfyUI is running there, but without Model Librarian 1.23 or newer (it opens the workflow): update Model Librarian.")
                data = await _answer(r, base)
                if r.status >= 400:
                    raise ComfyError(str(data.get("error") or f"ComfyUI said {r.status}"))
    except aiohttp.ClientConnectorError:
        raise ComfyError(f"ComfyUI isn't running at {base} (or the address in Settings is wrong).")
    except (aiohttp.ClientError, TimeoutError) as ex:
        raise ComfyError(f"Couldn't reach ComfyUI at {base}: {ex}")
    if not data.get("clients"):
        raise ComfyError("ComfyUI is running, but not open in a browser: open it, then try again.")
    return {"clients": data["clients"]}


def save_recipe(ml_data: str, path: str, kind: str, name: str, title: str | None = None, ffmpeg: str | None = None) -> dict:
    """Write it into Model Librarian's recipes folder (a new id, never replacing one there)."""
    from . import recipes
    if not ml_data or not os.path.isdir(ml_data):
        raise ComfyError("Model Librarian's data folder wasn't found: set it in Settings.")
    try:
        rec, thumb = recipes.from_file(path, kind, name, ffmpeg)
    except recipe_parse.NoMetadata as ex:
        raise ComfyError(str(ex))
    rec["source"]["site"] = rec["source"].get("site") or "Model Librarian Gallery"
    if title:
        rec["title"] = title
    r = recipes.save(ml_data, rec, thumb)
    return {"id": r["id"], "title": r["title"], "folder": os.path.join(ml_data, "recipes")}


async def open_recipe(url: str, recipe: dict, thumb: bytes | None) -> dict:
    """Into Model Librarian's Recipes tab in ComfyUI (Model Librarian 1.29.0 or newer), to download what's missing
    and fill the workflow."""
    import aiohttp
    import binascii
    base = (url or "").rstrip("/")
    if not re.match(r"^https?://[^/\s]+", base):
        raise ComfyError("Set ComfyUI's address in Settings first (e.g. http://127.0.0.1:8188).")
    body = {"name": recipe.get("title") or "Recipe", "recipe": recipe, "recipe_id": recipe.get("id")}  # (saved there already: that one opens)
    if thumb:
        body["thumb"] = "data:image/webp;base64," + binascii.b2a_base64(thumb, newline=False).decode()
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
            async with s.post(base + "/sm-fetcher/gallery/open", json=body) as r:
                data = await _answer(r, base) if r.status != 404 else None
                if r.status == 404 or (r.status == 400 and "recipe" not in str((data or {}).get("error") or "").lower()):
                    raise ComfyError("ComfyUI is running there, but its Model Librarian is older than 1.29.0 (it opens recipes from the Gallery): update Model Librarian.")
                if r.status >= 400:
                    raise ComfyError(str((data or {}).get("error") or f"ComfyUI said {r.status}"))
    except aiohttp.ClientConnectorError:
        raise ComfyError(f"ComfyUI isn't running at {base} (or the address in Settings is wrong).")
    except (aiohttp.ClientError, TimeoutError) as ex:
        raise ComfyError(f"Couldn't reach ComfyUI at {base}: {ex}")
    if not (data or {}).get("clients"):
        raise ComfyError("ComfyUI is running, but not open in a browser: open it, then try again.")
    return {"clients": data["clients"]}


# ---------------------------------------------------------------- variations
SEED_INPUTS = ("seed", "noise_seed")
SEED_MAX = 2 ** 53 - 1  # (what ComfyUI's front end keeps exactly; its own limit is higher)
MAX_VARIATIONS = 16


def seed_inputs(prompt: dict) -> list[tuple[str, str, int]]:
    """The seeds a ComfyUI prompt (the graph it ran) sets itself: [(node id, input, value)]. A seed that comes from
    another node (a link) isn't one: that node's own is, or the number in it (ComfyUI's Int node, say)."""
    out = []

    def comes_from(link, depth: int = 0) -> None:
        nid = str(link[0]) if isinstance(link, list) and len(link) == 2 else None
        node = prompt.get(nid) if nid is not None else None
        inputs = node.get("inputs") if isinstance(node, dict) else None
        if not isinstance(inputs, dict) or any(k in inputs for k in SEED_INPUTS) or depth > 8:
            return  # (a seed of its own: found by itself)
        links = [v for v in inputs.values() if isinstance(v, list)]
        numbers = [(k, v) for k, v in inputs.items() if isinstance(v, int) and not isinstance(v, bool)]
        numbers = [x for x in numbers if x[0] == "value"] or numbers
        if len(numbers) == 1 and not links:
            if (nid, *numbers[0]) not in out:
                out.append((nid, *numbers[0]))
        elif len(links) == 1 and not numbers:  # (passed on)
            comes_from(links[0], depth + 1)
    for nid, node in (prompt or {}).items():
        inputs = node.get("inputs") if isinstance(node, dict) else None
        if not isinstance(inputs, dict):
            continue
        for key in SEED_INPUTS:
            v = inputs.get(key)
            if isinstance(v, int) and not isinstance(v, bool):
                out.append((str(nid), key, v))
            else:
                comes_from(v)
    return out


# ---------------------------------------------------------------- the workflow that goes with a changed prompt
AFTER_SEED = {"fixed", "increment", "decrement", "randomize", "increment-wrap"}  # (what a seed's own setting is followed by, in a node's list of them)


def _way(workflow, nid: str) -> list[tuple[dict, dict]]:
    """The node of a prompt's id in the workflow as you see it, and the ones it's inside of: [(graph, node)], the outermost
    first. "12:3" is node 3 in the subgraph that node 12 is."""
    subs = (workflow.get("definitions") or {}).get("subgraphs") if isinstance(workflow, dict) and isinstance(workflow.get("definitions"), dict) else None
    subs = {s.get("id"): s for s in subs if isinstance(s, dict)} if isinstance(subs, list) else {}
    out, graph = [], workflow
    for part in nid.split(":"):
        nodes = graph.get("nodes") if isinstance(graph, dict) else None
        node = next((n for n in nodes if isinstance(n, dict) and str(n.get("id")) == part), None) if isinstance(nodes, list) else None
        if node is None:
            return []
        out.append((graph, node))
        graph = subs.get(node.get("type"))
    return out


def _set(node: dict, key: str, was, now) -> None:
    """A node's setting, where it still is what it was. ComfyUI 0.49 saves them by name too (widgets_values_named) and opens
    those; the list has no names, so there it's the one place that can be it: another setting of the same value stays."""
    for where in ("widgets_values", "widgets_values_named"):
        v = node.get(where)
        if isinstance(v, dict) and type(v.get(key)) is type(was) and v[key] == was:
            v[key] = now
        elif isinstance(v, list):
            at = [i for i, x in enumerate(v) if type(x) is type(was) and x == was]
            seeds = [i for i, x in enumerate(v[1:]) if isinstance(x, str) and x in AFTER_SEED and type(v[i]) is type(was)] if isinstance(was, int) else []
            at = [i for i in at if i in seeds] if seeds else at
            if at:
                v[at[0]] = now


def _origin(graph: dict, node: dict, key: str) -> tuple | None:
    """(node id, which of its outputs) a node's input is connected to."""
    def named(i) -> bool:
        return isinstance(i, dict) and (i.get("name") == key or isinstance(i.get("widget"), dict) and i["widget"].get("name") == key)
    link = next((i.get("link") for i in node.get("inputs") or () if named(i)), None) if isinstance(node.get("inputs"), list) else None
    for x in graph.get("links") or () if link is not None else ():
        if isinstance(x, list) and len(x) > 2 and x[0] == link:
            return x[1], x[2]
        if isinstance(x, dict) and x.get("id") == link:
            return x.get("origin_id"), x.get("origin_slot")
    return None


def swap(workflow, nid: str, key: str, was, now) -> None:
    """A change made in the prompt, made in the workflow as you see it too, so that a picture made by it opens in ComfyUI as
    it was made: in the node itself, wherever it is, and in the one its value comes from (a Primitive; the subgraph it's in)."""
    way = _way(workflow, nid)
    for _ in range(12):  # (never round and round)
        if not way:
            return
        graph, node = way[-1]
        _set(node, key, was, now)
        came = _origin(graph, node, key)
        if not came:
            return
        if came[0] == -10:  # (the subgraph's own input: set on the node it is outside)
            inputs = graph.get("inputs")
            slot = inputs[came[1]] if isinstance(inputs, list) and isinstance(came[1], int) and 0 <= came[1] < len(inputs) else None
            way, key = way[:-1], slot.get("name") if isinstance(slot, dict) else None
            continue
        node = next((n for n in graph.get("nodes") or () if isinstance(n, dict) and str(n.get("id")) == str(came[0])), None)
        if node is None:
            return
        first = next((i.get("name") for i in node.get("inputs") or () if isinstance(i, dict)), None) if isinstance(node.get("inputs"), list) else None
        way, key = [*way[:-1], (graph, node)], first if node.get("type") == "Reroute" else "value"


def with_seeds(workflow, before: dict, after: dict):
    """The workflow for a prompt given other seeds: a copy, with those in it."""
    import copy
    out = copy.deepcopy(workflow)
    for nid, key, v in seed_inputs(before):
        swap(out, nid, key, v, after[nid]["inputs"][key])
    return out


def variations(prompt: dict, count: int, mode: str = "random", rnd=None) -> list[dict]:
    """`count` copies of the prompt, each with new seeds: random ones, or the next ones (each seed + 1, + 2, ...)."""
    import copy
    import random
    rnd = rnd or random.SystemRandom()
    seeds = seed_inputs(prompt)
    if not seeds:
        raise ComfyError("There's no seed in this workflow to change.")
    if not 1 <= int(count) <= MAX_VARIATIONS:
        raise ComfyError(f"From 1 to {MAX_VARIATIONS} at a time.")
    out = []
    for k in range(int(count)):
        p = copy.deepcopy(prompt)
        for nid, key, v in seeds:
            p[nid]["inputs"][key] = (v + k + 1) % (SEED_MAX + 1) if mode == "next" else rnd.randint(0, SEED_MAX)
        out.append(p)
    return out


async def queue(url: str, prompts: list[dict], workflow: dict | list | None = None) -> list[str]:
    """Put each prompt in ComfyUI's queue (its own /prompt route: nothing of Model Librarian's is needed). -> the ids
    ComfyUI gave them. The workflow (a list: one for each) goes along as the saved pictures' workflow, as ComfyUI's Queue
    button sends it."""
    import aiohttp
    base = (url or "").rstrip("/")
    if not re.match(r"^https?://[^/\s]+", base):
        raise ComfyError("Set ComfyUI's address in Settings first (e.g. http://127.0.0.1:8188).")
    ids = []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
            for k, p in enumerate(prompts):
                body = {"prompt": p, "client_id": "model-librarian-gallery"}
                seen = workflow[k] if isinstance(workflow, list) else workflow
                if isinstance(seen, dict) and isinstance(seen.get("nodes"), list):
                    body["extra_data"] = {"extra_pnginfo": {"workflow": seen}}
                async with s.post(base + "/prompt", json=body) as r:
                    data = await r.json(content_type=None) if r.content_type == "application/json" else None
                    if r.status >= 400 or not isinstance(data, dict) or not data.get("prompt_id"):
                        raise ComfyError(_why(r.status, data, len(ids)))
                    ids.append(str(data["prompt_id"]))
    except aiohttp.ClientConnectorError:
        raise ComfyError(f"ComfyUI isn't running at {base} (or the address in Settings is wrong).")
    except (aiohttp.ClientError, TimeoutError) as ex:
        raise ComfyError(f"Couldn't reach ComfyUI at {base}: {ex}")
    return ids


def _why(status: int, data, queued: int) -> str:
    """What ComfyUI said when it wouldn't take one (a model it hasn't got, a node it doesn't know)."""
    said = ""
    if isinstance(data, dict):
        err = data.get("error")
        said = (err.get("message") or "") if isinstance(err, dict) else str(err or "")
        for node in (data.get("node_errors") or {}).values():
            for e in (node.get("errors") or []) if isinstance(node, dict) else []:
                detail = e.get("details") or e.get("message")
                if detail:
                    said = f"{said}: {detail}" if said else str(detail)
                    break
            else:
                continue
            break
    before = f" ({queued} queued before it)" if queued else ""
    return f"ComfyUI didn't take it{before}: {said or f'it said {status}'}"
