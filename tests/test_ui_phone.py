"""The phone's page in headless Edge: Back, one step at a time; the grid where the viewer left it; a zoom and a video kept
through a star; what a selection keeps; pictures that come once the PC answers; and the lists to pick from."""
import asyncio
import json
import os
import time

import pytest

from conftest import image
from edge import Edge, find_edge
from test_ui_failures import how, long_press, phone, tab
from test_ui_places import N, server, until  # noqa: F401

pytestmark = pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")

TILES, TITLE = "document.querySelectorAll('.p-tile').length", "document.querySelector('.p-title')?.textContent"
POS = "document.querySelector('.pv-pos')?.textContent"
ROWS = "[...document.querySelectorAll('dialog.pk .pk-row')].map(r => r.querySelector('.label').innerText)"


async def back(e):
    await e.js("history.back(); true")


async def row(e, name, where=".p-browse"):
    js = f"[...document.querySelectorAll('{where} .p-row')].find(r => (r.querySelector('.label')?.firstChild.textContent || '') === {json.dumps(name)})"
    await e.wait(f"!!{js}")
    await e.js(f"{js}.click(); true")


async def swipe(e, x0=320, x1=60):
    await e.js(f"""(() => {{ const s = document.querySelector('.pv-stage'), ev = (t, x) => s.dispatchEvent(new PointerEvent(t, {{bubbles: true, pointerId: 7, clientX: x, clientY: 400}}));
        ev('pointerdown', {x0}); ev('pointermove', {(x0 + x1) // 2}); ev('pointermove', {x1}); ev('pointerup', {x1}); }})(); true""")


async def fine(e):
    assert not await e.js("window.__errors.length"), await e.js("window.__errors")


def names(api, q):
    from urllib.parse import quote
    return sorted(i["name"] for i in api(f"/files?q={quote(q)}")["items"])


def test_back_closes_one_thing_at_a_time(server):  # noqa: F811
    url, api, g = server
    ids = [i["id"] for i in api("/files?sort=newest")["items"]]
    api("/ops/bulk", {"selection": ids[:3], "action": "album", "value": "Trips / Coast"})
    left = "(history.state?.depth || 0)"

    async def go():
        async with phone(url) as e:
            await e.wait(f"{TILES} === {N}")
            # an album from Browse, a selection in it, a picture with its details: each Back closes one
            await tab(e, "Browse")
            await e.js("const t = [...document.querySelectorAll('.p-browse .twist')].find(b => b.getAttribute('aria-label') === 'Open Trips'); t?.click(); !!t")
            await e.wait("document.querySelector('.p-browse').innerText.includes('Trips')")
            if not await e.js("document.querySelector('.p-browse').innerText.includes('Coast')"):
                await e.js("[...document.querySelectorAll('.p-browse .twist')].find(b => b.getAttribute('aria-label') === 'Open Trips').click(); true")
            await row(e, "Coast")
            await e.wait(f"{TITLE} === 'Coast3' && {TILES} === 3 && {left} === 2")
            await long_press(e, 0)
            await e.wait(f"{TITLE} === '1 selected' && {left} === 3")
            await back(e)
            await e.wait(f"{TITLE} === 'Coast3' && !document.querySelector('.p-tile.sel') && !document.querySelector('.p-app').classList.contains('selecting')")
            await e.js("document.querySelectorAll('.p-tile')[1].click(); true")
            await e.wait(f"{POS} === '2 of 3'")
            await e.js("document.querySelector('.pv-top [aria-label=Details]').click(); true")
            await e.wait("document.querySelector('.pv-sheet')?.innerText.includes('TAGS')")
            # a question over it goes first
            await e.js("[...document.querySelectorAll('.pv-add')].findLast(b => b.innerText === 'Change').click(); true")
            await e.wait("document.querySelector('dialog[open]')")
            await back(e)
            await e.wait(f"!document.querySelector('dialog') && {left} === 4")
            assert await e.js("!!document.querySelector('.pv-sheet')")
            await back(e)
            await e.wait("!document.querySelector('.pv-sheet')")
            assert await e.js("!!document.querySelector('.p-viewer')")
            await back(e)
            await e.wait(f"!document.querySelector('.p-viewer') && {TITLE} === 'Coast3'")
            await back(e)
            await e.wait(f"{TITLE} === 'Browse' && document.querySelector('.p-browse').innerText.includes('Coast')")
            await back(e)
            await e.wait(f"{TITLE} === 'All{N}' && {TILES} === {N} && {left} === 0")
            # closed by their own buttons, nothing is left for Back to go through
            await e.js("document.querySelector('.p-tile').click(); true")
            await e.wait(f"{POS} === '1 of {N}'")
            await e.js("document.querySelector('.pv-top [aria-label=Details]').click(); true")
            await e.wait("document.querySelector('.pv-sheet')")
            await e.js("document.querySelector('.pv-top [aria-label=Close]').click(); true")
            await e.wait(f"!document.querySelector('.p-viewer') && {left} === 0")
            # quick ones: closed and something else opened before the browser has gone back
            await long_press(e, 1)
            await e.js("document.querySelector('.p-top .p-icon').click(); [...document.querySelectorAll('.p-bar .p-tab')].find(b => b.innerText === 'Browse').click(); true")
            await e.wait(f"{TITLE} === 'Browse' && {left} === 1")
            await tab(e, "Library")
            await e.wait(f"{TITLE} === 'All{N}' && {TILES} === {N} && {left} === 0")
            # Swipe, and the arrow at the top of a view
            await tab(e, "Swipe")
            await e.wait("document.querySelector('.sw-card img')")
            await back(e)
            await e.wait(f"!document.querySelector('.swipe') && {left} === 0")
            await tab(e, "Browse")
            await row(e, "Favourites")
            await e.wait(f"{TITLE} === 'Favourites'")
            await e.js("document.querySelector('.p-top [aria-label=Back]').click(); true")
            await e.wait(f"{TITLE} === 'Browse' && {left} === 1")
            await fine(e)
    asyncio.run(go())


