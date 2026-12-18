"""Queue variations: a file's graph put back in ComfyUI's queue with new seeds, against a stand-in for ComfyUI's
own /prompt (no ComfyUI here: check it against a real one)."""
import asyncio
import json
import os
import random

import pytest
from aiohttp import web

from mlgallery import comfy
from sample_media import generation, make_image
from test_comfy import free_port
from test_compare import a1111, read_all
from test_server import H, run

GRAPH = {"3": {"class_type": "KSampler", "inputs": {"seed": 41, "steps": 20, "model": ["4", 0]}},
         "9": {"class_type": "SamplerCustom", "inputs": {"noise_seed": ["12", 0]}},  # (from another node: not its own)
         "12": {"class_type": "PrimitiveInt", "inputs": {"noise_seed": 7}},
         "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "a.safetensors"}}}


async def fake_prompt(refuse_after=None):
    got = []

    async def prompt(request):
        body = await request.json()
        if refuse_after is not None and len(got) >= refuse_after:
            return web.json_response({"error": {"type": "prompt_outputs_failed_validation", "message": "Prompt outputs failed validation"},
                                      "node_errors": {"4": {"errors": [{"message": "Value not in list", "details": "ckpt_name: 'a.safetensors' not in []"}]}}}, status=400)
        got.append(body)
        return web.json_response({"prompt_id": f"p{len(got)}", "number": len(got), "node_errors": {}})
    app = web.Application()
    app.router.add_post("/prompt", prompt)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return runner, f"http://127.0.0.1:{port}", got


def test_the_seeds_and_the_variations():
    assert comfy.seed_inputs(GRAPH) == [("3", "seed", 41), ("12", "noise_seed", 7)]
    nxt = comfy.variations(GRAPH, 3, "next")
    assert [(p["3"]["inputs"]["seed"], p["12"]["inputs"]["noise_seed"]) for p in nxt] == [(42, 8), (43, 9), (44, 10)]
    assert GRAPH["3"]["inputs"]["seed"] == 41 and nxt[0]["9"]["inputs"]["noise_seed"] == ["12", 0]  # (the graph itself untouched)
    rnd = comfy.variations(GRAPH, 4, rnd=random.Random(1))
    assert len({p["3"]["inputs"]["seed"] for p in rnd}) == 4 and all(0 <= p["3"]["inputs"]["seed"] <= comfy.SEED_MAX for p in rnd)
    with pytest.raises(comfy.ComfyError, match="no seed"):
        comfy.variations({"1": {"class_type": "LoadImage", "inputs": {"image": "x.png"}}}, 2)
    with pytest.raises(comfy.ComfyError, match="1 to 16"):
        comfy.variations(GRAPH, 17)


def test_queued_with_the_workflow_and_what_comfy_said():
    wf = {"nodes": [{"id": 3}], "links": []}

    async def go():
        runner, url, got = await fake_prompt()
        try:
            ids = await comfy.queue(url, comfy.variations(GRAPH, 2, "next"), wf)
            assert ids == ["p1", "p2"] and got[0]["extra_data"] == {"extra_pnginfo": {"workflow": wf}}
            assert got[1]["prompt"]["3"]["inputs"]["seed"] == 43
        finally:
            await runner.cleanup()
        runner, url, got = await fake_prompt(refuse_after=1)
        try:
            with pytest.raises(comfy.ComfyError, match=r"\(1 queued before it\): Prompt outputs failed validation: ckpt_name"):
                await comfy.queue(url, comfy.variations(GRAPH, 3), None)
        finally:
            await runner.cleanup()
        with pytest.raises(comfy.ComfyError, match="isn't running"):
            await comfy.queue(f"http://127.0.0.1:{free_port()}", [GRAPH], None)
    asyncio.run(go())


def test_the_route(lib, tmp_path):
    rnd = random.Random(3)
    os.makedirs(tmp_path / "g")
    make_image(str(tmp_path / "g" / "comfy.png"), (96, 64), 3, generation(0, rnd, (96, 64)))
    a1111(tmp_path / "g" / "a1111.png", "a robot", seed=1)
    ids = read_all(lib, lib.add_folder(str(tmp_path / "g")))

    async def fn(c):
        lib.settings.update({"comfy_url": f"http://127.0.0.1:{free_port()}"})
        r = await c.post(f"/api/file/{ids['comfy.png']}/variations", json={"count": 2}, headers=H)
        assert r.status == 502 and "isn't running" in (await r.json())["error"]
        r = await c.post(f"/api/file/{ids['a1111.png']}/variations", json={"count": 2}, headers=H)
        assert r.status == 422 and "no ComfyUI graph" in (await r.json())["error"]
        runner, url, got = await fake_prompt()
        lib.settings.update({"comfy_url": url})
        try:
            r = await (await c.post(f"/api/file/{ids['comfy.png']}/variations", json={"count": 3, "seeds": "next"}, headers=H)).json()
            assert r["queued"] == 3 and len(got) == 3 and got[0]["extra_data"]["extra_pnginfo"]["workflow"]["nodes"]
            r = await c.post(f"/api/file/{ids['comfy.png']}/variations", json={"count": 40}, headers=H)
            assert r.status == 422
        finally:
            await runner.cleanup()
    run(lib, fn)
