"""Ways round the window, in headless Edge: Copy details, Undo in the viewer, a way back after a jump, Find similar in the
whole library, and the lists and Compare by keyboard."""
import asyncio
import json

import pytest

from edge import Edge, find_edge
from test_ui_places import N, press, server, until  # noqa: F401

pytestmark = pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
TILES = "document.querySelectorAll('.tile').length"
COUNT = "document.getElementById('count').textContent"


async def view(e, name):
    await e.js(f"document.getElementById('view-{name}').click(); true")


async def button(e, text, within="document"):
    await e.js(f"[...{within}.querySelectorAll('button')].find(b => b.innerText.trim() === {json.dumps(text)}).click(); true")


def test_copy_details(server):  # noqa: F811
    url, api, g = server

    async def go():
        async with Edge(url, init="window.__copied = null; Object.defineProperty(navigator, 'clipboard', "
                                  "{ value: { writeText: async (t) => { window.__copied = t; } } });") as e:
            await e.wait(f"{TILES} === {N}")
            await e.js("setTimeout(() => { null.secretBeach; }, 0); true")  # a mistake in the page itself
            await asyncio.to_thread(until, lambda: "The window: TypeError" in api("/details")["text"], 20)
            await view(e, "settings")
            await e.wait("[...document.querySelectorAll('button')].some(b => b.innerText === 'Copy details…')")
            await button(e, "Copy details…")
            await e.wait("document.querySelector('.details-text')")
            text = await e.js("document.querySelector('.details-text').value")
            assert f"{N} files (0 videos) in 1 folder" in text and "Window: Edge " in text and "The window: TypeError" in text
            assert "secretBeach" not in text and str(g) not in text and "p00" not in text
            assert (g.parent / "data" / "log.txt").exists()
            await button(e, "Copy", "document.querySelector('dialog')")
            await e.wait("!document.querySelector('dialog') && window.__copied")
            assert await e.js("window.__copied") == text
    asyncio.run(go())