def test_the_grid_is_where_you_left_it(server):  # noqa: F811
    url, api, g = server
    now = time.time()
    for i in range(80):
        os.utime(image(g / f"q{i:02}.png", (64, 48), seed=300 + i), (now - 7200 - i * 60,) * 2)
    until(lambda: api("/status")["files"] == N + 80 and not api("/status")["thumbs_pending"])
    seen = "(n => { const t = [...document.querySelectorAll('.p-tile')].find(t => t.getAttribute('aria-label') === n)?.getBoundingClientRect(); return !!t && t.top >= document.querySelector('.p-top').offsetHeight && t.bottom <= innerHeight - document.querySelector('.p-bar').offsetHeight; })"

    async def go():
        async with phone(url) as e:
            await e.wait(f"{TILES} >= 60")
            # swiped on from the first by many: closed, the grid is at the one that was open
            await e.js("document.querySelector('.p-tile').click(); true")
            for k in range(2, 46):
                await swipe(e)
                await e.wait(f"{POS}?.startsWith('{k} of')")
            name = await e.js("document.querySelector('.pv-name').textContent")
            assert not await e.js(f"{seen}({json.dumps(name)})")
            await e.js("document.querySelector('.p-tile').dataset.old = 1; true")
            await back(e)
            await e.wait(f"!document.querySelector('.p-viewer') && {seen}({json.dumps(name)})")
            await asyncio.sleep(0.6)  # (and still, once it's been fetched again; the same, so the tiles are the same ones)
            assert await e.js(f"{seen}({json.dumps(name)})") and await e.js("document.querySelector('.p-tile').dataset.old") == "1"
            # to Browse and an album-like view, and back: as far down as before
            y = await e.js("window.scrollY")
            assert y > 500
            await tab(e, "Browse")
            await row(e, "Recently viewed")
            await e.wait(f"{TITLE}?.startsWith('Recently viewed')")
            await back(e)
            await e.wait(f"{TITLE} === 'Browse'")
            await back(e)
            await e.wait(f"{TITLE}?.startsWith('All') && Math.abs(window.scrollY - {y}) < 2")
            # files that come meanwhile, above: what you're looking at stays put
            await asyncio.sleep(0.5)
            for k in range(6):
                image(g / f"new-{k}.png", (64, 48), seed=700 + k)
            await asyncio.to_thread(until, lambda: api("/status")["files"] == N + 86)
            await e.js("document.dispatchEvent(new Event('visibilitychange', {bubbles: true})); true")
            await e.wait(f"{TITLE} === 'All{N + 86}'")
            assert await e.js(f"{seen}({json.dumps(name)})")
            await fine(e)
    asyncio.run(go())


