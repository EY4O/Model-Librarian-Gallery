"""What's done while something is Private and out of sight: it can be undone, says nothing of it, and loses nothing of it;
and a Private folder renamed in Explorer stays Private whatever else is in it."""
import json
import os
import shutil
import threading

import pytest

from conftest import image
from mlgallery import credits, edit, fileops, folders, inuse, libraries, private, scan, search, tags
from test_libraries import home, ids_by_name, marked_source, open_lib, scan_all  # noqa: F401
from test_private import H, MARK, names, on, one, shown, world  # noqa: F401
from test_scan import scan_now
from test_tags import some  # noqa: F401


def ask(lib, *reqs) -> list:
    """[(method, address, what's sent)] in order, each a value or a function of the answers so far -> [(status, answer)]."""
    out = []

    async def go(c):
        for method, path, body in reqs:
            r = await c.request(method, path(out) if callable(path) else path, json=body, headers=H)
            out.append((r.status, await r.json()))
    on(lib, go)
    return out


def back(n: int):
    """Undo of the step the n-th answer gave."""
    return "POST", lambda out: f"/api/ops/{out[n][1]['op']}/undo", {}


def kept(lib, table: str) -> list:
    with lib.db.read() as c:
        return sorted(tuple(r) for r in c.execute(f"SELECT * FROM {table}"))


# ---------------------------------------------------------------- undone where it's out of sight
def test_a_tag_an_artist_or_an_album_gone_everywhere_comes_back(lib, world):  # noqa: F811
    ids = world["ids"]
    with lib.db.write() as c:
        credits.set_user(c, ids[8], artist="Plain Artist")
        credits.resolve(c, [ids[8]])
        artist = c.execute("SELECT id FROM artists WHERE name='Plain Artist'").fetchone()[0]
    for method, path, body, table in (("POST", "/api/tags/change", {"names": ["plain tag"]}, "file_tags"), ("DELETE", f"/api/albums/{world['plain']}", {}, "album_files"),
                                      ("DELETE", f"/api/artists/{artist}", {}, "credits")):
        was = kept(lib, table)
        did, ops, undone = ask(lib, (method, path, body), ("GET", "/api/ops", None), back(0))
        assert did[0] == undone[0] == 200 and MARK not in json.dumps([did, ops, undone]).lower()
        assert ops[1]["ops"][0]["id"] == did[1]["op"] and ops[1]["ops"][0]["undoable"] and "lain" in ops[1]["ops"][0]["summary"]  # (the step Ctrl+Z takes)
        assert len(kept(lib, table)) == len(was), path
    assert one(lib, "SELECT artist FROM credits WHERE src='user' AND file_id=?", ids[8])[0] == "Plain Artist"


def test_duplicates_offered_again_and_not(lib, world):  # noqa: F811
    ids = world["ids"]
    lib.duplicates_keep([ids[5], ids[6]])
    lib.duplicates_keep([ids[1], ids[2]])
    r = ask(lib, ("POST", "/api/duplicates/unkeep", {}), back(0))
    assert r[1][0] == 200 and one(lib, "SELECT COUNT(*) FROM dupes_kept") == (2,)


def test_put_into_what_is_private_and_taken_out_again(lib, world):  # noqa: F811
    ids = world["ids"]
    r = ask(lib, ("POST", f"/api/file/{ids[2]}/tags", {"add": ["zebra tag"]}), ("GET", "/api/ops", None))
    assert r[0] == (200, {"tags": []}) and "plain-2.png" not in shown(lib)
    top = r[1][1]["ops"][0]
    assert top["summary"] == "Changed tags" and MARK not in json.dumps(r).lower()
    r = ask(lib, ("POST", f"/api/ops/{top['id']}/undo", {}), ("POST", "/api/ops/bulk", {"selection": [ids[4]], "action": "album", "value": "zebra album / inner"}), back(1),
            ("POST", "/api/ops/move", {"selection": [ids[3]], "folder": world["a"], "sub": "zebra-dir"}), back(3))
    assert [x[0] for x in r] == [200] * 5 and [r[n][1]["what"] for n in (0, 2, 4)] == ["Changed tags", "Changed what's in an album", "Moved files"]
    assert {"plain-2.png", "plain-3.png", "plain-4.png"} <= set(shown(lib))


