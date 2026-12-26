"""What the audit of 25 December 2026 found in the index and the file work: two scans taken for one, pictures renumbered
outside the Gallery, backups nobody could use, what an import leaves on the card, and copies ended half-way."""
import json
import os
import shutil
import sqlite3
import time

import pytest
from PIL import Image

from conftest import image
from mlgallery import __main__ as app
from mlgallery import backups, bulk, cardimport, eagle, edit, export, fileops, folders, libraries, moves, scan, xmp
from mlgallery.library import Library
from test_eagle import make_eagle
from test_scan import add, files, scan_now
from test_third_look import junction, one, rating, told, windows  # noqa: F401 - told is a fixture
from test_xmp import drain


def paper(path, mid, size=600):
    """An uncompressed scan: white edges, something of its own in the middle."""
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    im = Image.new("RGB", (size, size), (255, 255, 255))
    im.paste(mid, (200, 250, 400, 350))
    im.save(str(path))
    return str(path)


def tagged(lib):
    with lib.db.read() as c:
        return sorted(tuple(r) for r in c.execute("SELECT f.name, t.name, ft.source, ft.removed FROM file_tags ft JOIN tags t ON t.id=ft.tag_id JOIN files f ON f.id=ft.file_id"))


# ---------------------------------------------------------------- 1. two pictures taken for one
def test_other_scans_come_in_from_eagle(lib, media, tmp_path):
    a = paper(media / "one.tif", (200, 0, 0))
    b, c = paper(tmp_path / "b.tif", (0, 0, 200)), shutil.copy2(a, tmp_path / "c.tif")
    fid, _ = add(lib, media)
    assert scan.fingerprint(a, os.path.getsize(a)) == scan.fingerprint(b, os.path.getsize(b))
    eag = make_eagle(tmp_path, [{"id": "E1", "file": "other.tif", "src": b, "tags": ["blue"]}, {"id": "E2", "file": "same.tif", "src": c, "tags": ["red"]}])
    p = eagle.plan_import(lib.db, str(eag))
    assert [i["name"] for i in p["matched"]] == ["same.tif"] and [i["name"] for i in p["missing"]] == ["other.tif"]
    assert eagle.copy_in(lib.db, p, fid) == 1
    eagle.apply_import(lib.db, p)
    assert [t[:2] for t in tagged(lib)] == [("one.tif", "red"), ("other.tif", "blue")]


