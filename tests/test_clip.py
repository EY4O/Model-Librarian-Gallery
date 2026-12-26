"""Copy and paste (clip.py): what goes on the clipboard, the real Windows clipboard, and Ctrl+C and Ctrl+V in the page."""
import asyncio
import io
import json
import os
import struct
import subprocess
import sys

import pytest
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image, ImageCms
from PIL.PngImagePlugin import PngInfo

from conftest import image
from edge import Edge, find_edge
from mlgallery import clip
from mlgallery.server import make_app
from test_scan import add, files
from test_server import H, TOKEN
from test_ui_places import ROOT, server, until  # noqa: F401
from test_ui_words import SHOWN, TOAST, fine


def bitmap(formats) -> Image.Image:
    dib = dict(formats)[clip.CF_DIB]
    return Image.open(io.BytesIO(b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, 14 + struct.unpack("<I", dib[:4])[0]) + dib))


def test_as_an_image(tmp_path):
    info = PngInfo()
    info.add_text("prompt", '{"secret": "workflow"}')
    p = tmp_path / "a.png"
    im = Image.new("RGBA", (30, 20), (255, 0, 0, 255))
    im.putpixel((0, 0), (0, 0, 0, 0))
    im.save(p, pnginfo=info)
    got = clip.as_image(str(p))
    png = Image.open(io.BytesIO(dict(got)["PNG"]))
    assert png.size == (30, 20) and png.getpixel((0, 0))[3] == 0 and png.getpixel((5, 5)) == (255, 0, 0, 255)
    assert png.info == {} and b"secret" not in dict(got)["PNG"] + dict(got)[clip.CF_DIB]
    assert bitmap(got).size == (30, 20) and bitmap(got).convert("RGB").getpixel((5, 5)) == (255, 0, 0)
    ex = Image.Exif()
    ex[0x0112] = 6  # (held sideways: shown upright)
    Image.new("RGB", (30, 20)).save(tmp_path / "b.jpg", exif=ex)
    got = clip.as_image(str(tmp_path / "b.jpg"))
    assert bitmap(got).size == (20, 30) and Image.open(io.BytesIO(dict(got)["PNG"])).size == (20, 30)
    Image.new("RGB", (8, 8), (200, 30, 30)).save(tmp_path / "c.png", icc_profile=ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    got = clip.as_image(str(tmp_path / "c.png"))
    png = Image.open(io.BytesIO(dict(got)["PNG"]))
    assert "icc_profile" not in png.info and all(abs(a - b) <= 2 for a, b in zip(png.getpixel((1, 1)), (200, 30, 30)))
    Image.new("RGB", (8, 8)).save(tmp_path / "d.png", icc_profile=b"not one")
    clip.as_image(str(tmp_path / "d.png"))


OWN = r'''
import ctypes, json, sys
from ctypes import wintypes as w
u, s = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("shell32")
u.CreateWindowStationW.restype = u.CreateDesktopW.restype = u.GetClipboardData.restype = ctypes.c_void_p
u.CreateWindowStationW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p]
u.SetProcessWindowStation.argtypes = u.SetThreadDesktop.argtypes = [ctypes.c_void_p]
u.CreateDesktopW.argtypes = [w.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.c_void_p]
# a window station of its own has a clipboard of its own: the one you're using isn't touched
st = u.CreateWindowStationW(None, 0, 0x37F, None)
assert st and u.SetProcessWindowStation(st), "no station"
d = u.CreateDesktopW("clip", None, None, 0, 0x1FF, None)
assert d and u.SetThreadDesktop(d), "no desktop"
from mlgallery import clip
paths = json.loads(sys.argv[1])
clip.put(clip.as_image(paths[0]))
u.IsClipboardFormatAvailable.argtypes = [w.UINT]
png = u.RegisterClipboardFormatW("PNG")
image = [bool(u.IsClipboardFormatAvailable(f)) for f in (png, 8, 2, 15)]  # (a DIB is there as a bitmap too)
clip.put(clip.as_files(paths))
files = [bool(u.IsClipboardFormatAvailable(f)) for f in (png, 8, 2, 15)]
assert u.OpenClipboard(None)
h = u.GetClipboardData(15)
s.DragQueryFileW.argtypes = [ctypes.c_void_p, w.UINT, w.LPWSTR, w.UINT]
n = s.DragQueryFileW(h, 0xFFFFFFFF, None, 0)
got = []
for i in range(n):
    b = ctypes.create_unicode_buffer(1000)
    s.DragQueryFileW(h, i, b, 1000)
    got.append(b.value)
u.CloseClipboard()
print(json.dumps([image, files, got]))
'''


@pytest.mark.skipif(os.name != "nt", reason="the Windows clipboard")
def test_the_real_clipboard(tmp_path):
    paths = [str(image(tmp_path / n)) for n in ("one.png", "two é 猫.png")]
    r = subprocess.run([sys.executable, "-c", OWN, json.dumps(paths)], cwd=ROOT, capture_output=True, text=True, timeout=60)
    if "no station" in r.stderr or "no desktop" in r.stderr:
        pytest.skip("Windows gives no window station here")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [[True, True, True, False], [False, False, False, True], paths]


def test_the_route(lib, media):
    image(media / "a.png")
    image(media / "b.png", seed=1)
    (media / "v.mp4").write_bytes(b"\0" * 64)
    add(lib, media)
    ids = {n: f["id"] for n, f in files(lib).items()}
    put = []

    async def go():
        async def ask(hook, **b):
            c = TestClient(TestServer(make_app(lib, TOKEN, clipboard=hook), host="127.0.0.1"))
            await c.start_server()
            try:
                r = await c.post("/api/copy", json=b, headers=H)
                return r.status, await r.json()
            finally:
                await c.close()

        def busy(_):
            raise OSError("another program is using the clipboard")
        assert await ask(put.append, selection=[ids["a.png"], ids["b.png"]]) == (200, {"n": 2})
        assert str(media / "a.png").encode("utf-16-le") in put[0][0][1] and put[0][0][0] == clip.CF_HDROP
        assert (await ask(put.append, selection=[ids["a.png"]], **{"as": "image"}))[0] == 200 and [f for f, _ in put[1]] == ["PNG", clip.CF_DIB]
        assert (await ask(put.append, selection=[ids["v.mp4"]], **{"as": "image"}))[0] == 422
        assert (await ask(None, selection=[ids["a.png"]]))[0] == 501
        assert (await ask(busy, selection=[ids["a.png"]]))[0] == 409
        os.remove(media / "a.png")
        assert (await ask(put.append, selection=[ids["a.png"]]))[0] == 404
    asyncio.run(go())


@pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
def test_the_keys(server):  # noqa: F811
    url, api, g = server
    ids = {i["name"]: i["id"] for i in api("/files?limit=50")["items"]}
    PASTE = """(async (names) => {
        const dt = new DataTransfer(), c = new OffscreenCanvas(9, 7);
        c.getContext('2d').fillRect(0, 0, 9, 7);
        const b = await c.convertToBlob();
        for (const n of names) dt.items.add(new File([b], n, { type: 'image/png', lastModified: n === 'image.png' ? Date.now() : 1.6e12 }));
        document.body.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
        return true; })"""

    async def go():
        async with Edge(url, 1300, 850) as e:
            await e.wait(SHOWN)
            await e.js("""window.asked = []; const was = window.fetch; window.fetch = (u, o) => {
                if (!String(u).includes('/api/copy')) return was(u, o);
                asked.push(JSON.parse(o.body)); return Promise.resolve(new Response(JSON.stringify({ n: 1 }), { headers: { 'Content-Type': 'application/json' } })); }; true""")
            c = "(t) => t.dispatchEvent(new KeyboardEvent('keydown', { key: 'c', ctrlKey: true, bubbles: true, cancelable: true }))"
            await e.js(f"({c})(document.querySelector('.tile')); true")
            await e.wait(f"asked.length === 1 && {TOAST}.includes('Copied 1 file')")
            assert await e.js("asked[0]") == {"selection": [ids["p00.png"]], "as": "files"}
            await e.js(f"const t = document.querySelector('.tile'); t.focus(); t.click(); true")
            await e.wait("!document.getElementById('viewer').hidden")
            await e.js(f"({c})(document.body); true")
            await e.wait("asked.length === 2")
            await e.js(f"({PASTE})(['no.png'])")  # (over a picture: nothing is pasted)
            await e.js("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); true")
            await e.wait("document.getElementById('viewer').hidden")
            await e.js(f"({PASTE})(['x.png'])")
            await e.wait(f"{TOAST}.includes('open the folder in the sidebar')")
            await e.js("[...document.querySelectorAll('#side .nav-item')].find(b => b.innerText.trim().startsWith('g')).click(); true")
            await e.wait("document.querySelectorAll('.tile').length >= 14")
            await e.js(f"({PASTE})(['x.png', 'notes.txt', 'p00.png'])")
            await e.wait(f"{TOAST}.includes('Copied 2 files into') && {TOAST}.includes('1 file left out')")
            await e.js(f"({PASTE})(['image.png'])")
            await e.wait(f"{TOAST}.includes('Copied 1 file into')")
            await fine(e)
    asyncio.run(go())
    names = sorted(os.listdir(g))
    assert "x.png" in names and "p00 (2).png" in names and "no.png" not in names and len(names) == 14 + 3
    assert any(n.startswith("Pasted 20") and n.endswith(".png") for n in names)
    until(lambda: api("/status")["files"] == 17)