def test_a_star_keeps_the_zoom_and_the_video(server):  # noqa: F811
    url, api, g = server
    first = api("/files?sort=newest")["items"][0]
    shape = "document.querySelector('.pv-stage > *').style.transform"

    async def go():
        async with phone(url) as e:
            await e.wait(f"{TILES} === {N}")
            await e.js("document.querySelector('.p-tile').click(); true")
            await e.wait(f"{POS} === '1 of {N}'")
            await e.js("""(() => { const s = document.querySelector('.pv-stage'), ev = (t) => s.dispatchEvent(new PointerEvent(t, {bubbles: true, pointerId: 7, clientX: 100, clientY: 300}));
                ev('pointerdown'); ev('pointerup'); ev('pointerdown'); ev('pointerup'); document.querySelector('.pv-stage img').dataset.mine = 1; })(); true""")
            zoomed = await e.js(shape)
            assert "scale(2.5)" in zoomed
            for press, on in ((".pv-star:nth-child(4)", "document.querySelectorAll('.pv-star.on').length === 4"), (".p-icon.fav", "document.querySelector('.p-icon.fav.on')")):
                await e.js(f"document.querySelector('{press}').click(); true")
                await e.wait(f"!!({on})")
                assert await e.js(shape) == zoomed and await e.js("document.querySelector('.pv-stage img').dataset.mine") == "1"
            now = next(i for i in api("/files")["items"] if i["id"] == first["id"])
            assert now["rating"] == 4 and now["favorite"]
            await fine(e)
    asyncio.run(go())


def test_search_from_browse_is_everything(server):  # noqa: F811
    url, api, g = server
    api("/ops/trash", {"selection": [i["id"] for i in api("/files")["items"] if i["name"] == "p02.png"]})
    box, empty = "document.querySelector('.p-search:not(.p-find)')", "document.querySelector('.p-empty')"

    async def go():
        async with phone(url) as e:
            await e.wait(f"{TILES} === {N - 1}")
            await tab(e, "Browse")
            await row(e, "Trash")
            await e.wait(f"{TITLE} === 'Trash1' && {TILES} === 1")
            await tab(e, "Browse")
            await tab(e, "Search")
            await e.wait(f"{box}?.placeholder === 'Search'")
            await typed_in(e, "p00")
            await e.wait(f"{TILES} === 1 && document.querySelector('.p-tile').getAttribute('aria-label') === 'p00.png'")
            await e.js("[...document.querySelectorAll('.p-top .p-text')].find(b => b.innerText === 'Cancel').click(); true")
            await e.wait(f"{TITLE} === 'Browse'")
            # in the Trash itself it's the Trash, and says so, with everything a tap away
            await row(e, "Trash")
            await e.wait(f"{TITLE} === 'Trash1'")
            await e.js("document.querySelector('.p-top [aria-label=Search]').click(); true")
            await e.wait(f"{box}?.placeholder === 'Search in the Trash'")
            await typed_in(e, "p00")
            await e.wait(f"!{empty}.hidden && {empty}.innerText.includes('Nothing found in the Trash')")
            await e.js(f"[...{empty}.querySelectorAll('button')].find(b => b.innerText === 'Search everything').click(); true")
            await e.wait(f"{TILES} === 1 && {box}.value === 'p00' && {box}.placeholder === 'Search'")
            await back(e)
            await e.wait(f"{TITLE} === 'Trash1' && {TILES} === 1")
            await fine(e)
    asyncio.run(go())