def test_scans_have_thumbnails_of_their_own(lib, media):
    red, blue = paper(media / "red.tif", (200, 0, 0)), paper(media / "blue.tif", (0, 0, 200))
    when = os.stat(red).st_mtime
    os.utime(blue, (when, when))
    add(lib, media)
    got = {}
    for name, r in files(lib).items():
        with Image.open(lib.thumbs.get(r["id"])) as im:
            got[name] = max(range(3), key=im.convert("RGB").getpixel((im.width // 2, im.height // 2)).__getitem__)
        assert lib.thumbs.display(r["id"])
    assert got == {"red.tif": 0, "blue.tif": 2}
    assert lib.thumbs.display(files(lib)["red.tif"]["id"]) != lib.thumbs.display(files(lib)["blue.tif"]["id"])


def test_marks_from_another_library_reach_the_right_scan(tmp_path):
    a, b = Library(str(tmp_path / "a")), Library(str(tmp_path / "b"))
    paper(tmp_path / "one" / "red.tif", (200, 0, 0))
    paper(tmp_path / "two" / "renamed.tif", (200, 0, 0))
    paper(tmp_path / "two" / "blue.tif", (0, 0, 200))
    add(a, tmp_path / "one")
    add(b, tmp_path / "two")
    a.mark(files(a)["red.tif"]["id"], rating=5)
    assert libraries.bring_marks(b.db, a.db.path, "a")["files"] == 1
    assert rating(b, "renamed.tif") == (5,) and rating(b, "blue.tif") is None


def test_same_reads_whole_only_where_it_must(tmp_path):
    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    a.write_bytes(b"x" * 65536 + b"1" * 1000)  # (over 64 KB, under 128: its end isn't in the fingerprint)
    b.write_bytes(b"x" * 65536 + b"2" * 1000)
    assert scan.fingerprint(str(a), 66536) == scan.fingerprint(str(b), 66536) and not scan.same(str(a), str(b))
    b.write_bytes(a.read_bytes())
    os.utime(b, (1, 1))  # (written again within one tick of the clock, it would be taken for what it was)
    assert scan.same(str(a), str(b)) and not scan.same(str(a), str(tmp_path / "gone.jpg"))
    assert scan.doubtful("x.tif", 10**6) and not scan.doubtful("x.png", 10**6) and not scan.doubtful("x.tif", 1000)


# ---------------------------------------------------------------- 2. duplicates
def test_the_copy_you_organised_is_the_one_kept(lib, media):
    image(media / "best" / "coast.png", seed=3)
    for n in ("coast - copy.png", "a copy of coast.png", "coast (2).png"):
        shutil.copy2(media / "best" / "coast.png", media / n)
    add(lib, media)
    (g,) = lib._duplicates()["groups"]
    assert g["files"][0]["name"] == "coast.png"  # (nothing said of any: the one that isn't named a copy)
    ids = {n: r["id"] for n, r in files(lib).items()}
    for what, v in (("tag", "dusk"), ("album", "Keepers")):
        bulk.apply(lib.db, [ids["coast (2).png"]], what, v)
    lib.mark(ids["coast - copy.png"], rating=2)
    (g,) = lib._duplicates()["groups"]
    assert g["files"][0]["name"] == "coast (2).png" and g["files"][0]["yours"] == {"tags": 1, "albums": 1}
    bulk.apply(lib.db, [ids["coast (2).png"]], "flag", -1)
    assert lib._duplicates()["groups"][0]["files"][0]["name"] == "coast - copy.png"  # (never one you rejected)


# ---------------------------------------------------------------- 3. names that changed hands
@pytest.mark.parametrize("how", ["shift", "swap", "gap", "folders"])
def test_renumbered_pictures_keep_their_marks(lib, media, told, how):  # noqa: F811
    for n in range(1, 5):
        image(media / f"p{n}.png", seed=n)
    fid, _ = add(lib, media)
    ids = {f"p{n}.png": files(lib)[f"p{n}.png"]["id"] for n in range(1, 5)}
    for n in range(1, 5):
        lib.mark(ids[f"p{n}.png"], rating=n)
    time.sleep(0.05)
    mv = lambda a, b: os.renames(media / f"{a}.png", media / f"{b}.png")  # noqa: E731
    if how == "shift":
        for n in (4, 3, 2, 1):
            mv(f"p{n}", f"p{n + 1}")
        want = {"p2.png": 1, "p3.png": 2, "p4.png": 3, "p5.png": 4}
    elif how == "swap":
        mv("p1", "t"), mv("p2", "p1"), mv("t", "p2")
        want = {"p1.png": 2, "p2.png": 1, "p3.png": 3, "p4.png": 4}
    elif how == "gap":
        os.remove(media / "p2.png")
        mv("p3", "p2"), mv("p4", "p3")
        want = {"p1.png": 1, "p2.png": 3, "p3.png": 4}
    else:  # (into folders by number: each name used again in the other)
        mv("p1", "a/p2"), mv("p2", "b/p1"), mv("p3", "p1"), mv("p4", "p2")
        want = {"a/p2.png": 1, "b/p1.png": 2, "p1.png": 3, "p2.png": 4}
    scan_now(lib, fid)
    now = files(lib)
    assert {rel: rating(lib, rel)[0] for rel in now} == want
    assert all(now[rel]["id"] == ids[f"p{r}.png"] for rel, r in want.items())
    if how == "gap":
        assert one(lib, "SELECT missing FROM files WHERE id=?", ids["p2.png"]) == (1,)  # (gone, its marks kept for it)
    assert not any(scan_now(lib, fid).get(k) for k in ("moved", "changed", "added", "missing"))  # (and it stays so)


def test_a_copy_put_over_another_and_edited_stays_an_edit(lib, media, told):  # noqa: F811
    """a.png copied over b.png, then a.png edited: a.png is still the one you rated 1, not b."""
    a, b = image(media / "a.png", seed=1), image(media / "b.png", seed=2)
    fid, _ = add(lib, media)
    lib.mark(files(lib)["a.png"]["id"], rating=1)
    lib.mark(files(lib)["b.png"]["id"], rating=2)
    was = {n: r["id"] for n, r in files(lib).items()}
    time.sleep(0.05)
    shutil.copy2(a, media / "t.png")
    os.replace(media / "t.png", b)
    image(media / "t.png", seed=3)
    os.replace(media / "t.png", a)
    scan_now(lib, fid)
    assert {n: r["id"] for n, r in files(lib).items()} == was and rating(lib, "a.png") == (1,) and rating(lib, "b.png") == (2,)


def test_a_picture_saved_through_another_one_keeps_its_marks(lib, media, told):  # noqa: F811
    """A program that saves beside it, as a picture the watcher takes in, then puts that in its place."""
    image(media / "a.png", seed=1)
    fid, _ = add(lib, media)
    i = files(lib)["a.png"]["id"]
    lib.mark(i, rating=4)
    image(media / "a~saving.png", seed=2)
    scan_now(lib, fid)
    time.sleep(0.05)
    os.replace(media / "a~saving.png", media / "a.png")
    scan_now(lib, fid)
    assert files(lib)["a.png"]["id"] == i and rating(lib, "a.png") == (4,)


def test_sidecars_of_two_that_changed_names(lib, media):
    for n in (1, 2, 3):
        image(media / f"p{n}.png", seed=n)
    fid, _ = add(lib, media)
    ids = {n: files(lib)[f"p{n}.png"]["id"] for n in (1, 2)}
    lib.settings.update({"xmp_sidecars": True})
    for n in (1, 2):
        lib.mark(ids[n], rating=n)
        bulk.apply(lib.db, [ids[n]], "tag", f"tag{n}")
    drain(lib)
    os.rename(media / "p1.png", media / "t.png")
    os.rename(media / "p2.png", media / "p1.png")
    os.rename(media / "t.png", media / "p2.png")
    scan_now(lib, fid)
    drain(lib)
    for n, other in ((1, 2), (2, 1)):
        assert xmp.read(str(media / f"p{n}.png")) == {"rating": other, "tags": [f"tag{other}"]}
    # and each goes with its picture from there on, when nothing is left to say
    lib.mark(ids[1], rating=None)
    bulk.apply(lib.db, [ids[1]], "untag", "tag1")
    drain(lib)
    assert sorted(f for f in os.listdir(media) if f.endswith(".xmp")) == ["p1.png.xmp"]


@windows
def test_what_you_said_through_a_link_goes_to_the_real_one(lib, media):
    image(media / "real" / "a.png", seed=1)
    fid, _ = add(lib, media)
    junction(media / "link", media / "real")
    with lib.db.write() as c:  # (listed through the link by a version before 1.35.7, and rated there)
        c.execute("INSERT INTO files (folder_id, rel, name, ext, kind, size, mtime, fp, first_seen, last_seen, missing)"
                  " SELECT folder_id, 'link/a.png', name, ext, kind, size, mtime, fp, first_seen, last_seen, 1 FROM files")
        i = c.execute("SELECT id FROM files WHERE rel='link/a.png'").fetchone()[0]
        c.execute("INSERT INTO marks (file_id, rating, favorite, source, updated) VALUES (?, 5, 0, 'user', 1)", (i,))
    scan_now(lib, fid)
    assert set(files(lib)) == {"real/a.png"} and rating(lib, "real/a.png") == (5,)
    os.rmdir(media / "link")


# ---------------------------------------------------------------- 4. backups
def old(lib, day, src=None):
    p = os.path.join(lib.data_dir, "backups", f"library-2026-01-{day:02}.db")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    shutil.copyfile(src or lib.backup(force=True), p)
    return p


def test_an_empty_index_never_pushes_out_the_full_backups(lib, media, tmp_path):
    image(media / "a.png", seed=1)
    add(lib, media)
    for n in range(1, 10):
        if n == 4:
            lib.mark(files(lib)["a.png"]["id"], rating=5)
            bulk.apply(lib.db, [files(lib)["a.png"]["id"]], "tag", "dusk")
            full = lib.backup(force=True)
            continue
    empty = Library(str(tmp_path / "other"))
    os.makedirs(os.path.join(empty.data_dir, "backups"))
    old(empty, 1, full)
    blank = empty.backup(force=True)
    for n in range(2, 12):
        old(empty, n, blank)
    empty.backup(force=True)
    left = [os.path.basename(p) for p in backups.listing(empty.data_dir)]
    assert left[0] == "library-2026-01-01.db" and len(left) == 8 and backups.said(backups.listing(empty.data_dir)[0]) == 2
    assert backups.best(empty.data_dir).endswith("library-2026-01-01.db")  # (the one offered: not the newest, an empty one)


def damage(path):
    size = os.path.getsize(path)
    with open(path, "r+b") as f:
        f.seek(4096 * 3)
        f.write(os.urandom(size - 4096 * 4))


def test_a_damaged_index_isnt_backed_up_and_a_good_one_is_put_back(lib, media, monkeypatch):
    for n in range(40):
        image(media / f"a{n}.png", seed=n)
    add(lib, media)
    lib.mark(files(lib)["a1.png"]["id"], rating=5)
    good = old(lib, 5)
    shutil.copyfile(good, os.path.join(lib.data_dir, "backups", "library-2026-01-06.db"))
    damage(os.path.join(lib.data_dir, "backups", "library-2026-01-06.db"))
    os.remove(lib.backup(force=True))
    with lib.db.connect() as c:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.close()
    damage(lib.db.path)
    with pytest.raises((RuntimeError, sqlite3.DatabaseError)):
        lib.backup()
    assert len(backups.listing(lib.data_dir)) == 2 and backups.wrong(lib.data_dir) == "damaged" and "damaged" in lib.note
    assert backups.best(lib.data_dir) == good
    asked = []
    monkeypatch.setattr(app, "_ask", lambda text: asked.append(text) or False)
    assert not app._offer_backup(lib.data_dir, "damaged") and backups.wrong(lib.data_dir) is None  # (no: left as it is)
    monkeypatch.setattr(app, "_ask", lambda text: asked.append(text) or True)
    lib.stop()  # (it's asked before anything has the index open)
    assert app._offer_backup(lib.data_dir, "damaged")
    assert "5 January 2026" in asked[0] and any(f.startswith("library-damaged-") for f in os.listdir(lib.data_dir))
    assert rating(Library(lib.data_dir), "a1.png") == (5,)


def test_a_missing_index_offers_its_backup(lib, media, monkeypatch):
    image(media / "a.png", seed=1)
    add(lib, media)
    lib.mark(files(lib)["a.png"]["id"], rating=3)
    lib.backup()
    assert backups.wrong(lib.data_dir) is None
    os.makedirs(lib.data_dir + "2")
    shutil.copytree(os.path.join(lib.data_dir, "backups"), os.path.join(lib.data_dir + "2", "backups"))
    assert backups.wrong(lib.data_dir + "2") == "missing" and backups.wrong(str(media)) is None
    monkeypatch.setattr(app, "_ask", lambda text: "missing" in text)
    assert app._offer_backup(lib.data_dir + "2", "missing") and rating(Library(lib.data_dir + "2"), "a.png") == (3,)


# ---------------------------------------------------------------- 5. the card
def test_what_the_card_import_used_to_leave_unsaid(lib, tmp_path):
    d = tmp_path / "DCIM"
    image(d / "MISC" / "a.png", seed=1)
    image(d / "._real.png", seed=2)
    image(d / ".hidden" / "b.png", seed=3)
    image(d / ".thumbnails" / "c.png", seed=4)
    (d / "._a.png").write_bytes(b"\x00\x05\x16\x07" + b"\0" * 50)
    (d / "empty.jpg").write_bytes(b"")
    (d / "x.jfif").write_bytes(b"x")
    p = cardimport.plan(lib.db, lib.settings, str(d), "none")
    assert sorted(os.path.basename(i["path"]) for i in p["items"]) == ["._real.png", "a.png"]
    assert p["other"] == {".jfif": 1} and p["skipped"] == {"hidden": 1, "empty": 1}


# ---------------------------------------------------------------- 6. yours here win
def test_a_tag_or_album_you_decided_on_here_stays(tmp_path):
    a, b = Library(str(tmp_path / "a")), Library(str(tmp_path / "b"))
    for lib, d in ((a, "one"), (b, "two")):
        image(tmp_path / d / "x.png", seed=1)
        add(lib, tmp_path / d)
    ia, ib = files(a)["x.png"]["id"], files(b)["x.png"]["id"]
    with a.db.write() as c:  # (both came from a workflow there, and were taken off)
        from mlgallery import metadata
        c.execute("INSERT INTO file_tags (file_id, tag_id, source, removed) VALUES (?, ?, 'workflow', 1)", (ia, metadata.tag_id(c, "cat")))
        c.execute("INSERT INTO album_files (album_id, file_id, source, removed, added) VALUES (?, ?, 'workflow', 1, 1)", (bulk.album_id(c, "Keepers"), ia))
    bulk.apply(a.db, [ia], "tag", "new")
    bulk.apply(b.db, [ib], "tag", "cat")
    bulk.apply(b.db, [ib], "album", "Keepers")
    libraries.bring_marks(b.db, a.db.path, "a")
    assert [t[1:] for t in tagged(b)] == [("cat", "user", 0), ("new", "user", 0)]
    assert one(b, "SELECT source, removed FROM album_files") == ("user", 0)


# ---------------------------------------------------------------- 8, 11, 12. moves, undo, copies ended half-way
def test_a_move_keeps_its_copy_when_the_original_vanished(lib, tmp_path, monkeypatch):
    image(tmp_path / "a" / "x.png", seed=1)
    os.makedirs(tmp_path / "b")
    add(lib, tmp_path / "a")
    fb, _ = add(lib, tmp_path / "b")
    real = fileops.remove

    def gone(p):
        if p.endswith(os.path.join("a", "x.png")):
            os.remove(p)
            raise FileNotFoundError(2, "gone", p)
        real(p)
    monkeypatch.setattr(fileops, "_same_drive", lambda a, b: False)
    monkeypatch.setattr(fileops, "remove", gone)
    assert fileops.move(lib.db, [files(lib)["x.png"]["id"]], fb)["moved"] == 1
    assert (tmp_path / "b" / "x.png").is_file()


def test_undo_after_the_folder_was_added_again(lib, tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    for d, seed in ((a, 1), (b, 2)):
        image(d / "sub" / "x.png", seed=seed)
        add(lib, d)
    r = fileops.trash(lib.db, [f["id"] for f in lib.files()["items"]])
    for f in lib.folders():
        lib.remove_folder(f["id"])
    fa, _ = add(lib, a)
    add(lib, b)
    u = fileops.undo(lib.db, r["op"])
    assert u["undone"] == 2 and not u["gone"] and (a / "sub" / "x.png").is_file() and (b / "sub" / "x.png").is_file()  # (two of one name)
    r = folders.delete(lib.db, fa, "sub")
    lib.remove_folder(fa)
    fa, _ = add(lib, a)
    assert fileops.undo(lib.db, r["op"])["undone"] == 1 and (a / "sub" / "x.png").is_file()
    r = folders.delete(lib.db, fa, "sub")
    monkeypatch.setattr("send2trash.send2trash", lambda p: os.remove(p) if os.path.isfile(p) else shutil.rmtree(p))
    fileops.empty(lib.db)
    with pytest.raises(fileops.OpError, match="Recycle Bin"):
        fileops.undo(lib.db, r["op"])
    assert not (a / "sub").exists()


def full(*a, **k):
    raise OSError(28, "No space left on device")


def test_nothing_half_written_stays(lib, media, tmp_path, monkeypatch):
    a = image(media / "a.png", seed=1)
    fid, _ = add(lib, media)
    was = open(a, "rb").read()

    def half(src, dst, **k):
        with open(dst, "wb") as f:
            f.write(b"half")
        full()
    with monkeypatch.context() as m:
        m.setattr(shutil, "copy2", half)
        with pytest.raises(OSError):
            export.one(a, "image", str(tmp_path / "out"))
        assert os.listdir(tmp_path / "out") == []
        with pytest.raises(edit.OpError, match="No space"):
            edit.apply(lib.db, files(lib)["a.png"]["id"], rotate=90)
        p = eagle.plan_import(lib.db, str(make_eagle(tmp_path, [{"id": "E1", "file": "e.png", "seed": 9}])))
        assert eagle.copy_in(lib.db, p, fid) == 0 and p["failed"] == ["e.png"]
    monkeypatch.setattr(edit, "_save", lambda im, info, fmt, dest: half(None, dest))
    for copy in (False, True):
        with pytest.raises(edit.OpError, match="No space"):
            edit.apply(lib.db, files(lib)["a.png"]["id"], rotate=90, copy=copy)
    left = [os.path.join(d, n) for d, _, names in os.walk(media) for n in names]
    assert left == [a] and open(a, "rb").read() == was


# ---------------------------------------------------------------- 13, 14. phone pictures, and the Gallery Info node's entry
def test_a_phones_jpeg_with_a_second_picture_isnt_an_animation(lib, media, tmp_path):
    ex = Image.Exif()
    ex[0x010F] = "Phone"
    ex.get_ifd(0x8825).update({1: "N", 2: (52.0, 30.0, 0.0)})
    Image.new("RGB", (400, 300), (200, 90, 20)).save(media / "phone.jpg", "MPO", save_all=True, append_images=[Image.new("RGB", (100, 75))], exif=ex)
    add(lib, media)
    r = export.one(str(media / "phone.jpg"), "image", str(tmp_path / "out"), "jpeg", 200, keep=False)
    with Image.open(r["path"]) as im:
        assert im.size == (200, 150) and not im.getexif() and im.format == "JPEG"
    edit.apply(lib.db, files(lib)["phone.jpg"]["id"], rotate=90)
    with Image.open(media / "phone.jpg") as im:
        assert im.size == (300, 400) and im.getexif()[0x010F] == "Phone"


@pytest.mark.parametrize("fmt", ["png", "jpeg", "webp"])
def test_an_export_keeps_the_gallery_nodes_entry(media, tmp_path, fmt):
    from PIL.PngImagePlugin import PngInfo

    from mlgallery import metadata
    meta = PngInfo()
    entry = {"rating": 4, "tags": ["café"], "album": "Küste"}
    meta.add_text("mlgallery", json.dumps(entry, ensure_ascii=False))
    meta.add_text("prompt", json.dumps({"1": {"class_type": "X", "inputs": {"text": "été"}}}, ensure_ascii=False))
    Image.new("RGB", (300, 200), (9, 90, 200)).save(media / "a.png", pnginfo=meta)
    r = export.one(str(media / "a.png"), "image", str(tmp_path / "out"), fmt, 100)
    text = metadata.read_text(r["path"], "image")
    assert json.loads(text["mlgallery"]) == entry and "été" in json.dumps(json.loads(text["prompt"]), ensure_ascii=False) and r["lost"] == []


def test_a_png_is_measured_without_decoding_it(tmp_path, monkeypatch):
    p = image(tmp_path / "a.png", (80, 40))
    monkeypatch.setattr("PIL.PngImagePlugin.PngImageFile.load", full)
    assert scan.image_size(p) == (80, 40)


# ---------------------------------------------------------------- 10, 15, 17, 23, 26
def test_a_tag_or_an_album_counts_what_it_changed(lib, media):
    from mlgallery import bulk
    for i in range(3):
        image(media / f"{i}.png", seed=i)
    add(lib, media)
    ids = [f["id"] for f in lib.files()["items"]]
    assert bulk.apply(lib.db, ids[:1], "tag", "dusk")["count"] == 1
    r = bulk.apply(lib.db, ids, "tag", ["dusk", "sea"])
    assert r["count"] == 3
    r = bulk.apply(lib.db, ids[:2], "album", "Trip")
    assert bulk.apply(lib.db, ids, "album", "Trip")["count"] == 1
    assert fileops.history(lib.db)[0]["summary"] == "Added 1 file to Trip"
    n = len(fileops.history(lib.db))
    for action, value in (("untag", "nobody"), ("tag", "sea"), ("album", "trip")):
        assert bulk.apply(lib.db, ids, action, value) == {"op": None, "count": 0}  # (nothing new: no step in History)
    assert len(fileops.history(lib.db)) == n


def test_no_to_one_rule_leaves_what_another_found(lib, media):
    from mlgallery import bulk, characters
    n = characters.MUTE_AFTER
    for i in range(n + 3):
        image(media / f"{i:02}.png", seed=i)
    add(lib, media)
    ids = sorted(f["id"] for f in lib.files()["items"])
    bulk.apply(lib.db, ids, "tag", "red hair")
    bulk.apply(lib.db, ids[-1:], "tag", "freckles")
    cid = lib.character_save(None, "Mia", rules=[{"kind": "tag", "value": "red hair", "strength": "weak"},
                                                 {"kind": "tag", "value": "freckles", "strength": "weak"}])
    waiting = lambda: {i["file_id"] for i in lib.review_queue()}
    assert waiting() == set(ids)
    lib.character_review(cid, ids[:n], "reject")
    assert waiting() == {ids[-1]}  # (freckles still says so; the rest were only red hair's)


@pytest.mark.parametrize("q, says", [
    ("rating:abc", "rating takes 0 to 5"), ("is:nice", "is takes fav"), ("-shape:round", "shape takes square"), ("size:big", "1024x1536"),
    ("dusk (color:reddishy OR date:someday)", "a colour's name"), ("lora:mia@much", "name@0.6-0.8"), ("cfg:high", "a range"),
    ("modle:flux", "Did you mean model:flux?"), ("ratng:4", "Did you mean rating:4?"), ("has:arms", "has takes prompt"),
    ("dusk", None), ("rating:4", None), ("https://example.com", None), ("12:30", None), ("model:zzz", None), ("album:zzz", None),
    ("is:fav rating:>=3 cfg:5-7 size:1x1 shape:tall color:red date:7d filesize:>=5mb strength:0.8 has:note seed:1", None)])
def test_a_filter_that_isnt_understood_is_said(lib, media, q, says):
    image(media / "a.png")
    add(lib, media)
    r = lib.files(q=q)
    assert r["total"] == 0 or q.startswith("-")
    from mlgallery import search
    got = " ".join(search.unclear(q))
    assert (says in got) if says else got == ""
    assert r.get("unclear", []) == ([] if r["total"] else search.unclear(q))


def test_a_dismissed_download_comes_back(lib, media, tmp_path):
    add(lib, media)
    dl = tmp_path / "dl"
    for i in range(3):
        old = image(dl / f"{i}.png", seed=i)
        os.utime(old, (1.7e9, 1.7e9))
    lib.settings.update({"inbox_downloads": False})
    lib.inbox.add_folder(str(dl))
    with pytest.raises(ValueError, match="already"):
        lib.inbox.add_folder(str(dl))
    here = lambda: {e["name"]: e["key"] for e in lib.inbox.entries() if e["path"].startswith(str(dl))}
    keys = here()
    assert len(keys) == 3
    lib.inbox.dismiss([keys["0.png"]])
    lib.inbox.dismiss([keys["1.png"]])
    assert set(here()) == {"2.png"}
    assert lib.inbox.undismiss([keys["1.png"]]) == 1 and set(here()) == {"1.png", "2.png"}
    assert lib.inbox.undismiss() == 1 and len(here()) == 3


# ---------------------------------------------------------------- what the apps hand each other (S1 to S3)
def test_a_stability_matrix_models_folder(lib, tmp_path, monkeypatch):
    root = tmp_path / "Data" / "Models"
    for rel in ("StableDiffusion/base.safetensors", "DiffusionModels/flux.gguf", "Lora/Styles/mia.safetensors", "LyCORIS/old.safetensors"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"x")
    ml = root / ".sm_model_fetcher"
    ml.mkdir()
    (ml / "usage.json").write_text(json.dumps({"last_used": {"loras:mia": 17e8, "checkpoints:base": 16e8}}), encoding="utf-8")
    monkeypatch.setenv("MLG_ML_DATA", str(ml))
    lib.models._cache = None
    assert {(m["kind"], m["name"], m["last_used"]) for m in lib.models.models()["models"]} == {
        ("checkpoint", "base", 16e8), ("unet", "flux", None), ("lora", "mia", 17e8), ("lora", "old", None)}
    assert [lib.models.have(k, n) for k, n in (("checkpoint", "BASE"), ("lora", "mia"), ("lora", "nobody"))] == [True, True, False]


def test_editing_a_recipe_keeps_its_picture(tmp_path):
    from mlgallery import recipes
    ml = tmp_path / "ml"
    ml.mkdir()
    made = {"filename": "ComfyUI_0001_.png", "subfolder": "day", "type": "output", "size": 5}
    r = recipes.save(str(ml), {"title": "Coast", "source": {"output": made}})
    recipes.update(str(ml), r["id"], {"title": "Coast at dusk"})
    kept = json.loads((ml / "recipes" / f"{r['id']}.json").read_text(encoding="utf-8"))
    assert kept["title"] == "Coast at dusk" and kept["source"]["output"] == made


def test_new_downloads_in_a_library_for_ai(lib, media, tmp_path, monkeypatch):
    from mlgallery import downloads
    add(lib, media)
    dl = tmp_path / "Downloads"
    dl.mkdir()
    monkeypatch.setattr(downloads, "downloads_folder", lambda: str(dl))
    lib.set_kinds(["ai"])
    assert not lib.status()["inbox_on"] and lib.inbox.folders() == []  # (nothing the extension saved: not there)
    for p in (dl / "holiday.png", dl / downloads.EXT_FOLDER / "saved.png"):
        os.utime(image(p, seed=len(p.name)), (1.7e9, 1.7e9))
    s = lib.status()
    assert s["inbox_on"] and s["inbox"] == 1 and [e["name"] for e in lib.inbox.entries()] == ["saved.png"]
    lib.set_kinds(["illustrations"])
    lib.inbox._listing = None
    assert lib.status()["inbox"] == 2
    lib.set_kinds(["photos"])
    assert not lib.status()["inbox_on"]
