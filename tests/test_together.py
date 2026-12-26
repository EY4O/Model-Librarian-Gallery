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


# ---------------------------------------------------------------- what your pictures say about each model
def made(lib, media, rows):
    """Pictures made with a LoRA (and a checkpoint) at a strength, with a rating."""
    from mlgallery import metadata
    for n, _ in enumerate(rows):
        image(media / f"p{n}.png", seed=n)
    add(lib, media)
    with lib.db.write() as c:
        for n, (lora, strength, rating) in enumerate(rows):
            i = c.execute("SELECT id FROM files WHERE name=?", (f"p{n}.png",)).fetchone()[0]
            metadata.store(c, i, {"source": "comfyui", "uses": [{"kind": "lora", "name": lora, "file": f"Styles\\{lora}.safetensors", "strength": strength},
                                                              {"kind": "unet" if n % 2 else "checkpoint", "name": "Flux_Dev"}]})
            c.execute("UPDATE files SET shot=? WHERE id=?", (17e8 + n, i))
            if rating:
                c.execute("INSERT INTO marks (file_id, rating) VALUES (?,?)", (i, rating))


def read(d):
    p = d / "gallery_use.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def test_what_your_pictures_use(lib, ml, media):
    d, _ = ml
    assert not lib.use.write() and read(d) is None  # (no pictures: nothing to say)
    made(lib, media, [("Mia_v1", 0.7, 4), ("Mia_v1", 0.7, 5), ("Mia_v1", 1.0, None), ("Mia_v1", 0.7000001, None), ("mist", 0.5, 3)])
    assert lib.use.write()
    got = read(d)
    assert set(got) == {"v", "at", "gallery", "models"} and got["v"] == 1
    assert got["models"] == {"lora": {"mia_v1": {"n": 4, "last": 1700000003, "s": [[0.7, 3, 4.5], [1.0, 1, None]]},
                                      "mist": {"n": 1, "last": 1700000004, "s": [[0.5, 1, 3.0]]}},
                             "checkpoint": {"flux_dev": {"n": 5, "last": 1700000004, "s": []}}}
    text = (d / "gallery_use.json").read_text(encoding="utf-8")
    assert "p0" not in text and "Styles" not in text and str(media.name) not in text
    assert not lib.use.write()  # (nothing changed)
    lib.mark(files(lib)["p4.png"]["id"], favorite=True)
    at = os.stat(d / "gallery_use.json").st_mtime_ns
    assert not lib.use.write() and os.stat(d / "gallery_use.json").st_mtime_ns == at  # (counted again: the same)
    with lib.db.write() as c:
        c.execute("UPDATE files SET missing=2 WHERE name='p4.png'")  # (in the Trash)
    assert lib.use.write() and "mist" not in read(d)["models"]["lora"]
    lib.settings.update({"model_use": False})
    assert lib.use.write() and read(d) is None and not lib.use.write()
    lib.settings.update({"model_use": True})
    assert lib.use.write() and read(d)["models"]["lora"]["mia_v1"]["n"] == 4


def test_two_libraries_are_counted_together(lib, ml, media, tmp_path):
    from mlgallery.library import Library
    d, _ = ml
    made(lib, media, [("mia", 0.7, 2), ("mia", 0.7, 2)])
    assert lib.use.write()
    other = Library(str(tmp_path / "data2"), home=lib.home)
    second = tmp_path / "media2"
    second.mkdir()
    made(other, second, [("mia", 0.7, 5), ("mia", 0.9, None), ("sol", 1.0, None)])
    assert other.use.write()
    assert read(d)["models"]["lora"]["mia"] == {"n": 4, "last": 1700000001, "s": [[0.7, 3, 3.0], [0.9, 1, None]]}
    lib.mark(files(lib)["p0.png"]["id"], rating=5)
    assert lib.use.write() and read(d)["models"]["lora"]["mia"]["s"][0] == [0.7, 3, 4.0] and "sol" in read(d)["models"]["lora"]
    other.stop()
    os.rename(tmp_path / "data2", tmp_path / "data3")  # (that library's index is gone)
    lib.mark(files(lib)["p0.png"]["id"], rating=2)
    assert lib.use.write() and read(d)["models"]["lora"]["mia"]["n"] == 2


def test_not_while_pictures_are_still_being_read(lib, ml, media):
    d, _ = ml
    made(lib, media, [("mia", 0.7, 2)])
    with lib.db.write() as c:
        c.execute("UPDATE files SET meta=0")
    assert not lib.use.write() and read(d) is None
