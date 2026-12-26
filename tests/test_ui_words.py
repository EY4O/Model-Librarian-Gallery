"""What the window says and keeps, in headless Edge: where a dialog starts, what's typed and not yet added, a search that isn't
understood, Undo on a page of its own, and the phone's details, notes and Swipe."""
import asyncio
import json
import shutil

import pytest

from edge import Edge, find_edge
from test_ui_failures import FETCH, how
from test_ui_places import N, press, server, tick, until  # noqa: F401

pytestmark = pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
SHOWN = f"document.querySelectorAll('.tile').length === {N}"
TOAST = "(document.querySelector('.toast:not(.job)')?.innerText || '')"
EMPTY = "(document.getElementById('empty').hidden ? '' : document.getElementById('empty').innerText)"


async def button(e, text, within="document"):
    await e.js(f"[...{within}.querySelectorAll('button')].find(b => b.innerText.trim() === {json.dumps(text)}).click(); true")


async def fill(e, label, value, within="document.querySelector('dialog')"):
    await e.js(f"(() => {{ const i = {within}.querySelector('[aria-label={json.dumps(label)}]'); i.value = {json.dumps(value)};"
               " i.dispatchEvent(new Event('input', {bubbles: true})); })(); true")


async def fine(e):
    assert not await e.js("window.__errors.length"), await e.js("window.__errors")


def test_dialogs_start_where_you_type_and_keep_it(server):  # noqa: F811
    url, api, g = server

    async def go():
        async with Edge(url, 1300, 850) as e:
            await e.wait(SHOWN)
            await tick(e, "p01", "p02")
            await e.wait("!document.getElementById('selbar').hidden")
            for name, label in (("Tag", "Tags"), ("Album", "Album")):
                await e.js(f"[...document.querySelectorAll('#selbar .btn')].find(b => b.textContent.startsWith('{name}')).click(); true")
                await e.wait(f"document.querySelector('dialog')?.contains(document.activeElement) && document.activeElement.ariaLabel === '{label}'")
                await e.js("document.querySelector('dialog').querySelector('select').selectedIndex = 1; true")
                await fill(e, label, "nobody")
                if name == "Tag":
                    await button(e, "Apply", "document.querySelector('dialog')")
                    await e.wait(f"{TOAST} === 'None of them has that tag.' && !document.querySelector('dialog')")  # (no Undo: nothing changed)
                else:
                    await button(e, "Cancel", "document.querySelector('dialog')")
                    await e.wait("!document.querySelector('dialog')")
            assert api("/ops")["ops"] == []
            # a new character: the LoRA and the rule typed, neither added with its button
            await e.js("document.getElementById('view-characters').click(); true")
            await e.wait("[...document.querySelectorAll('main button')].some(b => /^New (person|character)/.test(b.innerText.trim()))")
            await e.js("[...document.querySelectorAll('main button')].find(b => /^New (person|character)/.test(b.innerText.trim())).click(); true")
            await e.wait("document.querySelector('dialog')")
            for label, value in (("Name", "Mia"), ("LoRA", "mia_look_v2"), ("Rule", "lighthouse")):
                await fill(e, label, value)
            await button(e, "Create", "document.querySelector('dialog')")
            await e.wait("document.querySelector('.c-title h1')?.innerText.includes('Mia')")
            c = api(f"/characters/{api('/characters')['characters'][0]['id']}")
            assert sorted((r["kind"], r["value"]) for r in c["rules"]) == [("lora", "lighthouse"), ("lora", "mia_look")]
            # one that can't be deleted now: its page stays
            await e.js("const real = window.fetch; window.fetch = (u, o) => (o?.method === 'DELETE' ? Promise.reject(new TypeError('no')) : real(u, o)); true")
            await e.js("document.querySelector('.c-del').click(); true")
            await e.wait("document.querySelector('dialog')")
            await e.js("[...document.querySelectorAll('dialog button')].at(-1).click(); true")
            await e.wait("document.querySelector('.toast.err')")
            assert "Mia" in await e.js("document.querySelector('.c-title h1').innerText")
            await fine(e)
    asyncio.run(go())


def test_an_empty_view_says_why(server):  # noqa: F811
    url, api, g = server

    async def go():
        async with Edge(url, 1300, 850, init=FETCH) as e:
            await e.wait(SHOWN)
            for q, says in (("modle:flux", "Did you mean model:flux?"), ("is:nice", "is takes fav, picked"), ("dusk", "Nothing here matches this search.")):
                await e.js(f"const q = document.getElementById('q'); q.value = '{q} '; q.dispatchEvent(new Event('input')); true")
                await e.wait(f"{EMPTY}.includes({json.dumps(says)})")
                await button(e, "Clear the search", "document.getElementById('empty')")
                await e.wait(SHOWN)
            # nothing found yet while it's still reading, and then nothing there
            status = {**api("/status"), "files": 0, "scanning": True}
            fake = ("(p) => (p.startsWith('/api/files?') ? {json: {total: 0, offset: 0, items: [], max_id: 0}} : p.startsWith('/api/status') ? {json: %s} : '')")
            await how(e, fake % json.dumps(status))
            await e.js("document.getElementById('view-recent').click(); document.getElementById('view-all').click(); true")
            await e.wait(f"{EMPTY}.includes('Indexing…')")
            await how(e, fake % json.dumps({**status, "scanning": False}))
            await e.wait(f"{EMPTY}.includes('No images or videos here.')")
            await how(e, fake % json.dumps(status))
            await e.wait(f"{EMPTY}.includes('Indexing…')")
            await fine(e)
    asyncio.run(go())


