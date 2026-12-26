"""Run through a workflow (runs.py): pictures sent to a stand-in for ComfyUI's own /upload/image and /prompt (no ComfyUI
here: check it against a real one)."""
import asyncio
import io
import json
import os
import random

import pytest
from aiohttp import web
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from conftest import image
from edge import Edge, find_edge
from mlgallery import comfy, runs
from test_comfy import free_port
from test_compare import read_all
from test_server import H, run
from test_ui_places import server, tick, until  # noqa: F401
from test_ui_words import SHOWN, TOAST, button, fine

UPSCALE = {"1": {"class_type": "LoadImage", "inputs": {"image": "old one.png"}, "_meta": {"title": "The picture"}},
           "2": {"class_type": "LoadImageMask", "inputs": {"image": "mask.png [input]", "channel": "red"}},
           "3": {"class_type": "KSampler", "inputs": {"seed": 41, "steps": 4}},
           "4": {"class_type": "ImageUpscaleWithModel", "inputs": {"image": ["1", 0]}}}
SEEN = {"nodes": [{"id": 1, "type": "LoadImage", "widgets_values": ["old one.png", "image"]}, {"id": 3, "type": "KSampler", "widgets_values": [41, "randomize", 4]}], "links": []}
VIDEO = {"7": {"class_type": "LoadImage", "inputs": {"image": "start.png"}}, "8": {"class_type": "VHS_VideoCombine", "inputs": {"images": ["7", 0]}}}
PLAIN = {"3": {"class_type": "KSampler", "inputs": {"seed": 1}}, "9": {"class_type": "SaveImage", "inputs": {"images": ["3", 0]}}}


def made_by(path, prompt, workflow=None, seed=0, at=None):
    info = PngInfo()
    info.add_text("prompt", json.dumps(prompt))
    if workflow:
        info.add_text("workflow", json.dumps(workflow))
    im = Image.new("RGB", (64, 48), (seed * 20 % 255, 90, 60))
    im.save(path, pnginfo=info)
    if at:
        os.utime(path, (at, at))


async def fake_comfy(refuse_after=None):
    got = {"files": {}, "prompts": []}

    async def upload(request):
        f = await request.post()
        assert f["type"] == "input" and f["subfolder"] == runs.SUB
        data, name = f["image"].file.read(), f["image"].filename
        Image.open(io.BytesIO(data)).load()
        while got["files"].get(name, data) != data:  # (as ComfyUI does: another picture of that name gets a number)
            name = "1 " + name
        got["files"][name] = data
        return web.json_response({"name": name, "subfolder": f["subfolder"], "type": "input"})

    async def prompt(request):
        if refuse_after is not None and len(got["prompts"]) >= refuse_after:
            return web.json_response({"error": {"message": "Prompt outputs failed validation"}, "node_errors": {}}, status=400)
        got["prompts"].append(await request.json())
        return web.json_response({"prompt_id": f"p{len(got['prompts'])}"})
    app = web.Application(client_max_size=1 << 26)
    app.router.add_post("/upload/image", upload)
    app.router.add_post("/prompt", prompt)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return runner, f"http://127.0.0.1:{port}", got


def test_the_picture_goes_in_and_the_workflow_says_so():
    assert [(x["id"], x["title"]) for x in runs.loaders(UPSCALE)] == [("1", "The picture"), ("2", "LoadImageMask")] and runs.loaders(PLAIN) == [] == runs.loaders(None)
    p, w = runs.prepare({"prompt": UPSCALE, "workflow": SEEN}, "1", "x/new.png", rnd=random.Random(1))
    new = p["3"]["inputs"]["seed"]
    assert p["1"]["inputs"]["image"] == "x/new.png" and p["2"]["inputs"]["image"] == "mask.png [input]" and new != 41
    assert w["nodes"][0]["widgets_values"] == ["x/new.png", "image"] and w["nodes"][1]["widgets_values"] == [new, "randomize", 4]
    assert UPSCALE["1"]["inputs"]["image"] == "old one.png" and SEEN["nodes"][1]["widgets_values"][0] == 41  # (theirs untouched)
    named = {"nodes": [{**SEEN["nodes"][0], "widgets_values_named": {"image": "old one.png", "upload": "image"}},  # (as ComfyUI 0.49 saves it)
                       {**SEEN["nodes"][1], "widgets_values_named": {"seed": 41, "control_after_generate": "randomize", "steps": 41}}]}
    p, w = runs.prepare({"prompt": UPSCALE, "workflow": named}, "1", "x/new.png", rnd=random.Random(1))
    assert w["nodes"][0]["widgets_values"][0] == "x/new.png" and w["nodes"][0]["widgets_values_named"] == {"image": "x/new.png", "upload": "image"}
    assert w["nodes"][1]["widgets_values"][0] == new and w["nodes"][1]["widgets_values_named"] == {"seed": new, "control_after_generate": "randomize", "steps": 41}
    assert named["nodes"][1]["widgets_values_named"]["seed"] == 41
    assert "widgets_values_named" not in runs.prepare({"prompt": UPSCALE, "workflow": SEEN}, "1", "x/new.png")[1]["nodes"][0]
    p, w = runs.prepare({"prompt": UPSCALE}, "2", "m.png", "same")
    assert p["3"]["inputs"]["seed"] == 41 and p["2"]["inputs"]["image"] == "m.png" and w is None
    with pytest.raises(comfy.ComfyError):
        runs.prepare({"prompt": UPSCALE}, "3", "m.png")