async def typed_in(e, text, box=".p-search:not(.p-find)"):
    await e.js(f"(() => {{ const q = document.querySelector('{box}'); q.value = {json.dumps(text)}; q.dispatchEvent(new Event('input')); }})(); true")


def test_a_long_selection_outlives_a_refresh(server):  # noqa: F811
    """More loaded than the server sends at once (made 3 here, for 1,000): still selected after another app was open."""
    url, api, g = server
    few = """const ask = window.fetch; window.fetch = (u, o) => { const s = String(u);
      return ask(s.startsWith('/api/files?') ? s.replace(/limit=(\\d+)/, (_, n) => 'limit=' + Math.min(3, n)) : u, o); };"""

    async def go():
        async with Edge(url.replace("/?t=", "/m?t="), 390, 844, init=few) as e:
            # (each answer is 3 long, so a refresh that asked once would be left with 3)
            await e.wait(f"{TILES} === {N}")
            await long_press(e, N - 1)
            await e.js(f"document.querySelectorAll('.p-tile')[0].dispatchEvent(new PointerEvent('pointerdown', {{bubbles: true}})); document.querySelectorAll('.p-tile')[0].dispatchEvent(new PointerEvent('pointerup', {{bubbles: true}})); document.querySelectorAll('.p-tile')[0].click(); true")
            await e.wait(f"{TITLE} === '2 selected'")
            await e.js("document.dispatchEvent(new Event('visibilitychange', {bubbles: true})); true")
            await asyncio.sleep(1)
            assert await e.js(TITLE) == "2 selected" and await e.js(TILES) == N and await e.js("document.querySelectorAll('.p-tile.sel').length") == 2
            # one of them gone from the view: only that one is let go
            last = api("/files?sort=newest")["items"][-1]["id"]
            await asyncio.to_thread(api, "/ops/trash", {"selection": [last]})
            await e.js("document.dispatchEvent(new Event('visibilitychange', {bubbles: true})); true")
            await e.wait(f"{TITLE} === '1 selected'")
            await fine(e)
    asyncio.run(go())


def test_pictures_come_once_the_pc_answers(server):  # noqa: F811
    url, api, g = server
    stage = "document.querySelector('.pv-stage')"

    async def net(e, off):
        await e.call("Network.emulateNetworkConditions", offline=off, latency=0, downloadThroughput=-1, uploadThroughput=-1)

    async def go():
        async with phone(url) as e:
            await e.call("Network.enable")
            await e.call("Network.setCacheDisabled", cacheDisabled=True)
            await e.wait(f"{TILES} === {N} && [...document.querySelectorAll('.p-tile img')].every(i => i.naturalWidth)")
            await e.js("document.querySelector('.p-tile').click(); true")
            await e.wait(f"{stage}?.querySelector('img')?.naturalWidth")
            await net(e, True)
            await swipe(e); await e.wait(f"{POS}?.startsWith('2 of')")
            await swipe(e); await e.wait(f"{POS}?.startsWith('3 of')")
            await e.wait(f"{stage}.innerText.includes(\"Can't reach the PC\")")
            await net(e, False)
            await e.wait(f"{stage}.querySelector('img')?.naturalWidth && !{stage}.querySelector('.pv-lost')")
            assert (await e.js(POS)).startswith("3 of")
            # a file that's gone: said, and not asked for over and over
            os.remove(g / "p03.png")
            await swipe(e)
            await e.wait(f"{stage}.querySelector('.pv-lost')")
            assert "Can't reach" not in await e.js(f"{stage}.innerText")
            await e.js("document.querySelector('.pv-top [aria-label=Close]').click(); true")
            await e.wait("!document.querySelector('.p-viewer')")
            await fine(e)
    asyncio.run(go())


