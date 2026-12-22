"""The hidden ._name.png files a Mac keeps beside pictures on a USB stick: never shown, never touched."""
import os
import shutil

import pytest

from conftest import image
from mlgallery import eagle, fileops, folders, scan
from test_eagle import make_eagle
from test_scan import add, files, scan_now
from test_server import H, run

MAC = b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X        " + bytes(4000)


def mac(path):
    path.write_bytes(MAC)
    return path


def test_a_macs_own_files_arent_pictures(lib, media):
    image(media / "a.png", seed=1)
    (media / "sub").mkdir()
    image(media / "sub" / "b.jpg", seed=2)
    left = [mac(media / "._a.png"), mac(media / "sub" / "._b.jpg"), mac(media / "._clip.mov")]
    image(media / "._mine.png", seed=3)  # (a picture that's only named that way)
    fid, n = add(lib, media)
    assert set(files(lib)) == {"a.png", "sub/b.jpg", "._mine.png"} and n["seen"] == 3 and n["errors"] == 0
    assert next(f for f in lib.folders() if f["id"] == fid)["file_count"] == 3
    folder = next(f for f in lib.folders() if f["id"] == fid)
    got = scan.index_files(lib.db, folder, ["._a.png", "sub/._b.jpg", "._mine.png"])  # (as the watcher does)
    assert set(files(lib)) == {"a.png", "sub/b.jpg", "._mine.png"} and got["seen"] == 1
    assert all(p.read_bytes() == MAC for p in left)


@pytest.mark.parametrize("how", ["scan", "watcher"])
def test_ones_listed_already_go(lib, media, monkeypatch, how):
    image(media / "a.png", seed=1)
    p = mac(media / "._a.png")
    with monkeypatch.context() as m:
        m.setattr(scan, "mac_extra", lambda path: False)  # (as 1.38.0 listed them)
        fid, _ = add(lib, media)
    assert set(files(lib)) == {"a.png", "._a.png"}
    if how == "scan":
        n = scan_now(lib, fid)
    else:
        n = scan.index_files(lib.db, next(f for f in lib.folders() if f["id"] == fid), ["._a.png"])
    assert set(files(lib)) == {"a.png"} and n["missing"] == 1
    assert next(f for f in lib.folders() if f["id"] == fid)["file_count"] == 1
    assert p.read_bytes() == MAC
    assert scan_now(lib, fid)["missing"] == 0  # (once)


def test_one_being_written_goes_once_it_can_be_told(lib, media):
    image(media / "a.png", seed=1)
    p = media / "._a.png"
    p.write_bytes(b"")
    fid, _ = add(lib, media)
    p.write_bytes(MAC)
    scan.index_files(lib.db, next(f for f in lib.folders() if f["id"] == fid), ["._a.png"])
    assert set(files(lib)) == {"a.png"}


def test_theyre_left_alone_when_the_picture_goes(lib, media):
    image(media / "a.png", seed=1)
    p = mac(media / "._a.png")
    fid, _ = add(lib, media)
    fileops.trash(lib.db, [files(lib)["a.png"]["id"]])
    assert p.read_bytes() == MAC and not (media / "a.png").exists()
    trash = next(d for d, _, names in os.walk(media / ".mlg-trash") if "a.png" in names)
    shutil.copy(p, os.path.join(trash, "._a.png"))  # (a Mac adds one there too)
    scan_now(lib, fid)
    with lib.db.read() as c:
        assert [tuple(r) for r in c.execute("SELECT rel, missing FROM files")] == [("a.png", 2)]


def test_one_dropped_in_is_refused(lib, media):
    image(media / "a.png", seed=1)
    fid, _ = add(lib, media)

    async def fn(c):
        r = await c.post(f"/api/folders/{fid}/copy", params={"sub": "", "name": "._b.png"}, data=MAC, headers=H)
        return r.status, (await r.json())["error"]
    status, said = run(lib, fn)
    assert status == 422 and "a Mac keeps" in said
    assert sorted(n for n in os.listdir(media) if n.endswith((".png", ".mlg-part"))) == ["a.png"]
    with pytest.raises(folders.OpError):
        folders.copy_target(lib.db, fid, "", "notes.txt")


def test_an_eagle_items_file_isnt_a_macs(tmp_path):
    root = make_eagle(tmp_path, [{"id": "E1", "file": "real.png", "eagle_name": "another name"}])
    mac(root / "images" / "E1.info" / "._real.png")
    assert [os.path.basename(x["file"]) for x in eagle.items(str(root))] == ["real.png"]