def test_not_for_long_nor_what_was_done_while_it_showed(lib, world):  # noqa: F811
    ids = world["ids"]
    op = ask(lib, ("POST", "/api/ops/bulk", {"selection": [ids[3]], "action": "tag", "value": "zebra tag"}))[0][1]["op"]
    with lib.db.write() as c:
        c.execute("UPDATE ops SET at=at-? WHERE id=?", (private.JUST_NOW + 1, op))
    lib.set_tags(ids[5], ["other"])  # (shown, or before it was Private)
    last = one(lib, "SELECT MAX(id) FROM ops")[0]
    r = ask(lib, ("POST", f"/api/ops/{op}/undo", {}), ("POST", f"/api/ops/{last}/undo", {}), ("GET", "/api/ops", None))
    assert r[0][0] == r[1][0] == 404 and not {op, last} & {o["id"] for o in r[2][1]["ops"]}
    fileops.undo(lib.db, op)


def test_a_word_in_it_hides_no_step(lib, world):  # noqa: F811
    image(world["media"] / "open" / "Work" / "w.png", seed=50)
    scan_now(lib, world["a"])
    private.change(lib, "folder", True, folder=world["a"], rel="Work")
    r = ask(lib, ("POST", "/api/ops/bulk", {"selection": [world["ids"][1]], "action": "tag", "value": "work in progress"}), ("GET", "/api/ops", None), back(0))
    assert r[1][1]["ops"][0]["id"] == r[0][1]["op"] and r[1][1]["ops"][0]["summary"] == "Changed tags" and r[2][0] == 200


# ---------------------------------------------------------------- nothing of it lost, or said
def test_reviewed_again_only_whats_seen(lib, world):  # noqa: F811
    with lib.db.write() as c:
        c.executemany("INSERT INTO reviewed VALUES (?, 1)", [(world["ids"][n],) for n in (1, 5, 6, 7, 8)])
    r = ask(lib, ("POST", "/api/sort/reset", {"sort": "newest"}))
    assert r[0][0] == 200 and {x[0] for x in kept(lib, "reviewed")} == {world["ids"][n] for n in (5, 6, 7, 8)}


def test_the_originals_of_private_edits_stay(lib, world, monkeypatch):  # noqa: F811
    def gone(p, wait=None):
        (shutil.rmtree if os.path.isdir(p) else os.remove)(p)
    monkeypatch.setattr(inuse, "recycle", gone)
    ids = world["ids"]
    mine, open_one = edit.apply(lib.db, ids[5], rotate=90)["op"], edit.apply(lib.db, ids[1], rotate=90)["op"]
    fileops.trash(lib.db, [ids[4]])
    r = ask(lib, ("POST", "/api/ops/empty", {}))[0][1]
    assert (r["emptied"], r["backups"], r["failed"]) == (1, 1, [])
    fileops.undo(lib.db, mine)
    with pytest.raises(fileops.OpError):
        fileops.undo(lib.db, open_one)
    edit.apply(lib.db, ids[5], rotate=90)  # shown: all of it goes
    assert fileops.empty(lib.db)["backups"] == 1 and not os.path.isdir(world["media"] / "open" / fileops.TRASH / "edits")


def test_answers_count_and_name_only_whats_seen(lib, world):  # noqa: F811
    r = ask(lib, ("POST", f"/api/albums/{world['plain']}", {"name": "plain album 2"}), ("POST", "/api/tags/change", {"names": ["plain tag"], "to": "other"}),
            ("POST", "/api/albums", {"name": "zebra album / another"}))
    assert (r[0][1]["n"], r[0][1]["latest"], r[1][1]["count"], r[2][0]) == (1, world["ids"][1], 1, 200)
    with lib.db.write() as c:
        c.execute("DELETE FROM folders WHERE id=?", (world["a"],))
    r = ask(lib, ("POST", "/api/folders", {"path": str(world["media"])}))
    assert "overlaps" in r[0][1]["error"] and MARK not in r[0][1]["error"]
    with pytest.raises(ValueError, match="zebra-lib"):
        lib.add_folder(str(world["media"]))


