"""The edge cases a bug hunt found: names Windows folds, records in the Trash that hold a name, undo that
can't finish, search with only words left out, very big characters, and requests that make no sense."""
import os
import time

import pytest

from conftest import image
from mlgallery import eagle, fileops, scan
from test_eagle import make_eagle
from test_meta import q
from test_server import H, run


def setup(lib, tmp_path, n=4):
    a, b = tmp_path / "A", tmp_path / "B"
    for i in range(n):
        image(a / f"f{i}.png", (64, 64), seed=i)
    b.mkdir()
    fa, fb = lib.add_folder(str(a))["id"], lib.add_folder(str(b))["id"]
    rescan(lib)
    return a, b, fa, fb, {r["name"]: r["id"] for r in lib.files()["items"]}


def rescan(lib):
    for f in lib.folders():
        scan.scan_folder(lib.db, f)


def rel(lib, fid):
    with lib.db.read() as c:
        return dict(c.execute("SELECT folder_id, rel, missing FROM files WHERE id=?", (fid,)).fetchone())


# ---------------------------------------------------------------- moves
def test_a_move_stores_the_folder_names_the_disk_has(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    (b / "sorted").mkdir()
    lib.mark(ids["f0.png"], rating=5)
    fileops.move(lib.db, [ids["f0.png"]], fb, "SORTED")  # Windows doesn't mind the case; the index would
    fileops.move(lib.db, [ids["f1.png"]], fb, "new. ")  # nor trailing dots and spaces, which it drops
    assert rel(lib, ids["f0.png"])["rel"] == "sorted/f0.png" and rel(lib, ids["f1.png"])["rel"] == "new/f1.png"
    assert (b / "new" / "f1.png").exists()
    rescan(lib)  # what every start does: nothing goes missing, nothing comes back as new
    assert rel(lib, ids["f0.png"])["missing"] == 0 and lib.info(ids["f0.png"])["rating"] == 5
    assert lib.files()["total"] == 4


def test_a_name_held_in_the_trash_is_taken(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    image(b / "f0.png", (64, 64), seed=99)
    rescan(lib)
    other = next(r["id"] for r in lib.files(folder=fb)["items"])
    fileops.trash(lib.db, [other])
    r = fileops.move(lib.db, [ids["f0.png"]], fb)  # B/f0.png is free on disk, but the Trash's record holds the name
    assert r["moved"] == 1 and not r["failed"] and rel(lib, ids["f0.png"])["rel"] == "f0 (2).png" and (b / "f0 (2).png").exists()
    assert fileops.restore(lib.db, [other])["restored"] == 1 and (b / "f0.png").exists()


def test_a_new_file_where_a_trashed_one_was(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    fid = ids["f1.png"]
    lib.mark(fid, rating=5)
    lib.set_tags(fid, add=["mine"])
    fileops.trash(lib.db, [fid])
    image(a / "f1.png", (80, 80), seed=77)  # a different picture saved under the same name
    rescan(lib)
    old = rel(lib, fid)
    assert old["missing"] == 2 and old["rel"] == "f1 (2).png"  # still in the Trash, with its rating and tag
    assert lib.info(fid)["rating"] == 5 and [t["name"] for t in lib.info(fid)["tags"]] == ["mine"]
    new = next(r for r in lib.files()["items"] if r["name"] == "f1.png")
    assert new["id"] != fid and not new["rating"]
    assert lib.status()["trash"] == 1
    fileops.restore(lib.db, [fid])  # put back beside the new one
    assert (a / "f1 (2).png").exists() and (a / "f1.png").exists() and rel(lib, fid)["missing"] == 0


def test_a_copy_across_drives_whose_original_stays_leaves_no_second_copy(lib, tmp_path, monkeypatch):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    monkeypatch.setattr(fileops, "_same_drive", lambda x, y: False)
    real = os.remove

    def busy(p):
        if os.path.normcase(str(p)) == os.path.normcase(str(a / "f3.png")):
            raise PermissionError(32, "in use", str(p))
        real(p)
    monkeypatch.setattr(fileops.os, "remove", busy)
    r = fileops.move(lib.db, [ids["f3.png"]], fb)
    assert r["moved"] == 0 and r["failed"] and (a / "f3.png").exists() and not (b / "f3.png").exists()


# ---------------------------------------------------------------- undo
def test_an_undo_that_cant_finish_can_be_tried_again(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    r = fileops.move(lib.db, [ids["f2.png"]], fb)
    image(a / "f2.png", (64, 64), seed=55)  # something took the old name
    with pytest.raises(fileops.OpError, match="Nothing could be undone"):
        fileops.undo(lib.db, r["op"])
    assert next(o for o in fileops.history(lib.db) if o["id"] == r["op"])["undoable"]
    os.remove(a / "f2.png")
    assert fileops.undo(lib.db, r["op"])["undone"] == 1 and (a / "f2.png").exists()


def test_undoing_an_emptied_trash_step_says_so(lib, tmp_path, monkeypatch):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    r = fileops.trash(lib.db, [ids["f0.png"]])
    import send2trash
    monkeypatch.setattr(send2trash, "send2trash", lambda p: os.remove(p))  # a stand-in: never your Recycle Bin
    fileops.empty(lib.db)
    with pytest.raises(fileops.OpError, match="emptied"):
        fileops.undo(lib.db, r["op"])


def test_search_follows_names_that_change(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    image(b / "f0.png", (64, 64), seed=99)
    rescan(lib)
    r = fileops.move(lib.db, [ids["f0.png"]], fb)  # becomes "f0 (2).png"
    assert ids["f0.png"] in [x["id"] for x in lib.files(q="2")["items"]]
    fileops.undo(lib.db, r["op"])
    assert ids["f0.png"] not in [x["id"] for x in lib.files(q="2")["items"]]


def test_eagle_undo_puts_a_twice_changed_note_back(lib, tmp_path):
    media = tmp_path / "media"
    pic = image(media / "one.png", (64, 64), seed=1)
    f = lib.add_folder(str(media))
    scan.scan_folder(lib.db, f)
    fid = lib.files()["items"][0]["id"]
    eag = make_eagle(tmp_path / "eagle", [{"id": "N1", "file": "a.png", "src": pic, "note": "first note"},
                                          {"id": "N2", "file": "b.png", "src": pic, "note": "second note"}])
    r = eagle.apply_import(lib.db, eagle.plan_import(lib.db, str(eag)))
    fileops.undo(lib.db, r["op"])
    assert lib.info(fid)["note"] is None


# ---------------------------------------------------------------- search
def test_words_left_out_anywhere_in_the_search(lib, media):
    for n in ("lighthouse.png", "forest.png", "lighthouse forest.png"):
        image(media / n, seed=len(n))
    f = lib.add_folder(str(media))
    scan.scan_folder(lib.db, f)  # names are found before any metadata is read
    assert q(lib, "lighthouse") == ["lighthouse forest.png", "lighthouse.png"]
    assert q(lib, "lighthouse -forest") == q(lib, "-forest lighthouse") == ["lighthouse.png"]
    assert q(lib, "-forest") == ["lighthouse.png"]
    lib.set_tags(lib.files(q="forest")["items"][0]["id"], add=["green"])
    assert len(q(lib, "-tag:green")) == 2 and len(q(lib, "tag:green")) == 1


def test_values_that_cant_be_read_match_nothing(lib, media):
    image(media / "x.png")
    scan.scan_folder(lib.db, lib.add_folder(str(media)))
    for bad in ("rating:-3", "rating:5-", "steps:abc", "seed:99999999999999999999", "steps:>=99999999999999999999",
                "size:99999999999x2", "date:0000-01", "date:9999-12", "date:0001-01", "date:99999999d"):
        assert q(lib, bad) == [], bad  # and no error
    assert lib.days(q="seed:99999999999999999999") == []


# ---------------------------------------------------------------- big characters
def test_a_character_in_more_files_than_an_in_list_takes(lib, tmp_path):
    n = 33000
    now = time.time()
    with lib.db.write() as c:
        fid = c.execute("INSERT INTO folders (path, added) VALUES (?, ?)", (str(tmp_path), now)).lastrowid
        c.executemany("INSERT INTO files (folder_id, rel, name, ext, kind, size, mtime, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?)",
                      [(fid, f"{i}.png", f"{i}.png", ".png", "image", 1, now, now, now) for i in range(n)])
        c.executemany("INSERT INTO prompt_tags (file_id, tag) VALUES (?, 'glow')", [(i,) for i in range(1, n + 1)])
    cid = lib.character_save(None, "Glow", [], [{"kind": "tag", "value": "glow"}])
    assert lib.character(cid)["rules"][0]["matches"] == n
    lib.character_review(cid, list(range(1, 11)), "reject")


# ---------------------------------------------------------------- requests that make no sense
def test_requests_that_make_no_sense_are_refused_not_crashed(lib, media):
    image(media / "x.png")
    scan.scan_folder(lib.db, lib.add_folder(str(media)))

    async def go(client):
        bad = [("delete", "/api/folders/abc", None), ("post", "/api/folders/abc/scan", None),
               ("post", "/api/ops/move", {"selection": [1], "folder": "abc"}),
               ("post", "/api/ops/bulk", {"selection": [1], "action": "rate", "value": [3]}),
               ("post", "/api/ops/bulk", {"selection": [1], "action": "album", "value": ["x"]}),
               ("post", "/api/ops/bulk", {"selection": [1], "action": "tag", "value": [["x"]]}),
               ("post", "/api/ops/bulk", {"selection": [2 ** 70], "action": "rate", "value": 3}),
               ("post", "/api/ops/99999999999999999999999/undo", None),
               ("get", "/api/files?offset=99999999999999999999999", None),
               ("post", "/api/characters/1/review", {"files": [987654], "verdict": "confirm"}),
               ("post", "/api/albums", {"name": ["x"]}),
               ("post", "/api/file/1/note", {"note": {"x": 1}})]
        out = []
        for method, path, body in bad:
            r = await getattr(client, method)(path, headers=H, json=body)
            out.append((path, r.status))
        return out
    for path, status in run(lib, go):
        assert 400 <= status < 500, (path, status)


def test_settings_that_cant_work_are_refused(lib, tmp_path):
    png = image(tmp_path / "only_one.png")

    async def go(client):
        out = {}
        for body in ({"ffmpeg": str(tmp_path / "nope.exe")}, {"ffmpeg": str(png)}, {"comfy_url": "not a url"},
                     {"ml_data": str(tmp_path / "nope")}, {"comfy_url": "127.0.0.1:8199"}):
            r = await client.post("/api/settings", headers=H, json=body)
            out[next(iter(body.values()))] = (r.status, (await r.json()).get("settings", {}).get("comfy_url"))
        return out
    out = run(lib, go)
    assert [s for s, _ in out.values()] == [422, 422, 422, 422, 200]
    assert out["127.0.0.1:8199"][1] == "http://127.0.0.1:8199"  # no scheme: http:// is meant


def test_folder_and_album_icons_and_colours(lib, media):
    image(media / "x.png")
    f = lib.add_folder(str(media))
    al = lib.album_save(None, "Picks")

    async def go(client):
        out = []
        for path, body in ((f"/api/folders/{f['id']}/look", {"icon": "svg:sparkle", "color": "#A78BFA"}),
                           (f"/api/albums/{al['id']}/look", {"icon": "e:🦊"}),
                           (f"/api/albums/{al['id']}/look", {"icon": "n:12", "color": None}),
                           (f"/api/folders/{f['id']}/look", {"icon": "<svg onload=x>"}),
                           (f"/api/folders/{f['id']}/look", {"color": "red"}),
                           ("/api/folders/999/look", {"icon": "svg:star"})):
            out.append((await client.post(path, headers=H, json=body)).status)
        return out
    assert run(lib, go) == [200, 200, 200, 422, 422, 404]
    assert {k: lib.folders()[0][k] for k in ("icon", "color")} == {"icon": "svg:sparkle", "color": "#a78bfa"}
    assert {k: lib.albums()[0][k] for k in ("icon", "color")} == {"icon": "n:12", "color": None}


# ---------------------------------------------------------------- found in the 1.9 QA pass
def _two(lib, media):
    from test_photos import folder
    for i in range(2):
        image(media / f"u{i}.png", seed=i)
    f = folder(lib, media)
    scan.scan_folder(lib.db, f)
    return f, [r["id"] for r in lib.files()["items"]]


def test_undo_leaves_out_files_gone_from_the_index(lib, media):
    from mlgallery import bulk
    f, ids = _two(lib, media)
    for action, value in (("rate", 4), ("tag", "dusk"), ("album", "Gone"), ("artist", "Ren")):
        r = bulk.apply(lib.db, ids, action, value)
        with lib.db.write() as c:  # as if one had been emptied from the Trash since
            c.execute("DELETE FROM files WHERE id=?", (ids[0],))
        assert fileops.undo(lib.db, r["op"])["undone"] >= 1, action  # (the other put back; no crash)
        scan.scan_folder(lib.db, f)
        ids = [r["id"] for r in lib.files()["items"]]


def test_undoing_a_move_after_its_folder_left_the_library(lib, media, tmp_path):
    from test_photos import folder
    f, ids = _two(lib, media)
    other = tmp_path / "other"
    other.mkdir()
    g = folder(lib, other)
    r = fileops.move(lib.db, ids[:1], g["id"], "")
    lib.remove_folder(f["id"])
    with pytest.raises(fileops.OpError):  # (said, not a crash: there's nowhere to put it back)
        fileops.undo(lib.db, r["op"])


def test_to_review_shows_each_characters_own(lib):
    with lib.db.write() as c:
        c.execute("INSERT INTO folders (id, path, added, online) VALUES (1, 'X:/none', 0, 1)")
        for i in range(30):
            c.execute("INSERT INTO files (id, folder_id, rel, name, ext, kind, size, mtime, shot, missing, first_seen, last_seen) VALUES (?, 1, ?, ?, '.png', 'image', 1, ?, ?, 0, 0, 0)",
                      (i + 1, f"f{i}.png", f"f{i}.png", i, i))
        a = c.execute("INSERT INTO characters (name) VALUES ('Aurelia')").lastrowid
        z = c.execute("INSERT INTO characters (name) VALUES ('Zed')").lastrowid
        for i in range(25):
            c.execute("INSERT INTO file_characters (file_id, character_id, state, source, at) VALUES (?, ?, 'review', 'tag', 0)", (i + 1, a))
        for i in range(25, 30):
            c.execute("INSERT INTO file_characters (file_id, character_id, state, source, at) VALUES (?, ?, 'review', 'tag', 0)", (i + 1, z))
    q = lib.review_queue(limit=10)
    assert [r["character"] for r in q].count("Aurelia") == 10 and [r["character"] for r in q].count("Zed") == 5  # (Zed isn't crowded out)
    assert q[0]["file_id"] == 25  # (newest first)
    assert lib.review_counts() == {a: 25, z: 5}


def test_a_library_from_a_newer_gallery_isnt_opened(tmp_path):
    import sqlite3
    from mlgallery.db import MIGRATIONS, Database, NewerLibrary
    Database(str(tmp_path / "library.db"))
    c = sqlite3.connect(str(tmp_path / "library.db"))
    c.execute(f"PRAGMA user_version={len(MIGRATIONS) + 1}")
    c.commit()
    c.close()
    with pytest.raises(NewerLibrary, match="github.com/EY4O/Model-Librarian-Gallery/releases"):  # (it can't open: Settings can't either)
        Database(str(tmp_path / "library.db"))


def test_a_statistics_range_is_whole_days():
    from mlgallery import stats
    t = time.localtime(stats._midnight(0))
    assert (t.tm_hour, t.tm_min, t.tm_sec) == (0, 0, 0) and stats._midnight(0) <= time.time() < stats._midnight(0) + 86400 + 3600
    assert round((stats._midnight(0) - stats._midnight(6)) / 86400) == 6


# ---------------------------------------------------------------- an audit (1.23.1)
def _rows(lib):
    with lib.db.read() as c:
        return sorted((r["rel"], r["missing"]) for r in c.execute("SELECT rel, missing FROM files"))


@pytest.mark.parametrize("how", ["rescan", "watcher"])
def test_a_rename_only_in_capitals_keeps_the_record(lib, tmp_path, how):
    root = tmp_path / "m"
    image(root / "sub" / "photo.png", (40, 40), seed=1)
    image(root / "sub" / "other.png", (40, 40), seed=2)
    f = lib.add_folder(str(root))
    scan.scan_folder(lib.db, f)
    ids = {r["name"]: r["id"] for r in lib.files()["items"]}
    lib.mark(ids["photo.png"], rating=5)

    def update(rels):
        if how == "rescan":
            scan.scan_folder(lib.db, f)
        else:  # what the watcher hands on: the old name and the new one
            scan.index_files(lib.db, f, rels)

    os.rename(root / "sub" / "photo.png", root / "sub" / "Photo.png")  # renamed in Explorer
    update(["sub/photo.png", "sub/Photo.png"])
    assert _rows(lib) == [("sub/Photo.png", 0), ("sub/other.png", 0)]
    assert lib.info(ids["photo.png"])["rating"] == 5
    os.rename(root / "sub", root / "Sub")  # and its folder
    update(["sub/Photo.png", "sub/other.png", "Sub/Photo.png", "Sub/other.png"])
    assert _rows(lib) == [("Sub/Photo.png", 0), ("Sub/other.png", 0)]
    assert lib.files()["total"] == 2 and lib.info(ids["photo.png"])["rating"] == 5
    scan.scan_folder(lib.db, f)  # and the next start finds nothing new
    assert _rows(lib) == [("Sub/Photo.png", 0), ("Sub/other.png", 0)]


def test_a_record_left_by_an_earlier_case_rename_is_marked_missing(lib, tmp_path):
    root = tmp_path / "m"
    image(root / "Photo.png", (40, 40), seed=1)
    f = lib.add_folder(str(root))
    scan.scan_folder(lib.db, f)
    with lib.db.write() as c:  # what 1.23.0 and before left: a second record under the old capitals
        c.execute("INSERT INTO files (folder_id, rel, name, ext, kind, size, mtime, fp, first_seen, last_seen)"
                  " SELECT folder_id, 'photo.png', 'photo.png', ext, kind, size, mtime, fp, first_seen, last_seen FROM files")
    scan.scan_folder(lib.db, f)
    assert _rows(lib) == [("Photo.png", 0), ("photo.png", 1)] and lib.files()["total"] == 1


def test_metadata_the_index_cant_hold_doesnt_stop_the_reader(lib, tmp_path):
    import json
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    root = tmp_path / "m"
    root.mkdir()
    cases = {  # writers that put a list or an object where text goes
        "swarm_list_prompt": {"sui_image_params": {"prompt": ["a cat", "a hat"], "model": "x.safetensors"}},
        "swarm_dict_model": {"sui_image_params": {"prompt": "a", "model": {"x": 1}}},
        "swarm_vae_list": {"sui_image_params": {"prompt": "a", "vae": ["v"]}},
        "fooocus_dict_prompt": {"Prompt": {"x": 1}, "Base Model": "m.safetensors"},
    }
    for i, (n, data) in enumerate(cases.items()):
        m = PngInfo()
        m.add_text("parameters", json.dumps(data))
        Image.new("RGB", (32, 32), (i, 0, 0)).save(root / f"{n}.png", pnginfo=m)
        os.utime(root / f"{n}.png", (time.time() - 100 + i,) * 2)
    image(root / "older.png", (32, 32), seed=9)  # read after them, newest first
    os.utime(root / "older.png", (time.time() - 1000,) * 2)
    f = lib.add_folder(str(root))
    scan.scan_folder(lib.db, f)
    lib.meta.start()
    try:
        deadline = time.time() + 20
        while lib.meta.pending() and time.time() < deadline:
            time.sleep(0.05)
    finally:
        lib.meta.stop()
    assert lib.meta.pending() == 0
    with lib.db.read() as c:
        meta = dict(c.execute("SELECT name, meta FROM files").fetchall())
    assert all(v != 0 for v in meta.values())  # each one read (or marked unreadable), the older one too
    assert q(lib, "hat") == ["swarm_list_prompt.png"]  # a prompt in parts is kept, joined


def _pngs(root):
    return sorted(os.path.relpath(os.path.join(dp, f), root).replace("\\", "/") for dp, _, fs in os.walk(root) for f in fs if f.endswith(".png"))


def test_a_file_in_the_trash_stays_with_its_trash_when_its_folder_moves_away(lib, tmp_path):
    from mlgallery import folders
    a, b = tmp_path / "A", tmp_path / "B"
    image(a / "sub" / "x0.png", seed=1)
    image(a / "sub" / "x1.png", seed=2)
    b.mkdir()
    fa, fb = lib.add_folder(str(a))["id"], lib.add_folder(str(b))["id"]
    rescan(lib)
    ids = {r["name"]: r["id"] for r in lib.files()["items"]}
    assert fileops.trash(lib.db, [ids["x0.png"]])["trashed"] == 1
    folders.move(lib.db, fa, "sub", fb, "")  # into the other library folder
    assert rel(lib, ids["x1.png"]) == {"folder_id": fb, "rel": "sub/x1.png", "missing": 0}
    assert rel(lib, ids["x0.png"])["folder_id"] == fa  # still A's: its file is in A's .mlg-trash
    r = fileops.restore(lib.db, [ids["x0.png"]])
    assert r["restored"] == 1 and r["failed"] == []
    assert (a / "sub" / "x0.png").exists() and rel(lib, ids["x0.png"]) == {"folder_id": fa, "rel": "sub/x0.png", "missing": 0}


def test_emptying_the_trash_leaves_a_drive_thats_not_there(lib, tmp_path, monkeypatch):
    import send2trash
    a, b, fa, fb, ids = setup(lib, tmp_path)
    fileops.trash(lib.db, [ids["f0.png"], ids["f1.png"]])
    with lib.db.write() as c:
        c.execute("UPDATE folders SET online=0 WHERE id=?", (fa,))  # unplugged
    monkeypatch.setattr(send2trash, "send2trash", lambda p: os.remove(p))  # (never this PC's Recycle Bin)
    r = fileops.empty(lib.db)
    assert r["emptied"] == 0 and len(r["failed"]) == 2
    with lib.db.read() as c:
        assert c.execute("SELECT COUNT(*) FROM files WHERE missing=2").fetchone()[0] == 2  # still in the Trash, to empty when it's back
    assert len([p for p in _pngs(a) if p.startswith(".mlg-trash/")]) == 2


@pytest.mark.parametrize("name", ["$stash", "Old.library", "@eaDir", "__pycache__", "a/.hidden"])
def test_nothing_is_moved_into_a_folder_the_gallery_leaves_out(lib, tmp_path, name):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    with pytest.raises(fileops.OpError):
        fileops.move(lib.db, [ids["f0.png"]], fa, name)
    assert (a / "f0.png").exists()


@pytest.mark.parametrize("name", ["Art.library", "@eadir", "System Volume Information"])
def test_no_folder_is_made_that_the_gallery_would_leave_out(name):
    from mlgallery import folders
    with pytest.raises(fileops.OpError):
        folders.check_name(name)


def test_a_cross_drive_move_never_replaces_a_file_saved_there_meanwhile(lib, tmp_path, monkeypatch):
    import shutil
    a, b, fa, fb, ids = setup(lib, tmp_path)
    monkeypatch.setattr(fileops, "_same_drive", lambda x, y: False)  # (a copy, as onto another drive)
    real = shutil.copy2

    def copy_while_comfy_saves(src, dst, **kw):
        out = real(src, dst, **kw)
        with open(b / "f0.png", "wb") as fh:  # a new generation, under the name the move picked
            fh.write(b"new picture")
        return out
    monkeypatch.setattr(fileops.shutil, "copy2", copy_while_comfy_saves)
    r = fileops.move(lib.db, [ids["f0.png"]], fb, "")
    assert (b / "f0.png").read_bytes() == b"new picture" and (a / "f0.png").exists()  # both kept
    assert not (b / "f0.png.mlg-part").exists() and r["moved"] == 0


def test_a_file_gone_before_the_index_knows_isnt_tried_again_and_again(lib, tmp_path):
    p = image(tmp_path / "m" / "gone.png", seed=1)
    f = lib.add_folder(str(tmp_path / "m"))
    scan.scan_folder(lib.db, f)
    os.remove(p)  # deleted while the Gallery was closed: no rescan yet
    v0 = lib.db.version
    lib.thumbs.start()
    try:
        time.sleep(1.5)
    finally:
        lib.thumbs.stop()
    assert lib.db.version - v0 <= 2  # (it spun before: hundreds of writes, each making every cached count stale)


def test_a_nul_in_a_search_is_just_left_out(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    assert q(lib, "f0\x00") == ["f0.png"]


def test_a_folder_too_big_for_the_trash_isnt_half_deleted(lib, tmp_path, monkeypatch):
    from mlgallery import folders
    image(tmp_path / "A" / "big" / "x0.png", seed=1)
    image(tmp_path / "A" / "big" / "x1.png", seed=2)
    lib.add_folder(str(tmp_path / "A"))
    rescan(lib)
    monkeypatch.setattr(fileops, "MAX_ITEMS", 1)
    with pytest.raises(fileops.OpError):
        folders.delete(lib.db, lib.folders()[0]["id"], "big")
    assert len(_pngs(tmp_path / "A" / "big")) == 2


def test_the_index_is_measured_again_once_it_has_grown(lib, tmp_path):
    with lib.db.read() as c:
        before = {r[0]: r[1] for r in c.execute("SELECT tbl, stat FROM sqlite_stat1 WHERE tbl IN ('files', 'uses')")}
    assert before.get("files", "0").split()[0] == "0"  # (a new library: measured while empty)
    root = tmp_path / "m"
    for i in range(12):
        image(root / f"x{i}.png", (16, 16), seed=i)
    scan.scan_folder(lib.db, lib.add_folder(str(root)))
    assert lib.db.analyze_if_grown(at_least=10)
    with lib.db.read() as c:
        assert c.execute("SELECT MAX(CAST(stat AS INTEGER)) FROM sqlite_stat1 WHERE tbl='files'").fetchone()[0] == 12
    assert not lib.db.analyze_if_grown(at_least=10)  # (measured: not again until it grows by a quarter)


def test_grid_pages_and_statistics_use_the_per_file_indexes_whatever_the_figures_say(lib):
    # the plans a library measured while empty got: a scan of every LoRA use for each file
    with lib.db.read() as c:
        page = " ".join(r[3] for r in c.execute("EXPLAIN QUERY PLAN SELECT file_id, name, strength FROM uses WHERE +kind='lora' AND file_id IN (1,2,3)"))
    assert "uses_file" in page or "file_id" in page
