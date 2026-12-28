"""The nuclear option in the window: the switch, what goes, the word, the countdown and stopping it, and the fresh air after."""
import asyncio
import os

import pytest

from edge import Edge, find_edge
from test_nuke import fill, program, seen  # noqa: F401

pytestmark = pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
SHOTS = os.environ.get("NUKE_SHOTS")  # a folder for screenshots, to look at


async def shot(e, name):
    if SHOTS:
        await asyncio.sleep(0.5)
        await e.shot(os.path.join(SHOTS, name + ".png"))


GO = "document.querySelector('dialog button[type=submit]')"


async def type_in(e, text):
    await e.js(f"const b = document.getElementById('nk-word'); b.value = '{text}'; b.dispatchEvent(new Event('input')); true")


async def settings(e):
    await e.click("#view-settings")
    await e.wait("!!document.getElementById('set-nuke')")


async def to_the_countdown(e):
    await e.click("#nk-button")
    await e.wait(f"!!document.querySelector('dialog .nk-steps li') && !{GO}.disabled")
    await e.click("dialog button[type=submit]")
    await e.wait("!!document.getElementById('nk-word')")


def test_from_the_switch_to_the_fresh_air(program, media, tmp_path):  # noqa: F811
    fill(program, media)
    was = {k: v[0] for k, v in seen(media).items()}
    ids = {f["name"]: f["id"] for f in program.api(1, "/files")["items"]}
    program.api(1, "/ops/bulk", {"selection": [ids["p0.png"], ids["p1.png"]], "action": "rate", "value": 5})
    program.api(1, "/ops/trash", {"selection": [ids["p5.png"]]})
    data = program.data

    async def go():
        async with Edge(program.url(1)) as e:
            await e.wait("document.querySelectorAll('.tile').length === 5")
            await settings(e)
            assert await e.js("[...document.querySelectorAll('.set-body section')].at(-1).getAttribute('aria-label')") == "Nuclear option"
            assert await e.js("document.getElementById('nk-button').offsetParent === null")  # (the switch first)
            await e.click("#set-nuke")
            assert await e.js("document.getElementById('nk-button').offsetParent !== null")
            for _ in range(3):  # (Space, above it, is counted as it comes by, and grows)
                await e.js("document.getElementById('nk-button').scrollIntoView({block: 'center', behavior: 'instant'}); true")
                await asyncio.sleep(0.3)
            await shot(e, "1-card")
            # a file in the Trash: not until that's sorted out
            await e.click("#nk-button")
            await e.wait("!!document.querySelector('.nk-way')")
            assert await e.js(f"{GO}.disabled") and "1 file is still in the Trash" in await e.js("document.querySelector('.nk-way').textContent")
            await shot(e, "2-trash")
            await e.click(".nk-way button")
            await e.wait("!document.querySelector('dialog') && document.querySelectorAll('.tile').length === 1")
            await asyncio.to_thread(program.api, 1, "/ops/restore", {"selection": [ids["p5.png"]]})
            await settings(e)
            assert not await e.js("document.getElementById('set-nuke').checked")  # (off again once you've been elsewhere)
            await e.click("#set-nuke")
            await e.click("#nk-button")
            await e.wait(f"!!document.querySelector('.nk-steps li') && !{GO}.disabled")
            said = await e.js("document.querySelector('.nk-steps').textContent")
            assert "6 pictures and videos" in said and "2 ratings and favourites" in said and "1 backup" in said
            assert await e.js("document.activeElement.textContent") == "Cancel"
            await shot(e, "3-what-goes")
            await e.click("dialog .row.end button[type=button]")
            await e.wait("!document.querySelector('dialog')")
            await to_the_countdown(e)
            await e.wait(f"{GO}.disabled")
            await type_in(e, "NUK")
            assert await e.js(f"{GO}.disabled")
            await type_in(e, "nuke")
            assert not await e.js(f"{GO}.disabled")
            await shot(e, "4-word")
            # stopped, with the button and with Escape: nothing happens, however long you wait
            await e.click("dialog button[type=submit]")
            await e.wait("document.querySelector('.nk-n')?.textContent === '3'")
            assert await e.js("document.activeElement.id") == "nk-abort"
            await shot(e, "5-countdown")
            await e.click("#nk-abort")
            await e.wait("!document.querySelector('dialog') && document.querySelector('.toast')?.textContent.includes('Aborted')")
            await to_the_countdown(e)
            await type_in(e, "nuke")
            await e.click("dialog button[type=submit]")
            await e.wait("!!document.querySelector('.nk-n')")
            for what in ("keyDown", "keyUp"):  # (a real key: the browser closes the dialog itself)
                await e.call("Input.dispatchKeyEvent", type=what, key="Escape", code="Escape", windowsVirtualKeyCode=27)
            await e.wait("!document.querySelector('dialog')")
            await asyncio.sleep(6)
            assert not os.path.exists(os.path.join(data, "nuke.json")) and len(program.starts()) == 1
            # and all the way
            await to_the_countdown(e)
            await type_in(e, "NUKE")
            await e.js("localStorage.setItem('mlg.swipe-albums', '[\"x\"]'); true")
            await e.click("dialog button[type=submit]")
            await asyncio.to_thread(program.url, 2)
            assert await e.js("localStorage.getItem('mlg.swipe-albums')") is None
            assert not await e.js("window.__errors.length"), await e.js("window.__errors.join()")
        assert program.first.wait(20) == 0
        async with Edge(program.url(2)) as e:
            await e.wait("!!document.querySelector('.hang-cat img')?.naturalWidth && document.getElementById('empty').textContent.includes('Take a breath')")
            await e.wait("!!document.querySelector('#setup li')")
            await asyncio.sleep(3)
            assert await e.js("!document.querySelector('dialog')")  # (what it's for isn't asked again)
            await shot(e, "6-fresh-air")
            await asyncio.to_thread(program.api, 2, "/folders", {"path": str(media)})
            await e.wait("document.querySelectorAll('.tile').length === 6")
            assert not await e.js("window.__errors.length"), await e.js("window.__errors.join()")
    asyncio.run(go())
    assert {k: v[0] for k, v in seen(media).items()} == was  # (not a byte of the pictures)
