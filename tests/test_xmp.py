"""XMP sidecars: written beside each file while they're on (off unless turned on), someone else's added to and
not replaced, moved with the file, read back for files with nothing of their own."""
import os

import pytest
import send2trash

from mlgallery import bulk, fileops, xmp
from test_compare import a1111, read_all
from test_server import H, run

DARKTABLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="XMP Core 4.4.0-Exiv2">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:darktable="http://darktable.sf.net/" xmp:Rating="1" darktable:xmp_version="5">
   <dc:subject><rdf:Bag><rdf:li>old</rdf:li></rdf:Bag></dc:subject>
   <darktable:history><rdf:Seq><rdf:li darktable:operation="exposure"/></rdf:Seq></darktable:history>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>"""


@pytest.fixture
def made(lib, tmp_path):
    for k in range(3):
        a1111(tmp_path / "g" / f"f{k}.png", f"a robot {k}", seed=k)
    return read_all(lib, lib.add_folder(str(tmp_path / "g")))


def drain(lib):
    lib.xmp.sync()
    while lib.xmp.step():
        pass


def test_render_and_read_back(tmp_path):
    data = xmp.render({"rating": 4, "tags": ["dusk", "coast"], "characters": ["Mira"], "note": "keep this one", "favorite": True})
    p = tmp_path / "a.png"
    (tmp_path / "a.png.xmp").write_bytes(data)
    assert xmp.is_ours(data) and b'xmp:Rating="4"' in data and b"Characters|Mira" in data and b"mlg:Favorite" in data
    assert xmp.read(str(p)) == {"rating": 4, "tags": ["dusk", "coast", "Mira"], "note": "keep this one"}
    (tmp_path / "b.xmp").write_bytes(xmp.render({"rating": -1}))  # (Lightroom's own name.xmp is read too)
    assert xmp.read(str(tmp_path / "b.jpg")) == {"rating": -1}
    assert xmp.read(str(tmp_path / "none.png")) == {}


def test_someone_elses_is_added_to():
    out = xmp.render({"rating": 5, "tags": ["new"]}, DARKTABLE)
    assert not xmp.is_ours(out)
    assert b"darktable:history" in out and b'darktable:operation="exposure"' in out and b'darktable:xmp_version="5"' in out
    assert b'xmp:Rating="5"' in out and b"<rdf:li>new</rdf:li>" in out and b">old<" in out  # (its keywords stay beside ours)
    cleared = xmp.render({}, out, xmp.said({"rating": 5, "tags": ["new"]}))  # (nothing to say any more: only ours taken out)
    assert b"Rating" not in cleared and b">new<" not in cleared and b">old<" in cleared and b"darktable:history" in cleared
    changed = xmp.render({}, out.replace(b'Rating="5"', b'Rating="2"'), xmp.said({"rating": 5}))  # (rated there since: theirs)
    assert b'Rating="2"' in changed
    assert b'xmp:Rating="1"' in xmp.render({"tags": ["new"]}, DARKTABLE)  # (no rating of ours: theirs stays)


def test_off_unless_turned_on(lib, made, tmp_path):
    bulk.apply(lib.db, [made["f0.png"]], "rate", 3)
    drain(lib)
    assert not (tmp_path / "g" / "f0.png.xmp").exists()
    with lib.db.read() as c:
        assert c.execute("SELECT COUNT(*) FROM xmp_dirty").fetchone()[0] == 0  # (the triggers note nothing while off)


def test_written_moved_and_gone(lib, made, tmp_path, monkeypatch):
    g = tmp_path / "g"
    bulk.apply(lib.db, [made["f0.png"]], "rate", 3)
    (g / "f2.png.xmp").write_bytes(DARKTABLE)
    lib.settings.update({"xmp_sidecars": True})
    drain(lib)  # turned on: the rated one is written; nothing else had anything to say
    assert xmp.read(str(g / "f0.png")) == {"rating": 3} and not (g / "f1.png.xmp").exists()
    bulk.apply(lib.db, [made["f1.png"]], "tag", "dusk")
    bulk.apply(lib.db, [made["f0.png"]], "flag", -1)
    bulk.apply(lib.db, [made["f2.png"]], "rate", 4)
    drain(lib)
    assert xmp.read(str(g / "f1.png")) == {"tags": ["dusk"]}
    assert xmp.read(str(g / "f0.png"))["rating"] == -1  # (rejected)
    theirs = (g / "f2.png.xmp").read_bytes()
    assert b"darktable:history" in theirs and b'xmp:Rating="4"' in theirs
    # moved with the file, to the Trash and back
    fileops.trash(lib.db, [made["f1.png"]])
    drain(lib)
    assert not (g / "f1.png.xmp").exists()
    assert any(n.endswith("f1.png.xmp") for _, _, ns in os.walk(g / ".mlg-trash") for n in ns)
    fileops.restore(lib.db, [made["f1.png"]])
    drain(lib)
    assert xmp.read(str(g / "f1.png")) == {"tags": ["dusk"]}
    # nothing to say any more: ours goes, theirs keeps theirs
    bulk.apply(lib.db, [made["f1.png"]], "untag", "dusk")
    bulk.apply(lib.db, [made["f2.png"]], "rate", 0)
    drain(lib)
    assert not (g / "f1.png.xmp").exists()
    assert b"darktable:history" in (g / "f2.png.xmp").read_bytes() and b"Rating" not in (g / "f2.png.xmp").read_bytes()
    # the Trash emptied: ours after its file, to the Recycle Bin (a stand-in here)
    binned = []
    monkeypatch.setattr(send2trash, "send2trash", lambda p: (binned.append(os.path.basename(p)), os.remove(p)))
    fileops.trash(lib.db, [made["f0.png"], made["f2.png"]])
    drain(lib)
    fileops.empty(lib.db, None)
    drain(lib)
    assert sorted(binned) == ["f0.png", "f0.png.xmp", "f2.png", "f2.png.xmp"]  # (theirs too: it went to the Trash with it)
    # turned off: the sidecars stay, nothing more is written
    bulk.apply(lib.db, [made["f1.png"]], "rate", 2)
    drain(lib)
    lib.settings.update({"xmp_sidecars": False})
    drain(lib)
    bulk.apply(lib.db, [made["f1.png"]], "rate", 5)
    drain(lib)
    assert xmp.read(str(g / "f1.png")) == {"rating": 2}


def test_what_another_program_put_in_ours_is_never_deleted(lib, made, tmp_path):
    side = tmp_path / "g" / "f0.png.xmp"
    lib.settings.update({"xmp_sidecars": True})
    bulk.apply(lib.db, [made["f0.png"]], "rate", 3)
    drain(lib)
    assert xmp.is_ours(side.read_bytes())
    side.write_bytes(side.read_bytes().replace(b"<rdf:Description ", b'<rdf:Description xmlns:darktable="http://darktable.sf.net/" darktable:history_end="4" '))
    assert not xmp.is_ours(side.read_bytes())
    bulk.apply(lib.db, [made["f0.png"]], "rate", 0)
    drain(lib)
    assert b'history_end="4"' in side.read_bytes() and b"Rating" not in side.read_bytes()


def test_theirs_isnt_touched_with_nothing_to_say(lib, made, tmp_path):
    side = tmp_path / "g" / "f0.png.xmp"
    side.write_bytes(DARKTABLE)
    lib.settings.update({"xmp_sidecars": True})
    drain(lib)
    fileops.trash(lib.db, [made["f0.png"]])  # (noted, as moved: with nothing of ours to write)
    fileops.restore(lib.db, [made["f0.png"]])
    drain(lib)
    assert side.read_bytes() == DARKTABLE


def test_a_change_made_while_writing_is_written_next(lib, made, tmp_path, monkeypatch):
    lib.settings.update({"xmp_sidecars": True})
    lib.xmp.sync()
    fid = made["f0.png"]
    bulk.apply(lib.db, [fid], "rate", 3)
    real = lib.xmp._one

    def one(*a):
        out = real(*a)
        if lib.info(fid)["rating"] == 3:
            bulk.apply(lib.db, [fid], "rate", 5)
        return out
    monkeypatch.setattr(lib.xmp, "_one", one)
    drain(lib)
    assert xmp.read(str(tmp_path / "g" / "f0.png")) == {"rating": 5}


def test_a_folder_taken_out_of_the_library_keeps_its_sidecars(lib, made, tmp_path, monkeypatch):
    g, side = tmp_path / "g", tmp_path / "g" / "f0.png.xmp"
    binned = []
    monkeypatch.setattr(send2trash, "send2trash", binned.append)
    lib.settings.update({"xmp_sidecars": True})
    bulk.apply(lib.db, [made["f0.png"]], "rate", 5)
    bulk.apply(lib.db, [made["f0.png"]], "tag", ["dusk", "coast"])
    drain(lib)
    was = side.read_bytes()
    assert lib.remove_folder(lib.folders()[0]["id"])
    drain(lib)
    assert binned == [] and side.read_bytes() == was
    # added again: a first mark is added to what the sidecar has, and bringing in finds all of it
    again = read_all(lib, lib.add_folder(str(g)))
    bulk.apply(lib.db, [again["f0.png"]], "favorite", True)
    drain(lib)
    assert xmp.read(str(g / "f0.png")) == {"rating": 5, "tags": ["coast", "dusk"]} and b"Favorite" in side.read_bytes()
    assert xmp.bring_in(lib)["rated"] == 1 and lib.info(again["f0.png"])["rating"] == 5


def test_a_sidecar_the_index_knows_nothing_of_is_added_to(lib, made, tmp_path):
    """One of the Gallery's own, from another PC or an index since lost: nothing in it is written over, or taken for ours."""
    g, side, fid = tmp_path / "g", tmp_path / "g" / "f0.png.xmp", made["f0.png"]
    side.write_bytes(xmp.render({"rating": 5, "tags": ["dusk"], "characters": ["Mira"], "note": "keep\nthis", "favorite": True, "picked": True}))
    kept = {"rating": 5, "tags": ["dusk", "Mira"], "note": "keep\nthis"}
    lib.settings.update({"xmp_sidecars": True})
    bulk.apply(lib.db, [fid], "tag", "found")
    drain(lib)
    assert xmp.read(str(g / "f0.png")) == {**kept, "tags": ["dusk", "Mira", "found"]}
    bulk.apply(lib.db, [fid], "tag", "second")  # (nor by the change after, when there's a record of it)
    drain(lib)
    bulk.apply(lib.db, [fid], "untag", ["found", "second"])  # (nothing to say any more: only what was put in goes)
    drain(lib)
    data = side.read_bytes()
    assert xmp.read(str(g / "f0.png")) == kept and b"Favorite" in data and b"Picked" in data and b"Characters|Mira" in data
    # brought in, it's ours: cleared here, it's cleared there
    assert xmp.bring_in(lib) == {"read": 1, "rated": 1, "tagged": 1, "noted": 1}
    drain(lib)
    bulk.apply(lib.db, [fid], "rate", 0)
    bulk.apply(lib.db, [fid], "untag", ["dusk", "Mira"])
    drain(lib)
    assert xmp.read(str(g / "f0.png")) == {"note": "keep\nthis"}


