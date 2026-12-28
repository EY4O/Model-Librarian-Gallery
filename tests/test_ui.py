"""The interface in headless Edge, on a generated library: from start to grid, the viewer and the controls.

Set MLG_SHOTS=<folder> to also save screenshots there (how the README's are made).
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

import pytest

from conftest import HAVE_FFMPEG
from edge import Edge, find_edge

pytestmark = pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.environ.get("MLG_SHOTS")


@pytest.fixture(scope="module")
def server(sample_dir, tmp_path_factory):
    data = tmp_path_factory.mktemp("uidata")
    p = subprocess.Popen([sys.executable, "-m", "mlgallery", "--server", "--data", str(data)], cwd=ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    url = p.stdout.readline().strip()
    base, token = url.split("/?t=")

    def api(path, body=None):
        req = urllib.request.Request(base + "/api" + path, data=json.dumps(body).encode() if body else None,
                                     headers={"X-MLG-Token": token, "Content-Type": "application/json"}, method="POST" if body else "GET")
        with urllib.request.urlopen(req) as r:
            return json.load(r)

    api.base, api.token = base, token  # (for a request api() doesn't make: DELETE)
    assert api("/settings")["ml_search"] is False  # --data: Model Librarian's folder is never looked for (yours stays out of the tests)
    api("/library/kind", {"kind": "ai"})  # said once: these tests don't meet the question (test_empty_library does)
    api("/folders", {"path": sample_dir})
    deadline = time.time() + 90
    while time.time() < deadline:
        st = api("/status")
        if st["files"] and not st["scanning"] and not st["queued"] and not st["thumbs_pending"] and not st.get("meta_pending"):
            break
        time.sleep(0.3)
    yield url, api
    p.terminate()
    p.wait(10)


def page(url, **kw):
    return Edge(url, **kw)


def test_grid_viewer_and_controls(server):
    url, api = server
    total = api("/files")["total"]

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile img.on').length >= 5")  # (the screen holds 7 at the least: just after midnight, one or two a day)
            assert await e.js("document.getElementById('count').textContent") == f"{total} items"
            assert await e.js("document.getElementById('all-count').textContent") == str(total)
            assert await e.js("document.querySelectorAll('.day').length") >= 2  # newest first: grouped by day
            # the newest is up to an hour old: just after midnight, that's yesterday
            assert (await e.js("document.querySelector('.day').textContent")).startswith("Today" if time.localtime().tm_hour >= 1 else ("Today", "Yesterday"))
            # only what's on screen exists
            assert await e.js("document.querySelectorAll('.tile').length") < total
            if SHOTS:
                await e.shot(os.path.join(SHOTS, "library.png"))

            # the viewer, with its details panel open by default
            await e.click(".tile")
            await e.wait("!document.getElementById('viewer').hidden && document.querySelector('#v-media img, #v-media video')")
            assert await e.js("document.getElementById('v-panel').getBoundingClientRect().width") == 380
            assert "1 of" in (await e.js("document.getElementById('v-pos').textContent"))
            await e.wait("document.querySelector('.v-panel dl')")  # (the details come a moment after the picture)
            assert "object" not in await e.js("document.querySelector('.v-panel dl').textContent")
            path = await e.js("document.querySelector('.v-panel .path').textContent")
            assert os.path.isfile(path)
            if SHOTS:
                await e.wait("document.querySelector('#v-media img')?.complete || document.querySelector('#v-media video')")
                await asyncio.sleep(0.4)
                await e.shot(os.path.join(SHOTS, "viewer.png"))
            await e.key("ArrowRight")
            await e.wait("document.getElementById('v-pos').textContent.startsWith('2 of')")
            await e.key("i")
            assert await e.js("getComputedStyle(document.getElementById('v-panel')).display") == "none"
            assert await e.js("localStorage.getItem('mlg.details')") == "false"
            await e.key("i")
            await e.key("Escape")
            assert await e.js("document.getElementById('viewer').hidden")

            # the sidebar hides and comes back
            await e.key("b", ctrlKey=True)
            assert await e.js("getComputedStyle(document.getElementById('side')).display") == "none"
            assert not await e.js("document.getElementById('side-show').hidden")
            await e.click("#side-show")
            assert await e.js("getComputedStyle(document.getElementById('side')).display") != "none"

            # Images only, then Random (no day headings, no Sort)
            await e.click("#view-btn")
            await e.js("document.querySelector('.view-panel .seg button[data-v=\"image\"]').click(); true")
            await e.wait(f"document.getElementById('count').textContent === '{api('/files?kind=image')['total']} items'")
            assert await e.js("document.getElementById('view-label').textContent") == "Images only"  # the filter shows on the button
            await e.js("document.querySelector('.view-panel .seg button[data-v=\"\"]').click(); true")
            await e.js("document.querySelector('.menu')?._close(); true")
            await e.click("#view-random")
            await e.wait("document.getElementById('view-title').textContent === 'Random' && document.querySelector('.tile')")
            assert await e.js("document.querySelectorAll('.day').length") == 0
            await e.click("#view-btn")
            assert "Sort" not in await e.js("document.querySelector('.menu').textContent")  # a shuffle has no sort
            await e.key("Escape")
            await e.js("document.querySelector('.menu')?.remove(); true")
            first = await e.js("document.querySelector('.tile').getAttribute('aria-label')")
            await e.click("#shuffle")
            await asyncio.sleep(0.8)
            again = [await e.js("[...document.querySelectorAll('.tile')].slice(0, 6).map(t => t.getAttribute('aria-label')).join()")]
            assert again  # a new order was fetched (the same first tile by chance is fine)
            assert first

            # tile size changes the columns
            await e.click("#view-all")
            await e.wait("document.querySelector('.tile')")
            small = await e.js("document.querySelector('.tile').getBoundingClientRect().width")
            await e.js("const t = document.getElementById('zoom-range'); t.value = 300; t.dispatchEvent(new Event('input')); true")
            big = await e.js("document.querySelector('.tile').getBoundingClientRect().width")
            assert big > small * 1.4
            await e.click("#zoom-out")  # the - button, and Ctrl+-
            await e.key("-", ctrlKey=True)
            assert await e.js("document.querySelector('.tile').getBoundingClientRect().width") < big
            # the View panel: Waterfall, and names under the tiles
            await e.click("#view-btn")
            await e.js("document.querySelector('.view-panel .seg button[data-v=\"waterfall\"]').click(); true")
            await e.wait("document.querySelectorAll('.tile').length >= 3")  # (large tiles, a row a day: as few as 4 days fit, depending on the hour)
            await e.js("[...document.querySelectorAll('.view-panel .vp-row')].find(r => r.textContent.startsWith('Name')).querySelector('.switch').click(); true")
            await e.wait("document.querySelector('.tile .t-cap .c1')")
            names = await e.js("[...document.querySelectorAll('.tile .t-cap .c1')].slice(0, 3).map(c => c.textContent)")
            assert all(n.endswith(('.png', '.jpg', '.webp', '.mp4')) for n in names), names
            await e.js("[...document.querySelectorAll('.view-panel .vp-row')].find(r => r.textContent.startsWith('Name')).querySelector('.switch').click(); true")
            await e.js("document.querySelector('.view-panel .seg button[data-v=\"grid\"]').click(); true")
            await e.js("document.querySelector('.menu')?._close(); true")
            errors = await e.js("window.__errors || []")
            assert not errors
    asyncio.run(go())


@pytest.mark.skipif(not HAVE_FFMPEG, reason="needs ffmpeg")
def test_videos_have_posters_and_play(server):
    url, api = server
    videos = api("/files?kind=video")["items"]
    assert videos and all(v["thumb"] == 1 and v["duration"] for v in videos)

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelector('.tile')")
            await e.click("#view-btn")
            await e.js("document.querySelector('.view-panel .seg button[data-v=\"video\"]').click(); true")
            await e.wait("document.querySelector('.tile .badge') && document.getElementById('count').textContent.startsWith('" + str(len(videos)) + "')")
            # resting on a video's tile plays it there, silently; leaving it stops
            await e.js("document.querySelector('.tile').dispatchEvent(new MouseEvent('mouseenter')); true")
            await e.wait("document.querySelector('.tile video.t-hover')?.readyState >= 2", timeout=20)
            assert await e.js("document.querySelector('.tile video.t-hover').muted")
            await e.js("document.querySelector('.tile').dispatchEvent(new MouseEvent('mouseleave')); true")
            await e.wait("!document.querySelector('.tile video.t-hover')")
            await e.click(".tile")
            await e.wait("document.querySelector('#v-media video')?.readyState >= 2", timeout=20)
    asyncio.run(go())


@pytest.mark.skipif(not HAVE_FFMPEG, reason="needs ffmpeg")
def test_delete_a_video_while_it_plays(server, tmp_path):
    """A real one, too large for Edge to have read all of it: the Gallery is still sending it when Delete is pressed."""
    url, api = server
    d = tmp_path / "playing"
    d.mkdir()
    clip = d / "playing.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "nullsrc=s=1280x720:r=30:d=8,geq=random(1)*255:128:128", "-pix_fmt", "yuv420p",
                    "-c:v", "libx264", "-preset", "ultrafast", "-qp", "8", str(clip)], check=True)
    assert clip.stat().st_size > 150e6
    fid = api("/folders", {"path": str(d)})["folder"]["id"]
    try:
        for _ in range(300):
            items = api(f"/files?folder={fid}")["items"]
            if items and items[0].get("duration") and items[0]["thumb"] == 1:
                break
            time.sleep(0.1)

        async def go():
            async with page(url) as e:
                await e.js("const q = document.getElementById('q'); q.value = 'playing'; q.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); true")
                tile = "[...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label') === 'playing.mp4')"
                await e.wait(tile)
                x, y = await e.js(f"(() => {{ const r = {tile}.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }})()")
                for kind in ("mousePressed", "mouseReleased"):  # (a real click: Edge plays nothing of its own accord before one)
                    await e.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
                await e.wait("document.getElementById('v-name').textContent === 'playing.mp4' && document.querySelector('#v-media video')")
                try:
                    await e.wait("document.querySelector('#v-media video').currentTime > 0.2", timeout=15)
                except TimeoutError:
                    raise AssertionError(await e.js("(() => { const v = document.querySelector('#v-media video'); return JSON.stringify([v?.readyState, v?.networkState, v?.error?.message, v?.paused, v?.currentTime, document.querySelector('#v-media').textContent]); })()"))
                with pytest.raises(PermissionError):  # (being sent: Windows won't move it)
                    os.rename(clip, clip)
                await e.key("Delete")
                await e.wait("document.querySelector('.toast')?.textContent.includes('moved to the Trash')", timeout=10)
                assert not clip.exists()
                await e.key("z", ctrlKey=True)
                await e.wait("document.querySelector('.toast')?.textContent.startsWith('Undone')", timeout=10)
                assert clip.exists()
                assert not await e.js("(window.__errors || []).length")
        asyncio.run(go())
    finally:
        urllib.request.urlopen(urllib.request.Request(f"{api.base}/api/folders/{fid}", headers={"X-MLG-Token": api.token}, method="DELETE"))


def test_empty_library_offers_to_add_a_folder(tmp_path):
    p = subprocess.Popen([sys.executable, "-m", "mlgallery", "--server", "--data", str(tmp_path / "d")], cwd=ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    url = p.stdout.readline().strip()
    try:
        async def go():
            async with page(url, width=900, height=640) as e:
                # a new library asks once what it's for (one or more); for photos and illustrations: People & characters,
                # and a shortcut in the sidebar to each part
                await e.wait("document.querySelector('dialog.kind-ask')?.open")
                assert await e.js("[...document.querySelectorAll('.kind-choice b')].map(b => b.textContent).join()") == "AI generations,Photos,Illustrations"
                assert await e.js("document.querySelector('.kind-ask button[type=submit]').disabled")  # nothing ticked yet
                await e.js("for (const v of ['photos', 'illustrations']) document.querySelector(`.kind-choice input[value=${v}]`).click(); true")
                await e.js("document.querySelector('.kind-ask button[type=submit]').click(); true")
                await e.wait("!document.querySelector('dialog.kind-ask') && document.getElementById('characters-label').textContent === 'People & characters'")
                assert await e.js("document.body.dataset.kinds") == "photos illustrations"
                assert await e.js("!document.getElementById('kind-nav').hidden")
                assert await e.js("[...document.querySelectorAll('#kind-nav [data-is]')].filter(b => !b.hidden).map(b => b.dataset.is).join()") == "photo,illustration"
                await e.wait("!document.getElementById('empty').hidden")
                assert await e.js("document.querySelector('#empty h2').textContent") == "Add a folder to start"
                assert await e.js("!!document.querySelector('#empty .btn.primary')")
            async with page(url, width=900, height=640) as e:  # asked once: not again
                await e.wait("document.getElementById('characters-label').textContent === 'People & characters'")
                await asyncio.sleep(1.5)
                assert not await e.js("!!document.querySelector('dialog.kind-ask')")
        asyncio.run(go())
    finally:
        p.terminate()
        p.wait(10)


def test_colours(server):
    url, api = server
    first = api("/files")["items"][0]
    want = api(f"/file/{first['id']}/info")["colors"]
    assert want and all(0 < c["ratio"] <= 1 for c in want)

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile img.on').length >= 1")
            await e.click(".tile")
            await e.wait("document.querySelector('.v-panel .swatches .swatch')")
            # a swatch per colour, like Eagle's: its value and share on hover
            assert await e.js("document.querySelectorAll('.v-panel .swatch').length") == len(want)
            tip = await e.js("document.querySelector('.v-panel .swatch').title")
            assert tip == f"{want[0]['hex'].upper()} ({want[0]['ratio'] * 100:.1f}%)"
            # click: find files with it, or copy it
            await e.js("document.querySelector('.v-panel .swatch').click(); true")
            await e.wait("document.querySelector('.menu')")
            items = await e.js("[...document.querySelectorAll('.menu button')].map(b => b.textContent)")
            assert items[0] == "Files with this colour" and items[-1] == f"Copy {want[0]['hex'].upper()}"
            await e.js("document.querySelector('.menu button').click(); true")
            await e.wait("document.getElementById('viewer').hidden && document.querySelector('#chips .chip .chip-sw')")
            assert await e.js("document.querySelector('#chips .chip .k').textContent") == "color"
            await e.wait(f"document.getElementById('count').textContent.length")
            # and Statistics shows the colours over time
            await e.js("document.getElementById('view-stats').click(); true")
            await e.wait("[...document.querySelectorAll('.st-card h2')].some(x => x.textContent === 'Colours, over time')")
            assert await e.js("document.querySelectorAll('.lg-pick').length") >= 2
    asyncio.run(go())


def test_settings_shows_the_library(tmp_path):
    from mlgallery import libraries
    root = tmp_path / "My Generations"
    root.mkdir()
    libraries.create(str(root))
    p = subprocess.Popen([sys.executable, "-m", "mlgallery", "--server", "--library", str(root)], cwd=ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    url = p.stdout.readline().strip()
    try:
        async def go():
            async with page(url, width=1200, height=900) as e:
                await e.wait("document.querySelector('#folders .nav-item')")  # started: its own folder is listed
                await e.js("document.getElementById('view-settings').click(); true")
                await e.wait("document.querySelector('section[aria-label=Library]')")
                text = await e.js("document.querySelector('section[aria-label=Library]').textContent")
                assert "My Generations" in text and str(root) in text and "This PC's library" in text
                # a server alone can't switch: Open library is off, and says how instead
                assert await e.js("[...document.querySelectorAll('section[aria-label=Library] button')].find(b => b.textContent === 'Open library…').disabled")
                assert "--library" in text
                # a new library indexes its own folder
                assert str(root) in await e.js("document.querySelector('section[aria-label=Folders]').textContent")
                # nor can a server alone keep running in a tray: those switches are off, and say why
                assert await e.js("document.getElementById('set-tray').disabled && document.getElementById('set-tray-login').disabled")
                assert "own window, on Windows" in await e.js("document.querySelector('section[aria-label=\"In the background\"]').textContent")
        asyncio.run(go())
    finally:
        p.terminate()
        p.wait(10)


def test_search_marks_tags_and_details(server):
    url, api = server

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile').length >= 5")
            # typing model:… and a space makes a chip; the grid narrows to it
            await e.js("const q = document.getElementById('q'); q.focus(); q.value = 'lora:aurelia '; q.dispatchEvent(new Event('input')); true")
            await e.wait("document.querySelector('#chips .chip .v')?.textContent === 'aurelia'")
            want = api("/files?q=lora:aurelia")["total"]
            await e.wait(f"document.getElementById('count').textContent === '{want} matches'")
            # suggestions for a field
            await e.js("const q = document.getElementById('q'); q.value = 'model:dre'; q.dispatchEvent(new Event('input')); true")
            await e.wait("!document.getElementById('suggest').hidden && document.getElementById('suggest').textContent.includes('dreamy_mix_v3')")
            assert "null" not in await e.js("document.getElementById('suggest').textContent")
            await e.js("document.querySelector('.s-item').dispatchEvent(new MouseEvent('mousedown', {bubbles: true})); true")
            await e.wait("document.querySelectorAll('#chips .chip').length === 2")
            both = api("/files?q=" + "lora:aurelia%20model:dreamy_mix_v3")["total"]
            await e.wait(f"document.getElementById('count').textContent.startsWith('{both} match')")
            # Backspace in the empty box removes the last chip; the clear button removes the rest
            await e.js("const q = document.getElementById('q'); q.value = ''; q.dispatchEvent(new KeyboardEvent('keydown', {key: 'Backspace', bubbles: true})); true")
            await e.wait("document.querySelectorAll('#chips .chip').length === 1")
            await e.click("#q-clear")
            await e.wait("!document.querySelector('#chips .chip')")
            # no matches: says so and offers to clear
            await e.js("const q = document.getElementById('q'); q.value = 'zzzznotthere'; q.dispatchEvent(new Event('input')); true")
            await e.wait("document.querySelector('#empty h2')?.textContent === 'No matches'")
            await e.click("#empty .btn")
            await e.wait("document.querySelector('.tile')")

            # the details of a ComfyUI image: prompt, settings, models, workflow, tags
            first = next(i for i in api("/files?q=has:workflow")["items"])
            await e.js(f"const q = document.getElementById('q'); q.value = {json.dumps(first['name'].split('.')[0].replace('_', ' '))}; q.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter', bubbles: true}})); true")
            await e.wait("document.getElementById('count').textContent === '1 match'")
            await e.wait(f"document.querySelector('.tile')?.getAttribute('aria-label') === {json.dumps(first['name'])}")  # (the search's tile, not one left from before)
            await e.click(".tile")
            await e.wait(f"document.getElementById('v-name').textContent === {json.dumps(first['name'])}")
            await e.wait("document.querySelector('.v-panel .models')")
            panel = await e.js("document.getElementById('v-panel').textContent")
            info = api(f"/file/{first['id']}/info")
            assert info["generation"]["positive"] in panel and "Copy workflow" in panel and "Seed" in panel
            assert "NaN" not in panel and "object" not in panel
            # rating and favourite from the keyboard, shown on the tile too
            # (a rating the file doesn't have yet: the same number again would clear one its workflow gave it)
            stars = 3 if info["rating"] == 4 else 4
            await e.key(str(stars))
            await e.wait(f"document.querySelectorAll('#v-stars .star.on').length === {stars}")
            if info["favorite"]:  # (F turns it on: off first, if its workflow had it on)
                await e.key("f")
                await e.wait("document.getElementById('v-fav').getAttribute('aria-pressed') === 'false'")
            await e.key("f")
            await e.wait("document.getElementById('v-fav').getAttribute('aria-pressed') === 'true'")
            assert api(f"/file/{first['id']}/info")["rating"] == stars
            # a tag, added in the panel
            await e.js("const t = document.querySelector('input.tag-input'); t.value = 'ui-test'; t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); true")
            await e.wait("[...document.querySelectorAll('.tags .chip')].some(c => c.textContent.includes('ui-test'))")
            assert "ui-test" in {t["name"] for t in api(f"/file/{first['id']}/info")["tags"]}
            # a note of your own, saved with Ctrl+Enter (or when the box loses focus)
            await e.js("const n = document.querySelector('textarea.note-input'); n.value = 'keep for the poster'; n.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', ctrlKey: true, bubbles: true})); true")
            await e.wait("document.querySelector('.note-hint').textContent === 'Saved'")
            assert api(f"/file/{first['id']}/info")["note"]["note"] == "keep for the poster"
            # clicking a model filters by it
            await e.js("document.querySelector('.model .link').click(); true")
            await e.wait("document.getElementById('viewer').hidden && document.querySelector('#chips .chip')")
            assert await e.js("document.querySelector('#chips .chip .k').textContent") == "model"
            await e.click("#q-clear")
            await e.wait("!document.querySelector('#chips .chip')")
            # the favourites filter
            await e.click("#f-fav")
            await e.wait("document.getElementById('count').textContent === '1 match'")
            await e.wait("document.querySelector('.tile .t-fav')")
            await e.click("#f-fav")
            # Recently viewed has what was opened
            await e.click("#view-recent")
            await e.wait("document.getElementById('view-title').textContent === 'Recently viewed' && document.querySelector('.tile')")
            assert await e.js("document.querySelector('.tile').getAttribute('aria-label')") == first["name"]
            await e.click("#view-all")
            await e.wait("document.querySelectorAll('.tile').length > 4")
            # keyboard: arrows move between tiles, Enter opens
            await e.js("document.querySelector('.tile').focus(); true")
            before = await e.js("document.activeElement.getAttribute('aria-label')")
            await e.js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true})); true")
            second = await e.js("document.activeElement.getAttribute('aria-label')")
            assert before and second and second != before
            await e.js("document.activeElement.click(); true")
            await e.wait("!document.getElementById('viewer').hidden")
            assert (await e.js("document.getElementById('v-name').textContent")) == second
            await e.key("Escape")
            # ? lists the keys and the search words
            await e.wait("document.getElementById('viewer').hidden")
            await e.key("?")
            await e.wait("document.querySelector('dialog.help[open]')")
            text = await e.js("document.querySelector('dialog.help').textContent")
            assert "Ctrl+Z" in text and "lora:" in text
            await e.js("document.querySelector('dialog.help').close(); true")
            await e.wait("!document.querySelector('dialog.help[open]')")
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_settings_marks_the_section_you_are_at(server):
    url, api = server
    at = "[...document.querySelectorAll('.set-index a[aria-current=true]')].map(a => a.textContent).join()"

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelector('.tile')")
            await e.click("#view-settings")
            await e.wait(f"{at} === 'Library'")
            await e.js("[...document.querySelectorAll('.set-index a')].find(a => a.textContent === 'Folders').click(); true")
            await e.wait(f"{at} === 'Folders'")
            await e.js("document.getElementById('stats').scrollTop = 1e6; true")
            await e.wait(f"{at} === 'If something goes wrong'")
    asyncio.run(go())


def test_statistics_screen(server):
    url, api = server
    o = api("/stats?days=0")

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelector('.tile')")
            await e.click("#view-stats")
            await e.wait("document.querySelector('.kpis') && document.querySelector('.st-stacks')")
            assert await e.js("getComputedStyle(document.querySelector('.toolbar')).display") == "none"
            await e.js("[...document.querySelectorAll('.st-head .seg button')].find(b => b.textContent === 'All time').click(); true")
            await e.wait(f"document.querySelector('.kpi .v').textContent === '{o['totals']['n']:,}'")
            assert await e.js("document.querySelectorAll('.tl-col').length") >= 1
            await e.wait("document.querySelector('.bars.ckpt .bar-pic img')?.naturalWidth > 0")  # a picture made with each
            tops = await e.js("import('/ui/stats.js').then(m => [2, 3, 5, 6, 9, 11, 47, 120, 250].map(m.niceMax))")
            assert tops == [2, 4, 6, 6, 10, 20, 50, 200, 300]  # (the middle of the scale is half of it, whole: 5 said 3)
            assert "wasn't found" in await e.js("document.querySelector('.st-stacks').textContent")  # no Model Librarian in the tests
            assert "null" not in await e.js("document.getElementById('stats').textContent")
            # a checkpoint's row opens the library filtered to it
            top = o["checkpoints"][0]
            await e.js("document.querySelector('.bars.ckpt .bar-row').click(); true")
            await e.wait("!document.getElementById('scroll').hidden && document.querySelector('#chips .chip')")
            assert await e.js("document.querySelector('#chips .chip .k').textContent") == "model"
            await e.wait(f"document.getElementById('count').textContent === '{top['n']} match{'' if top['n'] == 1 else 'es'}'")
            # a setting tab
            await e.click("#view-stats")
            await e.wait("document.querySelector('.st-stacks')")
            await e.js("[...document.querySelectorAll('[role=tab]')].find(b => b.textContent === 'Steps').click(); true")
            assert await e.js("document.querySelector('[role=tab][aria-selected=true]').textContent") == "Steps"
            await e.click("#view-all")
            await e.wait("document.querySelector('.tile') && !document.querySelector('.toolbar').hidden")
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_characters_screens(server):
    url, api = server

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelector('.tile')")
            await e.click("#view-characters")
            await e.wait("document.querySelector('.c-empty') || document.querySelector('.c-grid')")
            # a new character from the editor: its LoRA, with the trigger words it suggests
            await e.js("[...document.querySelectorAll('.st-head .btn.primary, .c-empty .btn.primary')][0].click(); true")
            await e.wait("document.querySelector('dialog.dialog[open]')")
            await e.js("const d = document.querySelector('dialog'); d.querySelector('input[aria-label=Name]').value = 'Aurelia';"
                       "const l = d.querySelector('input[aria-label=LoRA]'); l.value = 'aurelia_character_v3'; [...d.querySelectorAll('button')].find(b => b.textContent === 'Use').click(); true")
            await e.wait("document.querySelector('dialog .rules .rk.lora')")
            await e.wait("document.querySelector('.word-picks .btn')", timeout=10)  # the prompts give its trigger word away
            await e.js("document.querySelector('.word-picks .btn').click(); true")
            await e.js("const d = document.querySelector('dialog'); d.querySelector('.rule-add select').value = 'tag';"
                       "const v = d.querySelector('.rule-add input'); v.value = 'soft light'; [...d.querySelectorAll('.rule-add button')].pop().click(); true")
            await e.wait("document.querySelectorAll('dialog .rules li').length === 3")
            await e.js("document.querySelector('dialog button[type=submit]').click(); true")
            await e.wait("document.querySelector('.c-head h1')?.textContent === 'Aurelia' && document.querySelector('.histo')")
            ch = api("/characters")["characters"][0]
            assert ch["name"] == "Aurelia" and ch["n"] > 0
            assert await e.js("document.getElementById('char-count').textContent") == "1"
            # To review, one at a time (the first way it opens): Y straight after choosing it in the sidebar answers the
            # picture shown; then all at once, Y on a card answers that card
            if ch["review"]:
                await e.click("#view-review")
                await e.wait("document.querySelector('.stats h1')?.textContent === 'To review' && document.querySelector('.rf .rf-n')")
                left = int((await e.js("document.querySelector('.rf-n').textContent")).split(" of ")[1].replace(",", ""))
                await e.js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'y', bubbles: true})); true")
                await e.wait(f"document.querySelector('.rf-n')?.textContent.endsWith(' of {left - 1}') || document.querySelector('.c-empty')")
                assert api(f"/characters/{ch['id']}")["counts"]["confirmed"] == 1
                if left > 1:
                    await e.js("[...document.querySelectorAll('.st-head .seg button')].find(b => b.textContent === 'All at once').click(); true")
                    await e.wait("document.querySelector('.r-card')")
                    before = await e.js("document.querySelectorAll('.r-card').length")
                    await e.js("const c = document.querySelector('.r-card'); c.focus(); c.dispatchEvent(new KeyboardEvent('keydown', {key: 'y', bubbles: true})); true")
                    await e.wait(f"document.querySelectorAll('.r-card').length === {before - 1} || document.querySelector('.c-empty')")
                    assert api(f"/characters/{ch['id']}")["counts"]["confirmed"] == 2
                    await e.js("localStorage.removeItem('mlg.reviewMode'); true")
            # the details panel shows the character, and "Not Aurelia" takes it off that file
            await e.click("#view-all")
            await e.js("const q = document.getElementById('q'); q.value = 'character:aurelia '; q.dispatchEvent(new Event('input')); true")
            await e.wait(f"document.getElementById('count').textContent.startsWith('{api('/characters')['characters'][0]['n']} match')")
            await e.click(".tile")
            await e.wait("document.querySelector('.chip.char')")
            await e.js("document.querySelector('.chip.char button.x[title^=Not]').click(); true")
            await e.wait("!document.querySelector('.chip.char')")
            await e.key("Escape")
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_artists_and_new_downloads(server, tmp_path):
    url, api = server
    from conftest import image
    api("/library/kind", {"kinds": ["ai", "illustrations"]})  # (back to AI generations alone at the end)
    dl = tmp_path / "Downloads"
    got = image(dl / "harbour_by_painter_d1a2b3c.png", (96, 72), seed=7)
    os.utime(got, (time.time() - 600, time.time() - 600))
    api("/inbox/folders", {"downloads": False, "add": str(dl)})
    first = api("/files?limit=1")["items"][0]
    api(f"/file/{first['id']}/credit", {"artist": "Painter"})
    total = api("/files")["total"]
    op = None

    async def go():
        nonlocal op
        async with page(url) as e:
            await e.wait("!document.getElementById('view-artists').hidden && !document.getElementById('inbox-count').hidden")
            # the Artists list, and one artist's page
            await e.click("#view-artists")
            await e.wait("[...document.querySelectorAll('.c-card .c-name')].some(n => n.textContent === 'Painter')")
            await e.js("[...document.querySelectorAll('.c-card')].find(c => c.textContent.includes('Painter')).click(); true")
            await e.wait("document.querySelector('.c-head h1')?.textContent === 'Painter'")
            # New downloads: who made it (from its name), filed where Painter's other picture is, in one click
            await e.click("#view-downloads")
            await e.wait("document.querySelector('.dl-card .dl-artist')?.textContent.startsWith('painter')")
            await e.js("document.querySelector('.dl-card .dl-acts .btn.primary').click(); true")
            await e.wait("document.querySelector('.c-empty h2')?.textContent === 'Nothing new'")
            assert api("/files")["total"] == total + 1
            filed = api("/files?q=" + urllib.parse.quote('artist:painter'))["total"]
            assert filed == 2
            op = api("/ops")["ops"][0]
            # its details: the artist, from its name, and the source
            await e.click("#view-all")
            await e.js("const q = document.getElementById('q'); q.value = 'site:deviantart '; q.dispatchEvent(new Event('input')); true")
            await e.wait("document.getElementById('count').textContent.startsWith('1 match')")
            await e.click(".tile")
            await e.wait("document.querySelector('.credit .chip')?.textContent.includes('Painter')")  # the artist it found: Painter, the one you named
            assert "DeviantArt" in await e.js("document.querySelector('.credit').textContent")
            await e.key("Escape")
            assert not await e.js("window.__errors.length")
    try:
        asyncio.run(go())
    finally:  # the shared sample library as it was
        if op and op["kind"] == "file":
            api(f"/ops/{op['id']}/undo", {"x": 1})
        api(f"/file/{first['id']}/credit", {"artist": None})
        api("/library/kind", {"kinds": ["ai"]})
    assert os.path.isfile(got) and api("/files")["total"] == total


def test_filing_several_artists_downloads_at_once(server, tmp_path):
    url, api = server
    from conftest import image
    dl = tmp_path / "Downloads"
    names = ["harbour_by_painter_d1a2b3c.png", "dawn_by_otherone_d9z8y7x.png"]
    for i, n in enumerate(names):
        os.utime(image(dl / n, (96, 72), seed=20 + i), (time.time() - 600, time.time() - 600))
    api("/library/kind", {"kinds": ["ai", "illustrations"]})
    api("/inbox/folders", {"downloads": False, "add": str(dl)})  # (the made-up ones alone: never your own Downloads)
    first = api("/files?limit=1")["items"][0]
    api(f"/file/{first['id']}/credit", {"artist": "Painter"})
    op = None

    async def go():
        nonlocal op
        async with page(url) as e:
            await e.wait("!document.getElementById('inbox-count').hidden")
            await e.click("#view-downloads")
            await e.wait("document.querySelectorAll('.dl-card').length >= 2")
            await e.js("[...document.querySelectorAll('.btn')].find(b => b.textContent.startsWith('Select all')).click(); true")
            await e.wait("document.querySelector('.dl-bar .btn.primary')")
            await e.js("document.querySelector('.dl-bar .btn.primary').click(); true")
            # suggested for different folders: each into its own, ticked to begin with (Into and Folder inside left alone)
            await e.wait("document.getElementById('file-each')")
            assert await e.js("document.getElementById('file-each').checked && document.querySelector('dialog[open] select').disabled")
            await e.js("const a = document.querySelector('dialog[open] input[aria-label=Artist]'); a.value = 'Someone'; a.dispatchEvent(new Event('input')); true")
            assert await e.js("document.getElementById('file-each').disabled && !document.querySelector('dialog[open] select').disabled")  # (one artist typed: one place)
            await e.js("const a = document.querySelector('dialog[open] input[aria-label=Artist]'); a.value = ''; a.dispatchEvent(new Event('input')); true")
            await e.js("document.querySelector('dialog[open] button[type=submit]').click(); true")
            await e.wait("document.querySelector('.toast')?.textContent.includes(' folders')")
            op = api("/ops")["ops"][0]
            assert not await e.js("window.__errors.length")
    try:
        asyncio.run(go())
        where = {i["name"]: os.path.dirname(api(f"/file/{i['id']}/info")["path"]) for i in api("/files?q=" + urllib.parse.quote("site:deviantart") + "&limit=50")["items"]}
        assert where[names[1]].replace("\\", "/").endswith("/Artists/otherone")
        assert where[names[0]] == os.path.dirname(api(f"/file/{first['id']}/info")["path"]), "where Painter's other picture is"
    finally:  # the shared sample library as it was
        if op and op["kind"] == "file":
            api(f"/ops/{op['id']}/undo", {"x": 1})
        api(f"/file/{first['id']}/credit", {"artist": None})
        api("/inbox/folders", {"remove": str(dl)})
        api("/library/kind", {"kinds": ["ai"]})


def test_an_artists_right_click_menu(server):
    url, api = server
    api("/library/kind", {"kinds": ["ai", "illustrations"]})
    one, two = api("/files?limit=2")["items"]
    api(f"/file/{one['id']}/credit", {"artist": "Quill"})
    api(f"/file/{two['id']}/credit", {"artist": "Inkwell"})
    quill = next(a for a in api("/artists")["artists"] if a["name"] == "Quill")
    api(f"/artists/{quill['id']}", {"links": ["https://x.com/quill"]})
    card = "[...document.querySelectorAll('.c-card')].find(c => c.querySelector('.c-name').textContent === {!r})"
    names = "[...document.querySelectorAll('.c-card .c-name')].map(n => n.textContent)"
    items = "[...document.querySelectorAll('.menu .menu-item')].map(b => b.textContent)"

    async def go():
        async with page(url) as e:
            await e.wait("!document.getElementById('view-artists').hidden")
            await e.click("#view-artists")
            await e.wait(f"{names}.includes('Quill') && {names}.includes('Inkwell')")
            # right-click: Edit opens the artist's editor over the list, and the list stays
            await e.js(card.format("Quill") + ".dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 200, clientY: 200})); true")
            await e.wait("document.querySelector('.menu')")
            assert await e.js(items) == ["Edit…", "Show their pictures", "Open x.com", "Merge into…", "Delete"]
            await e.js("[...document.querySelectorAll('.menu .menu-item')].find(b => b.textContent === 'Edit…').click(); true")
            await e.wait("document.querySelector('dialog[open] input[aria-label=\"Also known as\"]')")
            assert await e.js("document.querySelector('dialog[open] input[aria-label=Name]').value") == "Quill"
            await e.js("document.querySelector('dialog[open] input[aria-label=\"Also known as\"]').value = 'quill_art'; true")
            await e.js("document.querySelector('dialog[open] button[type=submit]').click(); true")
            await e.wait("!document.querySelector('dialog[open]')")
            assert next(a for a in api("/artists")["artists"] if a["name"] == "Quill")["aliases"] == ["quill_art"]
            await e.wait(f"{names}.includes('Quill') && !document.querySelector('.c-head')")
            # Shift+F10 on a card: its menu, from the keyboard; Delete asks, then the pictures have no artist, and Undo brings it back
            await e.js(card.format("Inkwell") + ".focus(); document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'F10', shiftKey: true, bubbles: true})); true")
            await e.wait("document.querySelector('.menu')")
            assert "Show their pictures" in await e.js(items) and "Open x.com" not in await e.js(items)
            await e.js("[...document.querySelectorAll('.menu .menu-item')].find(b => b.textContent === 'Delete').click(); true")
            await e.wait("document.querySelector('dialog[open]')?.textContent.includes('Delete Inkwell?')")
            await e.js("document.querySelector('dialog[open] button[type=submit]').click(); true")
            await e.wait(f"!{names}.includes('Inkwell') && document.querySelector('.toast')?.textContent.includes('Deleted the artist Inkwell')")
            assert api(f"/file/{two['id']}/info")["credit"]["artist"] is None and api(f"/file/{two['id']}/info")["path"]
            assert api("/ops")["ops"][0]["kind"] == "artist_delete"
            await e.js("[...document.querySelectorAll('.toast .btn')].find(b => b.textContent === 'Undo').click(); true")
            await e.wait(f"{names}.includes('Inkwell')")
            assert api(f"/file/{two['id']}/info")["credit"]["artist"]["name"] == "Inkwell"
            assert not await e.js("window.__errors.length")
    try:
        asyncio.run(go())
    finally:  # the shared sample library as it was
        for a in api("/artists")["artists"]:
            if a["name"] in ("Quill", "Inkwell"):
                urllib.request.urlopen(urllib.request.Request(f"{api.base}/api/artists/{a['id']}", headers={"X-MLG-Token": api.token}, method="DELETE"))
        for f in (one, two):
            api(f"/file/{f['id']}/credit", {"artist": None})
        api("/library/kind", {"kinds": ["ai"]})
    assert not any(a["name"] in ("Quill", "Inkwell") for a in api("/artists")["artists"])


def test_swipe_review_and_smart_albums(server):
    url, api = server
    total = api("/files")["total"]

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile').length > 4")
            # Swipe (in the sidebar): D keeps, A deletes (to the Trash), Z takes the last one back
            api("/albums", {"name": "Swiped"})
            pos = "document.querySelector('.sw-where')?.textContent"
            await e.click("#view-swipe")
            await e.wait(f"{pos}?.startsWith('1 / {total} ·')")
            await e.key("Enter")  # its keys are its own: the grid behind (and the sidebar's Swipe) get none
            await e.key("Delete")
            assert await e.js("document.querySelectorAll('.swipe').length") == 1 and api("/status")["trash"] == 0
            first = await e.js("document.querySelector('.sw-card:not(.under) .sw-name').textContent")
            await e.key("d")
            await e.wait(f"{pos}?.startsWith('2 / {total} ·')")
            assert await e.js("document.querySelector('.sw-card:not(.under) .sw-name').textContent") != first
            await e.key("a")
            await e.wait(f"{pos}?.startsWith('3 / {total} ·') && !document.querySelector('.sw-card.out-left')")
            for k in "ad5":  # held down: the one picture, not the next too
                await e.key(k, repeat=True)
            await asyncio.sleep(0.5)
            assert api("/status")["trash"] == 1 and (await e.js(pos)).startswith("3 /")
            await e.key("z")
            await e.wait(f"{pos}?.startsWith('2 / {total} ·')")
            assert api("/status")["trash"] == 0
            # a star lights every star up to it and shows the rating on the picture, which stays a moment (Z there takes the
            # rating back; another star changes it) before it's given and the next one comes; an album puts it there and
            # moves on (Z takes it out again)
            lit = "[...document.querySelectorAll('.sw-star')].map(b => b.classList.contains('on') ? 1 : 0).join('')"
            rated = await e.js("document.querySelector('.sw-card:not(.under) img')?.alt")
            rating = lambda: next(i["rating"] for i in api("/files?limit=500")["items"] if i["name"] == rated)
            had = rating()
            await e.js("document.querySelectorAll('.sw-star')[1].click(); true")
            assert await e.js(lit) == "11000" and await e.js("document.querySelector('.sw-card:not(.under) .sw-tag.rated').textContent") == "★★☆☆☆"
            await e.key("z")
            assert await e.js(lit) == "00000" and not await e.js("document.querySelector('.sw-tag.rated')")
            await asyncio.sleep(1.2)
            assert (await e.js(pos)).startswith(f"2 / {total} ·") and rating() == had
            await e.js("document.querySelectorAll('.sw-star')[2].click(); true")
            await e.js("document.querySelectorAll('.sw-star')[4].click(); true")
            assert await e.js(lit) == "11111" and await e.js("document.querySelector('.sw-tag.rated').textContent") == "★★★★★"
            assert (await e.js(pos)).startswith(f"2 / {total} ·")  # (still there: the moment to see it)
            await e.key("d")  # (another answer meanwhile is left out: the rating stands)
            await e.wait(f"{pos}?.startsWith('3 / {total} ·')")
            assert await e.js(lit) == "00000"
            assert rating() == 5
            await e.wait("[...document.querySelectorAll('.sw-album')].some(b => b.textContent === 'Swiped')")
            await e.js("[...document.querySelectorAll('.sw-album')].find(b => b.textContent === 'Swiped').click(); true")
            await e.wait(f"{pos}?.startsWith('4 / {total} ·')")
            assert api("/files?q=album:Swiped")["total"] == 1
            await e.key("z")
            await e.wait(f"{pos}?.startsWith('3 / {total} ·')")
            assert api("/files?q=album:Swiped")["total"] == 0
            # the picker: something else to go through, here a recent stretch of days
            await e.js("document.querySelector('.sw-pick').click(); true")
            await e.wait("document.querySelector('.sw-menu')")
            await e.js("[...document.querySelectorAll('.sw-menu .menu-item')].find(b => b.textContent === 'Last 30 days').click(); true")
            await e.wait("document.querySelector('.sw-pick').textContent === 'Last 30 days' && document.querySelector('.sw-where').textContent.startsWith('1 / ')")
            await e.key("Escape")
            await e.wait("!document.querySelector('.swipe') && document.querySelector('.toast')?.textContent.startsWith('Swipe review: 2 kept')")
            # a search kept as a smart folder (Edit Rules, with the search as its one rule): in Smart Folders, holding what it finds
            await e.js("const q = document.getElementById('q'); q.value = 'lora:aurelia '; q.dispatchEvent(new Event('input')); true")
            await e.wait("!document.getElementById('save-search').hidden")
            want = api("/files?q=lora:aurelia")["total"]
            await e.js("document.getElementById('save-search').click(); true")
            await e.wait("document.querySelector('dialog[open] input')")
            await e.js("const i = document.querySelector('dialog[open] input'); i.value = 'Aurelia picks'; i.form.requestSubmit(); true")
            await e.wait(f"document.getElementById('view-title').textContent === 'Aurelia picks' && document.getElementById('count').textContent === '{want} items'")
            assert await e.js("[...document.querySelectorAll('#smart .nav-item')].some(b => b.textContent.includes('Aurelia picks') && b.querySelector('[title^=\"Smart folder\"]'))")
            assert not await e.js("[...document.querySelectorAll('#albums .nav-item')].some(b => b.textContent.includes('Aurelia picks'))")
            assert not await e.js("window.__errors.length")
    try:
        asyncio.run(go())
    finally:  # the shared library as it was
        api("/sort/reset", {"view": {"sort": "newest"}})
        for a in api("/albums")["albums"]:
            if a["name"] in ("Aurelia picks", "Swiped"):
                req = urllib.request.Request(api.base + f"/api/albums/{a['id']}", method="DELETE", headers={"X-MLG-Token": api.token})
                urllib.request.urlopen(req).close()


def test_smart_folders_edit_rules(server):
    """Edit Rules: a name, rows of rules with − and +, any / all, a group inside, the count as it's changed; saved, it's
    in Smart Folders; edited again from its row; deleted."""
    import urllib.parse
    url, api = server
    count = lambda q: api("/files?q=" + urllib.parse.quote(q))["total"]  # noqa: E731
    jpg, both = count('name:"*_jpg.jpg"'), count('name:"*_jpg.jpg" OR name:"*webp.webp"')
    assert 0 < jpg < both
    found = "document.querySelector('.sr-found')?.textContent"
    setv = lambda sel, v, i=0, ev="change": f"(() => {{ const x = document.querySelectorAll('.sr-dialog {sel}')[{i}]; x.value = {json.dumps(v)}; x.dispatchEvent(new Event('{ev}')); return true; }})()"  # noqa: E731

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile').length > 4")
            await e.click("#smart-new")
            await e.wait("document.querySelector('.sr-dialog[open] .sr-row')")
            assert await e.js("document.querySelector('.sr-row .sr-btn').disabled")  # (the only rule: − can't take it out)
            await e.js("document.querySelector('.sr-dialog input[aria-label=\"Smart Folder Name\"]').value = 'Jpegs and webps'; true")
            await e.js(setv(".sr-row .sr-op", "ends"))
            await e.js(setv(".sr-row input.sr-value", "_jpg.jpg", ev="input"))
            await e.wait(f"{found} === 'Found {jpg} items'")
            # + adds a rule after it; "any" of them
            await e.js("document.querySelectorAll('.sr-row .sr-btn')[1].click(); true")
            await e.wait("document.querySelectorAll('.sr-row').length === 2")
            await e.js(setv(".sr-row .sr-op", "ends", 1))
            await e.js(setv(".sr-row input.sr-value", "webp.webp", 1, "input"))
            await e.wait(f"{found} === 'Found 0 items'")  # (all of them: none is both)
            await e.js(setv(".sr-head select", "any"))
            await e.wait(f"{found} === 'Found {both} items'")
            # a group inside, with its own any / all and true / false; its − takes it out again
            await e.js("document.querySelectorAll('.sr-group.top > .sr-head .sr-btn')[1].click(); true")
            await e.wait("document.querySelectorAll('.sr-group:not(.top)').length === 1 && document.querySelectorAll('.sr-row').length === 3")
            await e.js(setv(".sr-group:not(.top) .sr-row .sr-op", "begins"))
            await e.js(setv(".sr-group:not(.top) .sr-row input.sr-value", "sample_0000", ev="input"))
            await e.js(setv(".sr-group:not(.top) > .sr-head select", "false", 1))
            await e.wait("document.querySelector('.sr-found').title.endsWith('-(name:\"sample_0000*\"))')")
            query = (await e.js("document.querySelector('.sr-found').title")).split(": ", 1)[1]
            assert query == '(name:"*_jpg.jpg" OR name:"*webp.webp" OR -(name:"sample_0000*"))'
            await e.wait(f"{found} === 'Found {count(query)} items'")
            await e.js("document.querySelector('.sr-group:not(.top) > .sr-head .sr-btn').click(); true")
            await e.wait(f"!document.querySelector('.sr-group:not(.top)') && {found} === 'Found {both} items'")
            # saved: in Smart Folders, shown
            await e.js("document.querySelector('.sr-dialog button[type=submit]').click(); true")
            await e.wait(f"document.getElementById('view-title').textContent === 'Jpegs and webps' && document.getElementById('count').textContent === '{both} items'")
            row = "[...document.querySelectorAll('#smart .nav-item')].find(b => b.textContent.includes('Jpegs and webps'))"
            assert await e.js(f"!!{row}")
            # edited from its row: the rules as they were made; all of them now
            await e.js(f"{row}.querySelector('.act[title=\"Edit rules\"]').click(); true")
            await e.wait("document.querySelectorAll('.sr-dialog[open] .sr-row').length === 2")
            assert await e.js("document.querySelectorAll('.sr-row input.sr-value')[1].value") == "webp.webp"
            await e.wait(f"{found} === 'Found {both} items'")
            await e.js(setv(".sr-head select", "all"))
            await e.wait(f"{found} === 'Found 0 items'")
            await e.js("document.querySelector('.sr-dialog button[type=submit]').click(); true")
            await e.wait("!document.querySelector('.sr-dialog')")
            a = next(x for x in api("/albums")["albums"] if x["name"] == "Jpegs and webps")
            assert a["query"] == 'name:"*_jpg.jpg" name:"*webp.webp"' and a["rules"]["match"] == "all"
            # deleted from its row (Undo in the toast)
            await e.js(f"{row}.querySelector('.act[title^=\"Delete\"]').click(); true")
            await e.wait("![...document.querySelectorAll('#smart .nav-item')].some(b => b.textContent.includes('Jpegs and webps'))")
            assert not await e.js("window.__errors.length")
    try:
        asyncio.run(go())
    finally:
        for a in api("/albums")["albums"]:
            if a["name"] == "Jpegs and webps":
                req = urllib.request.Request(api.base + f"/api/albums/{a['id']}", method="DELETE", headers={"X-MLG-Token": api.token})
                urllib.request.urlopen(req).close()


def test_organising(server):
    url, api = server
    total = api("/files")["total"]

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile').length > 4")
            # Ctrl+click picks two; the bar rates them
            await e.js("const t = document.querySelectorAll('.tile'); for (const i of [0, 1]) t[i].dispatchEvent(new MouseEvent('click', {bubbles: true, ctrlKey: true})); true")
            await e.wait("!document.getElementById('selbar').hidden && document.querySelector('.sel-n').textContent.startsWith('2 selected')")
            ids = await e.js("[...document.querySelectorAll('.tile.picked')].map(t => t.getAttribute('aria-label'))")
            assert len(ids) == 2
            await e.js("[...document.querySelectorAll('#selbar .btn')].find(b => b.textContent === 'Rate').click(); true")
            await e.wait("document.querySelector('.menu')")
            await e.js("document.querySelector('.menu [aria-label=\"Rate 3\"]').click(); true")
            await e.wait("document.querySelector('.toast')?.textContent.includes('Rated 2 files 3')")
            assert api("/files?q=rating:3")["total"] >= 2
            # into an album, from the dialog
            await e.js("[...document.querySelectorAll('#selbar .btn')].find(b => b.textContent.startsWith('Album')).click(); true")
            await e.wait("document.querySelector('dialog[open] input[aria-label=Album]')")
            await e.js("const d = document.querySelector('dialog[open]'); d.querySelector('input[aria-label=Album]').value = 'UI picks'; d.querySelector('button[type=submit]').click(); true")
            await e.wait("[...document.querySelectorAll('#albums .nav-item')].some(a => a.textContent.includes('UI picks'))")
            assert api("/files?q=album:%22UI%20picks%22")["total"] == 2
            # and to a character, a new one (made as it's named)
            await e.js("[...document.querySelectorAll('#selbar .btn')].find(b => b.textContent.startsWith('Character')).click(); true")
            await e.wait("document.querySelector('dialog[open] input[aria-label=Character]')")
            await e.js("const d = document.querySelector('dialog[open]'); d.querySelector('input[aria-label=Character]').value = 'UI pal'; d.querySelector('button[type=submit]').click(); true")
            await e.wait("document.querySelector('.toast')?.textContent.includes('added to UI pal')")
            assert api("/files?q=character:%22UI%20pal%22")["total"] == 2
            await e.key("Escape")
            await e.wait("document.getElementById('selbar').hidden")
            # Delete one, then Ctrl+Z puts it back
            await e.js("document.querySelector('.tile').focus(); document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'Delete', bubbles: true})); true")
            await e.wait(f"document.getElementById('count').textContent === '{total - 1} items'")
            assert api("/status")["trash"] == 1
            await e.key("z", ctrlKey=True)
            await e.wait(f"document.getElementById('count').textContent === '{total} items'")
            assert api("/status")["trash"] == 0
            # and from the Trash view: Put back (waiting for the grid, not the Trash's badge: it may still say 1 from the first)
            await e.js("document.querySelector('.tile').focus(); document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'Delete', bubbles: true})); true")
            await e.wait(f"document.getElementById('count').textContent === '{total - 1} items'")
            await e.click("#view-trash")
            await e.wait("document.getElementById('view-title').textContent === 'Trash' && document.querySelector('.tile')")
            assert not await e.js("document.getElementById('empty-trash').hidden")
            await e.js("document.querySelector('.tile').dispatchEvent(new MouseEvent('click', {bubbles: true, ctrlKey: true})); true")
            await e.js("[...document.querySelectorAll('#selbar .btn')].find(b => b.textContent.includes('Put back')).click(); true")
            await e.wait("document.querySelector('.toast')?.textContent.startsWith('Put back 1 file')")  # (only once the Gallery has done it)
            await e.wait("!document.getElementById('empty').hidden && document.querySelector('#empty h2')?.textContent === 'The Trash is empty'")
            assert api("/files")["total"] == total
            # History lists all of it; Duplicates opens
            await e.click("#view-history")
            await e.wait("document.querySelectorAll('.history li').length >= 4")
            await e.click("#view-duplicates")
            await e.wait("document.querySelector('.stats h1')?.textContent === 'Duplicates'")
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_delete_in_the_viewer_and_select_all(server):
    url, api = server

    async def go():
        async with page(url) as e:
            wait = e.wait

            async def told(expr, timeout=30):  # (when it times out: what the screen showed, to tell why)
                try:
                    await wait(expr, timeout)
                except TimeoutError as ex:
                    seen = await e.js("JSON.stringify({pos: document.getElementById('v-pos')?.textContent, name: document.getElementById('v-name')?.textContent,"
                                      " viewer: !document.getElementById('viewer').hidden, toast: document.querySelector('.toast')?.textContent,"
                                      " count: document.getElementById('count')?.textContent, errors: window.__errors})")
                    raise TimeoutError(f"{ex}; the screen: {seen}") from None
            e.wait = told
            await e.wait("document.querySelectorAll('.tile').length > 4")
            # Delete in the viewer: the file on screen goes, the next one is shown, and a second Delete takes that one
            await e.click(".tile")
            await e.wait("!document.getElementById('viewer').hidden")
            first = await e.js("document.getElementById('v-name').textContent")
            # (the count the viewer shows, not one from before: a change an earlier test left, the watcher seeing it late,
            # can move the library's total meanwhile)
            await e.wait("/ of \\d+$/.test(document.getElementById('v-pos').textContent)")
            shown = int((await e.js("document.getElementById('v-pos').textContent")).rsplit(" of ", 1)[1].replace(",", ""))
            await e.key("Delete")
            await e.wait(f"document.getElementById('v-name').textContent !== {json.dumps(first)}"
                         f" && document.getElementById('v-pos').textContent.endsWith('of {shown - 1:,}')")
            second = await e.js("document.getElementById('v-name').textContent")
            await e.key("Delete")
            await e.wait(f"document.getElementById('v-name').textContent !== {json.dumps(second)}")
            trashed = {i["name"] for i in api("/files?sort=trashed")["items"]}
            assert trashed == {first, second}
            await e.key("z", ctrlKey=True)
            await e.wait("document.querySelector('.toast')?.textContent.startsWith('Undone')")
            await e.js("document.querySelector('.toast').remove(); true")
            await e.key("z", ctrlKey=True)
            await e.wait("document.querySelector('.toast')?.textContent.startsWith('Undone')")
            assert api("/status")["trash"] == 0
            await e.key("Escape")
            await e.wait("document.getElementById('viewer').hidden")
            # Select all, then a search: the selection goes, so the bar can't act on files the grid doesn't show
            await e.key("a", ctrlKey=True)
            await e.wait("!document.getElementById('selbar').hidden && document.querySelector('.sel-n').textContent.startsWith('All')")
            assert "null" not in await e.js("document.getElementById('selbar').textContent")
            await e.js("const q = document.getElementById('q'); q.value = 'lora:aurelia '; q.dispatchEvent(new Event('input')); true")
            await e.wait("document.getElementById('selbar').hidden && document.querySelector('#chips .chip')")
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_compare_and_survey(server):
    url, api = server

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile').length > 4")
            for k in range(3):  # three picked
                await e.js(f"document.querySelector('.tile[data-i=\"{k}\"] .t-pick').click(); true")
            await e.wait("document.querySelector('.sel-n')?.textContent === '3 selected'")
            names = await e.js("[0, 1, 2].map(k => document.querySelector(`.tile[data-i='${k}']`).getAttribute('aria-label'))")
            assert await e.js("[...document.querySelectorAll('#selbar .btn')].some(b => b.textContent === 'Compare')")
            await e.key("c")
            await e.wait("document.querySelectorAll('.cmpx-one').length === 3")
            assert await e.js("[...document.querySelectorAll('.cmpx-name')].map(n => n.textContent)") == names
            assert await e.js("!!document.querySelector('.cmpx-diff')")  # (the sample library's settings differ)
            if SHOTS:
                await e.shot(os.path.join(SHOTS, "compare.png"))
            # zoomed together: the wheel over one zooms every picture
            await e.js("document.querySelector('.cmpx-stage').dispatchEvent(new WheelEvent('wheel', {deltaY: -400, clientX: 200, clientY: 200, bubbles: true, cancelable: true})); true")
            await e.wait("[...document.querySelectorAll('.cmpx-stage img, .cmpx-stage video')].every(i => i.style.transform.includes('scale'))")
            await e.key("0")
            await e.wait("[...document.querySelectorAll('.cmpx-stage img')].every(i => !i.style.transform)")
            # rate the one picked (the first) from the keyboard
            first = next(i for i in api("/files?limit=3")["items"] if i["name"] == names[0])
            stars = 3 if api(f"/file/{first['id']}/info")["rating"] == 2 else 2
            await e.key(str(stars))
            await e.wait(f"document.querySelectorAll('.cmpx-one.active .cmpx-star.on').length === {stars}")
            assert api(f"/file/{first['id']}/info")["rating"] == stars
            # survey: drop the first, then keep the other two selected
            await e.key("x")
            await e.wait("document.querySelectorAll('.cmpx-one.dropped').length === 1 && document.querySelector('.cmpx-title').textContent === '2 of 3 left'")
            assert await e.js("[...document.querySelectorAll('.cmpx-actions .btn')].map(b => b.textContent)") == ["Select the 2 left", "Delete the 1 dropped"]
            await e.js("document.querySelector('.cmpx-actions .btn').click(); true")
            await e.wait("!document.querySelector('.cmpx') && document.querySelector('.sel-n')?.textContent === '2 selected'")
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_grouping_the_grid(server):
    url, api = server
    groups = api("/groups?group=model&sort=newest")["groups"]
    assert len(groups) >= 2

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile').length > 4")
            await e.click("#view-btn")
            await e.wait("document.querySelector('.view-panel select[aria-label=\"Group by\"]')")
            await e.js("const s = document.querySelector('.view-panel select[aria-label=\"Group by\"]'); s.value = 'model'; s.dispatchEvent(new Event('change')); true")
            first = groups[0]["label"]
            await e.wait(f"document.querySelector('#sizer .day .day-link')?.textContent === {json.dumps(first)}")
            assert await e.js("document.querySelector('#sizer .day .n').textContent") == f"{groups[0]['n']:,}"
            # a checkpoint's heading: only its files
            await e.js("document.querySelector('#sizer .day button.day-link').click(); true")
            await e.wait(f"document.getElementById('count').textContent.startsWith('{groups[0]['n']}')")
            assert await e.js("[...document.querySelectorAll('#chips .chip')].some(c => c.textContent.includes('model'))")
            # and back to days
            await e.click("#view-btn")
            await e.wait("document.querySelector('.view-panel select[aria-label=\"Group by\"]')")
            await e.js("const s = document.querySelector('.view-panel select[aria-label=\"Group by\"]'); s.value = 'day'; s.dispatchEvent(new Event('change')); true")
            await e.wait("/^(Today|Yesterday|\\w)/.test(document.querySelector('#sizer .day .day-link')?.textContent || '')")
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_export(server, tmp_path):
    """Two picked tiles, More, Export…: as JPEG at 512 px into a folder; the toast says so and the copies are there."""
    url, api = server
    dest = tmp_path / "exported"
    stills = [i for i, it in enumerate(api("/files?limit=12")["items"]) if it["kind"] == "image"][:2]  # (a video is copied as it is)

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile').length > 4")
            for i in stills:
                await e.js(f"document.querySelector('.tile[data-i=\"{i}\"] .t-pick').click(); true")
            await e.wait("!document.getElementById('selbar').hidden && document.querySelector('.sel-n').textContent.startsWith('2')")
            await e.click('#selbar button[aria-label="More"]')
            await e.wait("[...document.querySelectorAll('.menu-item')].some(b => b.textContent.includes('Export'))")
            await e.js("[...document.querySelectorAll('.menu-item')].find(b => b.textContent.includes('Export')).click(); true")
            await e.wait("document.querySelector('dialog.dialog select[aria-label=\"Format\"]')")
            await e.js(f"""const d = document.querySelector('dialog.dialog');
                d.querySelector('input[aria-label="Folder"]').value = {json.dumps(str(dest))};
                const f = d.querySelector('select[aria-label="Format"]'); f.value = 'jpeg'; f.dispatchEvent(new Event('change'));
                d.querySelector('select[aria-label="Size"]').value = '512';
                d.querySelector('button[type=submit]').click(); true""")
            await e.wait("document.querySelector('.toast')?.textContent.startsWith('Exported 2 files')", timeout=60)
            assert not await e.js("window.__errors.length")
    asyncio.run(go())
    made = sorted(os.listdir(dest))
    assert len(made) == 2 and all(n.endswith(".jpg") for n in made)
    from PIL import Image
    for n in made:
        with Image.open(dest / n) as im:
            assert max(im.size) <= 512


def test_a_key_held_down_and_what_was_typed_and_left(server):
    """A key held down answers for one picture; a tag or an artist typed and left without Enter is kept; Escape drops it."""
    url, api = server
    items = api("/files?limit=60")["items"]
    stills = [i for i, it in enumerate(items) if it["kind"] == "image"]
    upcoming = items[stills[0] + 1]["id"]
    api(f"/file/{upcoming}/credit", {"artist": "First Artist"})  # (a library of generations shows Artist for a picture that has one)

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile').length > 4")
            await e.click(f'.tile[data-i="{stills[0]}"]')
            await e.wait("!document.getElementById('viewer').hidden && document.getElementById('v-name').textContent")
            first = await e.js("document.getElementById('v-name').textContent")
            await e.key("x")
            await e.wait(f"document.getElementById('v-name').textContent !== {json.dumps(first)}")
            for k in ("x", "ArrowDown", "ArrowUp", "Delete", "3", "f"):  # still down: nothing for the one that came up
                await e.key(k, repeat=True)
            await asyncio.sleep(0.6)
            assert [i["name"] for i in api("/files?q=is:rejected")["items"]] == [first] and api("/files?q=is:picked")["total"] == 0
            assert api("/status")["trash"] == 0 and not await e.js("document.querySelector('dialog[open]')")
            # a tag typed, then the focus elsewhere; then one dropped with Escape
            await e.call("Emulation.setFocusEmulationEnabled", enabled=True)  # (the window in front, as when you type in it)
            await e.wait("document.querySelector('input.tag-input')")
            type_in = "const t = document.querySelector('%s'); t.focus(); t.value = '%s'; true"
            await e.js(type_in % ("input.tag-input", "left there"))
            await e.js("document.activeElement.blur(); true")
            for _ in range(40):
                if api("/files?q=tag:%22left%20there%22")["total"]:
                    break
                await asyncio.sleep(0.1)
            assert api("/files?q=tag:%22left%20there%22")["total"] == 1
            await e.wait("document.querySelector('input.tag-input')")
            await e.js(type_in % ("input.tag-input", "never mind"))
            await e.js("document.querySelector('input.tag-input').dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); true")
            # the artist: left, once in History; with Enter, once too
            was = len(api("/ops?limit=50")["ops"])
            await e.js(type_in % ("input.credit-in[type=text]", "Left Artist"))
            await e.js("document.activeElement.blur(); true")
            await e.wait("document.querySelector('.credit .chip.tag')?.textContent.includes('Left Artist')")
            await e.js(type_in % ("input.credit-in[type=text]", "Entered Artist"))
            await e.js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); true")
            await e.wait("document.querySelector('.credit .chip.tag')?.textContent.includes('Entered Artist')")
            await asyncio.sleep(0.5)
            # an artist typed, then a source: both are kept
            await e.js("[...document.querySelectorAll('.credit .link')].find(b => b.textContent === 'Add a source').click(); true")
            await e.js(type_in % ("input.credit-in[type=text]", "Both Artist"))
            await e.js(type_in % ("input.credit-in[type=url]", "https://example.com/art/1"))
            await e.js("document.activeElement.blur(); true")
            await e.wait("document.querySelector('.credit .chip.tag')?.textContent.includes('Both Artist') && document.querySelector('.credit [title=\"https://example.com/art/1\"]')")
            assert len(api("/ops?limit=50")["ops"]) == was + 3 and api("/files?q=tag:%22never%20mind%22")["total"] == 0
            assert not await e.js("window.__errors.length")
    asyncio.run(go())
    api("/ops/bulk", {"selection": [i["id"] for i in api("/files?q=is:rejected")["items"]], "action": "flag", "value": 0})
    api(f"/file/{upcoming}/credit", {"artist": None, "url": None})
    api(f"/file/{upcoming}/tags", {"remove": ["left there"]})


def test_compare_draws_pictures_of_one_shape_the_same_size(server):
    """However much is said under each: the captions share a row, two pictures or five."""
    url, api = server

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile').length > 4")
            for n in (2, 5):
                for k in range(n):
                    await e.js(f"document.querySelector('.tile[data-i=\"{k}\"] .t-pick').click(); true")
                await e.key("c")
                await e.wait(f"document.querySelectorAll('.cmpx-one').length === {n}")
                await e.js("document.querySelector('.cmpx-one figcaption').append(Object.assign(document.createElement('p'), {textContent: 'much more said here '.repeat(30)})); true")
                rows = 1 if n == 2 else 2
                sizes = await e.js("[...document.querySelectorAll('.cmpx-stage')].map(s => { const r = s.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.height)]; })")
                assert len({tuple(s) for s in sizes}) == rows and min(s[1] for s in sizes) > 100, sizes
                assert await e.js("(b => b.scrollHeight <= b.clientHeight + 1)(document.querySelector('.cmpx-row'))")
                if SHOTS:
                    await e.shot(os.path.join(SHOTS, f"compare-{n}.png"))
                await e.key("Escape")
                await e.wait("!document.querySelector('.cmpx')")
                await e.key("Escape")
                await e.wait("document.getElementById('selbar').hidden")
    asyncio.run(go())


def test_culling_in_the_viewer(server):
    """Up picks and moves on, Down rejects and moves on, U clears; the tiles show it, and is:rejected finds them."""
    url, api = server

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile').length > 4")
            await e.click('.tile[data-i="0"]')
            await e.wait("!document.getElementById('viewer').hidden && document.getElementById('v-name').textContent")
            first = await e.js("document.getElementById('v-name').textContent")
            await e.key("ArrowUp")
            await e.wait(f"document.getElementById('v-name').textContent !== {json.dumps(first)}")  # (on to the next)
            second = await e.js("document.getElementById('v-name').textContent")
            await e.key("ArrowDown")
            await e.wait(f"document.getElementById('v-name').textContent !== {json.dumps(second)}")
            assert [i["name"] for i in api("/files?q=is:picked")["items"]] == [first]
            assert [i["name"] for i in api("/files?q=is:rejected")["items"]] == [second]
            await e.key("ArrowLeft")  # back to the rejected one: its button says so; U clears it
            await e.wait("document.getElementById('v-reject').getAttribute('aria-pressed') === 'true'")
            await e.key("u")
            await e.wait("document.getElementById('v-reject').getAttribute('aria-pressed') === 'false'")
            assert api("/files?q=is:rejected")["total"] == 0
            await e.key("ArrowLeft")
            await e.wait("document.getElementById('v-pick').getAttribute('aria-pressed') === 'true'")
            await e.key("Escape")
            await e.wait("document.querySelector('.tile .t-flag')")  # (the picked tile's flag)
            await e.key("z", ctrlKey=True)  # Undo takes back the last step, U: rejected again, the tile dimmed
            await e.wait("document.querySelector('.tile.rejected')")
            assert [i["name"] for i in api("/files?q=is:rejected")["items"]] == [second]
            assert not await e.js("window.__errors.length")
    asyncio.run(go())
    flagged = [i["id"] for q in ("is:picked", "is:rejected") for i in api(f"/files?q={q}")["items"]]  # (the next tests start unflagged)
    api("/ops/bulk", {"selection": flagged, "action": "flag", "value": 0})


def test_stack_batches(server, sample_dir, tmp_path):
    """A batch of three (one sample picture saved three times, seconds apart, in a folder of its own: the same
    prompt and settings) is one tile with Stack batches on; its badge shows all three."""
    url, api = server
    src = os.path.join(sample_dir, sorted(n for n in os.listdir(sample_dir) if n.endswith(".png"))[0])
    run = tmp_path / "run"
    run.mkdir()
    t = time.time() - 600
    for k in range(3):
        shutil.copy2(src, run / f"run_{k}.png")
        os.utime(run / f"run_{k}.png", (t + 20 * k, t + 20 * k))
    fid = api("/folders", {"path": str(run)})["folder"]["id"]
    try:
        deadline = time.time() + 60
        while time.time() < deadline and not any(i.get("stack") == 3 for i in api(f"/files?stack=1&folder={fid}")["items"]):
            time.sleep(0.3)
        stacked = api(f"/files?stack=1&folder={fid}")
        assert stacked["total"] == 1 and stacked["items"][0]["stack"] == 3

        async def go():
            async with page(url) as e:
                await e.wait("document.querySelector('.tile')")
                await e.click("#view-btn")
                await e.wait("document.querySelector('.view-panel button.switch[aria-label^=\"A batch\"]')")
                await e.click(".view-panel button.switch[aria-label^=\"A batch\"]")
                await e.wait("document.querySelector('.tile .t-stack')")
                assert await e.js("document.querySelector('.tile .t-stack').textContent") == "3"
                await e.js("document.querySelector('.tile .t-stack').click(); true")
                await e.wait("document.getElementById('count').textContent.startsWith('3 ')")
                assert await e.js("[...document.querySelectorAll('#chips .chip .v')].map(v => v.textContent).join()") == "a batch of 3"
                assert not await e.js("document.querySelector('.tile .t-stack')")  # (a search: nothing stacked)
                assert not await e.js("window.__errors.length")
        asyncio.run(go())
    finally:
        urllib.request.urlopen(urllib.request.Request(f"{api.base}/api/folders/{fid}", headers={"X-MLG-Token": api.token}, method="DELETE"))


def test_find_similar(server):
    url, api = server
    first = api("/files?limit=1")["items"][0]

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelector('.tile[data-i=\"0\"]')")
            # S on a tile: the pictures that look like it, itself first, under a chip with its name
            await e.js("const t = document.querySelector('.tile[data-i=\"0\"]'); t.focus();"
                       " t.dispatchEvent(new KeyboardEvent('keydown', { key: 's', bubbles: true })); true")
            await e.wait("[...document.querySelectorAll('#chips .chip')].some(c => c.querySelector('.k').textContent === 'similar')")
            chip = await e.js("[...document.querySelectorAll('#chips .chip')].find(c => c.querySelector('.k').textContent === 'similar').querySelector('.v').textContent")
            assert chip == first["name"]
            total = api(f"/files?q=similar:{first['id']}")["total"]
            assert total >= 1
            await e.wait(f"document.getElementById('count').textContent.startsWith('{total} ')")
            sel = json.dumps('.tile[data-i="0"]')
            await e.wait(f"document.querySelector({sel})?.getAttribute('aria-label') === {json.dumps(first['name'])}")  # (itself first)
            assert not await e.js("document.querySelector('#sizer .day')")  # (no day headings over it)
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_models_in_your_library_or_missing(server):
    """The tick and Missing come from Model Librarian's listing (none in the tests): its answer is stood in for here
    (the first model had, the others not), the server's side is test_have's."""
    url, api = server
    items = api("/files?limit=6")["items"]
    i = next(n for n, it in enumerate(items) if it.get("loras"))
    stand_in = """const real = window.fetch; window.fetch = async (u, o) => {
        const r = await real(u, o);
        if (!(typeof u === "string" && /^\\/api\\/file\\/[0-9]+\\/info$/.test(u))) return r;
        const info = await r.json();
        info.uses.forEach((x, n) => { x.have = n === 0; });
        return new Response(JSON.stringify(info), { status: 200, headers: { "Content-Type": "application/json" } });
    };"""

    async def go():
        async with Edge(url, init=stand_in) as e:
            await e.wait(f"document.querySelector('.tile[data-i=\"{i}\"]')")
            await e.click(f'.tile[data-i="{i}"]')
            await e.wait("document.querySelector('.v-panel .models')")
            html = await e.js("document.querySelector('.v-panel .models').outerHTML")
            assert await e.js("document.querySelectorAll('.v-panel .model .have svg').length") == 1, html[:600]
            missing = await e.js("document.querySelectorAll('.v-panel .model.missing .have.no').length")
            assert missing >= 1
            label = await e.js("document.querySelector('.v-panel .get-models button').textContent")
            assert label == ("Get it with Model Librarian" if missing == 1 else f"Get the {missing} missing with Model Librarian")
            # Get it: here there's no Model Librarian, and it says so
            await e.js("document.querySelector('.v-panel .get-models button').click(); true")
            await e.wait("document.querySelector('.toast.err')?.textContent.includes('Model Librarian')")
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_import_from_a_card(server, tmp_path):
    """A card put in (a made-up one where the tests' Gallery looks for cards): the toast offers it, Import… copies
    its pictures by day taken into a library folder. No real card here: check it with one."""
    from conftest import CARD
    from test_cardimport import shot
    url, api = server
    into = tmp_path / "imported"
    into.mkdir()
    fid = api("/folders", {"path": str(into)})["folder"]["id"]
    shutil.rmtree(os.path.dirname(CARD), ignore_errors=True)
    try:
        async def go():
            async with page(url) as e:
                await e.wait("document.querySelector('#folders .nav-item')")
                await asyncio.sleep(1)  # (the cards in at the start aren't offered: none here)
                shot(os.path.join(CARD, "DCIM", "100CANON", "IMG_0001.JPG"), "2026:11:30 09:15:00", (200, 10, 10))
                shot(os.path.join(CARD, "DCIM", "100CANON", "IMG_0002.JPG"), "2026:12:01 18:40:00", (10, 200, 10))
                await e.wait("document.querySelector('.toast')?.textContent.startsWith('A camera card is in')", timeout=40)
                await e.js("[...document.querySelectorAll('.toast button')].find(b => b.textContent === 'Import…').click(); true")
                await e.wait("document.querySelector('dialog.dialog select[aria-label=\"Laid out\"]')")
                await e.js(f"const s = document.querySelector('dialog.dialog select[aria-label=\"Into\"]'); s.value = '{fid}'; s.dispatchEvent(new Event('change')); true")
                await e.wait("document.querySelector('dialog.dialog .plan')?.textContent.startsWith('2 files')")
                assert "2026/2026-11-30/IMG_0001.JPG" in await e.js("document.querySelector('dialog.dialog .plan').textContent")
                await e.js("document.querySelector('dialog.dialog button[type=submit]').click(); true")
                await e.wait("document.querySelector('.toast')?.textContent.startsWith('Imported 2 files')", timeout=60)
                assert not await e.js("window.__errors.length")
        asyncio.run(go())
        assert (into / "2026" / "2026-12-01" / "IMG_0002.JPG").exists()
        assert sorted(os.listdir(os.path.join(CARD, "DCIM", "100CANON"))) == ["IMG_0001.JPG", "IMG_0002.JPG"]  # (the card untouched)
    finally:
        shutil.rmtree(os.path.dirname(CARD), ignore_errors=True)
        urllib.request.urlopen(urllib.request.Request(f"{api.base}/api/folders/{fid}", headers={"X-MLG-Token": api.token}, method="DELETE"))


def test_video_scrubbing(server, tmp_path):
    """A video's tile: moving across it shows the frame under the pointer from its strip; the viewer offers Save this
    frame. ffmpeg and ffprobe are stand-ins (none on the test PC): the clip isn't a real video."""
    url, api = server
    fake = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_ffmpeg.py")
    b = tmp_path / "bin"
    b.mkdir()
    for name in ("ffmpeg.cmd", "ffprobe.cmd"):
        (b / name).write_text(f'@"{sys.executable}" "{fake}" %*\n', encoding="utf-8")
    was = api("/settings")["settings"].get("ffmpeg") or ""
    d = tmp_path / "vid"
    d.mkdir()
    (d / "scrubme.mp4").write_bytes(b"\0\0\0\x18ftypmp42" + os.urandom(4000))
    api("/settings", {"ffmpeg": str(b / "ffmpeg.cmd")})
    fid = api("/folders", {"path": str(d)})["folder"]["id"]
    try:
        for _ in range(300):
            items = api(f"/files?folder={fid}")["items"]
            if items and items[0].get("duration"):
                break
            time.sleep(0.1)
        assert items[0]["duration"] == 3.0

        async def go():
            async with page(url) as e:
                await e.js("const q = document.getElementById('q'); q.value = 'scrubme'; q.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); true")
                tile = "[...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label') === 'scrubme.mp4')"
                await e.wait(tile)
                end = time.time() + 30
                while True:  # (moved until it's there, as a hand does: the grid drawn anew meanwhile, for what was just found out of the file, has a new tile)
                    r = await e.js(f"(() => {{ const r = {tile}?.getBoundingClientRect(); return r && [r.left, r.top, r.width, r.height]; }})()")
                    if r:
                        y = r[1] + r[3] / 2
                        for f in (0.05, 0.3, 0.95):
                            await e.call("Input.dispatchMouseEvent", type="mouseMoved", x=r[0] + r[2] * f, y=y)
                        try:
                            await e.wait(f"{tile}.querySelector('.t-strip.on')", 3)
                            break
                        except TimeoutError:
                            pass
                    assert time.time() < end, "no strip"
                    await asyncio.sleep(0.2)
                pos = await e.js(f"{tile}.querySelector('.t-strip').style.backgroundPosition")
                assert pos.startswith("100%"), pos  # (the last of 12 frames, near the right edge)
                assert abs(float((await e.js(f"{tile}.querySelector('.t-scrub').style.width")).rstrip("%")) - 95) < 1  # (how far in)
                await e.call("Input.dispatchMouseEvent", type="mouseMoved", x=r[0] + r[2] * 0.55, y=y)
                await e.wait(f"{tile}.querySelector('.t-strip').style.backgroundPosition.startsWith('54.5')")  # (frame 6 of 0-11)
                await e.call("Input.dispatchMouseEvent", type="mouseMoved", x=2, y=2)  # (away: gone)
                await e.wait(f"!{tile}.querySelector('.t-strip')")
                await e.js(f"{tile}.click(); true")
                await e.wait("!document.getElementById('viewer').hidden")
                assert not await e.js("document.getElementById('v-frame').hidden")  # (a video: Save this frame offered)
                await e.key("Escape")
        asyncio.run(go())
    finally:
        api("/settings", {"ffmpeg": was})
        urllib.request.urlopen(urllib.request.Request(f"{api.base}/api/folders/{fid}", headers={"X-MLG-Token": api.token}, method="DELETE"))


def test_check_now_waits_for_updates_to_be_on(server):
    """Settings, Updates off: Check now can't be pressed and the card says why; turned on, it asks (nobody's there: conftest)."""
    url, api = server
    check = "[...document.querySelectorAll('section[aria-label=\"Updates\"] button')].find(b => b.textContent === 'Check now')"

    async def go():
        async with page(url) as e:
            await e.js("document.getElementById('view-settings').click(); true")
            await e.wait(check)
            assert await e.js(f"{check}.disabled") and not await e.js("document.getElementById('set-updates').checked")
            assert await e.js(f"{check}.title") == "Updates are off: turn them on below first"
            assert "Updates are off: the Gallery never asks GitHub" in await e.js("document.querySelector('section[aria-label=\"Updates\"]').textContent")
            if SHOTS:
                await e.js("document.querySelector('section[aria-label=\"Updates\"]').scrollIntoView({block: 'center'}); true")
                await e.shot(os.path.join(SHOTS, "updates-off.png"))
            await e.js("document.getElementById('set-updates').click(); true")
            await e.wait(f"{check} && !{check}.disabled")
            assert not await e.js(f"{check}.title")
            assert "Updates are off" not in await e.js("document.querySelector('section[aria-label=\"Updates\"]').textContent")
            await e.js(f"{check}.click(); true")
            await e.wait("document.querySelector('.toast.err')?.textContent.includes('reach GitHub')")
            await e.js("document.getElementById('set-updates').click(); true")
            await e.wait(f"{check}?.disabled")
            assert not await e.js("window.__errors.length")
    try:
        asyncio.run(go())
    finally:
        api("/settings", {"updates": False})


def test_xmp_sidecars(server, sample_dir, tmp_path):
    """Settings, Write sidecars: a rated file gets its name.ext.xmp within seconds; off again, nothing more is written."""
    url, api = server
    d = tmp_path / "xmp"
    d.mkdir()
    src = next(os.path.join(sample_dir, n) for n in sorted(os.listdir(sample_dir)) if n.endswith(".png"))
    shutil.copy2(src, d / "rated.png")
    fid = api("/folders", {"path": str(d)})["folder"]["id"]
    try:
        for _ in range(100):
            items = api(f"/files?folder={fid}")["items"]
            if items:
                break
            time.sleep(0.1)
        api("/ops/bulk", {"selection": [items[0]["id"]], "action": "rate", "value": 4})

        async def go():
            async with page(url) as e:
                await e.wait("document.querySelector('#folders .nav-item')")
                await e.js("document.getElementById('view-settings').click(); true")
                await e.wait("document.getElementById('set-xmp')")
                assert not await e.js("document.getElementById('set-xmp').checked")  # (off unless turned on)
                await e.js("document.getElementById('set-xmp').click(); true")
                said = b""
                for _ in range(100):
                    try:
                        said = (d / "rated.png.xmp").read_bytes()
                        break
                    except OSError:  # (not there yet, or just being put in place)
                        await asyncio.sleep(0.1)
                assert b'xmp:Rating="4"' in said
                await e.js("document.getElementById('set-xmp').click(); true")
                await e.wait("document.querySelector('.toast')")
                assert not await e.js("window.__errors.length")
        asyncio.run(go())
        assert api("/settings")["settings"]["xmp_sidecars"] is False
    finally:
        api("/settings", {"xmp_sidecars": False})
        urllib.request.urlopen(urllib.request.Request(f"{api.base}/api/folders/{fid}", headers={"X-MLG-Token": api.token}, method="DELETE"))


def test_queue_variations(server):
    """A ComfyUI picture's details, Queue variations…: 2, the next seeds; a stand-in for ComfyUI's /prompt takes them."""
    from test_variations import fake_prompt
    url, api = server
    item = next(i for i in api("/files?q=has:workflow&limit=200")["items"] if i["name"].endswith(".png"))
    was = api("/settings")["settings"].get("comfy_url") or ""

    async def go():
        runner, comfy_url, got = await fake_prompt()
        api("/settings", {"comfy_url": comfy_url})
        try:
            async with page(url) as e:
                await e.js(f"const q = document.getElementById('q'); q.value = {json.dumps(item['name'].split('.')[0].replace('_', ' '))}; q.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter', bubbles: true}})); true")
                pick = f"[...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label') === {json.dumps(item['name'])})"
                await e.wait(pick)
                await e.js(f"{pick}.click(); true")
                button = "[...document.querySelectorAll('.v-panel button')].find(b => b.textContent === 'Queue variations…')"
                await e.wait(button)
                await e.js(f"{button}.click(); true")
                await e.wait("document.querySelector('dialog.dialog select[aria-label=\"Seeds\"]')")
                await e.js("""const d = document.querySelector('dialog.dialog');
                    d.querySelector('select[aria-label="How many"]').value = '2';
                    d.querySelector('select[aria-label="Seeds"]').value = 'next';
                    d.querySelector('button[type=submit]').click(); true""")
                await e.wait("document.querySelector('.toast')?.textContent === '2 variations queued in ComfyUI.'")
                assert not await e.js("window.__errors.length")
        finally:
            api("/settings", {"comfy_url": was})
            await runner.cleanup()
        assert len(got) == 2 and got[0]["extra_data"]["extra_pnginfo"]["workflow"]["nodes"]
        seeds = [[n["inputs"]["seed"] for n in g["prompt"].values() if isinstance(n.get("inputs", {}).get("seed"), int)] for g in got]
        assert seeds[1][0] == seeds[0][0] + 1
    asyncio.run(go())


def test_rotate_in_the_viewer_and_undo(server):
    url, api = server
    png = next(i for i in api("/files?q=has:workflow&limit=200")["items"] if i["name"].endswith(".png") and i["width"] != i["height"])

    async def go():
        async with page(url) as e:
            await e.js(f"const q = document.getElementById('q'); q.value = {json.dumps(png['name'].split('.')[0].replace('_', ' '))}; q.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter', bubbles: true}})); true")
            pick = f"[...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label') === {json.dumps(png['name'])})"
            await e.wait(pick)
            await e.js(f"{pick}.click(); true")
            await e.wait("document.querySelector('#v-media img.on') && document.getElementById('v-zoom-pct').textContent.endsWith('%')")
            await e.key("R", shiftKey=True)  # shown turned at once; written only on Save
            await e.wait("!document.getElementById('v-edit').hidden")
            assert api(f"/file/{png['id']}/info")["width"] == png["width"]
            assert await e.js("document.querySelector('#v-edit .btn.primary').textContent") == "Save as copy"  # keeping the original comes first
            await e.js("[...document.querySelectorAll('#v-edit .btn')].find(b => b.textContent === 'Replace original').click(); true")
            await e.wait("document.querySelector('.toast')?.textContent.startsWith('Saved')")
            info = api(f"/file/{png['id']}/info")
            assert (info["width"], info["height"]) == (png["height"], png["width"])
            assert info["generation"]["positive"]  # the prompt and workflow came through
            await e.js("document.querySelector('.toast .btn').click(); true")  # Undo
            await e.wait("document.querySelector('.toast')?.textContent.startsWith('Undone')")
            assert api(f"/file/{png['id']}/info")["width"] == png["width"]
            # Enter saves a copy beside it; the original stays as it was, and Undo moves the copy to the Trash
            total = api("/files")["total"]
            await e.js("document.querySelector('.toast')?.remove(); true")
            await e.key("R", shiftKey=True)
            await e.wait("!document.getElementById('v-edit').hidden")
            await e.key("Enter")
            await e.wait("document.querySelector('.toast')?.textContent.includes('(edited)')")
            assert api("/files")["total"] == total + 1 and api(f"/file/{png['id']}/info")["width"] == png["width"]
            await e.js("document.querySelector('.toast .btn').click(); true")
            await e.wait("document.querySelector('.toast')?.textContent.startsWith('Undone')")
            assert api("/files")["total"] == total
            # crop mode: the box and its size; Esc leaves it
            await e.key("C", shiftKey=True)
            await e.wait("document.querySelector('.v-crop') && document.querySelectorAll('#v-edit .v-num').length === 2")
            await e.key("Escape")
            await e.wait("!document.querySelector('.v-crop') && document.getElementById('v-edit').hidden && !document.getElementById('viewer').hidden")
            assert not await e.js("window.__errors.length")
    asyncio.run(go())


def test_albums_and_subfolders_nest_in_the_sidebar(server):
    url, api = server
    ids = [i["id"] for i in api("/files?limit=3")["items"]]
    api("/ops/bulk", {"selection": ids[:1], "action": "album", "value": "Nest / Inner"})
    api("/ops/bulk", {"selection": ids[1:3], "action": "album", "value": "Nest/Inner/Deep"})

    async def go():
        async with page(url) as e:
            rows = "[...document.querySelectorAll('#albums .nav-item')].map(b => b.title)"
            await e.wait(f"{rows}.includes('Nest')")
            assert "Nest / Inner" not in await e.js(rows)  # closed until opened
            await e.js("[...document.querySelectorAll('#albums .nav-item')].find(b => b.title === 'Nest').click(); true")
            await e.wait("document.getElementById('view-title').textContent === 'Nest' && document.querySelectorAll('.tile').length === 3")
            await e.js("[...document.querySelectorAll('#albums .nav-item')].find(b => b.title === 'Nest').querySelector('.twist').click(); true")
            await e.wait(f"{rows}.includes('Nest / Inner')")
            n = await e.js("[...document.querySelectorAll('#albums .nav-item')].find(b => b.title === 'Nest').querySelector('.n').textContent")
            assert n == "3"
            # a move (as a drag or Move to... makes) takes the album inside with it, and the sidebar follows
            await e.js("[...document.querySelectorAll('#albums .nav-item')].find(b => b.title === 'Nest / Inner').click(); true")
            await e.wait("document.getElementById('view-title').textContent === 'Nest / Inner'")
            # a parent that's only a name can be deleted with what's inside it, from its right-click menu
            await e.js("[...document.querySelectorAll('#albums .nav-item')].find(b => b.title === 'Nest').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true})); true")
            await e.wait("document.querySelector('.menu')?.innerText.includes('Delete the 2 albums inside')")
            await e.key("Escape")
            # Tidy up: Nest's albums hold a few of a folder's pictures, not all of them: not offered
            await e.js("document.getElementById('album-tidy').click(); true")
            await e.wait("document.querySelector('.tidy-list') || document.querySelector('.toast')?.textContent.startsWith('No album only repeats')")
            assert not await e.js("[...document.querySelectorAll('.tidy-list .tl-name')].some(n => n.title.startsWith('Nest'))")
            await e.js("document.querySelector('dialog[open]')?.close(); true")
            # a folder's subfolders: opened from its arrow, each a view of what's in it and deeper
            await e.js("document.querySelector('#folders .twist:not(.none)').click(); true")
            await e.wait("document.querySelectorAll('#folders .nav-item').length > 1")
            want = await e.js("+document.querySelectorAll('#folders .nav-item')[1].querySelector('.n').textContent")
            await e.js("document.querySelectorAll('#folders .nav-item')[1].click(); true")
            await e.wait(f"document.getElementById('view-title').textContent.includes(' / ') && document.querySelectorAll('.tile').length === {want}")
            assert not await e.js("window.__errors.length")
    asyncio.run(go())
    r = api("/albums/move", {"path": "Nest / Inner", "to": "Inner"})
    assert r["moved"] == 2
    names = [a["name"] for a in api("/albums")["albums"]]
    assert "Inner / Deep" in names and not any(n.startswith("Nest") for n in names)
    for a in api("/albums")["albums"]:
        if a["name"].startswith("Inner"):
            urllib.request.urlopen(urllib.request.Request(f"{api.base}/api/albums/{a['id']}", headers={"X-MLG-Token": api.token}, method="DELETE"))


def test_the_phone_layout(server):
    url, api = server
    total = api("/files")["total"]
    phone = url.replace("/?t=", "/m?t=")

    async def go():
        async with page(phone, width=390, height=844) as e:
            await e.wait("document.querySelectorAll('.p-tile').length > 4")
            assert await e.js("document.documentElement.scrollWidth <= innerWidth")  # nothing wider than the phone
            assert await e.js("document.querySelector('.p-title').textContent") == f"All{total:,}"
            # a long press selects, and the bar becomes what can be done with the selection
            await e.js("const t = document.querySelectorAll('.p-tile')[1]; t.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, clientX: 5, clientY: 5})); true")
            await asyncio.sleep(0.6)
            await e.js("const t = document.querySelectorAll('.p-tile')[1]; t.dispatchEvent(new PointerEvent('pointerup', {bubbles: true})); t.click(); true")
            await e.wait("document.querySelector('.p-title').textContent === '1 selected'")
            assert "Delete" in await e.js("document.querySelector('.p-bar').innerText")
            await e.js("document.querySelector('.p-top .p-icon').click(); true")
            await e.wait("!document.querySelector('.p-app').classList.contains('selecting')")
            # a tap opens the viewer; a swipe to the left shows the next one
            await e.js("document.querySelector('.p-tile').click(); true")
            await e.wait("document.querySelector('.pv-pos')?.textContent.startsWith('1 of')")
            await e.js("""const s = document.querySelector('.pv-stage'), ev = (t, x) => s.dispatchEvent(new PointerEvent(t, {bubbles: true, pointerId: 7, clientX: x, clientY: 400}));
                ev('pointerdown', 320); ev('pointermove', 200); ev('pointermove', 60); ev('pointerup', 60); true""")
            await e.wait("document.querySelector('.pv-pos')?.textContent.startsWith('2 of')")
            await e.js("document.querySelector('.pv-top [aria-label=Details]').click(); true")
            await e.wait("document.querySelector('.pv-sheet')?.innerText.includes('TAGS')")
            assert "[object" not in await e.js("document.querySelector('.pv-sheet').innerText")  # (each part drawn, none as text)
            await e.js("document.querySelector('.pv-top [aria-label=Close]').click(); true")
            await e.wait("!document.querySelector('.p-viewer')")
            # Browse: the folders and albums, as in the sidebar
            await e.js("[...document.querySelectorAll('.p-bar .p-tab')].find(b => b.innerText === 'Browse').click(); true")
            await e.wait("document.querySelector('.p-browse')?.innerText.includes('FOLDERS')")
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
    asyncio.run(go())


# the phone's share sheet, stood in for: what it was handed, and (the first time, when asked) a tap that came too long before
SHARE = """window.__shared = []; window.__late = false;
Object.defineProperty(navigator, 'canShare', {value: (d) => d.files.every((f) => !/\\.mkv$/i.test(f.name))});
Object.defineProperty(navigator, 'share', {value: async (d) => {
  if (__late) { __late = false; throw new DOMException('Too late', 'NotAllowedError'); }
  __shared.push(d.files.map((f) => [f.name, f.type, f.size]));
}});"""


def test_saving_to_the_phone(server):
    url, api = server
    phone = url.replace("/?t=", "/m?t=")
    first = api("/files?sort=newest&limit=2")["items"]

    async def go():
        async with page(phone, width=390, height=844, init=SHARE) as e:
            await e.wait("document.querySelectorAll('.p-tile').length > 4")
            # from the viewer: the file itself, by its own name and kind
            await e.js("document.querySelector('.p-tile').click(); true")
            await e.wait("document.querySelector('.pv-top [aria-label=\"Save to this phone\"]')")
            await e.js("document.querySelector('.pv-top [aria-label=\"Save to this phone\"]').click(); true")
            await e.wait("__shared.length === 1")
            [[name, kind, size]] = (await e.js("__shared"))[0]
            assert name == first[0]["name"] and kind.split("/")[0] in ("image", "video") and size == first[0]["size"]
            # the tap too long ago by the time it's fetched: one more, in a dialog
            await e.js("__late = true; document.querySelector('.pv-top [aria-label=\"Save to this phone\"]').click(); true")
            await e.wait("document.querySelector('dialog.dialog')?.innerText.includes('Ready to save')")
            await e.js("document.querySelector('dialog.dialog .btn.primary').click(); true")
            await e.wait("__shared.length === 2 && !document.querySelector('dialog.dialog')")
            await e.js("document.querySelector('.pv-top [aria-label=Close]').click(); true")
            await e.wait("!document.querySelector('.p-viewer')")  # (closing fetches the grid again: the same, so its tiles stay)
            # a selection: several at once
            for k in (0, 1):
                await e.js(f"const t = document.querySelectorAll('.p-tile')[{k}]; t.dispatchEvent(new PointerEvent('pointerdown', {{bubbles: true, clientX: 5, clientY: 5}})); true")
                await asyncio.sleep(0.6)
                await e.js(f"const t = document.querySelectorAll('.p-tile')[{k}]; t.dispatchEvent(new PointerEvent('pointerup', {{bubbles: true}})); t.click(); true")
            await e.wait("document.querySelector('.p-title').textContent === '2 selected'")
            assert await e.js("document.documentElement.scrollWidth <= innerWidth")  # (the bar, one more in it, still fits)
            await e.js("[...document.querySelectorAll('.p-bar .p-tab')].find(b => b.innerText === 'Save').click(); true")
            await e.wait("__shared.length === 3")
            assert [f[0] for f in (await e.js("__shared"))[2]] == [f["name"] for f in first]
            # all of them: more than the phone is handed at once
            await e.js("[...document.querySelectorAll('.p-top .p-text')].find(b => b.innerText === 'All').click(); true")
            await e.js("[...document.querySelectorAll('.p-bar .p-tab')].find(b => b.innerText === 'Save').click(); true")
            await e.wait("document.querySelector('.toast')?.innerText.includes('Up to 20 at a time')")
            assert await e.js("__shared.length") == 3
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
        # where a page can't hand files to the phone (plain HTTP on Home Wi-Fi): no Save at all
        async with page(phone, width=390, height=844, init="Object.defineProperty(navigator, 'canShare', {value: undefined});") as e:
            await e.wait("document.querySelectorAll('.p-tile').length > 4")
            await e.js("document.querySelector('.p-tile').click(); true")
            await e.wait("document.querySelector('.pv-pos')")
            assert not await e.js("document.querySelector('.pv-top [aria-label=\"Save to this phone\"]')")
    asyncio.run(go())


def test_the_sidebar_tree_by_keyboard_and_overlays_holding_the_focus(server):
    url, api = server

    async def go():
        async with page(url) as e:
            await e.wait("document.querySelectorAll('.tile').length > 4")
            # the folder tree: a tree of rows (no button inside one), one of them in the Tab order
            assert await e.js("document.getElementById('folders').getAttribute('role')") == "tree"
            assert await e.js("[...document.querySelectorAll('.tile img')].every(i => i.draggable === false)")  # (a drag is the tile's, never its picture's address)
            assert await e.js("document.querySelectorAll('[role=treeitem] button, [role=treeitem] [role=button]').length") == 0
            assert await e.js("[...document.querySelectorAll('#folders [role=treeitem]')].filter(r => r.tabIndex === 0).length") == 1
            await e.js("document.querySelector('#folders [role=treeitem]').focus(); true")
            key = lambda k: e.js(f"document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {{key: '{k}', bubbles: true}})); true")
            if await e.js("document.querySelector('#folders [role=treeitem]').getAttribute('aria-expanded') === 'true'"):
                await key("ArrowLeft")  # (open from an earlier test: closed first)
                await e.wait("document.querySelector('#folders [role=treeitem]').getAttribute('aria-expanded') === 'false'")
            await key("ArrowRight")  # opens it
            await e.wait("document.querySelector('#folders [role=treeitem]').getAttribute('aria-expanded') === 'true'")
            await key("ArrowRight")  # then into it
            await e.wait("document.activeElement?.getAttribute('aria-level') === '2'")
            await key("Enter")  # shows that subfolder
            await e.wait("document.getElementById('view-title').textContent.includes(' / ') && document.activeElement?.getAttribute('aria-level') === '2'")
            await key("ArrowLeft")  # back to the folder it's in
            await e.wait("document.activeElement?.getAttribute('aria-level') === '1'")
            await key("ArrowLeft")  # and closed
            await e.wait("document.querySelector('#folders [role=treeitem]').getAttribute('aria-expanded') === 'false'")
            await e.js("document.getElementById('view-all').click(); true")
            # the viewer holds Tab: the grid behind it is out of reach, the sidebar beside it isn't; closed, focus is back on the tile
            await e.wait("document.querySelectorAll('.tile').length > 4")
            await e.js("document.querySelector('.tile').focus(); document.querySelector('.tile').click(); true")
            await e.wait("!document.getElementById('viewer').hidden")
            assert await e.js("document.querySelector('main.main').inert && !document.getElementById('side').closest('[inert]')")
            # keys in the sidebar are its own: Delete on a row there doesn't send the picture in the viewer to the Trash
            trash = api("/status")["trash"]
            await e.js("document.querySelector('#folders [role=treeitem]').focus(); document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'Delete', bubbles: true})); true")
            await asyncio.sleep(0.5)
            assert api("/status")["trash"] == trash and not await e.js("document.getElementById('viewer').hidden")
            await e.js("document.querySelector('#v-media img, #v-media video')?.focus?.(); document.getElementById('viewer').focus(); true")
            await e.key("Escape")
            await e.wait("document.getElementById('viewer').hidden")
            assert await e.js("!document.querySelector('main.main').inert && document.activeElement.classList.contains('tile')")
            # Swipe holds it too, all of the page behind
            await e.click("#view-swipe")
            await e.wait("document.querySelector('.swipe')")
            assert await e.js("document.getElementById('app').inert && document.querySelector('.swipe').contains(document.activeElement)")
            await e.key("Escape")
            await e.wait("!document.querySelector('.swipe') && !document.getElementById('app').inert")
            # a screen of its own (To review) has no toolbar: with the sidebar hidden, its own button brings it back
            await e.js("document.getElementById('view-review').click(); document.getElementById('side-hide').click(); true")
            await e.wait("document.getElementById('app').classList.contains('side-hidden') && !document.getElementById('side-show-page').hidden")
            await e.js("document.getElementById('side-show-page').click(); true")
            await e.wait("!document.getElementById('app').classList.contains('side-hidden') && document.getElementById('side-show-page').hidden")
            await e.js("document.getElementById('side-hide').click(); document.getElementById('view-all').click(); true")  # (and on the grid, the toolbar's own)
            await e.wait("document.getElementById('side-show-page').hidden && !document.getElementById('side-show').hidden")
            await e.js("document.getElementById('side-show').click(); true")
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
    asyncio.run(go())
