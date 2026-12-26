"""Private in the page: made so from the menus, out of sight, shown and hidden again, and on the Tags page and in Settings."""
import asyncio

import pytest

from edge import Edge, find_edge
from test_ui_places import N, server, until  # noqa: F401
from test_ui_words import SHOWN, TOAST, button, fine

pytestmark = pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
TILES = "document.querySelectorAll('.tile').length"
KEYS = "document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'P', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true})); true"
BAR = "!document.getElementById('private-bar').hidden"


def rows(where):
    return f"[...document.querySelectorAll('#{where} .nav-item .label')].map(x => x.innerText).join('|')"


async def pick(e, row, item):
    """A row of the sidebar (or of the Tags page), its menu, and what's chosen there."""
    await e.js(f"[...document.querySelectorAll('.nav-item, .tg-list li')].find(r => (r.dataset.tag || r.querySelector('.label')?.innerText) === '{row}')"
               ".dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 90, clientY: 200})); true")
    await e.wait("document.querySelector('.menu')")
    await e.js(f"[...document.querySelectorAll('.menu-item')].find(b => b.innerText.includes('{item}')).click(); true")


def test_out_of_sight_until_asked_for(server):  # noqa: F811
    url, api, g = server
    ids = {i["name"]: i["id"] for i in api("/files?limit=50")["items"]}
    api("/ops/bulk", {"selection": [ids["p00.png"], ids["p01.png"]], "action": "album", "value": "Surprise"})
    api(f"/file/{ids['p02.png']}/tags", {"add": ["gift"]})
    api(f"/file/{ids['p03.png']}/tags", {"add": ["sea"]})

    async def go():
        async with Edge(url, 1300, 850) as e:
            await e.wait(f"{SHOWN} && {rows('albums')} === 'Surprise'")
            await e.js("[...document.querySelectorAll('#albums .nav-item')][0].click(); true")
            await e.wait(f"{TILES} === 2")
            await pick(e, "Surprise", "Make Private")
            await e.wait("document.querySelector('dialog')?.innerText.includes('(2 files)')")
            assert "not encrypted" in await e.js("document.querySelector('dialog').innerText")
            await e.shot("tests/out/shots/private-ask.png")
            await button(e, "Make Private", "document.querySelector('dialog')")
            await e.wait(f"{TILES} === {N - 2} && {rows('albums')} === '' && {TOAST}.includes('Surprise is Private: out of sight.')")
            assert await e.js("document.getElementById('view-title').innerText") == "All" and not await e.js(BAR)
            await button(e, "Undo", "document.querySelector('.toast')")
            await e.wait(f"{TILES} === {N} && {rows('albums')} === 'Surprise'")
            api("/private/change", {"kind": "album", "name": "Surprise"})

            # a tag, from its page: gone from the list there
            await e.js("document.getElementById('view-tags').click(); true")
            await e.wait("document.querySelectorAll('.tg-list li').length === 2")
            await pick(e, "gift", "Make Private")
            await e.wait("document.querySelector('dialog')")
            await button(e, "Make Private", "document.querySelector('dialog')")
            await e.wait("document.querySelectorAll('.tg-list li').length === 1")

            # shown: all there, with a lock, and a word that it is
            await e.js(KEYS)
            try:
                await e.wait(f"{BAR} && document.querySelectorAll('.tg-list li').length === 2 && document.querySelector('.tg-list li[data-tag=gift] .priv') && document.querySelector('#albums .priv')")
            except TimeoutError:
                await e.shot("tests/out/shots/dbg.png"); print(await e.js("document.body.innerText.slice(0,900)")); raise
            await e.shot("tests/out/shots/private-shown.png")
            await e.js("document.getElementById('view-settings').click(); true")
            await e.wait("document.querySelectorAll('[aria-label=Private].set .set-folders li').length === 2")
            await e.js("document.querySelector('[aria-label=Private].set').scrollIntoView({block: 'center'}); true")
            await e.shot("tests/out/shots/private.png")
            await e.js("document.querySelector('[aria-label=\"Take gift out of Private\"]').click(); true")
            await e.wait("document.querySelector('dialog')")
            await button(e, "Take out", "document.querySelector('dialog')")
            await e.wait("document.querySelectorAll('[aria-label=Private].set .set-folders li').length === 1")
            await fine(e)

            # hidden from where it's looked at: the page starts anew, with nothing of it
            await e.js("[...document.querySelectorAll('#albums .nav-item')][0].click(); true")
            await e.wait(f"{TILES} === 2")
            await e.js("document.querySelector('.tile').dispatchEvent(new MouseEvent('dblclick', {bubbles: true})); true")
            await e.js(KEYS)
            await e.wait(f"document.readyState === 'complete' && {TILES} === {N - 2} && !({BAR}) && {rows('albums')} === ''")
            assert not await e.js("document.body.innerHTML.includes('Surprise')")

            # put away behind the page's back (the window went to the tray): the page follows
            await e.js(KEYS)
            await e.wait(f"{BAR} && {TILES} === {N}")
            api("/private", {"show": False})
            await e.wait(f"{TILES} === {N - 2} && !({BAR})")
            await fine(e)
    asyncio.run(go())


def test_a_folder_and_nothing_private(server):  # noqa: F811
    url, api, g = server
    fid = api("/folders")["folders"][0]["id"]
    api(f"/folders/{fid}/dirs/new", {"parent": "", "name": "Presents"})
    p = api("/files?limit=50")["items"][0]
    api("/ops/move", {"selection": [p["id"]], "folder": fid, "sub": "Presents"})
    until(lambda: api("/status")["files"] == N)

    async def go():
        async with Edge(url, 1300, 850) as e:
            await e.wait(SHOWN)
            await e.js(KEYS)
            await e.wait(f"{TOAST}.includes('Nothing is Private')")
            await e.js("document.querySelector('#folders .twist').click(); true")
            await e.wait(f"{rows('folders')} === 'g|Presents'")
            await pick(e, "Presents", "Make Private")
            await e.wait("document.querySelector('dialog')?.innerText.includes('(1 file)')")
            await button(e, "Make Private", "document.querySelector('dialog')")
            await e.wait(f"{TILES} === {N - 1} && {rows('folders')} === 'g'")
            await e.js(KEYS)
            await e.wait(f"{rows('folders')} === 'g|Presents' && document.querySelectorAll('#folders .priv').length === 1")
            await pick(e, "Presents", "Take out of Private")
            await e.wait(f"!document.querySelector('#folders .priv') && {TOAST}.includes('Private any more')")
            await fine(e)
    asyncio.run(go())
