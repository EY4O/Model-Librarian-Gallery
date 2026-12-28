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


PLACE = "document.getElementById('v-pos').textContent"
NAME = "document.getElementById('v-name').textContent"
OPEN = "!document.getElementById('viewer').hidden"
TITLE = "document.getElementById('view-title').textContent"
CHIPS = "[...document.querySelectorAll('#chips .chip .v')].map(c => c.textContent).join()"
BACK = "document.getElementById('back')"
TOAST = "(document.querySelector('.toast:not(.job)')?.innerText || '')"


async def open_tile(e, name):
    assert await e.js(f"(() => {{ const t = [...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label').includes('{name}'));"
                      " t?.click(); return !!t; })()"), name
    await e.wait(f"{OPEN} && {NAME} === '{name}'")


def test_undo_in_the_viewer_goes_back_to_the_picture(server):  # noqa: F811
    url, api, g = server
    on = "document.getElementById('v-reject').getAttribute('aria-pressed')"

    async def go():
        async with Edge(url) as e:
            await e.wait(f"{TILES} === {N}")
            await open_tile(e, "p03.png")
            await e.js("document.getElementById('v-reject').click(); true")
            await e.wait(f"{NAME} === 'p04.png'")
            await e.js("document.getElementById('v-reject').click(); true")
            await e.wait(f"{NAME} === 'p05.png'")
            await e.js("document.getElementById('v-undo').click(); true")
            await e.wait(f"{NAME} === 'p04.png' && {on} === 'false'")
            await press(e, "z", ctrlKey=True)
            await e.wait(f"{NAME} === 'p03.png' && {on} === 'false'")
            # stars, taken back on the picture itself
            await press(e, "4")
            await e.wait("document.querySelectorAll('#v-stars .on').length === 4")
            await press(e, "z", ctrlKey=True)
            await e.wait("document.querySelectorAll('#v-stars .on').length === 0")
            # deleted, and back
            await press(e, "Delete")
            await e.wait(f"{NAME} === 'p04.png' && {PLACE} === '4 of {N - 1}'")
            await e.js("document.getElementById('v-undo').click(); true")
            await e.wait(f"{NAME} === 'p03.png' && {PLACE} === '4 of {N}'")
            # an edit not saved goes first: nothing on the server is touched
            await press(e, "5")
            await e.wait("document.querySelectorAll('#v-stars .on').length === 5")
            await press(e, "R", shiftKey=True)
            await e.wait("!document.getElementById('v-edit').hidden")
            await press(e, "z", ctrlKey=True)
            await e.wait("document.getElementById('v-edit').hidden")
            assert await e.js("document.querySelectorAll('#v-stars .on').length") == 5
    asyncio.run(go())


