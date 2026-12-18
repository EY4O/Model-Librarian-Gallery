"""Export: copies in a folder, as they are, or smaller and in another format, keeping or taking out what made them."""
import json
import os
import time

import pytest
from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo

from mlgallery import export
from mlgallery.meta import imagemeta
from test_compare import a1111, read_all

WORKFLOW = {"nodes": [{"id": 1, "type": "KSampler"}], "links": []}
PROMPT = {"3": {"class_type": "KSampler", "inputs": {"seed": 5}}}


def comfy_png(path, size=(300, 200), big=False):
    m = PngInfo()
    m.add_text("prompt", json.dumps(PROMPT))
    wf = dict(WORKFLOW, notes="x" * 80_000) if big else WORKFLOW
    m.add_text("workflow", json.dumps(wf))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new("RGB", size, (20, 90, 160)).save(path, pnginfo=m)


def texts(path):
    with open(path, "rb") as f:
        return imagemeta.read(f.read())["text"]


def test_as_they_are_is_a_plain_copy(tmp_path):
    src = tmp_path / "in" / "a.png"
    a1111(src, "a robot", 1)
    r = export.one(str(src), "image", str(tmp_path / "out"))
    assert open(r["path"], "rb").read() == open(src, "rb").read()
    r2 = export.one(str(src), "image", str(tmp_path / "out"))  # the name taken: a number, nothing replaced
    assert os.path.basename(r2["path"]) == "a (2).png"


def test_smaller_and_another_format_keep_what_made_it(tmp_path):
    src = tmp_path / "in" / "c.png"
    comfy_png(src)
    a = tmp_path / "in" / "a.png"
    a1111(a, "a robot, <lora:ink:0.8>", 7, size=(400, 100))
    out = str(tmp_path / "out")
    j = export.one(str(src), "image", out, "jpeg", 150)
    with Image.open(j["path"]) as im:
        assert im.format == "JPEG" and im.size == (150, 100)
    t = texts(j["path"])
    assert json.loads(t["prompt"]) == PROMPT and json.loads(t["workflow"]) == WORKFLOW  # (as ComfyUI's WebP saves put them)
    w = export.one(str(a), "image", out, "webp", 200)
    assert "Steps: 20" in texts(w["path"])["UserComment"]  # (A1111's parameters, as its UserComment)
    p = export.one(w["path"], "image", out, "png")  # and back: a PNG text chunk again
    assert "Steps: 20" in texts(p["path"])["parameters"]
    assert os.path.getmtime(j["path"]) == pytest.approx(os.path.getmtime(src), abs=1)  # (the original's date)


def test_never_larger_and_turned_as_shown(tmp_path):
    src = tmp_path / "in" / "t.jpg"
    os.makedirs(src.parent)
    im = Image.new("RGB", (60, 40), (200, 10, 10))
    ex = im.getexif()
    ex[0x0112] = 6  # (shown turned: 40 x 60)
    im.save(src, exif=ex.tobytes())
    r = export.one(str(src), "image", str(tmp_path / "out"), "original", 1000)
    with Image.open(r["path"]) as out:
        assert out.size == (40, 60) and out.getexif().get(0x0112, 1) == 1


def test_taken_out(tmp_path):
    src = tmp_path / "in" / "c.png"
    comfy_png(src)
    for fmt in ("original", "jpeg", "webp", "png"):
        r = export.one(str(src), "image", str(tmp_path / "out"), fmt, keep=False)
        assert not {"prompt", "workflow", "parameters"} & set(texts(r["path"])), fmt


def test_a_workflow_too_big_for_a_jpeg(tmp_path):
    src = tmp_path / "in" / "big.png"
    comfy_png(src, big=True)
    r = export.one(str(src), "image", str(tmp_path / "out"), "jpeg")
    assert r["lost"] == ["workflow"] and json.loads(texts(r["path"])["prompt"]) == PROMPT
    r = export.one(str(src), "image", str(tmp_path / "out"), "webp")  # (a WebP holds it)
    assert r["lost"] == [] and "workflow" in texts(r["path"])


def test_the_job_and_route(lib, tmp_path):
    from test_server import H, run
    for k in range(3):
        a1111(tmp_path / "lib" / f"f{k}.png", f"a robot {k}", k)
    ids = read_all(lib, lib.add_folder(str(tmp_path / "lib")))
    dest = tmp_path / "exported"

    async def go(c):
        r = await c.post("/api/export", json={"selection": list(ids.values()), "dest": "relative/path"}, headers=H)
        assert r.status == 422
        r = await c.post("/api/export", json={"selection": list(ids.values()), "dest": str(dest), "format": "gif"}, headers=H)
        assert r.status == 422
        r = await (await c.post("/api/export", json={"selection": {"view": {}}, "dest": str(dest), "format": "jpeg", "size": 64, "quality": 80}, headers=H)).json()
        assert r.get("state") == "running" and r["total"] == 3, r
        for _ in range(100):
            st = await (await c.get("/api/export", headers=H)).json()
            if st["state"] != "running":
                break
            time.sleep(0.05)
        assert st == {**st, "state": "done", "done": 3, "written": 3, "failed": []}
        assert sorted(os.listdir(dest)) == ["f0.jpg", "f1.jpg", "f2.jpg"]
    run(lib, go)