def test_albums_tags_and_characters_from_a_list(server):  # noqa: F811
    url, api, g = server
    ids = [i["id"] for i in api("/files?sort=newest")["items"]]
    api("/ops/bulk", {"selection": ids[4:5], "action": "album", "value": "Trips / Coast"})
    api("/ops/bulk", {"selection": ids[4:5], "action": "tag", "value": ["dusk", "rain"]})
    api("/characters", {"name": "Zoë Vale", "aliases": ["The Pilot"], "rules": []})

    async def find(e, text):
        await typed_in(e, text, "dialog.pk .p-search")

    async def pick(e, name):
        await row(e, name, "dialog.pk")

    async def go():
        async with phone(url) as e:
            await e.wait(f"{TILES} === {N}")
            await long_press(e, 0)
            await e.js("document.querySelectorAll('.p-tile')[1].click(); true")
            await e.wait(f"{TITLE} === '2 selected'")
            # an album: listed by its own name, with what it's in; found by any word; a tap does it
            await tab(e, "Album")
            await e.wait(f"{ROWS}.length === 1 && {ROWS}[0].startsWith('Coast')")
            assert await e.js("document.activeElement.tagName") == "DIALOG"  # (no keyboard over the list yet)
            await find(e, "coa")
            await e.wait(f"{ROWS}[0] === 'New album: coa' && {ROWS}.length === 2")
            await find(e, "trips / coast")
            await e.wait(f"{ROWS}.length === 1")  # (there already: no new one by that name)
            await pick(e, "Coast")
            await e.wait("!document.querySelector('dialog') && document.querySelector('.toast')?.textContent.includes('Added 2 files to Trips / Coast')")
            assert len(names(api, 'album:"Trips / Coast"')) == 3
            # several tags at once, one of them new
            await tab(e, "Tag")
            await pick(e, "dusk")
            await find(e, "harbour")
            await pick(e, "New: harbour")
            await e.wait("document.querySelector('.pk-go').textContent === 'Add 2 tags'")
            await e.js("document.querySelector('.pk-go').click(); true")
            await e.wait("!document.querySelector('dialog') && document.querySelector('.toast')?.textContent.startsWith('Tagged 2 files')")
            assert names(api, "tag:harbour") == ["p00.png", "p01.png"] and len(names(api, "tag:dusk")) == 3
            # typed and not ticked counts too; and taken off again
            await tab(e, "Tag")
            await e.js("[...document.querySelectorAll('.pk-seg button')].find(b => b.innerText === 'Take off').click(); true")
            await find(e, "harbour")
            await e.wait("document.querySelector('.pk-go').textContent === 'Take off harbour'")
            assert not await e.js("!!document.querySelector('.pk-new')")
            await e.js("document.querySelector('.pk-go').click(); true")
            await e.wait("document.querySelector('.toast')?.textContent.startsWith('Untagged 2 files')")
            # a character: by another name, or without the accent
            await tab(e, "Character")
            await find(e, "pilot")
            await e.wait(f"{ROWS}.includes('Zoë Vale')")
            await find(e, "zoe")
            await pick(e, "Zoë Vale")
            await e.wait("document.querySelector('.toast')?.textContent.includes('2 files added to Zoë Vale')")
            assert names(api, 'character:"Zoë Vale"') == ["p00.png", "p01.png"]
            await e.js("document.querySelector('.p-top .p-icon').click(); true")
            await e.wait("!document.querySelector('.p-app').classList.contains('selecting')")
            # in a picture's details: what it's in already is ticked, not to be tapped
            await e.js("document.querySelectorAll('.p-tile')[1].click(); true")
            await e.wait("document.querySelector('.pv-top')")
            await e.js("document.querySelector('.pv-top [aria-label=Details]').click(); true")
            await e.wait("[...document.querySelectorAll('.pv-add')].some(b => b.innerText === '+ Album')")
            await e.js("[...document.querySelectorAll('.pv-add')].find(b => b.innerText === '+ Album').click(); true")
            await e.wait("document.querySelector('dialog.pk .pk-row:disabled')?.innerText.startsWith('Coast')")
            assert not await e.js("!!document.querySelector('.pk-seg')")
            await back(e)
            await e.wait("!document.querySelector('dialog') && !!document.querySelector('.pv-sheet')")
            await e.js("[...document.querySelectorAll('.pv-add')].find(b => b.innerText === '+ Tag').click(); true")
            await pick(e, "rain")
            await e.js("document.querySelector('.pk-go').click(); true")
            await e.wait("[...document.querySelectorAll('.pv-chip')].some(c => c.innerText === 'rain')")
            # refused, or no answer: said in the list, which stays
            await e.js("[...document.querySelectorAll('.pv-add')].find(b => b.innerText === '+ Album').click(); true")
            await find(e, "Two")
            await e.wait(f"{ROWS}[0] === 'New album: Two'")
            await how(e, "(p) => (p.includes('/ops/bulk') ? 'fail' : '')")
            await pick(e, "New album: Two")
            await e.wait("document.querySelector('dialog.pk .form-err').textContent.includes('answering')")
            await how(e)
            await pick(e, "New album: Two")
            await e.wait("!document.querySelector('dialog') && [...document.querySelectorAll('.pv-chip')].some(c => c.innerText === 'Two')")
            await fine(e)
    asyncio.run(go())