def test_an_export_that_began_while_it_showed(lib, world, tmp_path):  # noqa: F811
    lib.private_shown = True

    async def go(c):
        os.remove(world["media"] / "open" / "zebra-5.png")
        r = await c.post("/api/export", json={"selection": [world["ids"][5]], "dest": str(tmp_path / "to")}, headers=H)
        assert r.status == 200
        while (st := await (await c.get("/api/export", headers=H)).json())["state"] == "running":
            pass
        assert st["failed"][0]["name"] == "zebra-5.png"
        lib.private_shown = False
        assert (await (await c.get("/api/export", headers=H)).json())["failed"][0]["name"] == "A file"
    on(lib, go)


# ---------------------------------------------------------------- its folder renamed in Explorer, with more in it
@pytest.mark.parametrize("new", ["a-new.png", "zz-new.png"])
def test_renamed_with_a_new_picture_in_it(lib, world, new):  # noqa: F811
    top = world["media"] / "open"
    os.rename(top / "zebra-dir", top / "holiday")
    image(top / "holiday" / new, seed=77)
    scan_now(lib, world["a"])
    assert not {"zebra-7.png", new} & set(shown(lib)) and ("folder", "holiday") in names(lib)


def test_renamed_and_the_new_picture_seen_first(lib, world):  # noqa: F811
    top = world["media"] / "open"
    os.rename(top / "zebra-dir", top / "holiday")
    image(top / "holiday" / "deep" / "z-new.png", seed=77)
    at = next(f for f in lib.folders() if f["id"] == world["a"])
    scan.index_files(lib.db, at, ["holiday/deep/z-new.png"])
    scan.index_files(lib.db, at, ["holiday/deep/zebra-7.png", "zebra-dir/deep/zebra-7.png"])
    assert not {"zebra-7.png", "z-new.png"} & set(shown(lib))


def test_a_whole_library_folder_renamed_and_added_again(lib, world):  # noqa: F811
    os.rename(world["media"] / "zebra-lib", world["media"] / "called something else")
    scan_now(lib, world["b"])
    scan_now(lib, lib.add_folder(str(world["media"] / "called something else"))["id"])
    assert "zebra-8.png" not in shown(lib) and "plain-1.png" in shown(lib)


@pytest.mark.parametrize("made", ["before", "while it was looked through"])
def test_put_in_a_folder_that_was_there_already(lib, world, made):  # noqa: F811
    """(The Private folder's only picture, moved by hand into another folder: that one isn't Private.)"""
    top = world["media"] / "open"
    image(top / "beach" / "b.png", seed=60)
    scan_now(lib, world["a"])
    if made != "before":  # (known since it was made, a moment after that scan began: see scan._visit)
        with lib.db.write() as c:
            c.execute("UPDATE files SET first_seen=last_seen+0.001 WHERE name='b.png'")
    os.makedirs(top / "beach" / "deep")
    os.rename(top / "zebra-dir" / "deep" / "zebra-7.png", top / "beach" / "deep" / "zebra-7.png")
    shutil.rmtree(top / "zebra-dir")
    scan_now(lib, world["a"])
    assert "b.png" in shown(lib) and ("folder", "beach") not in names(lib)


def test_renamed_and_an_older_picture_put_in_it(lib, world):  # noqa: F811
    top = world["media"] / "open"
    for n in (1, 2):
        image(top / "zebra-dir" / f"zebra-1{n}.png", seed=70 + n)
    scan_now(lib, world["a"])
    os.rename(top / "zebra-dir", top / "holiday")
    os.rename(top / "plain-1.png", top / "holiday" / "a-plain-1.png")
    scan_now(lib, world["a"])
    assert not any(n.startswith("zebra") for n in shown(lib)) and ("folder", "holiday") in names(lib)


