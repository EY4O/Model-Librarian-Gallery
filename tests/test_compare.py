"""Compare: what differs between what made a few pictures (the settings, LoRAs and prompt parts), and its route."""
import os

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from mlgallery import compare, scan


def a1111(path, prompt, seed, *, cfg=7, steps=20, negative="blurry, lowres", size=(64, 64)):
    """A PNG with A1111's parameters text: the settings given."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    m = PngInfo()
    m.add_text("parameters", f"{prompt}\nNegative prompt: {negative}\nSteps: {steps}, Sampler: Euler a, CFG scale: {cfg}, Seed: {seed}, "
                             f"Size: {size[0]}x{size[1]}, Model: sample_model")
    Image.new("RGB", size, (seed % 255, 40, 90)).save(path, pnginfo=m)


def read_all(lib, folder):
    scan.scan_folder(lib.db, folder)
    with lib.db.read() as c:
        rows = c.execute("SELECT f.id, f.rel, f.kind, d.path FROM files f JOIN folders d ON d.id=f.folder_id").fetchall()
    for r in rows:
        lib.meta.read_one(r)
    return {r["name"]: r["id"] for r in lib.files(limit=50)["items"]}


@pytest.fixture
def batch(lib, tmp_path):
    root = tmp_path / "batch"
    a1111(root / "a.png", "a lighthouse, paper cut style, <lora:inkwash:0.8>", seed=1)
    a1111(root / "b.png", "a lighthouse, paper cut style, <lora:inkwash:0.6>", seed=2)
    a1111(root / "c.png", "a lighthouse, watercolor, <lora:inkwash:0.8>, <lora:grain:1>", seed=3, cfg=5)
    return read_all(lib, lib.add_folder(str(root)))


def test_only_what_differs_is_listed(lib, batch):
    out = compare.compare(lib, [batch["a.png"], batch["b.png"], batch["c.png"]])
    assert [f["name"] for f in out["files"]] == ["a.png", "b.png", "c.png"]
    rows = {d["key"]: d["values"] for d in out["differs"]}
    assert rows["seed"] == [1, 2, 3] and rows["cfg"] == [7, 7, 5]
    assert "steps" not in rows and "sampler" not in rows and "model" not in rows and "size" not in rows  # (the same in all)
    assert rows["lora:inkwash"] == ["0.8", "0.6", "0.8"]
    assert rows["lora:grain"] == [None, None, "1"]  # (only in c)
    assert out["common"] == ["a lighthouse"]
    assert out["own"] == [["paper cut style"], ["paper cut style"], ["watercolor"]]
    assert out["neg_own"] == [[], [], []]


def test_order_is_kept_and_repeats_and_unknown_ids_left_out(lib, batch):
    out = compare.compare(lib, [batch["c.png"], batch["a.png"], batch["c.png"], 99999])
    assert [f["name"] for f in out["files"]] == ["c.png", "a.png"]
    assert len(compare.compare(lib, list(batch.values()) * 5)["files"]) == 3


def test_at_most_eight(lib, tmp_path):
    root = tmp_path / "many"
    for i in range(10):
        a1111(root / f"m{i}.png", "a robot", seed=i)
    ids = list(read_all(lib, lib.add_folder(str(root))).values())
    assert len(compare.compare(lib, ids)["files"]) == compare.MAX == 8


def test_files_without_generation_data(lib, tmp_path):
    from conftest import image
    root = tmp_path / "plain"
    image(root / "p1.png", seed=1)
    image(root / "p2.png", (80, 40), seed=2)
    ids = read_all(lib, lib.add_folder(str(root)))
    out = compare.compare(lib, [ids["p1.png"], ids["p2.png"]])
    assert [f["has_generation"] for f in out["files"]] == [False, False]
    assert [d["key"] for d in out["differs"]] == ["size"] and out["common"] == [] and out["own"] == [[], []]


def test_the_route(lib, batch):
    from test_server import H, run

    async def go(client):
        r = await client.get(f"/api/compare?ids={batch['a.png']},{batch['b.png']}", headers=H)
        assert r.status == 200
        body = await r.json()
        assert [f["name"] for f in body["files"]] == ["a.png", "b.png"]
        assert (await client.get(f"/api/compare?ids={batch['a.png']}", headers=H)).status == 400  # (one alone)
        assert (await client.get("/api/compare?ids=a,b", headers=H)).status == 400
    run(lib, go)
