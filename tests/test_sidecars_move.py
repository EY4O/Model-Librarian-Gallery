"""The .xmp files beside pictures go with them when the Gallery moves, renames, trashes or puts them back, whoever wrote
them and with Write sidecars off (as it is unless turned on)."""
import os

import pytest
import send2trash

from conftest import image
from mlgallery import bulk, fileops, folders, rename, xmp
from test_scan import add, files
from test_xmp import DARKTABLE, drain


@pytest.fixture
def g(lib, tmp_path):
    d = tmp_path / "g"
    for k, n in enumerate(("a.jpg", "b.jpg", "sub/c.jpg")):
        image(d / n, seed=k)
        (d / f"{n}.xmp").write_bytes(DARKTABLE.replace(b"old", n[-5:-4].encode()))
    fid, _ = add(lib, d)
    (tmp_path / "h").mkdir()
    lib.fid, lib.other = fid, add(lib, tmp_path / "h")[0]
    return d


def ids(lib):
    return {rel: r["id"] for rel, r in files(lib).items()}


def of(p):  # (whose it is)
    data = p.read_bytes()
    return next(x for x in "abc" if f"<rdf:li>{x}</rdf:li>".encode() in data)


def trashed(d):
    return sorted(n for _, _, ns in os.walk(d / ".mlg-trash") for n in ns)


@pytest.mark.parametrize("drive", ["same", "another"])
def test_moved_and_undone(lib, g, tmp_path, monkeypatch, drive):
    if drive == "another":
        monkeypatch.setattr(fileops, "_same_drive", lambda *a: False)
        real = os.replace

        def replace(a, b):
            if str(a).endswith(".jpg.xmp"):
                raise OSError(18, "another drive")
            real(a, b)
        monkeypatch.setattr(xmp.os, "replace", replace)
    r = fileops.move(lib.db, [ids(lib)["a.jpg"], ids(lib)["b.jpg"]], lib.other, "x")
    h = tmp_path / "h" / "x"
    assert sorted(os.listdir(h)) == ["a.jpg", "a.jpg.xmp", "b.jpg", "b.jpg.xmp"] and of(h / "a.jpg.xmp") == "a" and of(h / "b.jpg.xmp") == "b"
    assert sorted(os.listdir(g)) == ["sub"]
    fileops.undo(lib.db, r["op"])
    assert os.listdir(h) == [] and of(g / "a.jpg.xmp") == "a" and of(g / "b.jpg.xmp") == "b"


def test_renamed_into_each_others_names(lib, g):
    i = ids(lib)
    first = rename.apply(lib.db, [i["a.jpg"], i["b.jpg"]], "p{n:1}", 1)
    one, two = files(lib)["p1.jpg"]["id"], files(lib)["p2.jpg"]["id"]
    mine = {n: of(g / f"{n}.xmp") for n in ("p1.jpg", "p2.jpg")}
    assert {mine["p1.jpg"], mine["p2.jpg"]} == {"a", "b"} and not (g / "a.jpg.xmp").exists()
    rename.apply(lib.db, [two], "P2", 1)  # (only the capitals)
    assert "P2.jpg.xmp" in os.listdir(g)
    rename.apply(lib.db, [two], "last", 1)
    rename.apply(lib.db, [one], "p2", 1)
    assert of(g / "last.jpg.xmp") == mine["p2.jpg"] and of(g / "p2.jpg.xmp") == mine["p1.jpg"]
    for _ in range(4):
        op = next(o for o in fileops.history(lib.db) if not o["undone"])
        fileops.undo(lib.db, op["id"])
    assert of(g / "a.jpg.xmp") == "a" and of(g / "b.jpg.xmp") == "b" and first["renamed"] == 2


def test_to_the_trash_back_and_emptied(lib, g, monkeypatch):
    i = ids(lib)["a.jpg"]
    fileops.trash(lib.db, [i])
    assert not (g / "a.jpg.xmp").exists() and trashed(g) == ["a.jpg", "a.jpg.xmp"]
    fileops.restore(lib.db, [i])
    assert of(g / "a.jpg.xmp") == "a" and not (g / ".mlg-trash").exists()  # (no empty folders left there)
    binned = []
    monkeypatch.setattr(send2trash, "send2trash", lambda p: (binned.append(os.path.basename(p)), os.remove(p)))
    fileops.trash(lib.db, [i])
    fileops.empty(lib.db)
    assert binned == ["a.jpg", "a.jpg.xmp"] and trashed(g) == [] and of(g / "b.jpg.xmp") == "b"