def test_browse_and_characters_find_by_name(server):  # noqa: F811
    url, api, g = server
    os.makedirs(g / "sorted" / "Deep Coast")
    image(g / "sorted" / "Deep Coast" / "in.png", (64, 48), seed=900)
    ids = [i["id"] for i in api("/files?sort=newest")["items"]]
    api("/ops/bulk", {"selection": ids[:1], "action": "album", "value": "Trips / Coast"})
    for i in range(14):
        api("/characters", {"name": f"Someone {i:02}", "aliases": ["Coastal"] if i == 3 else [], "rules": []})
    until(lambda: api("/status")["files"] == N + 1)
    lists, find = "document.querySelector('.p-lists').innerText", "document.querySelector('.p-find')"

    async def go():
        async with phone(url) as e:
            await e.wait(f"{TILES} === {N + 1}")
            await tab(e, "Browse")
            await e.wait(f"{lists}.includes('Someone 05')")
            await e.js(f"{find}.focus(); true")
            await typed_in(e, "coast", ".p-find")
            await e.wait(f"{lists}.includes('Deep Coast') && !{lists}.includes('Someone 05')")
            assert await e.js("[...document.querySelectorAll('.p-lists .p-row .label')].map(l => l.firstChild.textContent)") == ["Deep Coast", "Coast", "Someone 03"]
            assert await e.js(f"document.activeElement === {find}")
            await row(e, "Deep Coast")
            await e.wait(f"{TITLE} === 'Deep Coast1' && {TILES} === 1")
            await back(e)  # as it was
            await e.wait(f"{TITLE} === 'Browse' && {find}.value === 'coast' && {lists}.includes('Deep Coast')")
            await typed_in(e, "nothing like it", ".p-find")
            await e.wait(f"{lists}.includes('No folder, album, character or artist')")
            await tab(e, "Library")
            await e.wait(f"{TITLE}?.startsWith('All')")
            await tab(e, "Browse")
            await e.wait(f"{find}.value === '' && {lists}.includes('LIBRARY')")
            await fine(e)
        async with Edge(url) as e:  # the PC's Characters page
            await e.wait("document.querySelectorAll('.tile').length > 4")
            await e.click("#view-characters")
            cards = "[...document.querySelectorAll('.c-card .c-name')].map(n => n.textContent)"
            await e.wait(f"{cards}.length === 14")
            await typed_in(e, "coastal", "#stats .a-find")
            await e.wait(f"{cards}.join() === 'Someone 03'")
            await typed_in(e, "xyz", "#stats .a-find")
            await e.wait("document.querySelector('#stats').innerText.includes('No one here is called xyz')")
            await typed_in(e, "", "#stats .a-find")
            await e.wait(f"{cards}.length === 14 && document.querySelector('.st-none')?.hidden !== false")
            await fine(e)
    asyncio.run(go())


