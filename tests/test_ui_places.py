"""The window keeps its place, in headless Edge: files arriving, being culled or deleted never move what the keyboard, the
viewer or the selection is on to another picture."""
import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request

import pytest

from conftest import image
from edge import Edge, find_edge

pytestmark = pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
N = 14


@pytest.fixture
def server(tmp_path):
    g = tmp_path / "g"
    for i in range(N):  # p00 the newest
        os.utime(image(g / f"p{i:02}.png", (64, 48), seed=i), (time.time() - 3600 - i * 60,) * 2)
    p = subprocess.Popen([sys.executable, "-m", "mlgallery", "--server", "--data", str(tmp_path / "data")], cwd=ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    url = p.stdout.readline().strip()
    base, token = url.split("/?t=")

    def api(path, body=None):
        req = urllib.request.Request(base + "/api" + path, data=json.dumps(body).encode() if body else None,
                                     headers={"X-MLG-Token": token, "Content-Type": "application/json"}, method="POST" if body else "GET")
        with urllib.request.urlopen(req) as r:
            return json.load(r)
    api("/library/kind", {"kind": "ai"})
    api("/folders", {"path": str(g)})
    until(lambda: api("/status")["files"] == N and not api("/status")["thumbs_pending"])
    yield url, api, g
    p.terminate()
    p.wait(10)


def until(fn, seconds=60):
    end = time.time() + seconds
    while not fn():
        assert time.time() < end, "it never happened"
        time.sleep(0.2)


def test_delete_while_two_refreshes_are_on_their_way(server):
    """A key pressed on a tile that's on the screen does what it says, however many answers are still to come."""
    url, api, g = server
    slow = "const ask = window.fetch; window.late = 0; window.asked = 0; window.fetch = async (u, o) => { if (window.late && String(u).startsWith('/api/files?') && ++asked) await new Promise(r => setTimeout(r, late)); return ask(u, o); };"

    async def go():
        async with Edge(url, init=slow) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N}")
            await tick(e, "p05", "p06")  # (two: a star for several fetches the grid again)
            await e.js("[...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label').includes('p05')).focus(); window.late = 2500; true")
            for n, k in enumerate("34", 1):
                await press(e, k)
                await e.wait(f"window.asked >= {n}")
            await press(e, "Escape")
            await e.js("document.querySelector('.tile').focus(); document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'Delete', bubbles: true})); true")
            await asyncio.to_thread(until, lambda: api("/status")["trash"] == 1, 5)
            await e.js("window.late = 0; true")
            await e.wait(f"document.querySelectorAll('.tile').length === {N - 1}")
    asyncio.run(go())


NAME = "document.getElementById('v-name').textContent"
FOCUSED = "document.activeElement?.closest?.('.tile')?.getAttribute('aria-label') || ''"


async def press(e, key, **mods):  # where the keyboard is, as a real key goes
    opts = json.dumps({"key": key, "bubbles": True, "cancelable": True, **mods})
    await e.js(f"(document.activeElement || document).dispatchEvent(new KeyboardEvent('keydown', {opts})); true")


async def tick(e, *names):  # Ctrl+click these
    for n in names:
        assert await e.js(f"(() => {{ const t = [...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label').includes('{n}'));"
                          " t?.dispatchEvent(new MouseEvent('click', {bubbles: true, ctrlKey: true})); return !!t; })()"), n


async def arrive(e, api, g, *names):
    for k, n in enumerate(names):
        image(g / n, (64, 48), seed=100 + ord(n[0]) + k)
    total = await e.js("Number(document.getElementById('all-count').textContent)")
    await asyncio.to_thread(until, lambda: api("/status")["files"] == total + len(names))
    await e.wait(f"Number(document.getElementById('all-count').textContent) === {total + len(names)}", timeout=30)


async def search(e, q):
    await e.js(f"const q = document.getElementById('q'); q.value = '{q} '; q.dispatchEvent(new Event('input')); true")


