"""Model Librarian's library, read (never written): the model files you have, to show the ones your images never use.

Model Librarian keeps its shared data in `<models folder>/.sm_model_fetcher`. The Gallery finds that folder
(or uses the one set in Settings) and lists the checkpoints, diffusion models and LoRAs by file name, with when
Model Librarian last saw each one used in ComfyUI. Which folders they're in, Model Librarian says itself
(folders.json there: every folder ComfyUI has, and the archive); from one that doesn't yet, the models folder
its data sits in. When the data isn't in one of the usual places, a ComfyUI running on this PC is asked for it.
Nothing is required: without it, statistics just leave out "never used".
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import string
import threading
import time
import urllib.parse

from . import log

DIRNAME = ".sm_model_fetcher"
KINDS = {"checkpoints": "checkpoint", "diffusion_models": "unet", "unet": "unet", "loras": "lora",
         "StableDiffusion": "checkpoint", "DiffusionModels": "unet", "Lora": "lora", "LyCORIS": "lora"}  # (Stability Matrix's own names)
USED_AS = {"StableDiffusion": "checkpoints", "DiffusionModels": "diffusion_models", "Lora": "loras", "LyCORIS": "loras"}  # (as usage.json has them)
MODEL_EXTS = (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf", ".sft")
TYPES = {"checkpoints": "checkpoint", "diffusion_models": "unet", "loras": "lora"}  # (as folders.json has them)
PORTS = (8188, 8000, 8189)  # where a ComfyUI on this PC usually listens (Comfy Desktop: 8000)
ASK_AGAIN = 120  # seconds between asking a ComfyUI on this PC where Model Librarian's data is, while it isn't known
CACHE_FOR = 600  # seconds a listing is reused (walking the models folder takes a moment on a hard drive)


def _candidates() -> list[str]:
    """Where Model Librarian's shared folder usually is: next to Comfy Desktop's or Stability Matrix's models."""
    out = []
    appdata = os.environ.get("APPDATA") or ""
    for cfg in (os.path.join(appdata, "ComfyUI", "extra_models_config.yaml"),):
        try:
            with open(cfg, encoding="utf-8") as f:
                for line in f:
                    k, _, v = line.partition(":")
                    if k.strip() == "base_path" and v.strip():
                        base = v.strip().strip("'\"")
                        out += [os.path.join(base, DIRNAME), os.path.join(base, "models", DIRNAME)]
        except OSError:
            pass
    drives = [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")] if os.name == "nt" else ["/"]
    for root in drives:
        out += [os.path.join(root, "StabilityMatrix", "Data", "Models", DIRNAME),
                os.path.join(root, "Comfy-Desktop", "ComfyUI-Shared", "models", DIRNAME)]
    out.append(os.path.join(os.path.expanduser("~"), "Documents", "ComfyUI", "models", DIRNAME))
    return out


def _is_ml(p: str) -> bool:
    return any(os.path.isfile(os.path.join(p, f)) for f in ("registry.json", "hash_cache.json", "usage.json", "folders.json"))


# False in a Gallery on a data folder of its own (--data or MLG_DATA: the tests, a throwaway): Model Librarian's folder
# is never looked for, only the one set in Settings or MLG_ML_DATA, so a test run can't sync characters into yours
SEARCH = True


def find(configured: str = "", told: str = "") -> str | None:
    """Model Librarian's shared data folder, or None. A folder set in Settings (or MLG_ML_DATA) is the only one
    looked at; otherwise the usual places are, then the one a ComfyUI told (ask), unless SEARCH is off."""
    configured = os.environ.get("MLG_ML_DATA") or configured
    if configured:
        return os.path.normpath(configured) if _is_ml(configured) else None
    if not SEARCH:
        return None
    return next((os.path.normpath(p) for p in (*_candidates(), *([told] if told else [])) if _is_ml(p)), None)


def _where(d) -> dict | None:
    """What Model Librarian says about its folders (folders.json, /gallery/where), checked: {data_dir, folders, archive},
    or None when it isn't that."""
    if not isinstance(d, dict) or d.get("v") != 1:
        return None

    def paths(x) -> dict:
        x = x if isinstance(x, dict) else {}
        return {t: [p for p in (x.get(t) if isinstance(x.get(t), list) else []) if isinstance(p, str) and os.path.isabs(p)] for t in TYPES}
    data = d.get("data_dir")
    return {"data_dir": data if isinstance(data, str) and os.path.isabs(data) else "", "folders": paths(d.get("folders")), "archive": paths(d.get("archive"))}


def _get(url: str, seconds: float = 3) -> bytes:
    """What a program on this PC answers: straight from it (no proxy, and nowhere it sends us on to), in so many seconds in all."""
    u = urllib.parse.urlsplit(url)
    conn = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.hostname, u.port, timeout=min(2, seconds))
    late = None
    try:
        conn.connect()
        sock = conn.sock

        def stop() -> None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        late = threading.Timer(seconds, stop)
        late.daemon = True
        late.start()
        conn.request("GET", u.path)
        r = conn.getresponse()
        if r.status != 200:
            raise OSError(f"HTTP {r.status}")
        return r.read(1 << 20)
    finally:
        if late:
            late.cancel()
        conn.close()


