"""Settings, Space and History's runs, in headless Edge."""
import asyncio
import os
import sqlite3
import time

import pytest

from edge import Edge, find_edge
from test_ui_places import N, server, until  # noqa: F401

pytestmark = pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
SHOTS = os.environ.get("SPACE_SHOTS")  # a folder for screenshots, to look at


async def shot(e, name):
    if SHOTS:
        await asyncio.sleep(0.4)
        await e.shot(os.path.join(SHOTS, name + ".png"))


TEXT = "(document.querySelector('%s')?.textContent || '')"


def test_what_takes_space_and_clearing_it(server, tmp_path):
    url, api, g = server
    ids = {f["name"]: f["id"] for f in api("/files")["items"]}
    api("/ops/bulk", {"selection": [ids["p02.png"]], "action": "rate", "value": 5})
    api("/ops/trash", {"selection": [ids["p09.png"]]})
    for n in ("p01", "p02", "p03"):
        os.remove(g / f"{n}.png")
    api("/scan", {"x": 1})
    until(lambda: api("/status")["files"] == N - 4)
    db = next(os.path.join(d, f) for d, _, fs in os.walk(tmp_path / "data") for f in fs if f == "library.db")
    with sqlite3.connect(db, timeout=10) as c:
        c.execute("UPDATE files SET gone=? WHERE missing=1", (time.time() - 90000,))
    c.close()
    damaged = os.path.join(os.path.dirname(db), "library-damaged-2026-01-01-000000.db")
    with open(damaged, "wb") as f:
        f.write(b"x" * 30000)

    async def go():
        async with Edge(url) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N - 4}")
            await e.click("#view-settings")
            await e.wait("!!document.querySelector('.sp-rows')")
            await e.js("document.querySelector('.sp-rows').scrollIntoView({block: 'center'}); true")
            await e.wait("!!document.getElementById('sp-gone') && !!document.getElementById('sp-thumbs') && !!document.getElementById('sp-trash')")
            await shot(e, "space")
            await e.js("document.getElementById('sp-thumbs').focus(); true")
            await e.click("#sp-thumbs")
            await e.wait(TEXT % ".sp-rows" + ".includes('All in use')")
            assert await e.js("!!document.activeElement.closest('.sp-rows')")  # (its button is gone: the keyboard is still here)
            await e.click("#sp-damaged")  # (asked first)
            await e.wait(TEXT % "dialog" + ".includes('nowhere else')")
            assert os.path.exists(damaged)
            await e.click("dialog button[type=submit]")
            await e.wait("!document.querySelector('dialog') && !document.getElementById('sp-damaged')")
            assert not os.path.exists(damaged)
            # what's gone: those with nothing of yours, and the rated one only when it's ticked
            await e.click("#sp-gone")
            await e.wait("document.querySelectorAll('.sp-gone li').length === 3")
            assert await e.js("document.activeElement.textContent") == "Cancel"
            assert "Clear 2 pictures" in await e.js(TEXT % "dialog button[type=submit]")
            assert "Has your rating or favourite" in await e.js(TEXT % "dialog")
            await shot(e, "gone")
            await e.click("dialog button[type=submit]")
            await e.wait("!document.querySelector('dialog') && " + TEXT % ".sp-rows" + ".includes('1 picture still on record')")
            await e.click("#sp-gone")
            await e.wait("document.querySelectorAll('.sp-gone li').length === 1 && document.querySelector('dialog button[type=submit]').disabled")
            await e.click("#sp-mine")
            await e.wait("!document.querySelector('dialog button[type=submit]').disabled")
            await e.click("dialog button[type=submit]")
            await e.wait(TEXT % ".sp-rows" + ".includes('None on record')")
            assert (await asyncio.to_thread(api, "/space"))["backups"]["n"] == 2  # (one from before each clearing)
            await e.click("#sp-trash")
            await e.wait("document.querySelectorAll('.tile').length === 1")
    asyncio.run(go())
    assert sorted(os.listdir(g))[-1] == "p13.png" and api("/status")["trash"] == 1  # (nothing beside it was touched)


def test_a_run_is_one_line_in_history(server):
    url, api, g = server
    ids = {f["name"]: f["id"] for f in api("/files")["items"]}
    for n in ("p01", "p02", "p03", "p04"):
        api("/ops/trash", {"selection": [ids[n + ".png"]]})
    api("/ops/bulk", {"selection": [ids["p06.png"]], "action": "flag", "value": -1})

    async def go():
        async with Edge(url) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N - 4}")
            await e.click("#view-history")
            await e.wait("document.querySelectorAll('.history > li').length === 2")
            assert "Moved 4 files to the Trash" in await e.js("document.querySelectorAll('.history > li')[1].textContent")
            await e.click(".h-steps summary")
            await e.wait("document.querySelectorAll('.h-steps li').length === 4")
            assert "Moved p04.png to the Trash" in await e.js("document.querySelector('.h-steps li').textContent")
            await shot(e, "history")
            # one of them by itself, then the rest together
            await e.js("document.querySelector('.h-steps li button').click(); true")
            await asyncio.to_thread(until, lambda: api("/status")["trash"] == 3, 10)
            await e.wait("[...document.querySelectorAll('.history > li')].some(l => l.textContent.includes('Moved 3 files to the Trash'))")
            await e.js("[...document.querySelectorAll('.history > li > button')].find(b => b.textContent === 'Undo all').click(); true")
            await asyncio.to_thread(until, lambda: api("/status")["trash"] == 0, 10)
            await e.wait("![...document.querySelectorAll('button')].some(b => b.textContent === 'Undo all')")
            await shot(e, "history2")
    asyncio.run(go())
    assert api("/files")["total"] == N