def test_files_that_arrive_move_nothing_you_are_on(server):
    url, api, g = server

    async def go():
        async with Edge(url) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N}")
            # the keyboard stays on its picture
            await e.js("[...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label').includes('p05.png')).focus(); true")
            await press(e, "ArrowRight")
            await e.wait(f"({FOCUSED}).includes('p06.png')")
            await arrive(e, api, g, "new-a.png", "new-b.png")
            await e.wait(f"document.querySelectorAll('.tile').length === {N + 2} && ({FOCUSED}).includes('p06.png')")
            # the viewer: Delete goes on to the picture after it, though files came meanwhile
            await press(e, " ")
            await e.wait(f"!document.getElementById('viewer').hidden && {NAME} === 'p06.png'")
            await arrive(e, api, g, "new-c.png", "new-d.png", "new-e.png")
            await press(e, "Delete")
            await e.wait(f"{NAME} === 'p07.png'")
            await press(e, "ArrowRight")
            await e.wait(f"{NAME} === 'p08.png'")
            # closed after more came: back in the grid on that picture
            await arrive(e, api, g, "new-f.png")
            await press(e, "Escape")
            await e.wait(f"document.getElementById('viewer').hidden && ({FOCUSED}).includes('p08.png')")
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_culling_skips_nothing_and_leaves_no_hidden_selection(server):
    url, api, g = server

    async def go():
        async with Edge(url) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N}")
            await search(e, "is:unflagged")
            await e.wait("document.getElementById('count').textContent.includes('match')")
            await e.click(".tile")
            await e.wait(f"{NAME} === 'p00.png'")
            for k in range(3):  # picked: on to the next each time
                await press(e, "ArrowUp")
                await e.wait(f"{NAME} === 'p{k + 1:02}.png'")
            await press(e, "Delete")
            await e.wait(f"{NAME} === 'p04.png'")
            # the picture on show leaves the view: → is the one after it, ← the one before
            item = next(i for i in api("/files?limit=50")["items"] if i["name"] == "p04.png")
            assert item["flag"] is None
            await press(e, "Escape")
            await e.wait("document.getElementById('viewer').hidden")
            # rejected, they leave the grid, and the selection with it: Delete takes only what's picked since
            await tick(e, "p05.png", "p06.png", "p07.png")
            await e.wait("document.querySelector('.sel-n').textContent === '3 selected'")
            await e.js("[...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label').includes('p06.png'))"
                       ".dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 300, clientY: 300})); true")
            await e.js("[...document.querySelectorAll('.menu .menu-item')].find(b => b.textContent.startsWith('Reject')).click(); true")
            await e.wait("document.getElementById('selbar').hidden && ![...document.querySelectorAll('.tile')].some(t => t.getAttribute('aria-label').includes('p06.png'))")
            await tick(e, "p09.png")
            await e.wait("document.querySelector('.sel-n').textContent === '1 selected'")
            await press(e, "Delete")
            await e.wait("document.querySelector('.toast')?.textContent.startsWith('1 file moved to the Trash')")
            assert {i["name"] for i in api("/files?sort=trashed")["items"]} == {"p03.png", "p09.png"}
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_an_or_stays_in_the_view_it_is_typed_in(server):
    """In an album, with a filter, on the phone: what an OR finds, and what Select all takes, is in there."""
    url, api, g = server
    ids = {i["name"]: i["id"] for i in api("/files")["items"]}
    api("/ops/bulk", {"selection": [ids["p00.png"], ids["p05.png"]], "action": "album", "value": "Trip"})
    api("/ops/bulk", {"selection": [ids["p01.png"], ids["p05.png"]], "action": "favorite", "value": True})
    names = "[...document.querySelectorAll('.tile')].map(t => t.getAttribute('aria-label')).join()"

    async def go():
        async with Edge(url, 1300, 850) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N}")
            await e.js("[...document.querySelectorAll('#albums .nav-item')].find(a => a.textContent.includes('Trip')).click(); true")
            await e.wait("document.querySelectorAll('.tile').length === 2")
            for typed in ("p00 OR p01 OR p02", "p00) OR p01 OR p02", '"p00" OR (p01 OR p02'):  # (a bracket or quote left open too)
                await search(e, typed)
                await e.wait("document.getElementById('count').textContent === '1 match'")
                await e.wait(names + ".includes('p00')")
            await e.key("a", ctrlKey=True)
            await e.wait("!document.getElementById('selbar').hidden")
            assert "1 " in await e.js("document.querySelector('.sel-n').textContent")
            await e.key("Escape")
            # everything, favourites only
            await e.click("#view-all")
            await e.click("#f-fav")
            await search(e, "p01 OR p02 OR p03")
            await e.wait("document.getElementById('count').textContent === '1 match'")
            await e.wait(names + ".includes('p01')")
            # saved: the filter and what's typed are a rule each, so it holds there too
            await e.click("#save-search")
            await e.wait("document.querySelector('dialog[open]')")
            values = await e.js("[...document.querySelectorAll('dialog[open] input')].map(i => i.value)")
            assert "is:fav" in values and "p01 OR p02 OR p03" in values, values
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
        async with Edge(url.replace("/?t=", "/m?t="), 390, 844) as e:
            await e.wait(f"document.querySelectorAll('.p-tile').length === {N}")
            await e.js("[...document.querySelectorAll('.p-bar .p-tab')].find(b => b.innerText === 'Browse').click(); true")
            await e.wait("document.querySelector('.p-browse')?.innerText.includes('Trip')")
            await e.js("[...document.querySelectorAll('.p-browse button')].find(b => b.innerText.includes('Trip')).click(); true")
            await e.wait("document.querySelectorAll('.p-tile').length === 2")
            await e.js("[...document.querySelectorAll('.p-bar .p-tab')].find(b => b.innerText === 'Search').click(); true")
            await e.wait("document.querySelector('.p-search')")
            await e.js("const q = document.querySelector('.p-search'); q.value = 'p00 OR p01 OR p02'; q.dispatchEvent(new Event('input')); true")
            await e.wait("document.querySelectorAll('.p-tile').length === 1")
    asyncio.run(go())


