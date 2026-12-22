"""Files being read while they should move (inuse.py): Windows won't rename a file somebody has open.

The Trash, moves, renames, Undo and folders wait a moment for it, a file the Gallery itself is sending (a video that
plays) is let go of, and one that stays in use is said plainly. Windows only: elsewhere an open file moves anyway.
"""
import asyncio
import os
import shutil
import threading
import time

import pytest

from conftest import image
from mlgallery import edit, fileops, folders, inuse, rename, scan

pytestmark = pytest.mark.skipif(os.name != "nt", reason="an open file only stays put on Windows")
BIG = 64 << 20  # more than a connection's buffers hold, so a reader that stops keeps it open


@pytest.fixture
def two(lib, tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    b.mkdir()
    for i in range(6):
        image(a / "sub" / f"f{i}.png", (64, 64), seed=i)
    fa, fb = lib.add_folder(str(a))["id"], lib.add_folder(str(b))["id"]
    rescan(lib)
    return a, b, fa, fb, {r["name"]: r["id"] for r in lib.files()["items"]}


def rescan(lib):
    for f in lib.folders():
        scan.scan_folder(lib.db, f)


def hold(path, seconds):
    """path open, as whatever reads it has it, for that long."""
    f = open(path, "rb")
    t = threading.Timer(seconds, f.close)
    t.start()
    return t


def test_it_waits_for_a_file_thats_being_read(lib, two):
    a, b, fa, fb, ids = two
    fid = ids["f0.png"]
    hold(a / "sub" / "f0.png", 0.4)
    r = fileops.trash(lib.db, [fid])
    assert r["trashed"] == 1 and not r["failed"]
    hold(lib.file_path(fid), 0.4)
    assert fileops.undo(lib.db, r["op"])["undone"] == 1 and (a / "sub" / "f0.png").is_file()
    hold(a / "sub" / "f0.png", 0.4)
    r = fileops.move(lib.db, [fid], fb)
    assert r["moved"] == 1 and (b / "f0.png").is_file()
    hold(b / "f0.png", 0.4)
    assert fileops.undo(lib.db, r["op"])["undone"] == 1
    hold(a / "sub" / "f0.png", 0.4)
    r = rename.apply(lib.db, [fid], "renamed")
    assert r["renamed"] == 1 and not r["failed"] and (a / "sub" / "renamed.png").is_file()
    hold(a / "sub" / "renamed.png", 0.4)  # (a folder can't move while a file in it is open)
    assert folders.rename(lib.db, fa, "sub", "other")["rel"] == "other"
    assert (a / "other" / "renamed.png").is_file()


def test_one_that_stays_in_use_is_said_plainly_and_a_lot_of_them_dont_take_forever(lib, two, monkeypatch):
    a, b, fa, fb, ids = two
    monkeypatch.setattr(inuse, "EACH", 0.3)
    monkeypatch.setattr(inuse, "TOTAL", 0.6)
    held = [open(a / "sub" / f"f{i}.png", "rb") for i in range(5)]
    try:
        t = time.time()
        r = fileops.trash(lib.db, list(ids.values()))
        assert time.time() - t < 1.5  # (the wait is shared: not 5 times each one's)
        assert r["trashed"] == 1 and len(r["failed"]) == 5
        assert "in use" in r["failed"][0]["error"] and "WinError" not in r["failed"][0]["error"]
    finally:
        for f in held:
            f.close()
    assert all((a / "sub" / f"f{i}.png").is_file() for i in range(5))  # (left where they were)


def test_replacing_a_picture_thats_open(lib, two, monkeypatch):
    a, b, fa, fb, ids = two
    fid, p = ids["f0.png"], a / "sub" / "f0.png"
    was = p.read_bytes()
    hold(p, 0.4)
    r = edit.apply(lib.db, fid, rotate=90)
    now = p.read_bytes()
    assert now != was
    hold(p, 0.4)
    assert fileops.undo(lib.db, r["op"])["undone"] == 1 and p.read_bytes() == was
    monkeypatch.setattr(inuse, "EACH", 0.2)
    with open(p, "rb"), pytest.raises(fileops.OpError, match="open in another program"):
        edit.apply(lib.db, fid, rotate=90)
    assert p.read_bytes() == was and sorted(x.name for x in (a / "sub").iterdir()) == [f"f{i}.png" for i in range(6)]
    assert not list((a / ".mlg-trash").rglob("*.png"))  # (no copy kept for an edit that wasn't made)


def test_emptying_the_trash(lib, two, monkeypatch):
    import send2trash
    a, b, fa, fb, ids = two
    sent = []
    monkeypatch.setattr(send2trash, "send2trash", lambda p: (sent.append(os.path.basename(p)), shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)))  # never your Recycle Bin
    fileops.trash(lib.db, list(ids.values()))
    hold(lib.file_path(ids["f0.png"]), 0.4)
    r = fileops.empty(lib.db, [ids["f0.png"]])
    assert r["emptied"] == 1 and not r["failed"] and sent == ["f0.png"]
    monkeypatch.setattr(inuse, "EACH", 0.3)
    monkeypatch.setattr(inuse, "TOTAL", 0.6)
    held = [open(lib.file_path(ids[f"f{i}.png"]), "rb") for i in range(1, 5)]
    try:
        t = time.time()
        r = fileops.empty(lib.db)
        assert time.time() - t < 1.5 and r["emptied"] == 1 and len(r["failed"]) == 4  # (f5 went)
        assert "in use" in r["failed"][0]["error"] and "WinError" not in r["failed"][0]["error"]
    finally:
        for f in held:
            f.close()
    assert fileops.empty(lib.db)["emptied"] == 4  # (still in the Trash: they go the next time)
    # the originals kept for undoing edits, one of them being read
    rescan(lib)
    p = a / "sub" / "g.png"
    image(p, (64, 64), seed=9)
    rescan(lib)
    edit.apply(lib.db, next(r["id"] for r in lib.files()["items"] if r["name"] == "g.png"), rotate=90)
    kept = next((a / ".mlg-trash" / "edits").rglob("g.png"))
    with open(kept, "rb"):
        r = fileops.empty(lib.db)
        assert r["backups"] == 0 and "in use" in r["failed"][0]["error"] and kept.is_file()
    assert fileops.empty(lib.db)["backups"] == 1


