"""What a trial on a Mac and on Linux found (December 2026): a rename there replaces a file that has the name already, and
a disk may tell coast from Coast, or not mind while Python thinks it does. On Windows those systems are imitated."""
import os
import re
import shutil
import socket
import types

import pytest

from conftest import image
from mlgallery import fileops, folders, inuse, moves, remote, rename, scan
from test_edges import setup
from test_server import H, run

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture(params=["looked at first"] if os.name == "nt" else ["looked at first", "refused by the system"])
def elsewhere(request, monkeypatch):
    """Not Windows: os.rename replaces, and normcase leaves capitals be."""
    if os.name == "nt":
        monkeypatch.setattr(moves, "REFUSES", False)
        monkeypatch.setattr(os, "rename", os.replace)
        monkeypatch.setattr(os.path, "normcase", os.fspath)
    if request.param == "looked at first":
        monkeypatch.setattr(moves, "_rename", None)
    else:
        assert moves._rename


def test_a_name_thats_taken_is_refused(tmp_path, elsewhere):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    a.write_bytes(b"a")
    b.write_bytes(b"b")
    with pytest.raises(FileExistsError):
        moves.rename(str(a), str(b))
    assert a.read_bytes() == b"a" and b.read_bytes() == b"b"
    moves.rename(str(a), str(tmp_path / "c.png"))
    moves.rename(str(tmp_path / "c.png"), str(tmp_path / "C.png"))  # (only its capitals)
    assert sorted(os.listdir(tmp_path)) == ["C.png", "b.png"]
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    with pytest.raises(FileExistsError):
        moves.rename(str(tmp_path / "one"), str(tmp_path / "two"))  # (an empty folder too)
    with pytest.raises(FileNotFoundError):
        moves.rename(str(tmp_path / "gone"), str(tmp_path / "new"))


def test_a_file_saved_there_during_the_copy_stays(lib, tmp_path, monkeypatch, elsewhere):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    monkeypatch.setattr(fileops, "_same_drive", lambda x, y: False)
    real = shutil.copy2

    def copy_while_comfy_saves(src, dst, **kw):
        out = real(src, dst, **kw)
        (b / "f0.png").write_bytes(b"new picture")
        return out
    monkeypatch.setattr(fileops.shutil, "copy2", copy_while_comfy_saves)
    r = fileops.move(lib.db, [ids["f0.png"]], fb, "")
    assert (b / "f0.png").read_bytes() == b"new picture" and (a / "f0.png").exists() and r["moved"] == 0
    assert not (b / "f0.png.mlg-part").exists()


def test_every_rename_goes_that_way():
    """os.rename itself only where the name is the file's own, or no one else's."""
    app = os.path.join(os.path.dirname(HERE), "mlgallery")
    used = set()
    for n in os.listdir(app):
        if n.endswith(".py"):
            with open(os.path.join(app, n), encoding="utf-8") as f:
                if re.search(r"\bos\.rename\b(?! itself|, with| replaces)", f.read()):
                    used.add(n)
    assert used == {"moves.py", "inuse.py", "charfiles.py"}


def test_a_file_renamed_only_in_capitals(lib, tmp_path, elsewhere):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    it = {"id": ids["f0.png"], "folder": fa, "from_rel": "f0.png", "to_rel": "F0.png"}
    assert rename._move(lib.db, it, inuse.Patience(), [])
    assert "F0.png" in os.listdir(a) and "f0.png" not in os.listdir(a) and lib.info(ids["f0.png"])["name"] == "F0.png"
    assert not rename._move(lib.db, {**it, "from_rel": "F0.png", "to_rel": "f1.png"}, inuse.Patience(), [])  # (another file's)


def test_two_names_planned_that_differ_only_in_capitals(tmp_path, elsewhere):
    taken = set()
    assert [fileops._free_name(str(tmp_path), n, taken) for n in ("Cat.png", "cat.png")] == ["Cat.png", "cat (2).png"]


@pytest.mark.parametrize("what", ["rename", "delete"])
def test_a_folder_beside_one_with_other_capitals(lib, tmp_path, monkeypatch, what):
    root = tmp_path / "m"
    image(root / "coast" / "a.png", seed=1)
    f = lib.add_folder(str(root))
    twins = not (root / "Coast").exists()
    if twins:
        image(root / "Coast" / "b.png", seed=2)
    scan.scan_folder(lib.db, f)
    if not twins:  # (this disk can't have both: the other one is only in the index)
        monkeypatch.setattr(folders, "_twins", lambda root, rel: rel == "coast")
        with lib.db.write() as c:
            c.execute("INSERT INTO files (folder_id, rel, name, ext, kind, size, mtime, fp, first_seen, last_seen)"
                      " SELECT folder_id, 'Coast/b.png', 'b.png', ext, kind, size, mtime, 'other', first_seen, last_seen FROM files")
    if what == "rename":
        folders.rename(lib.db, f["id"], "coast", "Shore")
    else:
        assert folders.delete(lib.db, f["id"], "coast")["trashed"] == 1
    with lib.db.read() as c:
        got = {r["name"]: (r["rel"], r["missing"]) for r in c.execute("SELECT name, rel, missing FROM files")}
    assert got["b.png"] == ("Coast/b.png", 0)
    assert got["a.png"] == (("Shore/a.png", 0) if what == "rename" else ("coast/a.png", 2))
    if twins:
        assert (root / "Coast" / "b.png").exists() and not (root / "coast").exists()


def test_a_folder_isnt_its_own_twin(lib, tmp_path):
    (tmp_path / "Coast" / "Sub").mkdir(parents=True)
    assert not folders._twins(str(tmp_path), "Coast/Sub") and not folders._twins(str(tmp_path), "nowhere")
    if (tmp_path / "coast").exists():
        assert not folders._twins(str(tmp_path), "coast/sub")
    assert fileops._real_sub(str(tmp_path), "Coast/Sub") == "Coast/Sub"


def test_the_computers_own_name_isnt_looked_up(monkeypatch):
    """A Mac can wait half a minute for it, and Settings with it."""
    monkeypatch.setattr(remote, "os", types.SimpleNamespace(name="posix", environ=os.environ))
    monkeypatch.setattr(remote, "_main", lambda: "192.168.1.5")
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: pytest.fail("looked up"))
    assert remote.addresses() == [{"ip": "192.168.1.5", "kind": "home"}]


@pytest.mark.skipif(os.name == "nt", reason="it opens Explorer")
def test_show_in_explorer_says_it_cant(lib, media):
    f = lib.add_folder(str(media))

    async def fn(c):
        assert (await c.post(f"/api/folders/{f['id']}/reveal", headers=H)).status == 501
    run(lib, fn)