def test_a_way_back_after_a_jump(server):  # noqa: F811
    url, api, g = server
    api("/albums", {"name": "Trip"})
    ids = {f["name"]: f["id"] for f in api("/files")["items"]}
    api("/ops/bulk", {"selection": [ids[f"p{i:02}.png"] for i in range(6)], "action": "album", "value": "Trip"})
    api(f"/file/{ids['p02.png']}/tags", {"add": ["dusk"]})

    async def go():
        async with Edge(url) as e:
            await e.wait(f"{TILES} === {N}")
            assert await e.js(f"{BACK}.hidden")
            await e.js("[...document.querySelectorAll('#albums [role=treeitem]')].find(r => r.innerText.includes('Trip')).click(); true")
            await e.wait(f"{TITLE} === 'Trip' && {TILES} === 6")
            assert await e.js(f"{BACK}.hidden")  # (chosen in the sidebar: no button, but Alt+Left goes back)
            await open_tile(e, "p02.png")
            await e.wait("[...document.querySelectorAll('#v-panel .link')].some(b => b.innerText === 'dusk')")
            await button(e, "dusk", "document.getElementById('v-panel')")
            await e.wait(f"{CHIPS} === 'dusk' && {TILES} === 1 && !{BACK}.hidden && !({OPEN})")
            assert await e.js(f"{BACK}.title") == "Back to p02.png (Alt+←)"
            await e.js(f"{BACK}.click(); true")
            await e.wait(f"{TITLE} === 'Trip' && {OPEN} && {NAME} === 'p02.png' && {PLACE} === '3 of 6' && {CHIPS} === ''")
            assert await e.js(f"{BACK}.hidden")

            # Find similar: the whole library, and back to the album with the picture open
            await e.wait("document.querySelector('#v-panel .v-similar')")
            await e.js("document.querySelector('#v-panel .v-similar').click(); true")
            total = api(f"/files?q=similar:{ids['p02.png']}")["total"]
            await e.wait(f"{TITLE} === 'All' && {CHIPS} === 'p02.png' && !{BACK}.hidden && {TILES} === {total}")
            assert "whole library" in await e.js(TOAST)
            assert "p02.png" in await e.js("document.querySelector('.tile').getAttribute('aria-label')")
            await press(e, "ArrowLeft", altKey=True)
            await e.wait(f"{TITLE} === 'Trip' && {OPEN} && {NAME} === 'p02.png'")
            await press(e, "ArrowLeft", altKey=True)  # (the viewer is in front: the grid)
            await e.wait(f"!({OPEN}) && {TITLE} === 'Trip'")
            await press(e, "ArrowLeft", altKey=True)
            await e.wait(f"{TITLE} === 'All' && {TILES} === {N} && {CHIPS} === ''")
            await press(e, "ArrowLeft", altKey=True)  # (nowhere further)
            assert await e.js(TITLE) == "All"

            # a page of its own, and out of it: the page again, as far down as it was
            await view(e, "stats")
            await e.wait("document.querySelector('.st-head h1')?.textContent === 'Statistics' && document.querySelector('.kpi, .st-card')")
            await e.wait("(() => { const s = document.getElementById('stats'); s.scrollTop = 60; return s.scrollTop === 60 || s.scrollHeight <= s.clientHeight + 60; })()")
            down = await e.js("document.getElementById('stats').scrollTop")
            await e.js("[...document.querySelectorAll('#stats .bar-row')][0].click(); true")
            await e.wait(f"!{BACK}.hidden && document.getElementById('stats').hidden")
            assert await e.js(f"{BACK}.title") == "Back to Statistics (Alt+←)"
            await e.js("document.dispatchEvent(new MouseEvent('mouseup', {button: 3, bubbles: true})); true")
            await e.wait(f"document.querySelector('.st-head h1')?.textContent === 'Statistics' && document.getElementById('stats').scrollTop === {down}")
            assert await e.js("!document.querySelector('.page-back')")

            # an album deleted since is passed over
            await e.js("[...document.querySelectorAll('#albums [role=treeitem]')].find(r => r.innerText.includes('Trip')).click(); true")
            await e.wait(f"{TITLE} === 'Trip'")
            await view(e, "all")
            await e.wait(f"{TITLE} === 'All'")
            await e.js("[...document.querySelectorAll('#albums [role=treeitem]')].find(r => r.innerText.includes('Trip')).querySelector('.act[title^=Delete]').click(); true")
            await e.wait("![...document.querySelectorAll('#albums [role=treeitem]')].some(r => r.innerText.includes('Trip'))", 40)
            await press(e, "ArrowLeft", altKey=True)
            await e.wait("document.querySelector('.st-head h1')?.textContent === 'Statistics' && document.getElementById('scroll').hidden")
    asyncio.run(go())


def test_the_grid_goes_back_to_the_row_you_were_on(server):  # noqa: F811
    url, api, g = server

    async def go():
        async with Edge(url, 700, 420) as e:
            await e.wait(f"{TILES} >= 1")
            await e.js("document.getElementById('scroll').scrollTop = 150; true")
            top = await e.js("document.getElementById('scroll').scrollTop")
            assert top == 150
            await e.wait("document.querySelectorAll('.tile img.on').length > 2")
            first = await e.js("(() => { const box = document.getElementById('scroll').getBoundingClientRect(); const t = [...document.querySelectorAll('.tile')]"
                               ".find(t => { const r = t.getBoundingClientRect(); return r.top >= box.top && r.bottom <= box.bottom; }); t.focus({preventScroll: true}); return t.getAttribute('aria-label'); })()")
            await press(e, "s")
            await e.wait(f"!{BACK}.hidden && {CHIPS} !== ''")
            await e.js(f"{BACK}.click(); true")
            await e.wait(f"{CHIPS} === '' && document.activeElement.classList.contains('tile')")
            assert await e.js("document.activeElement.getAttribute('aria-label')") == first
            assert abs(await e.js("document.getElementById('scroll').scrollTop") - top) < 2
            # and when the list is read again just then (a new picture came in)
            await press(e, "s")
            await e.wait(f"!{BACK}.hidden && {CHIPS} !== ''")
            await e.js(f"{BACK}.click(); document.getElementById('view-btn').click(); document.querySelector('.vp-refresh').click(); true")
            await e.wait(f"{CHIPS} === '' && document.activeElement.getAttribute('aria-label') === {json.dumps(first)}")
            assert abs(await e.js("document.getElementById('scroll').scrollTop") - top) < 2
    asyncio.run(go())


