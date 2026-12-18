"""Videos: the strip of frames for scrubbing on a tile, and Save this frame, with a stand-in for ffmpeg (there's
none on the test PC: check them with a real one)."""
import json
import os
import sys
import zlib

import pytest
from PIL import Image

from mlgallery import fileops, frames
from mlgallery.meta import imagemeta
from test_compare import read_all
from test_server import H, run

HERE = os.path.dirname(os.path.abspath(__file__))
GRAPH = {"prompt": {"3": {"class_type": "KSampler", "inputs": {"seed": 5}}}, "workflow": {"nodes": [{"id": 3}], "links": []}}


@pytest.fixture
def ffmpeg(tmp_path):
    d = tmp_path / "bin"
    d.mkdir()
    cmd = d / "ffmpeg.cmd"
    cmd.write_text(f'@set "FAKE_FFMPEG_LOG={d / "asked.log"}"\n@"{sys.executable}" "{os.path.join(HERE, "fake_ffmpeg.py")}" %*\n', encoding="utf-8")
    return str(cmd)


def asked(tmp_path):
    p = tmp_path / "bin" / "asked.log"
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


@pytest.fixture
def clip(lib, tmp_path, ffmpeg):
    d = tmp_path / "v"
    d.mkdir()
    (d / "clip.mp4").write_bytes(b"\0\0\0\x18ftypmp42" + os.urandom(4000))  # (not a real video: the stand-in never reads it)
    fid = read_all(lib, lib.add_folder(str(d)))["clip.mp4"]
    with lib.db.write() as c:
        c.execute("UPDATE files SET duration=3.0 WHERE id=?", (fid,))
        c.execute("INSERT OR REPLACE INTO generations (file_id, source, workflow) VALUES (?, 'comfyui', ?)",
                  (fid, zlib.compress(json.dumps(GRAPH).encode())))
    lib.settings.update({"ffmpeg": ffmpeg})
    return fid


def test_the_strip(lib, clip, tmp_path):
    p = frames.strip(lib, clip)
    with Image.open(p) as im:
        assert im.height == frames.STRIP_H and im.width > 10 * im.height  # (12 frames side by side)
    got = asked(tmp_path)
    assert len(got) == 1 and "fps=4.000000" in got[0] and "tile=12x1" in got[0]  # (12 over 3 s, in one run)
    assert frames.strip(lib, clip) == p and len(asked(tmp_path)) == 1  # (kept with the thumbnails)


def test_no_strip_without_ffmpeg_or_a_length(lib, clip, monkeypatch):
    with lib.db.write() as c:
        c.execute("UPDATE files SET duration=NULL WHERE id=?", (clip,))
    assert frames.strip(lib, clip) is None
    with lib.db.write() as c:
        c.execute("UPDATE files SET duration=3.0 WHERE id=?", (clip,))
    monkeypatch.setattr(frames, "find_ffmpeg", lambda configured="": None)
    assert frames.strip(lib, clip) is None
    with pytest.raises(fileops.OpError, match="needs ffmpeg"):
        frames.save_frame(lib, clip, 1)


def test_save_this_frame(lib, clip, tmp_path):
    r = frames.save_frame(lib, clip, 1.25)
    assert r["name"] == "clip (frame 1.25s).png"
    p = tmp_path / "v" / r["name"]
    from fake_ffmpeg import colour
    with Image.open(p) as im:
        assert im.size == (320, 180) and im.getpixel((5, 5)) == colour(1.25)  # (the frame asked for)
    with open(p, "rb") as f:
        t = imagemeta.read(f.read())["text"]
    assert json.loads(t["prompt"]) == GRAPH["prompt"] and json.loads(t["workflow"]) == GRAPH["workflow"]
    assert os.path.getmtime(p) == pytest.approx(os.path.getmtime(tmp_path / "v" / "clip.mp4"), abs=1)
    again = frames.save_frame(lib, clip, 1.25)
    assert again["name"] == "clip (frame 1.25s) (2).png"  # (never over one)
    assert lib.info(r["id"])["name"] == r["name"]
    fileops.undo(lib.db, r["op"])
    assert not p.exists()  # (Undo: to the Trash)
    with pytest.raises(fileops.OpError, match="Only a video"):
        frames.save_frame(lib, again["id"], 0)


def test_the_routes(lib, clip):
    async def fn(c):
        r = await c.get(f"/api/file/{clip}/strip", headers=H)
        assert r.status == 200 and r.headers["Content-Type"] == "image/webp" and r.headers["X-Frames"] == "12"
        r = await c.post(f"/api/file/{clip}/frame", json={"at": 0.5}, headers=H)
        assert r.status == 200 and (await r.json())["name"] == "clip (frame 0.50s).png"
        r = await c.post(f"/api/file/{clip}/frame", json={"at": "soon"}, headers=H)
        assert r.status == 422
        assert (await c.get("/api/file/999999/strip", headers=H)).status == 404
    run(lib, fn)