def test_a_note_of_several_lines_is_cleared_there_too(lib, made, tmp_path):
    side = tmp_path / "g" / "f0.png.xmp"
    lib.settings.update({"xmp_sidecars": True})
    with lib.db.write() as c:
        c.execute("INSERT INTO file_notes (file_id, note, source) VALUES (?, ?, 'user')", (made["f0.png"], "one\r\ntwo"))
    drain(lib)
    assert xmp.read(str(tmp_path / "g" / "f0.png")) == {"note": "one\ntwo"}
    with lib.db.write() as c:
        c.execute("DELETE FROM file_notes")
    drain(lib)
    assert not side.exists()


def test_bring_in(lib, made, tmp_path):
    g = tmp_path / "g"
    (g / "f0.png.xmp").write_bytes(xmp.render({"rating": 5, "tags": ["sunset"], "note": "from Lightroom"}))
    (g / "f1.xmp").write_bytes(xmp.render({"rating": -1}))
    (g / "f2.png.xmp").write_bytes(xmp.render({"rating": 1, "tags": ["nope"]}))
    bulk.apply(lib.db, [made["f2.png"]], "rate", 3)  # (its own rating stays)
    bulk.apply(lib.db, [made["f2.png"]], "tag", "mine")

    async def fn(c):
        r = await (await c.post("/api/xmp/bring-in", headers=H)).json()
        assert r == {"read": 3, "rated": 2, "tagged": 1, "noted": 1}
    run(lib, fn)
    info = {k: lib.info(v) for k, v in made.items()}
    assert info["f0.png"]["rating"] == 5 and "sunset" in [t["name"] if isinstance(t, dict) else t for t in info["f0.png"]["tags"]]
    assert info["f0.png"]["note"]["note"] == "from Lightroom"
    assert info["f1.png"]["flag"] == -1
    assert info["f2.png"]["rating"] == 3 and "nope" not in str(info["f2.png"]["tags"])