# ---------------------------------------------------------------- what Model Librarian is told, and another library
def test_the_counts_dont_wait(lib, world, tmp_path, monkeypatch):  # noqa: F811
    ml = tmp_path / "ml"
    ml.mkdir()
    monkeypatch.setattr(lib.models, "data_dir", lambda: str(ml))
    for r in private.listing(lib):
        private.change(lib, r["kind"], False, name=r["path"] or r["name"])
    monkeypatch.setattr(lib.meta, "pending", lambda: 0)
    said = lambda: MARK in (ml / "gallery_use.json").read_text()  # noqa: E731
    assert lib.use.write() and said()
    monkeypatch.setattr(lib.meta, "pending", lambda: 5)  # (new pictures are being read)
    private.change(lib, "folder", True, folder=world["b"], rel="")
    private.change(lib, "folder", True, folder=world["a"], rel="zebra-dir")
    for n in (5, 6):
        lib.set_tags(world["ids"][n], ["kept to myself"])
    private.change(lib, "tag", True, name="kept to myself")
    assert lib.use.write() and not said() and not lib.use.write()
    # one more tagged so: written though it was a moment ago
    stop, done, write = threading.Event(), threading.Event(), lib.use.write
    monkeypatch.setattr(lib.use, "write", lambda: (write(), done.set())[0])
    lib.use._at = __import__("time").monotonic()
    t = threading.Thread(target=lib.use.loop, args=(stop,), daemon=True)
    t.start()
    lib.set_tags(world["ids"][1], ["kept to myself"])
    lib.use.wake.set()
    try:
        assert done.wait(10)
    finally:
        stop.set()
        lib.use.wake.set()
        t.join(10)
    assert json.loads((ml / "gallery_use.json").read_text())["models"]["checkpoint"]["plainmodel"]["n"] == 3


def test_switched_off_while_the_file_is_in_use(lib, world, tmp_path, monkeypatch):  # noqa: F811
    ml = tmp_path / "ml"
    ml.mkdir()
    monkeypatch.setattr(lib.models, "data_dir", lambda: str(ml))
    monkeypatch.setattr(lib.meta, "pending", lambda: 0)
    assert lib.use.write()
    monkeypatch.setattr(lib.models, "data_dir", lambda: None)
    lib.settings.update({"model_use": False})
    remove = fileops.remove
    monkeypatch.setattr(fileops, "remove", lambda p: (_ for _ in ()).throw(PermissionError(p)) if p.startswith(str(ml)) else remove(p))
    lib.use.write()
    assert (ml / "gallery_use.json").exists()
    monkeypatch.setattr(fileops, "remove", remove)
    lib.use.write()
    assert not (ml / "gallery_use.json").exists() and not os.listdir(os.path.dirname(lib.use._part()))


def test_brought_to_another_library_it_stays_private(tmp_path, home):  # noqa: F811
    src, media = marked_source(tmp_path)
    private.change(src, "tag", True, name="dusk")
    private.change(src, "album", True, name="Lighthouses")
    with src.db.write() as c:
        private.add(c, "tag", "not brought")
    root = tmp_path / "Drive" / "Gen"
    shutil.copytree(media, root)
    libraries.create(str(root), bring_from={"data": src.data_dir, "name": "this PC's library"})
    lib = open_lib(root)
    scan_all(lib)
    libraries.bring_when_scanned(lib, str(root))
    assert lib.db.private and names(lib) == {("tag", "dusk"), ("album", "Lighthouses")} and shown(lib) == ["2.png"]
    fileops.undo(lib.db, one(lib, "SELECT id FROM ops WHERE kind='carry'")[0])
    assert not lib.db.private and len(ids_by_name(lib)) == 3


# ---------------------------------------------------------------- tags
def test_a_rename_from_before_takes_its_rule_back(lib, some):  # noqa: F811
    cid = lib.character_save(None, "Dusk", rules=[{"kind": "tag", "value": "dusk"}])
    op = tags.change(lib.db, ["dusk"], "evening")["op"]
    with lib.db.write() as c:  # (as 1.42.0 to 1.44.0 wrote it)
        data = json.loads(c.execute("SELECT data FROM ops WHERE id=?", (op,)).fetchone()[0])
        data["rules"] = [[cid, c.execute("SELECT id FROM character_rules WHERE value='evening'").fetchone()[0]]]
        c.execute("UPDATE ops SET data=? WHERE id=?", (json.dumps(data), op))
    fileops.undo(lib.db, op)
    with lib.db.read() as c:
        assert [r[0] for r in c.execute("SELECT value FROM character_rules WHERE character_id=?", (cid,))] == ["dusk"]


@pytest.mark.parametrize("q, n", [('24" tag:dusk', 1), ('foo"bar tag:dusk', 1), ('note:"see tag:dusk"', 0), ('-"tag:dusk"', 0), ('("tag:dusk" OR tag:dusk)', 1),
                                  ('-tag:"dusk" x', 1), ('"tag:dusk', 0)])
def test_filters_are_those_the_search_sees(q, n):
    assert len(search.filters(search.TAG_FILTER, q)) == n