def test_try_again_where_it_failed(server):  # noqa: F811
    from test_ui_failures import FETCH
    url, api, g = server
    dead = "(p, n, m) => (m === 'POST' && p.includes('/mark') ? 'fail' : '')"

    async def go():
        async with Edge(url, init=FETCH) as e:
            await e.wait(f"{TILES} === {N}")
            await open_tile(e, "p01.png")
            await e.js(f"window.__how = {dead}; true")
            await press(e, "4")
            await e.wait(f"{TOAST}.includes('Try again')")
            await e.js("window.__how = () => ''; true")
            await button(e, "Try again", "document.querySelector('.toast:not(.job)')")
            await e.wait("document.querySelectorAll('#v-stars .on').length === 4")
            # refused, not lost: only said
            await e.js("window.__how = (p) => (p.includes('/mark') ? {status: 409, error: 'No.'} : ''); true")
            await press(e, "f")
            await e.wait(f"{TOAST} === 'No.'")
            # the details, and the whole grid
            await e.js("window.__how = (p) => (p.includes('/info') ? 'fail' : ''); true")
            await press(e, "ArrowRight")
            await e.wait("[...document.querySelectorAll('#v-panel button')].some(b => b.innerText === 'Try again')")
            await e.js("window.__how = () => ''; true")
            await button(e, "Try again", "document.getElementById('v-panel')")
            await e.wait("document.querySelector('#v-panel section')")
            await press(e, "Escape")
            await e.js("window.__how = (p) => (p.startsWith('/api/files?') ? 'fail' : ''); true")
            await view(e, "random")
            await e.wait("!document.getElementById('empty').hidden && document.getElementById('empty').innerText.includes(\"Couldn't load this.\")")
            await asyncio.sleep(1)
            assert "Try again" in await e.js("document.getElementById('empty').innerText")
            await e.js("window.__how = () => ''; true")
            await button(e, "Try again", "document.getElementById('empty')")
            await e.wait(f"{TILES} === {N} && document.getElementById('empty').hidden")
    asyncio.run(go())


async def in_front(e):  # as a window you're in: without it, no focus event comes
    await e.call("Emulation.setFocusEmulationEnabled", enabled=True)


ON = "document.activeElement"
CARD = f"({ON}.querySelector('.c-name')?.textContent || '')"
ROW = f"({ON}.querySelector('.label')?.textContent || '')"


def test_characters_by_keyboard(server):  # noqa: F811
    url, api, g = server
    names = ["Anya", "Aurelia", "Bea", "Cass", "Dov", "Ember", "Fen", "Gil", "Hana", "Ivo", "Juno"]
    for n in names:
        api("/characters", {"name": n, "rules": []})

    async def go():
        async with Edge(url, 1000, 700) as e:
            await e.wait(f"{TILES} >= 1")
            await in_front(e)
            await view(e, "characters")
            await e.wait(f"document.querySelectorAll('.c-card').length === {len(names)}")
            assert await e.js("[...document.querySelectorAll('.c-card')].filter(c => c.tabIndex === 0).length") == 1
            await e.js("document.querySelector('.c-card[tabindex=\"0\"]').focus(); true")
            cols = await e.js("[...document.querySelectorAll('.c-card')].filter((c, i, all) => c.offsetTop === all[0].offsetTop).length")
            assert 2 <= cols < len(names)
            for key, name in (("ArrowRight", names[1]), ("ArrowDown", names[1 + cols]), ("ArrowUp", names[1]), ("End", "Juno"), ("ArrowRight", "Juno"),
                              ("Home", "Anya"), ("ArrowLeft", "Anya"), ("a", "Aurelia"), ("a", "Anya"), ("PageDown", None), ("PageUp", None)):
                await press(e, key)
                if name:
                    assert await e.js(CARD) == name, key
            await asyncio.sleep(0.9)
            for k in "em":
                await press(e, k)
            assert await e.js(CARD) == "Ember"
            assert await e.js("[...document.querySelectorAll('.c-card')].filter(c => c.tabIndex === 0).map(c => c.querySelector('.c-name').textContent).join()") == "Ember"
            # into it, and back onto its card
            await e.js(f"{ON}.click(); true")
            await e.wait("document.querySelector('.c-title h1')?.textContent === 'Ember' && document.querySelector('.c-crumb .link')")
            assert not await e.js("!!document.querySelector('.page-back')")  # (the way to the list is on the page already)
            await press(e, "ArrowLeft", altKey=True)
            await e.wait(f"{CARD} === 'Ember'")
            await e.js(f"{ON}.click(); true")
            await e.wait("document.querySelector('.c-crumb .link')")
            await e.js("document.querySelector('.c-crumb .link').click(); true")
            await e.wait(f"{CARD} === 'Ember' && !document.querySelector('.page-back')")
    asyncio.run(go())


