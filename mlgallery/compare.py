"""Compare: a few pictures side by side, and what differs between what made them.

For a batch that varies one thing (the seed, a LoRA's strength, a word in the prompt), the settings that are the
same in all of them are left out, so what's left is what changed: the settings, the models and LoRAs (with their
strengths), and the parts of the prompt one picture has that the others haven't.
"""
from __future__ import annotations

from .metadata import prompt_tags

MAX = 8  # pictures compared at once (two rows of four)

# the settings compared, in the order they're shown
FIELDS = [
    ("model", "Model"), ("seed", "Seed"), ("steps", "Steps"), ("cfg", "CFG"), ("sampler", "Sampler"),
    ("scheduler", "Scheduler"), ("denoise", "Denoise"), ("clip_skip", "CLIP skip"), ("size", "Size"),
]


def _strength(v) -> str:
    return "—" if v is None else f"{v:g}"


def compare(lib, ids) -> dict:
    """-> {files, differs, common, own, neg_own}: each file (in the order asked for, up to MAX, ones not in the index
    left out); the settings and LoRAs whose values aren't all the same ({key, label, values}, a value per file, None
    where a file has none); the prompt parts every file has; and for each file, the parts only some have, its own."""
    seen, wanted = set(), []
    for i in ids:
        i = int(i)
        if i not in seen:
            seen.add(i)
            wanted.append(i)
    infos = [x for x in (lib.info(i) for i in wanted[:MAX]) if x]
    files, values, loras, parts, negs = [], [], [], [], []
    for f in infos:
        g = f.get("generation") or {}
        w, h = g.get("width") or f.get("width"), g.get("height") or f.get("height")
        values.append({**{k: g.get(k) for k, _ in FIELDS if k != "size"}, "size": f"{w} × {h}" if w and h else None})
        loras.append({u["name"]: u.get("strength") for u in f.get("uses") or [] if u.get("kind") == "lora"})
        parts.append(prompt_tags(g.get("positive") or ""))
        negs.append(prompt_tags(g.get("negative") or ""))
        files.append({k: f.get(k) for k in ("id", "name", "rel", "folder_path", "kind", "width", "height", "size", "mtime", "duration",
                                            "rating", "favorite", "meta", "v")} | {"has_generation": bool(g)})
    differs = []
    for key, label in FIELDS:
        vals = [v[key] for v in values]
        if len(set(map(str, vals))) > 1:
            differs.append({"key": key, "label": label, "values": vals})
    names = []  # every LoRA, in the order first met
    for l in loras:
        for n in l:
            if n not in names:
                names.append(n)
    for n in names:
        vals = [_strength(l[n]) if n in l else None for l in loras]
        if len(set(vals)) > 1:  # (in some and not others, or at another strength)
            differs.append({"key": f"lora:{n}", "label": n, "values": vals, "lora": True})

    def split(lists):
        every = set(lists[0]).intersection(*lists[1:]) if lists else set()
        return [p for p in (lists[0] if lists else []) if p in every], [[p for p in l if p not in every] for l in lists]
    common, own = split(parts)
    _, neg_own = split(negs)
    return {"files": files, "differs": differs, "common": common, "own": own, "neg_own": neg_own}
