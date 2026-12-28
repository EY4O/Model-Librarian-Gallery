"""Export: copies in a folder, as they are, or smaller and in another format, keeping or taking out what made them."""
import json
import os
import time

import pytest
from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo

from mlgallery import export
from mlgallery.meta import imagemeta
from test_compare import a1111, read_all

WORKFLOW = {"nodes": [{"id": 1, "type": "KSampler"}], "links": []}
PROMPT = {"3": {"class_type": "KSampler", "inputs": {"seed": 5}}}


def comfy_png(path, size=(300, 200), big=False):
    m = PngInfo()
    m.add_text("prompt", json.dumps(PROMPT))
    wf = dict(WORKFLOW, notes="x" * 80_000) if big else WORKFLOW
    m.add_text("workflow", json.dumps(wf))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new("RGB", size, (20, 90, 160)).save(path, pnginfo=m)


def texts(path):
    with open(path, "rb") as f:
        return imagemeta.read(f.read())["text"]


def test_as_they_are_is_a_plain_copy(tmp_path):
    src = tmp_path / "in" / "a.png"
    a1111(src, "a robot", 1)
    r = export.one(str(src), "image", str(tmp_path / "out"))
    assert open(r["path"], "rb").read() == open(src, "rb").read()
    r2 = export.one(str(src), "image", str(tmp_path / "out"))  # the name taken: a number, nothing replaced
    assert os.path.basename(r2["path"]) == "a (2).png"


def test_smaller_and_another_format_keep_what_made_it(tmp_path):
    src = tmp_path / "in" / "c.png"
    comfy_png(src)
    a = tmp_path / "in" / "a.png"
    a1111(a, "a robot, <lora:ink:0.8>", 7, size=(400, 100))
    out = str(tmp_path / "out")
    j = export.one(str(src), "image", out, "jpeg", 150)
    with Image.open(j["path"]) as im:
        assert im.format == "JPEG" and im.size == (150, 100)
    t = texts(j["path"])
    assert json.loads(t["prompt"]) == PROMPT and json.loads(t["workflow"]) == WORKFLOW  # (as ComfyUI's WebP saves put them)
    w = export.one(str(a), "image", out, "webp", 200)
    assert "Steps: 20" in texts(w["path"])["UserComment"]  # (A1111's parameters, as its UserComment)
    p = export.one(w["path"], "image", out, "png")  # and back: a PNG text chunk again
    assert "Steps: 20" in texts(p["path"])["parameters"]
    assert os.path.getmtime(j["path"]) == pytest.approx(os.path.getmtime(src), abs=1)  # (the original's date)


def test_never_larger_and_turned_as_shown(tmp_path):
    src = tmp_path / "in" / "t.jpg"
    os.makedirs(src.parent)
    im = Image.new("RGB", (60, 40), (200, 10, 10))
    ex = im.getexif()
    ex[0x0112] = 6  # (shown turned: 40 x 60)
    im.save(src, exif=ex.tobytes())
    r = export.one(str(src), "image", str(tmp_path / "out"), "original", 1000)
    with Image.open(r["path"]) as out:
        assert out.size == (40, 60) and out.getexif().get(0x0112, 1) == 1


def test_taken_out(tmp_path):
    src = tmp_path / "in" / "c.png"
    comfy_png(src)
    for fmt in ("original", "jpeg", "webp", "png"):
        r = export.one(str(src), "image", str(tmp_path / "out"), fmt, keep=False)
        assert not {"prompt", "workflow", "parameters"} & set(texts(r["path"])), fmt


def test_a_workflow_too_big_for_a_jpeg(tmp_path):
    src = tmp_path / "in" / "big.png"
    comfy_png(src, big=True)
    r = export.one(str(src), "image", str(tmp_path / "out"), "jpeg")
    assert r["lost"] == ["workflow"] and json.loads(texts(r["path"])["prompt"]) == PROMPT
    r = export.one(str(src), "image", str(tmp_path / "out"), "webp")  # (a WebP holds it)
    assert r["lost"] == [] and "workflow" in texts(r["path"])


def test_the_job_and_route(lib, tmp_path):
    from test_server import H, run
    for k in range(3):
        a1111(tmp_path / "lib" / f"f{k}.png", f"a robot {k}", k)
    ids = read_all(lib, lib.add_folder(str(tmp_path / "lib")))
    dest = tmp_path / "exported"

    async def go(c):
        r = await c.post("/api/export", json={"selection": list(ids.values()), "dest": "relative/path"}, headers=H)
        assert r.status == 422
        r = await c.post("/api/export", json={"selection": list(ids.values()), "dest": str(dest), "format": "gif"}, headers=H)
        assert r.status == 422
        r = await (await c.post("/api/export", json={"selection": {"view": {}}, "dest": str(dest), "format": "jpeg", "size": 64, "quality": 80}, headers=H)).json()
        assert r.get("state") == "running" and r["total"] == 3, r
        for _ in range(100):
            st = await (await c.get("/api/export", headers=H)).json()
            if st["state"] != "running":
                break
            time.sleep(0.05)
        assert st == {**st, "state": "done", "done": 3, "written": 3, "failed": []}
        assert sorted(os.listdir(dest)) == ["f0.jpg", "f1.jpg", "f2.jpg"]
    run(lib, go)


