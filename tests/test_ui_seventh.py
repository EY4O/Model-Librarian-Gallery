"""What the audit of 26 December 2026 found in the window of 1.45.1, in headless Edge: a recipe's note, the sidecar button
twice, a long library's chart, the keyboard's place on a page drawn again, Edit Rules, and an import cut short."""
import asyncio
import json
import os
import time

import pytest

from conftest import image
from edge import Edge, find_edge
from mlgallery import recipes
from test_recipes import ml  # noqa: F401
from test_ui_places import server, until  # noqa: F401
from test_ui_words import SHOWN, TOAST, button, fill, fine

pytestmark = pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
FOCUS = "document.activeElement?.textContent.trim() || document.activeElement?.getAttribute('aria-label')"


async def page(e, view, ready):
    await e.js(f"document.getElementById('view-{view}').click(); true")
    await e.wait(ready)


async def mouse(e, find):  # (a real press and release where it is, as a hand does)
    x, y = await e.js(f"(() => {{ const r = ({find}).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }})()")
    for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
        await e.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="none" if kind == "mouseMoved" else "left", clickCount=1)
        await asyncio.sleep(0.06)


def test_a_note_typed_then_a_button_pressed(ml, server):  # noqa: F811
    url, api, g = server
    rid = recipes.save(str(ml), {"schema": "recipe/1", "title": "Lighthouse", "prompt": {"positive": "a lighthouse"}})["id"]
    api("/settings", {"recipes": True, "comfy_url": "http://127.0.0.1:9"})
    assert api("/recipes")["recipes"]

    async def go():
        async with Edge(url, 1300, 900) as e:
            await e.wait(SHOWN)
            await page(e, "recipes", "document.querySelector('.rc-card')")
            await e.js("document.querySelector('.rc-card').click(); true")
            await e.wait("document.querySelector('.rc-notes')")
            for k in range(3):
                await mouse(e, "document.querySelector('.rc-notes')")
                await e.call("Input.insertText", text=f"n{k}")
                await mouse(e, "[...document.querySelectorAll('.btn[aria-pressed]')].find(b => /Favourite/.test(b.innerText))")
                until(lambda: recipes.get(str(ml), rid).get("fav") is (k % 2 == 0), 10)
                await e.wait(f"document.querySelector('.rc-notes')?.value.includes('n{k}') && [...document.querySelectorAll('.btn[aria-pressed]')].some(b => /Favourite/.test(b.innerText) && b.getAttribute('aria-pressed') === '{'true' if k % 2 == 0 else 'false'}')")
                assert f"n{k}" in recipes.get(str(ml), rid)["notes"]
            await fine(e)
    asyncio.run(go())


def test_pages_drawn_again_keep_the_keyboards_place(server):  # noqa: F811
    url, api, g = server
    now = time.time()
    for years in (22, 11):  # (a library of many years: a column for each month)
        os.utime(image(g / f"old{years}.png", seed=100 + years), (now - years * 365.25 * 86400,) * 2)
    until(lambda: api("/status")["files"] == 16)
    ids = {i["name"]: i["id"] for i in api("/files?limit=50")["items"]}
    for name, tag in (("p03.png", "alpha"), ("p04.png", "beta"), ("p05.png", "gamma")):
        api("/ops/bulk", {"selection": [ids[name]], "action": "tag", "value": [tag]})
    api("/albums", {"name": "One", "rules": {"match": "all", "is": True, "rules": [{"field": "tags", "op": "has", "value": "alpha"}]}})
    api("/albums", {"name": "Two", "rules": {"match": "all", "is": True, "rules": [{"field": "album", "op": "in", "value": "One"}]}})

    async def go():
        async with Edge(url, 1300, 900) as e:
            await e.wait("document.querySelectorAll('.tile').length === 16")
            await page(e, "stats", "document.querySelector('.kpis')")
            await e.js("const b = [...document.querySelectorAll('.st-filters button')].find(b => b.innerText === 'All time'); b.focus(); b.click(); true")
            await e.wait("document.querySelectorAll('.tl-col').length > 200 && document.querySelector('.st-card-head span').innerText.startsWith('Per month')")
            assert await e.js(FOCUS) == "All time"
            assert await e.js("[...document.querySelectorAll('.tl')][0].querySelectorAll('.tl-col:not(:disabled)').length") == 3
            await page(e, "tags", "document.querySelectorAll('.tg-list li').length === 3")
            await e.js("const m = document.querySelector('[aria-label=\"More for beta\"]'); m.focus(); m.click(); true")
            await e.js("[...document.querySelectorAll('.menu button, .menu [role=menuitem]')].find(b => b.innerText.startsWith('Rename')).click(); true")
            await e.wait("document.querySelector('dialog[open] input')")
            await fill(e, "New name", "better")
            await button(e, "Rename", "document.querySelector('dialog')")
            await e.wait("document.querySelector('[data-tag=better]')")
            await asyncio.sleep(0.5)
            assert await e.js("document.activeElement.closest('li')?.dataset.tag") == "better", await e.js("document.activeElement.outerHTML.slice(0, 300)")
            await page(e, "settings", "document.getElementById('set-inbox-notify')")
            await e.js("const n = document.getElementById('set-inbox-notify'); n.focus(); n.click(); true")
            await e.wait(f"{TOAST}.includes('downloads') || {TOAST}.includes('pictures arrive')")
            await asyncio.sleep(0.6)
            assert await e.js("document.activeElement.id") == "set-inbox-notify"
            for _ in range(2):  # (once wasn't enough: the button stayed grey)
                await button(e, "Bring in from sidecars")
                await e.wait("[...document.querySelectorAll('button')].some(b => b.innerText === 'Bring in from sidecars' && !b.disabled)", 10)
            # a smart folder another looks for
            await e.js("[...document.querySelectorAll('#smart .nav-item')].find(b => b.textContent.includes('One')).querySelector('.act[title^=Delete]').click(); true")
            await e.wait(f"{TOAST}.includes('Still looked for by Two') && {TOAST}.includes('smart folder One')")
            await fine(e)
            # narrow: a setting's label above what it's for
            await e.call("Emulation.setDeviceMetricsOverride", width=640, height=800, deviceScaleFactor=1, mobile=False)
            await e.wait("document.querySelector('.set-row')")
            assert await e.js("[...document.querySelectorAll('.set-row')].every(n => getComputedStyle(n).gridTemplateColumns.split(' ').length === 1)")
    asyncio.run(go())


