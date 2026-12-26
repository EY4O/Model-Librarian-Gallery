"""What the Gallery and Model Librarian tell each other: where the models are (folders.json, /gallery/where), and what
your pictures say about each model (gallery_use.json)."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import image
from mlgallery import mllink, stats
from test_scan import add, files


def model(p):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")


@pytest.fixture
def ml(lib, tmp_path, monkeypatch):
    """A Model Librarian whose models are in three places, with an archive -> (its data folder, say(archive=…))."""
    d = tmp_path / "shared" / "models" / ".sm_model_fetcher"
    d.mkdir(parents=True)
    (d / "usage.json").write_text(json.dumps({"last_used": {"checkpoints:base": 17e8}}), encoding="utf-8")
    model(tmp_path / "shared" / "models" / "checkpoints" / "stray.safetensors")  # (beside its data, but ComfyUI doesn't have that folder)
    model(tmp_path / "a" / "SDXL" / "base.safetensors")
    model(tmp_path / "b" / "flux.gguf")
    model(tmp_path / "c" / "mia.safetensors")
    model(tmp_path / "arch" / "old.safetensors")
    model(tmp_path / "arch" / "mia.safetensors")  # (a copy of one that's here too)
    monkeypatch.setenv("MLG_ML_DATA", str(d))

    def say(archive=(tmp_path / "arch",), **more):
        p = d / "folders.json"
        was = p.stat().st_mtime_ns if p.exists() else 0
        p.write_text(json.dumps({"v": 1, "ml": "1.32.0", "at": 1, "data_dir": str(d), **more,
                                 "folders": {"checkpoints": [str(tmp_path / "a"), str(tmp_path / "gone")], "diffusion_models": [str(tmp_path / "b")], "loras": [str(tmp_path / "c")]},
                                 "archive": {"checkpoints": [], "diffusion_models": [], "loras": [str(a) for a in archive]}}), encoding="utf-8")
        os.utime(p, ns=(was + 10**9, was + 10**9))
    say()
    return d, say


def test_every_folder_comfyui_has_and_the_archive(lib, ml, tmp_path):
    d, say = ml
    got = lib.models.models()
    assert {(m["kind"], m["name"], m["archived"]) for m in got["models"]} == {
        ("checkpoint", "base", False), ("unet", "flux", False), ("lora", "mia", False), ("lora", "mia", True), ("lora", "old", True)}
    assert next(m for m in got["models"] if m["name"] == "base")["last_used"] == 17e8
    where = lib.models.where
    assert [where("checkpoint", "BASE"), where("unet", "flux.gguf"), where("lora", "mia"), where("lora", "old"), where("lora", "nobody"), where("vae", "x")] \
        == ["here", "here", "here", "archive", "missing", None]
    assert lib.models.have("lora", "old") is True and lib.models.have("lora", "nobody") is False
    say(archive=[tmp_path / "arch", tmp_path / "unplugged"])  # (read again at once: the file changed)
    assert where("lora", "nobody") == "away" and lib.models.have("lora", "nobody") is None and where("lora", "old") == "archive"
    assert where("checkpoint", "nobody") == "missing"  # (that archive has only LoRAs)


@pytest.mark.parametrize("text", ["", "[]", '{"v": 2}', '{"v": 1}', '{"v": 1, "folders": {"loras": "C:/"}}', '{"v": 1, "folders": {"loras": ["relative", 5]}}'])
def test_a_list_of_folders_it_cant_use(lib, ml, text):
    d, _ = ml
    (d / "folders.json").write_text(text, encoding="utf-8")
    assert [m["name"] for m in lib.models.models()["models"]] == ["stray"]  # (the folder its data sits in, as before)


def test_the_page_gets_no_paths(lib, ml, media):
    image(media / "a.png")
    add(lib, media)
    un = stats.overview(lib, None, lib.models, fresh=True)["library"]
    assert {m["name"] for m in un["unused"]} == {"base", "flux", "mia", "old"} and "path" not in un["unused"][0]


class Where(BaseHTTPRequestHandler):
    answer = {}
    asked = []

    def do_GET(self):
        Where.asked.append(self.path)
        body = json.dumps(Where.answer).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def test_a_comfyui_here_says_where_it_is(lib, ml, tmp_path, monkeypatch):
    d, _ = ml
    monkeypatch.delenv("MLG_ML_DATA")
    monkeypatch.setattr(mllink, "_candidates", lambda: [])
    monkeypatch.setattr(mllink, "PORTS", ())
    srv = HTTPServer(("127.0.0.1", 0), Where)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        Where.asked, Where.answer = [], {"v": 1, "data_dir": str(d), "folders": {}, "archive": {}}
        lib.settings.update({"comfy_url": f"http://127.0.0.1:{srv.server_port}"})
        monkeypatch.setattr(mllink, "SEARCH", False)  # a throwaway Gallery never asks
        lib.models.look()
        assert Where.asked == [] and lib.models.data_dir() is None
        monkeypatch.setattr(mllink, "SEARCH", True)
        lib.models.look()
        assert Where.asked == ["/sm-fetcher/gallery/where"] and lib.models.data_dir() == os.path.normpath(str(d))
        lib.models._asked = None
        lib.models.look()
        assert len(Where.asked) == 1  # (found: not asked again)
        lib.settings.update({"ml_told": ""})
        Where.answer = {"v": 1, "data_dir": str(tmp_path / "nothing"), "folders": {}, "archive": {}}
        lib.models.look()
        lib.models.look()  # (asked again only after a while)
        assert len(Where.asked) == 2 and lib.models.data_dir() is None
        assert mllink.ask("http://192.0.2.7:8188") is None and len(Where.asked) == 2  # (another PC's isn't asked)
    finally:
        srv.shutdown()
        srv.server_close()