XMP = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Rating="4"/></rdf:RDF></x:xmpmeta>'


def photo(path, size=(300, 200), **kw):
    """A made-up photo with a date, a place and a rating."""
    ex = Image.Exif()
    ex[0x010F] = "Maker"
    ex[0x8769] = {0x9003: "2026:12:01 10:00:00"}
    ex[0x8825] = {1: "N", 2: (47.0, 30.0, 0.0), 3: "E", 4: (19.0, 2.0, 0.0)}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.effect_noise(size, 60).convert("RGB").save(path, exif=ex, xmp=XMP, **kw)


def test_a_photo_with_a_place(tmp_path):
    src = tmp_path / "in" / "p.jpg"
    photo(src)
    for fmt in ("jpeg", "webp", "png"):
        r = export.one(str(src), "image", str(tmp_path / "out"), fmt, 100)
        with Image.open(r["path"]) as im:
            ex = im.getexif()
            assert ex.get_ifd(0x8825)[2] == (47.0, 30.0, 0.0) and ex.get_ifd(0x8769)[0x9003] == "2026:12:01 10:00:00" and ex[0x010F] == "Maker", fmt
            assert b"Rating" in (im.info.get("xmp") or b""), fmt
        r = export.one(str(src), "image", str(tmp_path / "bare"), fmt, 100, keep=False)
        with Image.open(r["path"]) as im:
            assert not len(im.getexif()) and not im.info.get("xmp"), fmt


def test_a_tiffs_layout_isnt_the_copys(tmp_path):
    src = tmp_path / "t.tif"
    Image.new("RGB", (300, 200), "red").save(src, description="a scan", compression="tiff_lzw")
    with Image.open(export.one(str(src), "image", str(tmp_path / "out"), "jpeg")["path"]) as im:
        assert dict(im.getexif()) == {0x010E: "a scan"}


def test_a_comment_is_taken_out_too(tmp_path):
    src = tmp_path / "c.jpg"
    Image.new("RGB", (80, 60), "red").save(src, comment="a robot, Steps: 20")
    out = str(tmp_path / "out")
    assert b"Steps" not in open(export.one(str(src), "image", out, "original", keep=False)["path"], "rb").read()
    assert b"Steps" in open(export.one(str(src), "image", out, "jpeg", 40)["path"], "rb").read()


def test_deep_grey_isnt_white(tmp_path):
    src = tmp_path / "depth.png"
    im = Image.new("I;16", (100, 50))
    im.putdata([20_000 + 200 * (k % 100) for k in range(5000)])
    im.save(src)
    for fmt in ("jpeg", "webp"):
        with Image.open(export.one(str(src), "image", str(tmp_path / "out"), fmt)["path"]) as got:
            g = got.convert("L")
            assert g.getpixel((1, 20)) < 20 and 110 < g.getpixel((50, 20)) < 145 and g.getpixel((98, 20)) > 235, fmt
    with Image.open(export.one(str(src), "image", str(tmp_path / "out"), "png", 64)["path"]) as got:  # (a PNG holds all 16 bits)
        assert got.mode.startswith("I") and abs(got.getpixel((32, 10)) - 30_000) < 400


def test_see_through_parts(tmp_path):
    clear = Image.new("RGBA", (80, 60), (0, 255, 0, 0))
    clear.paste((200, 0, 0, 255), (0, 0, 40, 60))
    clear.save(tmp_path / "a.png")
    clear.quantize(8).save(tmp_path / "p.png")
    clear.convert("LA").save(tmp_path / "l.png")
    for name in ("a", "p", "l"):
        src = str(tmp_path / f"{name}.png")
        with Image.open(export.one(src, "image", str(tmp_path / "out"), "jpeg")["path"]) as im:
            assert min(im.convert("RGB").getpixel((70, 30))) > 245, name  # (white)
        for fmt, edge in (("webp", None), ("webp", 40), ("png", 40), ("png", None)):
            with Image.open(export.one(src, "image", str(tmp_path / "out"), fmt, edge)["path"]) as im:
                im = im.convert("RGBA")
                assert im.getpixel((im.width - 3, 10))[3] == 0 and im.getpixel((3, 10))[3] == 255, (name, fmt, edge)