def test_albums_by_keyboard(server):  # noqa: F811
    url, api, g = server
    for n in ("Coast", "Night", "Trips", "Zoo"):
        api("/albums", {"name": n})
    rows = "[...document.querySelectorAll('#albums [role=treeitem] .label')].map(l => l.textContent).join()"

    async def go():
        async with Edge(url) as e:
            await e.wait(f"{TILES} === {N} && {rows} === 'Coast,Night,Trips,Zoo'")
            await e.js("document.querySelector('#albums [role=treeitem]').focus(); true")
            await press(e, "t")
            assert await e.js(ROW) == "Trips"
            await press(e, "F2")
            await e.wait("document.querySelector('dialog[open] input')")
            await e.js("document.querySelector('dialog[open] input').value = 'Holidays'; document.querySelector('dialog[open] button[type=submit]').click(); true")
            await e.wait(f"{rows} === 'Coast,Holidays,Night,Zoo' && {ROW} === 'Holidays'")
            await press(e, "Delete")
            await e.wait(f"{rows} === 'Coast,Night,Zoo' && {ROW} === 'Night'")
            await press(e, "z", ctrlKey=True)
            await e.wait(f"{rows} === 'Coast,Holidays,Night,Zoo'")
            assert api("/status")["files"] == N
            # a library folder: neither does anything to it
            await e.js("document.querySelector('#folders [role=treeitem]').focus(); true")
            await press(e, "Delete")
            await press(e, "F2")
            await asyncio.sleep(0.5)
            assert not await e.js("!!document.querySelector('dialog[open]')") and len(api("/folders")["folders"]) == 1
    asyncio.run(go())


def test_compare_by_keyboard(server):  # noqa: F811
    url, api, g = server
    at = "[...document.querySelectorAll('.cmpx-one')].findIndex(p => p.classList.contains('active'))"
    style = "document.querySelector('.cmpx-stage img').style.transform"

    async def go():
        async with Edge(url) as e:
            await e.wait(f"{TILES} === {N}")
            await in_front(e)
            for n in range(6):
                await e.js(f"[...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label').includes('p{n:02}')).dispatchEvent(new MouseEvent('click', {{bubbles: true, ctrlKey: true}})); true")
            await e.wait("document.querySelector('.sel-n')?.textContent === '6 selected'")
            await e.js("document.querySelector('.tile').focus(); true")
            await press(e, "c")
            await e.wait("document.querySelectorAll('.cmpx-one').length === 6")
            assert await e.js(at) == 0  # (three across, two down)
            for key, i in (("ArrowDown", 3), ("ArrowRight", 4), ("ArrowDown", 4), ("ArrowUp", 1), ("ArrowUp", 1), ("ArrowLeft", 0), ("ArrowLeft", 0)):
                await press(e, key)
                assert await e.js(at) == i, key
            # zoom and pan, all of them together
            await press(e, "ArrowRight", shiftKey=True)
            assert await e.js(style) == ""  # (nothing to pan at Fit)
            await press(e, "+", shiftKey=True)
            await press(e, "+", shiftKey=True)
            zoomed = await e.js(style)
            assert "scale(1.56" in zoomed and await e.js(at) == 0
            await press(e, "ArrowRight", shiftKey=True)
            moved = await e.js(style)
            assert moved != zoomed and await e.js(f"[...document.querySelectorAll('.cmpx-stage img')].every(i => i.style.transform === {json.dumps(moved)})")
            for _ in range(3):
                await press(e, "-")
            assert await e.js(style) == ""
            # the focus stays in here; a button inside a picture makes that one the one the keys are for
            assert await e.js("document.getElementById('app').inert")
            await e.js("document.querySelectorAll('.cmpx-one')[2].querySelector('.cmpx-fav').focus(); true")
            assert await e.js(at) == 2
            await press(e, "Escape")
            await e.wait("!document.querySelector('.cmpx')")
            assert not await e.js("document.getElementById('app').inert") and await e.js(f"{ON}.classList.contains('tile')")
    asyncio.run(go())