def test_a_folder_deleted_and_put_back(lib, g):
    r = folders.delete(lib.db, lib.fid, "sub")
    assert r["gone"] and r["kept"] == 0
    fileops.undo(lib.db, r["op"])
    assert of(g / "sub" / "c.jpg.xmp") == "c" and (g / "sub" / "c.jpg").exists()


def test_never_over_another(lib, g, tmp_path):
    (tmp_path / "h" / "a.jpg.xmp").write_bytes(b"someone's")
    fileops.move(lib.db, [ids(lib)["a.jpg"]], lib.other)
    assert (tmp_path / "h" / "a.jpg.xmp").read_bytes() == b"someone's" and of(g / "a.jpg.xmp") == "a"


def test_lightrooms_goes_unless_its_a_raws(lib, g, tmp_path):
    h = tmp_path / "h"
    (g / "a.xmp").write_bytes(b"a's")
    (g / "b.xmp").write_bytes(b"the raw's")
    (g / "b.CR2").write_bytes(b"raw")
    fileops.move(lib.db, [ids(lib)["a.jpg"], ids(lib)["b.jpg"]], lib.other)
    assert (h / "a.xmp").read_bytes() == b"a's" and not (g / "a.xmp").exists()
    assert (g / "b.xmp").read_bytes() == b"the raw's" and not (h / "b.xmp").exists() and of(h / "b.jpg.xmp") == "b"


def test_a_live_photos_goes_with_both(lib, tmp_path):
    from test_photos import live
    lib.set_kind("photos")
    d, h = tmp_path / "p", tmp_path / "q"
    d.mkdir()
    h.mkdir()
    live(d)
    (d / "IMG_0010.xmp").write_bytes(b"both's")
    (d / "IMG_0010.HEIC.xmp").write_bytes(DARKTABLE)
    add(lib, d)
    to = add(lib, h)[0]
    i = next(r["id"] for rel, r in files(lib).items() if rel.endswith("HEIC"))
    all4 = ["IMG_0010.HEIC", "IMG_0010.HEIC.xmp", "IMG_0010.MOV", "IMG_0010.xmp"]
    r = fileops.move(lib.db, [i], to)
    assert sorted(os.listdir(h)) == all4 and os.listdir(d) == []
    fileops.undo(lib.db, r["op"])
    assert sorted(os.listdir(d)) == all4 and os.listdir(h) == []
    r = rename.apply(lib.db, [i], "beach", 1)
    assert sorted(os.listdir(d)) == ["beach.HEIC", "beach.HEIC.xmp", "beach.MOV", "beach.xmp"]
    fileops.undo(lib.db, r["op"])
    assert sorted(os.listdir(d)) == all4


def test_one_in_use_never_stops_the_picture(lib, g, tmp_path, monkeypatch):
    monkeypatch.setattr(xmp, "_follow", lambda a, b: (_ for _ in ()).throw(PermissionError(13, "in use")))
    r = fileops.move(lib.db, [ids(lib)["a.jpg"]], lib.other)
    assert r["moved"] == 1 and not r["failed"] and (tmp_path / "h" / "a.jpg").exists() and of(g / "a.jpg.xmp") == "a"


def test_with_a_rating_added_to_it(lib, g, tmp_path):
    i = ids(lib)["a.jpg"]
    lib.settings.update({"xmp_sidecars": True})
    bulk.apply(lib.db, [i], "rate", 4)
    drain(lib)
    r = fileops.move(lib.db, [i], lib.other)
    drain(lib)
    side = tmp_path / "h" / "a.jpg.xmp"
    assert of(side) == "a" and b'Rating="4"' in side.read_bytes() and b"darktable:history" in side.read_bytes() and not (g / "a.jpg.xmp").exists()
    fileops.undo(lib.db, r["op"])
    drain(lib)
    bulk.apply(lib.db, [i], "rate", 2)
    drain(lib)
    assert b'Rating="2"' in (g / "a.jpg.xmp").read_bytes() and os.listdir(tmp_path / "h") == []
