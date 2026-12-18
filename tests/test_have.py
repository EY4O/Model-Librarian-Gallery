"""The details panel's models: in your models folder or not, and Get it, which hands what's missing to Model Librarian."""
import asyncio

import pytest

from test_comfy import fake_comfy
from test_compare import a1111, read_all
from test_server import H, run


@pytest.fixture
def ml(tmp_path, monkeypatch):
    root = tmp_path / "models"
    d = root / ".sm_model_fetcher"
    d.mkdir(parents=True)
    (d / "registry.json").write_text("{}", encoding="utf-8")
    for rel in ["checkpoints/SDXL/Sample_Model.safetensors", "loras/style/ink.safetensors"]:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    monkeypatch.setenv("MLG_ML_DATA", str(d))
    return str(d)


@pytest.fixture
def made(lib, tmp_path):
    a1111(tmp_path / "g" / "a.png", "a robot, <lora:Ink:0.8>, <lora:grain:1>", seed=1)
    return read_all(lib, lib.add_folder(str(tmp_path / "g")))["a.png"]


def test_which_models_you_have(lib, ml, made):
    lib.models._cache = None
    have = {u["name"]: u["have"] for u in lib.info(made)["uses"]}
    # by the file's name, without its folders or extension, capitals aside
    assert have == {"sample_model": True, "Ink": True, "grain": False}
    assert lib.models.have("vae", "anything") is None  # (a kind Model Librarian doesn't list)
    assert lib.models.have("lora", None, "loras/other/INK.safetensors") is True


def test_without_model_librarian_it_cant_tell(lib, made, monkeypatch, tmp_path):
    monkeypatch.setenv("MLG_ML_DATA", str(tmp_path / "not-there"))
    lib.models._cache = None
    assert {u["have"] for u in lib.info(made)["uses"]} == {None}


def test_get_it_saves_a_recipe_and_opens_it_in_model_librarian(lib, ml, made):
    async def fn(c):
        lib.settings.update({"comfy_url": "http://127.0.0.1:9"})  # (nothing there)
        r = await c.post(f"/api/file/{made}/get-models", headers=H)
        assert r.status == 502 and "isn't running" in (await r.json())["error"]
        runner, url, got = await fake_comfy(clients=1)
        lib.settings.update({"comfy_url": url})
        try:
            r = await (await c.post(f"/api/file/{made}/get-models", headers=H)).json()
            assert r["clients"] == 1 and r["recipe"]["title"]
            sent = got[-1]["recipe"]
            assert sent["id"] == r["recipe"]["id"] and {l["name"] for l in sent.get("loras") or []} >= {"grain"}
        finally:
            await runner.cleanup()
        assert (await c.post("/api/file/999999/get-models", headers=H)).status == 404
    run(lib, fn)