def test_edit_rules_says_whats_missing_and_doesnt_lose_them(server):  # noqa: F811
    url, api, g = server
    leave = "[...document.querySelectorAll('dialog[open]')].find(d => d.innerText.includes('Leave without saving'))"

    async def go():
        async with Edge(url, 1300, 900) as e:
            await e.wait(SHOWN)
            await e.js("document.getElementById('smart-new').click(); true")
            await e.wait("document.querySelector('.sr-dialog[open] .sr-row')")
            await e.js("document.querySelector('.sr-dialog input[aria-label=\"Smart Folder Name\"]').value = 'Wide'; true")
            await e.js("const f = document.querySelector('.sr-field'); f.value = 'width'; f.dispatchEvent(new Event('change')); true")
            await e.js("const o = document.querySelector('.sr-op'); o.value = 'between'; o.dispatchEvent(new Event('change')); true")
            await e.js("const v = document.querySelector('.sr-between input'); v.value = '60'; v.dispatchEvent(new Event('input')); true")
            await e.wait("document.querySelector('.sr-found').textContent.includes('fill in both')")
            await e.js("document.querySelector('.sr-dialog button[type=submit]').click(); true")
            await e.wait("document.querySelector('.sr-dialog .form-err').textContent.includes('fill in both')")
            await e.js("const v = document.querySelectorAll('.sr-between input')[1]; v.value = '70'; v.dispatchEvent(new Event('input')); true")
            await e.wait("document.querySelector('.sr-found').textContent === 'Found 14 items' && !document.querySelector('.sr-dialog .form-err').textContent")
            await e.js("document.querySelector('.sr-dialog').requestClose(); true")  # (as Escape does)
            await e.wait(leave)
            await button(e, "Cancel", leave)
            await e.wait(f"!{leave} && document.querySelector('.sr-dialog[open]')")
            await e.js("document.querySelector('.sr-dialog').requestClose(); true")
            await e.wait(leave)
            await button(e, "Leave", leave)
            await e.wait("!document.querySelector('.sr-dialog')")
            await fine(e)
    asyncio.run(go())


def test_an_import_cut_short_is_said_once(server, tmp_path):  # noqa: F811
    url, api, g = server
    src = tmp_path / "card"
    src.mkdir()
    api("/settings", {"skip_eagle": True})
    said = {"state": "cut", "src": str(src), "dest": str(g), "done": 3, "total": 9, "failed": []}
    init = ("const real = window.fetch; window.__stopped = 0; window.fetch = (u, o) => { const p = String(u.url || u);"
            f" if (/\\/api\\/import$/.test(p) && !o?.method?.includes('POST')) return Promise.resolve(new Response({json.dumps(json.dumps(said))}, {{headers: {{'Content-Type': 'application/json'}}}}));"
            " if (/\\/api\\/import\\/stop$/.test(p)) window.__stopped++; return real(u, o); };")

    async def go():
        async with Edge(url, 1300, 900, init=init) as e:
            await e.wait(f"{TOAST}.includes('was cut short: the Gallery ended 3 of 9 files in') && window.__stopped === 1")
            await e.js("[...document.querySelectorAll('.toast button')].find(b => b.textContent.startsWith('Import again')).click(); true")
            await e.wait("document.querySelector('dialog[open] input[aria-label=\"Folder to import\"]')")
            assert await e.js("document.querySelector('input[aria-label=\"Folder to import\"]').value") == str(src)
            await e.wait("document.querySelector('dialog .plan').textContent.startsWith('Nothing new')")
            await fine(e)
    asyncio.run(go())