def ask(comfy_url: str = "") -> str | None:
    """The data folder of the Model Librarian in a ComfyUI running on this PC, or None: the address in Settings when it's
    this PC's, then the usual ports. Nothing but this PC is asked (its answer is about this PC's folders)."""
    bases = []
    try:
        if urllib.parse.urlsplit(comfy_url or "").hostname in ("127.0.0.1", "localhost", "::1"):
            bases.append(comfy_url.rstrip("/"))
    except ValueError:
        pass
    bases += [f"http://127.0.0.1:{p}" for p in PORTS]
    for base in dict.fromkeys(bases):
        try:
            got = _where(json.loads(_get(base + "/sm-fetcher/gallery/where")))
        except (OSError, ValueError, http.client.HTTPException, RecursionError):
            continue  # (nothing there, another program, or a Model Librarian that doesn't answer this yet)
        if got and got["data_dir"] and _is_ml(got["data_dir"]):
            return os.path.normpath(got["data_dir"])
    return None


def _read(path: str, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def stem(name: str) -> str:
    base = str(name).replace("\\", "/").split("/")[-1]
    low = base.lower()
    for ext in MODEL_EXTS:
        if low.endswith(ext):
            return base[: -len(ext)]
    return base


class ModelLibrary:
    def __init__(self, settings):
        self.settings = settings
        self._lock = threading.Lock()
        self._cache: tuple[float, str | None, dict] | None = None
        self._have: tuple[dict, dict] | None = None  # (a listing, the names in it by kind)
        self._asked: float | None = None

    def data_dir(self) -> str | None:
        return find(self.settings.get("ml_data"), self.settings.get("ml_told"))

    def look(self) -> None:
        """While Model Librarian's data isn't found: ask a ComfyUI on this PC, now and then, and remember what it says."""
        if not SEARCH or self.settings.get("ml_data") or os.environ.get("MLG_ML_DATA"):
            return
        if (self._asked is not None and time.monotonic() - self._asked < ASK_AGAIN) or self.data_dir():
            return
        self._asked = time.monotonic()
        found = ask(self.settings.get("comfy_url"))
        if found:
            self.settings.update({"ml_told": found})

    def have(self, kind: str, name: str | None, file: str | None = None) -> bool | None:
        """Whether you have a checkpoint (or diffusion model) or LoRA a file was made with (the archive counts). None
        when that can't be told."""
        return {"here": True, "archive": True, "missing": False}.get(self.where(kind, name, file))

    def where(self, kind: str, name: str | None, file: str | None = None) -> str | None:
        """Where the checkpoint (or diffusion model) or LoRA a file was made with is, by its file name (without folders
        or extension, capitals aside): "here", "archive" (only in Model Librarian's archive), "away" (not found, and
        an archive it may be in isn't connected) or "missing". None when that can't be told: no Model Librarian here,
        or a kind it doesn't list (a VAE)."""
        group = "checkpoint" if kind in ("checkpoint", "unet") else "lora" if kind == "lora" else None
        if not group:
            return None
        have = self.models()
        if not have.get("data_dir"):
            return None
        idx = self._have[1] if self._have and self._have[0] is have else None
        if idx is None:  # (made once for each listing)
            idx = {"checkpoint": {}, "lora": {}}
            for m in have["models"]:
                names, n = idx["checkpoint" if m["kind"] in ("checkpoint", "unet") else "lora"], m["name"].casefold()
                names[n] = "archive" if m["archived"] and names.get(n) != "here" else "here"
            self._have = (have, idx)
        found = {idx[group].get(stem(x).casefold()) for x in (file, name) if x}
        return "here" if "here" in found else "archive" if "archive" in found else "away" if group in have["away"] else "missing"

    @staticmethod
    def _places(d: str) -> tuple[list[tuple[str, str, str, bool]], set[str]]:
        """The folders to list: [(folder, kind, usage.json's word for it, archived)], and the groups an archive that
        isn't connected may have models of."""
        w = _where(_read(os.path.join(d, "folders.json"), None))
        if w and any(os.path.isdir(p) for ps in w["folders"].values() for p in ps):
            out = [(p, TYPES[t], t, False) for t in TYPES for p in w["folders"][t]]
            out += [(p, TYPES[t], t, True) for t in TYPES for p in w["archive"][t]]
            away = {"lora" if kind == "lora" else "checkpoint" for p, kind, _, archived in out if archived and not os.path.isdir(p)}
            return out, away
        root = os.path.dirname(d)
        return [(os.path.join(root, folder), kind, USED_AS.get(folder, folder), False) for folder, kind in KINDS.items()], set()

    def models(self) -> dict:
        """{data_dir, root, away, models: [{kind, name, file, path, size, last_used, archived}]} (cached for a while, or
        until Model Librarian's folders change)."""
        d = self.data_dir()
        key = d
        if d:
            try:
                key = (d, os.stat(os.path.join(d, "folders.json")).st_mtime_ns)
            except OSError:
                pass
        with self._lock:
            if self._cache and self._cache[1] == key and time.time() - self._cache[0] < CACHE_FOR:
                return self._cache[2]
        out = {"data_dir": d, "root": None, "away": set(), "models": []}
        if d:
            root = os.path.dirname(d)
            out["root"] = root
            usage = _read(os.path.join(d, "usage.json"), {})
            last = usage.get("last_used") or {}
            seen = set()
            places, out["away"] = self._places(d)
            for base, kind, used_as, archived in places:
                if not os.path.isdir(base):
                    continue
                for dp, dirs, files in os.walk(base):
                    dirs[:] = [x for x in dirs if not x.startswith(".")]
                    for fn in files:
                        if not fn.lower().endswith(MODEL_EXTS):
                            continue
                        full = os.path.join(dp, fn)
                        real = os.path.normcase(os.path.realpath(full))
                        if real in seen:  # the same file reached through a linked folder
                            continue
                        seen.add(real)
                        name = stem(fn)
                        try:
                            size = os.path.getsize(full)
                        except OSError:
                            size = None
                        lu = last.get(f"{used_as}:{name.lower()}") or last.get(f"*:{name.lower()}")
                        out["models"].append({"kind": kind, "name": name, "file": os.path.relpath(full, base).replace("\\", "/"),
                                              "path": full, "size": size, "last_used": lu, "archived": archived})
        with self._lock:
            self._cache = (time.time(), key, out)
        return out