# ---------------------------------------------------------------- the second look at 1.46.0
SHOWN = "[...document.querySelectorAll('.p-tile')].map(t => t.getAttribute('aria-label'))"
SLOW = "(ms) => { const f = window.fetch; window.fetch = async (u, o) => { if (window.__slow?.(String(u))) await new Promise(r => setTimeout(r, ms)); return f(u, o); }; }"


async def slow(e, ms, which):
    await e.js(f"({SLOW})({ms}); window.__slow = {which}; true")


def test_every_picture_once_after_back_at_the_bottom(server):  # noqa: F811
    url, api, g = server
    now = time.time()
    for i in range(150):
        os.utime(image(g / f"q{i:03}.png", (64, 48), seed=300 + i), (now - 7200 - i * 60,) * 2)
    until(lambda: api("/status")["files"] == N + 150 and not api("/status")["thumbs_pending"])

    async def go():
        async with phone(url) as e:
            await e.wait(f"{TILES} >= 60")
            # away before the next ones have come, and back
            await how(e, "(p) => (p.startsWith('/api/files?') && p.includes('offset=60') ? 'hold' : '')")
            await e.js("window.scrollTo(0, document.body.scrollHeight); true")
            await e.wait("__held.length >= 1")
            await tab(e, "Browse")
            await e.wait(f"{TITLE} === 'Browse'")
            await how(e)
            await back(e)
            await e.wait(f"{TITLE}?.startsWith('All') && {TILES} >= 60")
            await e.js("__release(); true")
            for _ in range(40):
                await e.js("window.scrollTo(0, document.body.scrollHeight); true")
                if await e.js(TILES) >= N + 150:
                    break
                await asyncio.sleep(0.2)
            got = await e.js(SHOWN)
            assert len(got) == N + 150 and len(set(got)) == len(got)
            # one deleted in the viewer near the end of what's loaded: on through the rest, none twice
            await fine(e)
        async with phone(url) as e:
            await e.wait(f"{TILES} >= 60")
            name = "document.querySelector('.pv-name').textContent"
            await e.js("document.querySelectorAll('.p-tile')[54].click(); true")
            await e.wait(f"{POS}?.startsWith('55 of')")
            await e.js("document.querySelector('.pv-bar [aria-label=Delete]').click(); true")
            await e.wait(f"{POS} === '55 of {N + 149}'")
            seen = [await e.js(name)]
            for k in range(56, 68):
                await swipe(e)
                await e.wait(f"{POS} === '{k} of {N + 149}'")
                seen.append(await e.js(name))
            assert len(set(seen)) == len(seen)
            await fine(e)
    asyncio.run(go())