def test_no_permission_isnt_waited_for():
    def refused(path):
        tries.append(path)
        raise PermissionError(13, "Access is denied", path, 5)
    tries = []
    with pytest.raises(PermissionError):
        inuse.Patience()(refused, "x")
    assert len(tries) == 1 and not inuse.leaving("x")


def test_a_video_thats_playing_goes_to_the_trash_and_moves(lib, two):
    from aiohttp.test_utils import TestClient, TestServer
    from mlgallery.server import make_app
    a, b, fa, fb, _ = two
    clip = a / "clip.mp4"
    with open(clip, "wb") as f:
        f.write(b"\0\0\0\x18ftypmp42")
        f.truncate(BIG)
    rescan(lib)
    fid = next(r["id"] for r in lib.files()["items"] if r["name"] == "clip.mp4")

    async def go():
        async with TestClient(TestServer(make_app(lib, "t"), host="127.0.0.1")) as c:
            head = {"X-MLG-Token": "t"}

            async def playing():  # as a video element does: some of it read, the rest left waiting
                r = await c.get(f"/api/file/{fid}", headers=head)
                assert r.status == 200
                await r.content.readexactly(1 << 16)
                await asyncio.sleep(0.3)
                return r
            one = await playing()
            with pytest.raises(PermissionError):  # (it is held open)
                os.rename(clip, str(clip) + ".x")
            t = time.time()
            r = await (await c.post("/api/ops/trash", json={"selection": [fid]}, headers=head)).json()
            assert r["trashed"] == 1 and not r["failed"], r
            assert time.time() - t < 1.5 and not clip.exists()
            one.close()
            second = await playing()  # in the Trash it plays too, and can be put back
            u = await c.post(f"/api/ops/{r['op']}/undo", headers=head)
            assert u.status == 200 and clip.is_file()
            second.close()
            third = await playing()
            r = await (await c.post("/api/ops/move", json={"selection": [fid], "folder": fb, "sub": ""}, headers=head)).json()
            assert r["moved"] == 1 and (b / "clip.mp4").stat().st_size == BIG
            third.close()
            again = await playing()  # and it's there to play from its new place
            again.close()
    asyncio.run(go())