@pytest.fixture
def used(lib, tmp_path):
    g = tmp_path / "g"
    os.makedirs(g / "sub")
    made_by(g / "up1.png", UPSCALE, SEEN, 1, 1000)
    made_by(g / "up2.png", UPSCALE, SEEN, 2, 3000)
    made_by(g / "vid.png", VIDEO, None, 3, 2000)
    made_by(g / "plain.png", PLAIN, None, 4, 4000)
    image(g / "a.png", seed=5)
    image(g / "sub" / "a.png", seed=6)
    Image.new("RGB", (30, 20), (9, 9, 9)).save(g / "scan.tiff")
    (g / "clip.mp4").write_bytes(b"\0" * 64)
    read_all(lib, lib.add_folder(str(g)))
    with lib.db.read() as c:
        return {r[0]: r[1] for r in c.execute("SELECT rel, id FROM files")}


def test_the_workflows_you_have_used(lib, used):
    got = runs.workflows(lib.db)
    assert [(w["name"], w["kind"], w["n"], w["seeds"], len(w["loaders"])) for w in got["workflows"]] == [("up2.png", "upscale", 2, 1, 2), ("vid.png", "video", 1, 0, 1)]
    assert got["all"] and got["looked"] == 4
    assert runs.workflows(lib.db, budget=-1) == {"workflows": [], "looked": 0, "all": False}


def test_the_route(lib, used):
    picks = [used["a.png"], used["sub/a.png"], used["scan.tiff"], used["clip.mp4"]]

    async def fn(c):
        async def ask(**b):
            r = await c.post("/api/runs", json={"selection": picks, "workflow": used["up2.png"], "node": "1", **b}, headers=H)
            return r.status, await r.json()
        runner, url, got = await fake_comfy()
        lib.settings.update({"comfy_url": url})
        try:
            assert (await (await c.get("/api/runs", headers=H)).json())["most"] == runs.MOST
            assert await ask(check=True) == (200, {"n": 3, "left": 1}) and not got["files"] and not got["prompts"]
            assert (await ask(workflow=used["plain.png"]))[0] == 422 and (await ask(workflow="x"))[0] == 400 and (await ask(node="3"))[0] == 502
            assert (await ask(selection=[used["clip.mp4"]]))[0] == 422 and not got["prompts"]
            got["files"].clear()
            assert await ask() == (200, {"queued": 3, "ids": ["p1", "p2", "p3"]})
        finally:
            await runner.cleanup()
        assert sorted(got["files"]) == ["1 a.png", "a.png", "scan.png"]  # (a TIFF goes as a PNG; two of one name are told apart)
        names = [p["prompt"]["1"]["inputs"]["image"] for p in got["prompts"]]
        assert sorted(names) == [f"{runs.SUB}/{n}" for n in ("1 a.png", "a.png", "scan.png")]
        assert len({p["prompt"]["3"]["inputs"]["seed"] for p in got["prompts"]}) == 3
        assert [p["extra_data"]["extra_pnginfo"]["workflow"]["nodes"][0]["widgets_values"][0] for p in got["prompts"]] == names
        runner, url, got = await fake_comfy(refuse_after=1)
        lib.settings.update({"comfy_url": url})
        try:
            status, said = await ask()
            assert status == 502 and said["error"].endswith("failed validation. 1 of 3 were queued before it.") and len(got["files"]) == 2
        finally:
            await runner.cleanup()
        status, said = await ask()
        assert status == 502 and "isn't running" in said["error"]
        was, runs.MOST = runs.MOST, 2
        try:
            assert (await ask())[0] == 422
        finally:
            runs.MOST = was
    run(lib, fn)


@pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
def test_the_dialog(server):  # noqa: F811
    url, api, g = server
    was = api("/settings")["settings"].get("comfy_url") or ""

    async def go():
        runner, comfy_url, got = await fake_comfy()
        api("/settings", {"comfy_url": comfy_url})
        try:
            async with Edge(url, 1300, 850) as e:
                await e.wait(SHOWN)
                await tick(e, "p00.png", "p01.png", "p02.png")
                OPEN = "[...document.querySelectorAll('.menu-item')].find(b => b.innerText.includes('Run through a workflow')).click(); true"
                more = "document.querySelector('#selbar [aria-label=\"More\"], .selbar [aria-label=\"More\"]').click(); true"
                await e.js(more)
                await e.wait("document.querySelector('.menu')")
                await e.js(OPEN)
                await e.wait("document.querySelector('dialog')?.innerText.includes('Run one in ComfyUI once')")
                assert await e.js("document.querySelector('dialog button[type=submit]').disabled")
                await e.js("document.querySelector('dialog').close(); true")
                made_by(g / "up.png", UPSCALE, SEEN, 1, 1.7e9)
                made_by(g / "vid.png", VIDEO, None, 3, 1.6e9)
                await asyncio.to_thread(until, lambda: len(api("/files?q=has:workflow")["items"]) == 2)
                await e.js(more)
                await e.wait("document.querySelector('.menu')")
                await e.js(OPEN)
                await e.wait("document.querySelectorAll('.run-wf').length === 2")
                said = await e.js("document.querySelector('dialog').innerText")
                assert "3 runs are queued in ComfyUI at" in said and "Queue 3" in said and "50 at a time" in said and not got["prompts"]
                await asyncio.sleep(0.5)
                await e.shot("tests/out/shots/runs.png")
                assert await e.js("document.querySelector('dialog select').options.length") == 2
                await button(e, "Queue 3", "document.querySelector('dialog')")
                await e.wait(f"{TOAST}.includes('3 pictures queued in ComfyUI')")
                await fine(e)
        finally:
            api("/settings", {"comfy_url": was})
            await runner.cleanup()
        assert len(got["prompts"]) == 3 and set(got["files"]) == {"p00.png", "p01.png", "p02.png"}
    asyncio.run(go())