def test_a_late_answer_moves_nothing_under_the_finger(server):  # noqa: F811
    url, api, g = server
    now = time.time()
    for i in range(40):
        os.utime(image(g / f"q{i:02}.png", (64, 48), seed=300 + i), (now - 7200 - i * 60,) * 2)
    until(lambda: api("/status")["files"] == N + 40 and not api("/status")["thumbs_pending"])
    name = "document.querySelector('.pv-name')?.textContent"

    async def go():
        async with phone(url) as e:
            await e.wait(f"{TILES} === {N + 40}")
            # Delete, answered late: gone on to another by then, that one stays
            await slow(e, 1200, "(u) => u.includes('/ops/trash')")
            await e.js("document.querySelectorAll('.p-tile')[2].click(); true")
            await e.wait(f"{name} === 'p02.png'")
            await e.js("document.querySelector('.pv-bar [aria-label=Delete]').click(); true")
            for n in ("p03.png", "p04.png"):
                await swipe(e)
                await e.wait(f"{name} === '{n}'")
            await e.wait(f"{POS} === '4 of {N + 39}'")
            assert await e.js(name) == "p04.png"
            # a heart while the grid is being fetched again: it stays on
            await slow(e, 900, "(u) => u.startsWith('/api/files?')")
            await e.js("document.querySelector('.pv-top [aria-label=Details]').click(); true")
            await e.wait("document.querySelector('.pv-sheet .pv-add')")
            await e.js("[...document.querySelectorAll('.pv-add')].find(b => b.innerText === '+ Album').click(); true")
            await typed_in(e, "One", "dialog.pk .p-search")
            await row(e, "New album: One", "dialog.pk")
            await e.wait("!document.querySelector('dialog')")
            await e.js("document.querySelector('.p-icon.fav').click(); true")
            await e.wait("document.querySelector('.p-icon.fav.on')")
            await asyncio.sleep(2.2)
            assert await e.js("!!document.querySelector('.p-icon.fav.on')") and await e.js(name) == "p04.png"
            # closed, and scrolled on before the answer: it isn't pulled back
            await e.js("document.querySelector('.pv-top [aria-label=Close]').click(); true")
            await e.wait("!document.querySelector('.p-viewer')")
            await e.js("window.scrollTo(0, 1200); true")
            await asyncio.sleep(1.4)
            assert await e.js("window.scrollY") == 1200
            # at the bottom, with new ones above: the same ones on the screen, and all still loaded
            await e.js("window.__slow = null; window.scrollTo(0, document.body.scrollHeight); true")
            last = (await e.js(SHOWN))[-1]
            for k in range(9):
                image(g / f"new-{k}.png", (64, 48), seed=700 + k)
            await asyncio.to_thread(until, lambda: api("/status")["files"] == N + 48)
            await e.js("document.dispatchEvent(new Event('visibilitychange', {bubbles: true})); true")
            await e.wait(f"{TILES} === {N + 48}")
            assert (await e.js(SHOWN))[-1] == last
            assert await e.js("(r => r.top > 0 && r.top < innerHeight)(document.querySelector('.p-tile:last-child').getBoundingClientRect())")
            await fine(e)
    asyncio.run(go())


def test_typed_and_gone_at_once_and_back_out_of_swipe(server):  # noqa: F811
    url, api, g = server

    async def go():
        async with phone(url) as e:
            await e.wait(f"{TILES} === {N}")
            # typed, and to Browse (or a picture) before it was searched for: searched for once you're back
            await tab(e, "Search")
            await typed_in(e, "p03")
            await tab(e, "Browse")
            await e.wait(f"{TITLE} === 'Browse'")
            await back(e)
            await e.wait(f"document.querySelector('.p-search')?.value === 'p03' && {TILES} === 1")
            await typed_in(e, "p0")
            await e.wait(f"{TILES} === 10")
            await typed_in(e, "p04")
            await e.js("document.querySelector('.p-tile').click(); true")
            await e.wait(f"{POS} === '1 of 10'")
            await asyncio.sleep(0.8)
            assert await e.js(POS) == "1 of 10"
            await back(e)
            await e.wait(f"!document.querySelector('.p-viewer') && {TILES} === 1")
            await tab(e, "Library")
            await e.wait(f"{TILES} === {N}")
            # a star in Swipe still being saved: Back is Swipe's, and the next one is for what's under it, on the screen by then
            await tab(e, "Browse")
            await row(e, "All")
            await e.wait(f"{TILES} === {N}")
            await slow(e, 1200, "(u) => u.includes('/mark') || (u.includes('/sort') && !u.includes('?'))")
            await tab(e, "Swipe")
            await e.wait("document.querySelector('.sw-card img')")
            await e.js("document.querySelector('.sw-star:nth-child(4)').click(); true")
            await back(e)
            await e.wait("!document.querySelector('.swipe') || getComputedStyle(document.querySelector('.swipe')).visibility === 'hidden'", )
            await e.wait("!document.querySelector('.swipe')")
            assert await e.js(TITLE) == f"All{N}"
            await asyncio.to_thread(until, lambda: api("/files?q=rating:4")["total"] == 1, 10)
            await fine(e)
    asyncio.run(go())
