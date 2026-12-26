"""What makes the Gallery fast: connections to the index kept and used again, tags looked at only where a character cares."""
import os
import sqlite3
import threading
import time

import pytest

from conftest import image
from mlgallery import bulk, charfiles, characters as chars, db as dbm, fileops, recipes
from test_scan import add, files


def test_connections_are_used_again(lib):
    with lib.db.read() as c:
        first = c
        with lib.db.read() as d:
            assert d is not c
    with lib.db.write() as c:
        c.execute("INSERT INTO folders (path, added) VALUES ('X:/a', 1)")
        with lib.db.read() as d:  # (not seen before it's kept)
            assert d.execute("SELECT COUNT(*) FROM folders").fetchone()[0] == 0
    assert len(lib.db._kept) == 2 and first in lib.db._kept
    v = lib.db.version
    with lib.db.write() as c:
        c.execute("SELECT 1")
    assert lib.db.version == v  # (nothing written: what's counted stays good)
    with lib.db.write() as c:
        c.execute("UPDATE folders SET added=2")
    assert lib.db.version == v + 1


def test_a_query_left_half_read_doesnt_hold_the_index_as_it_was(lib):
    with lib.db.write() as c:
        c.executemany("INSERT INTO folders (path, added) VALUES (?, 1)", [(f"X:/{n}",) for n in range(500)])
    with lib.db.read() as c:
        left = c.execute("SELECT * FROM folders")
        left.fetchone()
    with lib.db.write() as d:
        d.execute("DELETE FROM folders")
    for _ in range(3):
        with lib.db.read() as c:
            assert c.execute("SELECT COUNT(*) FROM folders").fetchone()[0] == 0
    with pytest.raises(sqlite3.ProgrammingError):
        left.fetchone()


def test_a_write_that_fails_leaves_nothing_behind(lib):
    with pytest.raises(ValueError):
        with lib.db.write() as c:
            c.execute("INSERT INTO folders (path, added) VALUES ('X:/a', 1)")
            raise ValueError
    with lib.db.read() as c:
        assert not c.in_transaction and c.execute("SELECT COUNT(*) FROM folders").fetchone()[0] == 0
    kept = list(lib.db._kept)
    with pytest.raises(sqlite3.OperationalError):  # an error of the index's own: none of them is trusted any more
        with lib.db.read() as c:
            c.execute("SELECT * FROM nowhere")
    assert kept and not lib.db._kept
    with lib.db.read() as c:
        assert c.execute("SELECT 1").fetchone()[0] == 1


def test_many_at_once(lib):
    wrong = []

    def work(n):
        try:
            for i in range(40):
                with lib.db.write() as c:
                    c.execute("INSERT INTO folders (path, added) VALUES (?, 1)", (f"X:/{n}/{i}",))
                with lib.db.read() as c:
                    assert c.execute("SELECT COUNT(*) FROM folders WHERE path LIKE ?", (f"X:/{n}/%",)).fetchone()[0] == i + 1
        except BaseException as ex:
            wrong.append(ex)
    ts = [threading.Thread(target=work, args=(n,)) for n in range(12)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not wrong and len(lib.db._kept) <= dbm.KEPT
    with lib.db.read() as c:
        assert c.execute("SELECT COUNT(*) FROM folders").fetchone()[0] == 480


def test_the_file_is_kept_up_to_date_and_let_go(lib, tmp_path, monkeypatch):
    lib.db.close()
    lib.db._closed = False
    monkeypatch.setattr(dbm, "TIDY", 0.1)
    monkeypatch.setattr(dbm, "UNUSED", 1.0)

    def alone() -> int:  # what a copy of the file by itself has
        copy = tmp_path / "copy.db"
        copy.write_bytes((tmp_path / "data" / "library.db").read_bytes())
        c = sqlite3.connect(copy)
        try:
            return c.execute("SELECT COUNT(*) FROM folders").fetchone()[0]
        finally:
            c.close()
    with lib.db.write() as c:
        c.execute("INSERT INTO folders (path, added) VALUES ('X:/a', 1)")
    end = time.time() + 5
    while alone() != 1 and time.time() < end:
        time.sleep(0.05)
    assert alone() == 1
    while lib.db._kept and time.time() < end:
        time.sleep(0.05)
    os.rename(tmp_path / "data" / "library.db", tmp_path / "data" / "elsewhere.db")  # (Windows refuses while anything has it open)
    os.rename(tmp_path / "data" / "elsewhere.db", tmp_path / "data" / "library.db")
    with lib.db.write() as c:
        c.execute("INSERT INTO folders (path, added) VALUES ('X:/b', 1)")
    lib.stop()
    assert not lib.db._kept
    with lib.db.read() as c:  # (a thread that isn't done yet still can)
        assert c.execute("SELECT COUNT(*) FROM folders").fetchone()[0] == 2
    assert not lib.db._kept


def test_a_tag_is_only_weighed_where_it_can_matter(lib, media, monkeypatch):
    image(media / "a.png")
    add(lib, media)
    i = files(lib)["a.png"]["id"]
    mia = lib.character_save(None, "Mia Vale", rules=[{"kind": "tag", "value": "Mia"}, {"kind": "word", "value": "Mia Vale"}])
    for n in range(5):
        lib.character_save(None, f"Other {n}", rules=[{"kind": "lora", "value": f"other_{n}"}])

    def theirs() -> dict:
        with lib.db.read() as c:
            return dict(c.execute("SELECT character_id, state FROM file_characters WHERE file_id=?", (i,)).fetchall())
    seen = []
    real = chars.match_file
    monkeypatch.setattr(chars, "match_file", lambda c, f, rules=None: (seen.append(len(rules or [])), real(c, f, rules))[1])
    bulk.apply(lib.db, [i], "tag", ["sunset"])
    assert seen == [0] and theirs() == {}
    for tag in ("MIA", "vale_mia"):  # a tag rule in any capitals, its name in any order
        r = bulk.apply(lib.db, [i], "tag", [tag])
        assert list(theirs()) == [mia], tag
        fileops.undo(lib.db, r["op"])
        assert theirs() == {}, tag
    bulk.apply(lib.db, [i], "tag", ["mia"])
    bulk.apply(lib.db, [i], "untag", ["mia"])
    assert theirs() == {} and max(seen) < 5


def test_what_the_extension_took_back_isnt_filed_twice(tmp_path, monkeypatch):
    ml, dl = tmp_path / "ml", tmp_path / "dl"
    ml.mkdir(), dl.mkdir()
    note = dl / ("one" + recipes.SUFFIX)
    note.write_text("{}", encoding="utf-8")

    async def slow(note_, ffmpeg):
        note.unlink()  # (the extension, while the picture is fetched)
        return {"title": "One", "source": {}}, None
    monkeypatch.setattr(recipes, "read_note", lambda p: {"page": ""})
    monkeypatch.setattr(recipes, "_from_note", slow)
    assert recipes.pickup(str(ml), str(dl)) == [] and not (ml / "recipes").exists()
    card = dl / ("two" + charfiles.SUFFIX)
    card.write_text("{}", encoding="utf-8")

    def read(p):
        card.unlink()
        return {"character": {"name": "Mia"}, "picture": None}
    monkeypatch.setattr(charfiles, "read", read)
    assert charfiles.pickup(str(ml), str(dl)) == 0