def test_undo_draws_the_page_it_is_on_again(server):  # noqa: F811
    url, api, g = server
    shutil.copy2(g / "p03.png", g / "p03 - Copy.png")
    until(lambda: api("/status")["files"] == N + 1 and not api("/status")["thumbs_pending"])

    async def go():
        async with Edge(url, 1300, 850) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N + 1}")
            await e.js("document.getElementById('view-duplicates').click(); true")
            await e.wait("document.querySelectorAll('.d-file').length === 2")
            await button(e, "Trash the other 1")
            await e.wait("document.querySelector('.page-root')?.innerText.includes('No duplicates')")
            await button(e, "Undo", "document.querySelector('.toast')")
            await e.wait("document.querySelectorAll('.d-file').length === 2")
            await fine(e)
    asyncio.run(go())


def test_rejecting_says_so_and_contrast_themes(server):  # noqa: F811
    url, api, g = server
    fills = "[...document.querySelectorAll('#v-stars .star svg')].map(s => getComputedStyle(s).fill === 'none' ? 0 : 1).join('')"

    async def go():
        async with Edge(url, 1300, 850) as e:
            await e.wait(SHOWN)
            await e.js("document.querySelector('.tile').click(); true")
            await e.wait("document.getElementById('v-name').textContent === 'p00.png'")
            await press(e, "x")
            await e.wait(f"{TOAST}.startsWith('Rejected p00.png.') && document.getElementById('v-name').textContent === 'p01.png'")
            await button(e, "Undo", "document.querySelector('.toast')")
            await e.wait("document.getElementById('v-name').textContent === 'p00.png' && document.getElementById('v-reject').getAttribute('aria-pressed') === 'false'")
            await e.call("Emulation.setEmulatedMedia", features=[{"name": "forced-colors", "value": "active"}])
            await press(e, "3")
            await e.wait(f"{fills} === '11100'")
            await e.js("document.getElementById('v-close').click(); true")
            await tick(e, "p02")
            await e.wait("document.querySelector('.tile.picked')")
            assert await e.js("[...document.querySelectorAll('.t-pick svg')].filter(s => getComputedStyle(s).visibility === 'visible').length") == 1
            await fine(e)
    asyncio.run(go())


def test_the_phones_details_notes_and_swipe(server):  # noqa: F811
    url, api, g = server
    fid = next(f["id"] for f in api("/files")["items"] if f["name"] == "p00.png")
    note = "first line\nsecond line"
    api(f"/file/{fid}/note", {"note": note})
    details = "document.querySelector('.pv-top [aria-label=Details]').click(); true"
    change = "[...document.querySelectorAll('.pv-add')].filter(b => b.innerText === 'Change').at(-1).click(); true"

    async def go():
        async with Edge(url.replace("/?t=", "/m?t="), 390, 844, init=FETCH) as e:
            await e.wait(f"document.querySelectorAll('.p-tile').length === {N}")
            await e.js("document.querySelector('.p-tile').click(); true")
            await e.wait("document.querySelector('.pv-top')")
            await how(e, "(p) => (p.includes('/info') ? 'fail' : '')")
            await e.js(details)
            await e.wait("document.querySelector('.pv-sheet [role=alert]')")
            assert "Loading" not in await e.js("document.querySelector('.pv-sheet').innerText")
            await how(e)
            await button(e, "Try again", "document.querySelector('.pv-sheet')")
            await e.wait("document.querySelector('.pv-sheet')?.innerText.includes('second line')")
            # changed, its lines stay; cleared, it's gone
            for new in (note + "\nthird", ""):
                await e.js(change)
                await e.wait("document.querySelector('dialog textarea')")
                await e.js(f"(() => {{ const t = document.querySelector('dialog textarea'); if (!t.value.startsWith({json.dumps(note)})) throw Error(t.value); t.value = {json.dumps(new)}; }})(); true")
                await button(e, "Save", "document.querySelector('dialog')")
                await asyncio.to_thread(until, lambda: ((api(f"/file/{fid}/info")["note"] or {}).get("note") or "") == new, 10)
                await e.wait(f"document.querySelector('.pv-sheet').innerText.includes({json.dumps('third' if new else 'None')})")
            await e.js("document.querySelector('.pv-top [aria-label=Close]').click(); true")
            await e.wait("!document.querySelector('.p-viewer')")
            # Swipe: how to keep is said, and held sideways the picture has the height
            await e.js("[...document.querySelectorAll('.p-bar .p-tab')].find(b => b.innerText === 'Swipe').click(); true")
            await e.wait("document.querySelector('.sw-card img')")
            assert await e.js("document.querySelector('.sw-hint').innerText") == "Swipe right to keep as it is"
            await e.call("Emulation.setDeviceMetricsOverride", width=844, height=390, deviceScaleFactor=1, mobile=True)
            box = "(s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom].map(Math.round); })"
            await e.wait(f"{box}('.sw-stage')[3] === 390")
            left, top, right, _ = await e.js(f"{box}('.sw-stage')")
            assert top == 0 and right - left > 500
            for part in (".sw-bar", ".sw-rate", ".sw-act.del", ".sw-act.fav", ".sw-sort-head"):
                l, t, r, b = await e.js(f"{box}({json.dumps(part)})")
                assert l >= right and r <= 844 and t >= 0 and b <= 390 and r > l, part
            await fine(e)
    asyncio.run(go())
