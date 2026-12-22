"""Screenshots of the Gallery on generated sample media, for the README and for checking the look.

    python tools/shots.py OUT_DIR [--url URL] [--media DIR] [--only swipe,review,phone]

Without --url it starts its own server on a throwaway data folder and a fresh sample library (so nothing of
yours is ever in a screenshot). Needs Microsoft Edge; ffmpeg on PATH for the sample videos. The README's views: hero, viewer,
compare, grouped, stats, similar (and character, selection, which it no longer shows); phone-grid and phone-viewer (--only phone), side by side as phone.png.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from edge import Edge  # noqa: E402
from sample_media import make_batch, make_library  # noqa: E402


def fake_model_library(root: str) -> str:
    """A made-up Model Librarian library (invented names, empty files), so "Never used" has something to show."""
    data = os.path.join(root, ".sm_model_fetcher")
    os.makedirs(data, exist_ok=True)
    with open(os.path.join(data, "registry.json"), "w") as f:
        json.dump({"version": 1, "entries": {}}, f)
    with open(os.path.join(data, "usage.json"), "w") as f:
        json.dump({"last_used": {"loras:old_ink_style_v1": time.time() - 40 * 86400}}, f)
    # in family folders, as Model Librarian's organizer files them (that's how the Gallery knows a model's family)
    files = {"checkpoints": ["SDXL/sample_xl_base", "Illustrious/dreamy_mix_v3", "Qwen/turbo_sample_int4", "Moss/retro_anime_v5", "Flux/photoreal_mix_v2"],
             "diffusion_models": ["video_sample_14b_fp8"],
             "loras": ["paper_cut_style_v2", "aurelia_character_v3", "soft_light_v1", "old_ink_style_v1", "neon_city_v2", "detail_slider"]}
    for folder, names in files.items():
        for i, n in enumerate(names):
            os.makedirs(os.path.dirname(os.path.join(root, folder, n)), exist_ok=True)
            with open(os.path.join(root, folder, n + ".safetensors"), "wb") as f:
                f.write(b"\0" * 1024 * (i + 1))  # tiny placeholders: never real sizes (Windows doesn't make sparse files)
    return data


def api_for(url):
    base, token = url.split("/?t=")

    def api(path, body=None, method=None):
        req = urllib.request.Request(base + "/api" + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-MLG-Token": token, "Content-Type": "application/json"},
                                     method=method or ("POST" if body is not None else "GET"))
        with urllib.request.urlopen(req) as r:
            return json.load(r)
    return api


def wait_idle(api, timeout=180):
    t = time.time()
    while time.time() - t < timeout:
        st = api("/status")
        if st["files"] and not (st["scanning"] or st["queued"] or st["thumbs_pending"] or st.get("meta_pending") or st.get("dates_pending") or st.get("credits_pending")):
            return st
        time.sleep(0.4)
    raise TimeoutError("the library didn't finish indexing")


async def capture(url, out, scenes):
    async with Edge(url, 1440, 900) as e:
        await e.wait("document.querySelectorAll('.tile img.on').length >= Math.min(12, document.querySelectorAll('.tile').length || 12)", 60)  # (a small --media library: all of it)
        await asyncio.sleep(0.6)
        for name, steps in scenes:
            for s in steps:
                await s(e)
            await asyncio.sleep(0.5)
            await e.shot(os.path.join(out, f"{name}.png"))
            print("wrote", name)


# a phone's share sheet, stood in for: its Save shows, as it does over HTTPS
PHONE_SHARE = "Object.defineProperty(navigator, 'canShare', {value: () => true}); Object.defineProperty(navigator, 'share', {value: async () => {}});"


async def capture_phone(url, out):
    """The phone layout (/m on this PC shows it) at an iPhone's size: the grid, and a picture in the viewer."""
    async with Edge(url.replace("/?t=", "/m?t="), 390, 844, init=PHONE_SHARE) as e:
        await e.wait("[...document.querySelectorAll('.p-tile img')].filter(i => i.complete && i.naturalWidth).length >= 9", 60)
        await asyncio.sleep(0.6)
        await e.shot(os.path.join(out, "phone-grid.png"))
        print("wrote phone-grid")
        await e.js("document.querySelectorAll('.p-tile')[2].click(); true")
        await e.wait("document.querySelector('.pv-stage img')?.complete")
        await asyncio.sleep(0.6)
        await e.shot(os.path.join(out, "phone-viewer.png"))
        print("wrote phone-viewer")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--url")
    ap.add_argument("--media")
    ap.add_argument("--only", help="just these scenes, by name (phone: the phone layout's two)")
    a = ap.parse_args()
    proc = None
    tmp = None
    url = a.url
    if not url:
        tmp = tempfile.mkdtemp(prefix="mlg-shots-")
        media = a.media or os.path.join(tmp, "Samples")
        if not a.media:
            made = make_library(media, images=140, videos=3, days=6, stills=True)
            # a few runs of several pictures, for Stack batches; the first tries a LoRA at four strengths, for Compare
            now = time.time()
            for k, (name, i, n, size, strengths) in enumerate([("lake", 1, 4, (832, 1216), (0.4, 0.6, 0.8, 1.0)), ("harbour", 5, 6, (1024, 1024), None), ("lighthouse", 8, 4, (1152, 896), None),
                                                               ("dunes", 10, 8, (896, 1152), None), ("hills", 6, 3, (1216, 832), None)]):
                made += make_batch(media, name, i, n, now - 900 * (k + 1), 40 + k, size, strengths)
            # a copy and a picture saved again, so Duplicates has something to show
            import shutil
            from PIL import Image
            pngs = [m for m in made if m.endswith(".png")]
            shutil.copy2(pngs[3], os.path.join(media, "batch_b", "copy of " + os.path.basename(pngs[3])))
            Image.open(pngs[5]).convert("RGB").save(os.path.join(media, os.path.splitext(os.path.basename(pngs[5]))[0] + "_again.jpg"), quality=90)
        # none of this PC's own: no Downloads, card, Tailscale, settings or recent libraries
        env = dict(os.environ, MLG_ML_DATA=fake_model_library(os.path.join(tmp, "models")), MLG_DOWNLOADS=os.path.join(tmp, "no-downloads"),
                   MLG_HOME=os.path.join(tmp, "home"), MLG_CARD_ROOTS="", MLG_NO_TAILSCALE="1")
        proc = subprocess.Popen([sys.executable, "-m", "mlgallery", "--server", "--data", os.path.join(tmp, "data")], cwd=ROOT,
                                stdout=subprocess.PIPE, text=True, env=env)
        url = proc.stdout.readline().strip()
        api_for(url)("/folders", {"path": media})
        api_for(url)("/library/kind", {"kinds": ["ai"]})  # the sample library is AI generations: answers the first-run question
    api = api_for(url)
    wait_idle(api)
    # a few marks, so the grid shows them
    items = api("/files?limit=40")["items"]
    for it, (r, fav) in zip(items[1:12:2], [(5, True), (4, False), (3, False), (5, False), (4, True), (2, False)]):
        api(f"/file/{it['id']}/mark", {"rating": r, "favorite": fav})

    # two characters: one its LoRA gives away, one only a weak tag suggests (so To review has something)
    have = {c["name"] for c in api("/characters")["characters"]}  # (from a run before, on the same --url)
    if "Aurelia" not in have:
        api("/characters", {"name": "Aurelia", "aliases": ["Aury"], "rules": [{"kind": "lora", "value": "aurelia_character"}, {"kind": "word", "value": "aurelia"}]})
    if "Glow" not in have:
        api("/characters", {"name": "Glow", "rules": [{"kind": "tag", "value": "soft light", "strength": "weak"}]})
    # a folder and an album with an icon and colour of their own, as you'd set from the sidebar
    for f in api("/folders")["folders"][:1]:
        api(f"/folders/{f['id']}/look", {"icon": "svg:sparkle", "color": "#a78bfa"})
    for al in api("/albums")["albums"][:1]:
        api(f"/albums/{al['id']}/look", {"icon": "svg:mountain", "color": "#22d3ee"})

    async def js(e, code):
        await e.js(code)

    first_png = next(i for i in items if i["name"].endswith(".png"))
    scenes = [
        ("library", []),
        ("search", [lambda e: js(e, "document.getElementById('q').focus(); true"),
                    lambda e: js(e, "const q = document.getElementById('q'); q.value = 'lora:aurelia glacier'; q.dispatchEvent(new Event('input')); true"),
                    lambda e: e.wait("document.querySelector('.chip')"),
                    lambda e: js(e, "document.getElementById('q').blur(); true"),
                    lambda e: e.wait("document.querySelector('.tile img.on')")]),
        ("viewer", [lambda e: js(e, "document.getElementById('q-clear').click(); true"),
                    lambda e: e.wait("!document.querySelector('.chip') && document.querySelector('.tile')"),
                    lambda e: js(e, f"([...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label') === {json.dumps(first_png['name'])}) || document.querySelector('.tile')).click(); true"),
                    lambda e: e.wait("document.querySelector('.v-panel .models') && document.querySelector('#v-media img')?.complete")]),
        ("crop", [lambda e: e.key("C", shiftKey=True), lambda e: e.wait("document.querySelector('.v-crop')"), lambda e: asyncio.sleep(0.3)]),
        ("stats", [lambda e: js(e, "document.getElementById('v-close').click(); true"),
                   lambda e: js(e, "document.getElementById('view-stats').click(); true"),
                   lambda e: e.wait("document.querySelector('.kpis') && document.querySelector('.tl-col')")]),
        ("stats-more", [lambda e: js(e, "const s = document.getElementById('stats'); s.scrollTop = s.scrollHeight; true")]),
        ("selection", [lambda e: js(e, "document.getElementById('view-all').click(); true"),
                       lambda e: e.wait("document.querySelectorAll('.tile img.on').length > 8"),
                       lambda e: js(e, "const t = document.querySelectorAll('.tile'); for (const i of [1, 2, 4, 7]) t[i].dispatchEvent(new MouseEvent('click', {bubbles: true, ctrlKey: true})); true"),
                       lambda e: asyncio.sleep(0.4)]),
        ("duplicates", [lambda e: js(e, "document.querySelector('#selbar .icon-btn').click(); document.getElementById('view-duplicates').click(); true"),
                        lambda e: e.wait("document.querySelector('.d-file img')"), lambda e: asyncio.sleep(0.8)]),
        ("settings", [lambda e: js(e, "document.getElementById('view-settings').click(); true"),
                      lambda e: e.wait("document.querySelector('.set-row')"), lambda e: asyncio.sleep(0.4)]),
        ("characters", [lambda e: js(e, "document.getElementById('view-characters').click(); true"),
                        lambda e: e.wait("document.querySelectorAll('.c-card').length >= 2 && [...document.querySelectorAll('.c-card img')].every(i => i.complete)")]),
        ("character", [lambda e: js(e, "document.querySelector('.c-card').click(); true"),
                       lambda e: e.wait("document.querySelector('.rules') && document.querySelector('.histo')"),
                       lambda e: asyncio.sleep(0.8)]),
        ("review", [lambda e: js(e, "document.getElementById('view-review').click(); true"),
                    lambda e: e.wait("document.querySelector('.r-card img, .rf-stage img')?.complete"),  # (one at a time, since 1.12)
                    lambda e: asyncio.sleep(0.8)]),
        ("review-next", [lambda e: e.key("ArrowRight"), lambda e: e.wait("document.querySelector('.rf-n')?.textContent.startsWith('2 of') && document.querySelector('.rf-stage img')?.complete"),
                         lambda e: asyncio.sleep(0.6)]),  # (the next one: the sample library's first is its test-pattern video)
        ("waterfall", [lambda e: js(e, "document.getElementById('view-all').click(); true"),
                       lambda e: e.wait("document.querySelectorAll('.tile img.on').length > 8"),
                       lambda e: js(e, "document.getElementById('view-btn').click(); true"),
                       lambda e: js(e, "document.querySelector('.view-panel .seg button[data-v=waterfall]').click(); true"),
                       lambda e: js(e, "[...document.querySelectorAll('.view-panel .vp-row')].find(r => r.textContent.startsWith('Name')).querySelector('.switch').click(); true"),
                       lambda e: js(e, "[...document.querySelectorAll('.view-panel .vp-row')].find(r => r.textContent.startsWith('Info')).querySelector('.switch').click(); true"),
                       lambda e: js(e, "document.querySelector('.menu')._close(); true"),
                       lambda e: e.wait("document.querySelector('.tile .t-cap') && document.querySelectorAll('.tile img.on').length > 8"),
                       lambda e: asyncio.sleep(0.6)]),
        ("view-panel", [lambda e: js(e, "document.getElementById('view-btn').click(); true"), lambda e: asyncio.sleep(0.2)]),
        ("folder-menu", [lambda e: js(e, "document.querySelector('.menu')?._close(); document.querySelector('#folders .nav-item').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true})); true"),
                         lambda e: e.wait("document.querySelector('.look-colors')")]),
        ("icon-picker", [lambda e: js(e, "document.querySelector('.menu .menu-item').click(); true"), lambda e: e.wait("document.querySelector('.look-grid')")]),
        ("grid-captions", [lambda e: js(e, "document.querySelector('.menu')?._close(); document.getElementById('view-btn').click(); true"),
                           lambda e: js(e, "document.querySelector('.view-panel .seg button[data-v=grid]').click(); document.querySelector('.menu')._close(); true"),
                           lambda e: e.wait("document.querySelectorAll('.tile img.on').length > 8"), lambda e: asyncio.sleep(0.4)]),
        ("swipe", [lambda e: js(e, "document.getElementById('view-swipe').click(); true"),
                   lambda e: e.wait("document.querySelector('.sw-card:not(.under) img')?.complete"), lambda e: asyncio.sleep(0.8)]),
    ]
    # the view as someone would set it (its own window: the scenes above start from the defaults)
    def view(**want):
        """View: layout, group and stack, by the panel's own controls."""
        async def go(e):
            await e.js("document.getElementById('view-btn').click(); true")
            await e.wait("document.querySelector('.view-panel select[aria-label=\"Group by\"]')")
            if "layout" in want:
                await e.js(f"document.querySelector('.view-panel .seg button[data-v={want['layout']}]').click(); true")
            if "group" in want:
                await e.js(f"const s = document.querySelector('.view-panel select[aria-label=\"Group by\"]'); s.value = '{want['group']}'; s.dispatchEvent(new Event('change')); true")
            if "stack" in want:
                await e.js(f"const b = document.querySelector('.view-panel button.switch[aria-label^=\"A batch\"]'); if (b.getAttribute('aria-checked') !== '{str(want['stack']).lower()}') b.click(); true")
            await e.js("document.querySelector('.menu')?._close(); document.activeElement?.blur(); true")
            await shown(e)
        return go

    async def shown(e):
        await e.wait("(() => { const i = [...document.querySelectorAll('.tile img')]; return i.length && i.every(x => x.complete && x.naturalWidth); })()")
        await asyncio.sleep(0.8)

    def tile(name):
        return f"[...document.querySelectorAll('.tile')].find(t => t.getAttribute('aria-label') === {json.dumps(name)})"

    async def second_heading(e):
        """Down to where one checkpoint's pictures end and the next one's begin."""
        first = await e.js("document.querySelector('#sizer .day').textContent")
        for y in range(300, 6000, 300):  # (only the headings near the view are drawn)
            await e.js(f"document.getElementById('scroll').scrollTop = {y}; true")
            await asyncio.sleep(0.1)
            if await e.js(f"(() => {{ const d = [...document.querySelectorAll('#sizer .day')].find(x => x.textContent !== {json.dumps(first)});"
                          " if (d) document.getElementById('scroll').scrollTop = d.offsetTop - 330; return !!d; })()"):
                break
        await shown(e)

    lakes = sorted((i for i in api("/files?limit=1000&q=lake")["items"] if i["name"].startswith("lake_")), key=lambda i: i["name"])
    views = []
    if lakes:  # (the sample library's own: not with --media or --url)
        for it, r in zip(lakes, (2, 3, 5, 3)):
            api(f"/file/{it['id']}/mark", {"rating": r, "favorite": r == 5})
        views = [
            ("hero", [view(layout="waterfall", stack=True)]),
            ("grouped", [view(layout="grid", group="model", stack=True), second_heading]),
            ("compare", [view(layout="grid", group="day", stack=True), lambda e: js(e, "document.getElementById('scroll').scrollTop = 0; true"), shown,
                         lambda e: js(e, f"{tile(lakes[0]['name'])}.querySelector('.t-stack').click(); true"),
                         lambda e: e.wait(f"document.querySelectorAll('.tile').length === {len(lakes)}"), shown,
                         lambda e: js(e, "document.querySelectorAll('.tile .t-pick').forEach(b => b.click()); true"),
                         lambda e: e.wait(f"document.querySelector('.sel-n')?.textContent === '{len(lakes)} selected'"),
                         lambda e: e.key("c"),
                         lambda e: e.wait(f"document.querySelectorAll('.cmpx-one').length === {len(lakes)} && [...document.querySelectorAll('.cmpx-stage img')].every(i => i.complete && i.naturalWidth)")]),
            ("similar", [view(layout="grid", group="day", stack=False), lambda e: js(e, "document.getElementById('scroll').scrollTop = 0; true"), shown,
                         lambda e: js(e, f"const t = {tile(lakes[2]['name'])}; t.focus(); t.dispatchEvent(new KeyboardEvent('keydown', {{key: 's', bubbles: true}})); true"),
                         lambda e: e.wait("document.querySelector('#chips .chip')"), shown, lambda e: js(e, "document.activeElement?.blur(); true")]),
        ]
    only = set(a.only.split(",")) if a.only else None
    if only:  # (each scene starts from its own sidebar button, so most stand alone; review-next follows review)
        scenes = [sc for sc in scenes if sc[0] in only]
        views = [sc for sc in views if sc[0] in only]
    os.makedirs(a.out, exist_ok=True)
    try:
        for some in [[v] for v in views] + [scenes]:  # (a window each for the views: any can be asked for alone)
            if some:
                asyncio.run(capture(url, a.out, some))
        if not only or "phone" in only:
            asyncio.run(capture_phone(url, a.out))
    finally:
        if proc:
            proc.terminate()
            proc.wait(15)
        if tmp:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)  # the sample library, its index and the fake models


if __name__ == "__main__":
    main()