def test_never_squeezed_again_for_nothing(tmp_path):
    src = tmp_path / "in" / "p.jpg"
    photo(src, quality=60)
    raw = open(src, "rb").read()
    for fmt, q in (("original", 92), ("jpeg", 95)):
        assert open(export.one(str(src), "image", str(tmp_path / "out"), fmt, 1000, quality=q)["path"], "rb").read() == raw
    assert len(open(export.one(str(src), "image", str(tmp_path / "out"), "jpeg", quality=40)["path"], "rb").read()) < len(raw)


def test_a_printers_colours(tmp_path):
    src = tmp_path / "c.jpg"
    Image.new("CMYK", (80, 60), (0, 255, 255, 0)).save(src, icc_profile=b"\0" * 16 + b"CMYK" + b"\0" * 200)  # (a broken one: the plain way)
    for fmt in ("jpeg", "webp", "png"):
        with Image.open(export.one(str(src), "image", str(tmp_path / "out"), fmt, 40)["path"]) as im:
            assert im.mode == "RGB" and not im.info.get("icc_profile") and im.getpixel((10, 10))[0] > 200 > 60 > im.getpixel((10, 10))[1]


def test_too_long_for_a_webp(tmp_path):
    src = tmp_path / "long.png"
    Image.new("RGB", (16_500, 20)).save(src)
    with pytest.raises(export.ExportError, match="16,383"):
        export.one(str(src), "image", str(tmp_path / "out"), "webp")
    assert os.listdir(tmp_path / "out") == []


def test_a_lossless_webp_stays_one(tmp_path):
    src = tmp_path / "w.webp"
    noise = Image.effect_noise((120, 90), 60).convert("RGB")
    noise.save(src, lossless=True)
    with Image.open(export.one(str(src), "image", str(tmp_path / "out"), "original", keep=False)["path"]) as im:
        assert im.convert("RGB").tobytes() == noise.tobytes()


def test_whats_still_inside_is_said(lib, tmp_path):
    a = tmp_path / "in" / "a.png"
    a1111(a, "a robot", 1)
    frames = [Image.new("RGB", (40, 40), c) for c in ("red", "blue")]
    m = PngInfo()
    m.add_text("parameters", "a robot\nSteps: 20")
    frames[0].save(tmp_path / "in" / "moves.png", save_all=True, append_images=frames[1:], pnginfo=m)
    (tmp_path / "in" / "v.mp4").write_bytes(b"\0" * 64)
    files = [{"name": n, "path": str(tmp_path / "in" / n), "kind": k} for n, k in (("a.png", "image"), ("moves.png", "image"), ("v.mp4", "video"))]

    def go(**kw):
        job = export.Job()
        job.start(files, str(tmp_path / "out"), **{"fmt": "original", "long_edge": None, "keep": True, "quality": 92, **kw})
        while (st := job.status())["state"] == "running":
            time.sleep(0.02)
        return st
    assert (st := go(keep=False))["asis"] == 2 and st["keep"] is False and st["written"] == 3 and st["lost"] == 0
    assert go()["asis"] == 0
    assert go(fmt="jpeg")["asis"] == 1  # (the animation: a video's never anything else)


def test_deep_grey_stripes_made_smaller_keep_their_range(tmp_path):
    im = Image.new("I;16", (400, 40))
    im.putdata([60_000 if x // 40 % 2 else 0 for _ in range(40) for x in range(400)])
    im.save(tmp_path / "s.png")
    r = export.one(str(tmp_path / "s.png"), "image", str(tmp_path / "out"), fmt="jpeg", long_edge=130)
    with Image.open(r["path"]) as out:
        assert out.getpixel((6, 6)) <= 6 and out.getpixel((19, 6)) >= 249
    r = export.one(str(tmp_path / "s.png"), "image", str(tmp_path / "out"), fmt="png", long_edge=130)
    with Image.open(r["path"]) as out:
        lo, hi = out.getextrema()
        assert out.mode.startswith("I") and lo == 0 and 60_000 <= hi <= 65_535 and out.getpixel((19, 6)) > 59_000


def test_deep_colour_isnt_made_shallow_for_nothing(tmp_path):
    import struct
    import zlib
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    rows = b"".join(b"\0" + b"".join(struct.pack(">HHH", x * 257 + 1, y * 100, 40_000) for x in range(64)) for y in range(64))
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 16, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
    (tmp_path / "deep.png").write_bytes(data)
    r = export.one(str(tmp_path / "deep.png"), "image", str(tmp_path / "out"), fmt="png")
    with open(r["path"], "rb") as f:
        assert f.read() == data


def test_a_comment_too_long_for_a_jpeg(tmp_path):
    info = PngInfo()
    info.add_text("comment", "word " * 24_000)
    photo(tmp_path / "c.png", pnginfo=info)
    r = export.one(str(tmp_path / "c.png"), "image", str(tmp_path / "out"), fmt="jpeg")
    assert r["lost"] == ["comment"]
    with Image.open(r["path"]) as im:
        assert "comment" not in im.info