def test_tagging_several_from_the_dialog(server):
    url, api, g = server

    async def go():
        async with Edge(url, 1300, 850) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N}")
            for mode, typed, left in (("tag", "dusk, coast", 2), ("untag", "coast", 0)):
                await tick(e, "p01", "p02")
                await e.wait("!document.getElementById('selbar').hidden")
                await e.js("[...document.querySelectorAll('#selbar .btn')].find(b => b.textContent.startsWith('Tag')).click(); true")
                await e.wait("document.querySelector('dialog[open] input[aria-label=Tags]')")
                await e.js(f"""const d = document.querySelector('dialog[open]'); d.querySelector('select').value = '{mode}';
                    d.querySelector('input[aria-label=Tags]').value = '{typed}'; d.querySelector('button[type=submit]').click(); true""")
                await e.wait(f"[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('{'Tagged' if mode == 'tag' else 'Untagged'} 2 files')) && !document.querySelector('dialog')")
                assert api("/files?q=tag:dusk")["total"] == 2 and api("/files?q=tag:coast")["total"] == left
                await e.key("Escape")
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
    asyncio.run(go())


def test_an_export_that_takes_a_while_says_when_its_done(server):
    """Looked at while it runs (more than once), then what it did, and what couldn't be."""
    url, api, g = server
    slow = """const real = window.fetch; let n = 0, begun = false; const st = {state: 'running', done: 1, total: 3, written: 2, dest: 'X:/out', lost: 0, failed: []};
        window.fetch = (u, o) => String(u).split('?')[0] === '/api/export' ? Promise.resolve(new Response(JSON.stringify((begun ||= o?.method === 'POST') ? o?.method === 'POST' || ++n < 3 ? st
            : {...st, state: 'done', done: 3, failed: [{name: 'p01.png', error: 'it is in use'}]} : {state: 'idle'}), {headers: {'Content-Type': 'application/json'}})) : real(u, o);"""

    async def go():
        async with Edge(url, 1300, 850, init=slow) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N}")
            await tick(e, "p01", "p02")
            await e.wait("!document.getElementById('selbar').hidden")
            await e.click('#selbar button[aria-label="More"]')
            await e.wait("document.querySelector('.menu-item')")
            await e.js("[...document.querySelectorAll('.menu-item')].find(b => b.textContent.includes('Export')).click(); true")
            await e.wait("document.querySelector('dialog[open] input[aria-label=Folder]')")
            await e.js("const d = document.querySelector('dialog[open]'); d.querySelector('input[aria-label=Folder]').value = 'X:/out'; d.querySelector('button[type=submit]').click(); true")
            await e.wait("document.querySelector('.toast.job')?.textContent.includes('Exporting 1 of 3 files')")
            await e.wait("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('Exported 2 files to out.') && t.textContent.includes('p01.png, it is in use'))")
            assert not await e.js("!!document.querySelector('.toast.job') || window.__errors.length")
    asyncio.run(go())


def test_the_marking_keys_and_ctrl_z(server):
    url, api, g = server

    def ratings():
        return {i["name"]: i["rating"] for i in api("/files?limit=50")["items"] if i["rating"]}

    async def go():
        async with Edge(url) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N}")
            await tick(e, "p01.png", "p02.png", "p03.png")
            await e.js("[...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label').includes('p03.png')).focus(); true")
            await press(e, "4")
            await e.wait("document.querySelector('.toast')?.textContent.startsWith('Rated 3 files 4')")
            assert ratings() == {"p01.png": 4, "p02.png": 4, "p03.png": 4}
            await press(e, "Escape")
            await e.wait("document.getElementById('selbar').hidden")
            # one file, its own key: and Ctrl+Z takes back that, not what was done before it
            await e.js("[...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label').includes('p05.png')).focus(); true")
            await press(e, "2")
            await asyncio.to_thread(until, lambda: ratings().get("p05.png") == 2)
            await press(e, "z", ctrlKey=True)
            await e.wait("document.querySelector('.toast')?.textContent === 'Undone: Rated p05.png 2.'")
            assert ratings() == {"p01.png": 4, "p02.png": 4, "p03.png": 4}
            assert not await e.js("window.__errors.length")
    asyncio.run(go())
