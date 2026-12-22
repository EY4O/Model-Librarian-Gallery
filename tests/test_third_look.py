"""What the audit of 22 December 2026 found in the index and the file work: links to folders, names used again, Undo
after later changes, the Trash of a folder taken out and added again, sidecars that couldn't be written, big pictures,
and the port that stopped answering."""
import asyncio
import ctypes
import os
import shutil
import socket
import stat
import struct
import subprocess
import threading
import time

import pytest

from conftest import image
from mlgallery import bulk, db, eagle, edit, fileops, folders, libraries, loop, pics, remote, rename, scan, server, tailnet, watch, xmp
from mlgallery.library import Library
from test_scan import add, files, scan_now
from test_server import H, run

windows = pytest.mark.skipif(os.name != "nt", reason="Windows' folder links")


def junction(link, target):
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def one(lib, sql, *args):
    with lib.db.read() as c:
        r = c.execute(sql, args).fetchone()
        return tuple(r) if r else None


def rating(lib, rel):
    return one(lib, "SELECT m.rating FROM files f JOIN marks m ON m.file_id=f.id WHERE f.rel=? AND f.missing=0", rel)


# ---------------------------------------------------------------- links to folders
@windows
def test_a_link_to_a_folder_isnt_followed(lib, media, tmp_path):
    image(media / "real" / "a.png", seed=1)
    junction(media / "link", media / "real")
    junction(media / "loop", media)
    fid, counts = add(lib, media)
    assert counts["added"] == 1 and set(files(lib)) == {"real/a.png"}
    scan.index_files(lib.db, {"id": fid, "path": str(media)}, ["link/a.png"])  # (nor by the watcher)
    assert set(files(lib)) == {"real/a.png"} and lib._duplicates()["groups"] == []
    assert scan.is_link(str(media / "link")) and not scan.is_link(str(media / "real"))
    # listed through the link by a version before: not there, its rating kept for the folder it's really in
    with lib.db.write() as c:
        c.execute("INSERT INTO files (folder_id, rel, name, ext, kind, size, mtime, fp, first_seen, last_seen)"
                  " SELECT folder_id, 'link/a.png', name, ext, kind, size, mtime, fp, first_seen, last_seen FROM files")
    scan_now(lib, fid)
    assert set(files(lib)) == {"real/a.png"}
    # a library folder that's a link to one already added, or to a place inside it
    junction(tmp_path / "other", media / "real")
    with pytest.raises(ValueError, match="overlaps"):
        lib.add_folder(str(tmp_path / "other"))


@windows
def test_one_file_under_two_names_isnt_a_duplicate(lib, media, tmp_path):
    image(media / "a.png", seed=1)
    shutil.copy2(media / "a.png", media / "copy.png")
    junction(tmp_path / "again", media)
    add(lib, media)
    add(lib, tmp_path / "again")  # (added by a version before)
    (group,) = lib._duplicates()["groups"]
    assert sorted(f["name"] for f in group["files"]) == ["a.png", "copy.png"]


@windows
def test_deleting_a_folder_leaves_whats_behind_a_link(lib, media, tmp_path):
    outside = tmp_path / "outside"
    (outside / "empty").mkdir(parents=True)
    image(outside / "pic.png")
    image(media / "proj" / "x.png", seed=2)
    junction(media / "proj" / "link", outside)
    fid, _ = add(lib, media)
    r = folders.delete(lib.db, fid, "proj")
    assert r["trashed"] == 1 and r["kept"] == 1 and not r["gone"]  # (the link stays, and so its folder)
    assert (outside / "empty").is_dir() and (outside / "pic.png").is_file()
    with pytest.raises(fileops.OpError, match="link"):
        folders.delete(lib.db, fid, "proj/link")


# ---------------------------------------------------------------- names used again
def made(path, like):
    """Gives a file the very date `like` was made: what Windows does by itself on most C: drives when a name is used again
    within 15 seconds (and not on every drive, so not here for sure)."""
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = wintypes.HANDLE
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k.SetFileTime.argtypes = k.GetFileTime.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    t = wintypes.FILETIME()
    for p, access, do in ((like, 0x80, k.GetFileTime), (path, 0x100, k.SetFileTime)):  # (read, then write, its attributes)
        f = k.CreateFileW(str(p), access, 7, None, 3, 0, None)
        assert do(f, ctypes.byref(t), None, None)
        k.CloseHandle(f)
    assert os.stat(path).st_birthtime == os.stat(like).st_birthtime


def reuse(old, new, seed, soon=False):
    """The picture at old moved to new (Explorer), and another made under its name since. soon: with the old one's date (made)."""
    os.makedirs(os.path.dirname(new), exist_ok=True)
    os.rename(old, new)
    time.sleep(0.02)
    image(old, seed=seed)
    if soon:
        made(old, new)


SOON = [False, True] if os.name == "nt" else [False]


@pytest.fixture(params=["dates", "numbers"] if os.name == "nt" else ["numbers"])
def told(request, lib, monkeypatch):
    """A picture that moved is told from a copy both ways: as on Windows, and as on a Mac and on Linux (NTFS numbers its files too)."""
    if request.param == "numbers":
        monkeypatch.setattr(scan, "NUMBERS", True)
        with lib.db.write() as c:
            c.execute(db.NUMBERS)
    return request.param


@pytest.mark.parametrize("soon", SOON)
@pytest.mark.parametrize("to", ["keep", "z"])  # (found before the name used again, and after it)
def test_a_name_used_again_isnt_the_old_picture(lib, media, to, soon, told):
    image(media / "out" / "c_00001_.png", seed=1)
    fid, _ = add(lib, media)
    i = files(lib)["out/c_00001_.png"]["id"]
    lib.mark(i, rating=5)
    time.sleep(0.05)
    reuse(str(media / "out" / "c_00001_.png"), str(media / to / "c_00001_.png"), 2, soon)
    scan_now(lib, fid)
    assert files(lib)[f"{to}/c_00001_.png"]["id"] == i and rating(lib, f"{to}/c_00001_.png") == (5,)
    assert files(lib)["out/c_00001_.png"]["id"] != i and rating(lib, "out/c_00001_.png") is None


@pytest.mark.parametrize("soon", SOON)
@pytest.mark.parametrize("first", [0, 1])
def test_a_name_used_again_when_it_went_to_another_library_folder(lib, tmp_path, first, soon, told):
    out, keep = tmp_path / "out", tmp_path / "keep"
    keep.mkdir()
    image(out / "c_00001_.png", seed=1)
    ids = [add(lib, out)[0], add(lib, keep)[0]]
    i = files(lib)["c_00001_.png"]["id"]
    lib.mark(i, rating=5)
    time.sleep(0.05)
    reuse(str(out / "c_00001_.png"), str(keep / "best.png"), 2, soon)
    lib._queue[:] = [ids[first], ids[1 - first]]  # (the queue, as at the start, in either order)
    t = threading.Thread(target=lib._scan_loop, daemon=True)
    t.start()
    for _ in range(200):
        if set(files(lib)) == {"best.png", "c_00001_.png"} and files(lib)["best.png"]["id"] == i and files(lib)["c_00001_.png"]["id"] != i:
            break
        time.sleep(0.05)
    lib._stop.set()
    with lib._queue_cv:
        lib._queue_cv.notify_all()
    t.join(10)
    assert rating(lib, "best.png") == (5,) and rating(lib, "c_00001_.png") is None


def test_a_picture_saved_over_is_still_the_same_one(lib, media, told):
    image(media / "a.png", seed=1)
    fid, _ = add(lib, media)
    i = files(lib)["a.png"]["id"]
    lib.mark(i, rating=4)
    shutil.copy2(media / "a.png", media / "a before.png")  # a copy kept, then the picture edited: it's still the rated one
    time.sleep(0.05)
    image(media / "tmp.png", (80, 80), 2)
    os.replace(media / "tmp.png", media / "a.png")  # (as most programs save)
    counts = scan_now(lib, fid)
    assert counts["changed"] == 1 and files(lib)["a.png"]["id"] == i and rating(lib, "a.png") == (4,) and rating(lib, "a before.png") is None


def test_a_copy_with_the_first_ones_dates_isnt_the_first_one(lib, media, monkeypatch, told):
    """As Finder makes them: the day it was made is the original's. The numbers still tell the two apart."""
    if told == "dates":
        pytest.skip("Windows gives a copy a date of its own")
    image(media / "a.png", seed=1)
    fid, _ = add(lib, media)
    i = files(lib)["a.png"]["id"]
    lib.mark(i, rating=4)
    first = os.stat(media / "a.png").st_mtime
    monkeypatch.setattr(scan, "_born", lambda st: first - 1)
    shutil.copy2(media / "a.png", media / "a before.png")
    image(media / "tmp.png", (80, 80), 2)
    os.replace(media / "tmp.png", media / "a.png")
    scan_now(lib, fid)
    assert files(lib)["a.png"]["id"] == i and rating(lib, "a.png") == (4,) and rating(lib, "a before.png") is None
    # its number now is the new file's: moved away, and its name used once more, it's still followed
    os.rename(media / "a.png", media / "z.png")
    image(media / "a.png", seed=3)
    scan_now(lib, fid)
    assert files(lib)["z.png"]["id"] == i and rating(lib, "z.png") == (4,) and rating(lib, "a.png") is None


def test_a_library_without_the_numbers_gets_them(lib, media, monkeypatch):
    """One made on Windows and opened on a Mac: the first look through notes them, and says nothing changed."""
    image(media / "a.png", seed=1)
    monkeypatch.setattr(scan, "NUMBERS", False)
    fid, _ = add(lib, media)
    with lib.db.write() as c:
        c.execute(db.NUMBERS)
        c.execute("DELETE FROM disk_numbers")
    monkeypatch.setattr(scan, "NUMBERS", True)
    assert scan_now(lib, fid)["unchanged"] == 1 and one(lib, "SELECT number FROM disk_numbers") == (os.stat(media / "a.png").st_ino,)
    lib.remove_folder(fid)
    assert one(lib, "SELECT COUNT(*) FROM disk_numbers") == (0,)


def test_an_edited_picture_beside_a_copy_keeps_its_marks(lib, media, told):
    image(media / "b.png", seed=1)
    fid, _ = add(lib, media)
    i = files(lib)["b.png"]["id"]
    lib.mark(i, rating=4)
    time.sleep(0.05)
    for name in ("a before.png", "z before.png"):
        shutil.copy2(media / "b.png", media / name)
    image(media / "tmp.png", (80, 80), 2)
    with open(media / "tmp.png", "rb") as f, open(media / "b.png", "r+b") as g:  # (written into the same file: it keeps its date)
        g.write(f.read())
        g.truncate()
    os.remove(media / "tmp.png")
    scan_now(lib, fid)
    assert files(lib)["b.png"]["id"] == i and rating(lib, "b.png") == (4,) and rating(lib, "a before.png") is None and rating(lib, "z before.png") is None


@windows
def test_a_picture_made_while_the_folder_is_looked_through(lib, media, monkeypatch):
    """Known since it was made, not since the look began: else, moved later, it counted as a copy."""
    image(media / "a.png", seed=1)
    monkeypatch.setattr(scan.time, "time", lambda real=time.time: real() - 5)  # (the look began 5 seconds before)
    fid, _ = add(lib, media)
    monkeypatch.undo()
    with lib.db.read() as c:
        i, first = c.execute("SELECT id, first_seen FROM files").fetchone()
    assert first == os.stat(media / "a.png").st_birthtime
    reuse(str(media / "a.png"), str(media / "z.png"), 2)
    scan_now(lib, fid)
    assert files(lib)["z.png"]["id"] == i and files(lib)["a.png"]["id"] != i


@pytest.mark.parametrize("soon", SOON)
def test_the_watcher_decides_it_too(lib, tmp_path, monkeypatch, soon, told):
    monkeypatch.setattr(watch, "QUIET", 0)
    out, keep = tmp_path / "out", tmp_path / "keep"
    keep.mkdir()
    image(out / "a.png", seed=1)
    fid, kid = add(lib, out)[0], add(lib, keep)[0]
    i = files(lib)["a.png"]["id"]
    time.sleep(0.05)
    reuse(str(out / "a.png"), str(keep / "a2.png"), 2, soon)
    by = {f["id"]: f for f in lib.folders()}
    lib.watcher.touched(by[fid], str(out / "a.png"))
    lib.watcher.touched(by[kid], str(keep / "a2.png"))
    for _ in range(3):
        lib.watcher._index_settled()
    assert files(lib)["a2.png"]["id"] == i
    assert set(files(lib)) == {"a.png", "a2.png"}


def test_a_files_number_is_never_given_out_again(lib, media):
    for k in range(3):
        image(media / f"{k}.png", seed=k)
    fid, _ = add(lib, media)
    last = files(lib)["2.png"]["id"]
    op = bulk.apply(lib.db, [max(r["id"] for r in files(lib).values())], "rate", 5)["op"]
    lib.remove_folder(fid)
    fid, _ = add(lib, media)
    assert min(r["id"] for r in files(lib).values()) > last
    assert fileops.undo(lib.db, op)["undone"] == 0 and not any(r["rating"] for r in files(lib).values())  # (nothing of another file's)


# ---------------------------------------------------------------- Undo, after you've changed it since
@pytest.fixture
def two(lib, media, tmp_path):
    """A library with marks, and another one with the same three pictures, which gets them. -> (lib, op, ids)"""
    for k in range(3):
        image(media / f"{k}.png", seed=k)
    add(lib, media)
    ids = {n: r["id"] for n, r in files(lib).items()}
    for n in ids:
        bulk.apply(lib.db, [ids[n]], "rate", 2)
        bulk.apply(lib.db, [ids[n]], "flag", 1)
        bulk.apply(lib.db, [ids[n]], "artist", "Ann")
        lib.set_note(ids[n], "old note") if hasattr(lib, "set_note") else None
    with lib.db.write() as c:
        c.executemany("INSERT OR REPLACE INTO file_notes (file_id, note, source) VALUES (?, 'old note', 'user')", [(i,) for i in ids.values()])
        cid = c.execute("INSERT INTO characters (name, aliases, created) VALUES ('Mira', '[]', 1)").lastrowid
        c.executemany("INSERT INTO file_characters (file_id, character_id, state, source, at) VALUES (?,?, 'confirmed', 'user', 1)", [(i, cid) for i in ids.values()])
    other = Library(str(tmp_path / "other"))
    other_media = tmp_path / "m2"
    shutil.copytree(media, other_media)
    add(other, other_media)
    op = libraries.bring_marks(other.db, lib.db.path, "First")["op"]
    return other, op, {n: r["id"] for n, r in files(other).items()}


def state(lib, i):
    return (one(lib, "SELECT rating, favorite FROM marks WHERE file_id=?", i), one(lib, "SELECT flag FROM flags WHERE file_id=?", i),
            one(lib, "SELECT note FROM file_notes WHERE file_id=?", i), one(lib, "SELECT artist FROM credits WHERE src='user' AND file_id=?", i),
            one(lib, "SELECT state FROM file_characters WHERE file_id=?", i))


def test_undoing_a_bring_in_keeps_what_you_did_since(two):
    lib, op, ids = two
    a, b, d = ids["0.png"], ids["1.png"], ids["2.png"]
    assert state(lib, a) == ((2, 0), (1,), ("old note",), ("Ann",), ("confirmed",))
    bulk.apply(lib.db, [a], "rate", 5)
    bulk.apply(lib.db, [a], "flag", -1)
    bulk.apply(lib.db, [a], "artist", "Bea")
    bulk.apply(lib.db, [b], "favorite", 1)
    with lib.db.write() as c:
        c.execute("UPDATE file_notes SET note='my long new note' WHERE file_id=?", (a,))
        c.execute("UPDATE file_characters SET state='rejected' WHERE file_id=?", (a,))
    fileops.undo(lib.db, op)
    assert state(lib, a) == ((5, 0), (-1,), ("my long new note",), ("Bea",), ("rejected",))
    assert state(lib, b) == ((None, 1), None, None, None, None)  # (made a favourite since: that stays, the rating goes)
    assert state(lib, d) == (None, None, None, None, None)


def test_undoing_a_flag_an_artist_or_a_character_keeps_a_later_one(two):
    lib, _, ids = two
    a, b = ids["0.png"], ids["1.png"]
    for action, first, then, sql, stays, back in (
            ("flag", -1, 0, "SELECT flag FROM flags WHERE file_id=?", None, (1,)),
            ("artist", "Bea", "Cyd", "SELECT artist FROM credits WHERE src='user' AND file_id=?", ("Cyd",), ("Ann",))):
        op = bulk.apply(lib.db, [a, b], action, first)["op"]
        bulk.apply(lib.db, [a], action, then)
        fileops.undo(lib.db, op)
        assert one(lib, sql, a) == stays and one(lib, sql, b) == back
    with lib.db.write() as c:
        c.execute("INSERT INTO characters (name, aliases, created) VALUES ('Rook', '[]', 1)")
    op = bulk.apply(lib.db, [a, b], "character", "Rook")["op"]
    rook = one(lib, "SELECT id FROM characters WHERE name='Rook'")[0]
    with lib.db.write() as c:
        c.execute("UPDATE file_characters SET state='rejected' WHERE file_id=? AND character_id=?", (a, rook))
    fileops.undo(lib.db, op)
    assert one(lib, "SELECT state FROM file_characters WHERE file_id=? AND character_id=?", a, rook) == ("rejected",)
    assert one(lib, "SELECT state FROM file_characters WHERE file_id=? AND character_id=?", b, rook) is None


def test_undoing_an_eagle_import_keeps_a_later_rating_and_note(lib, media):
    for k in range(2):
        image(media / f"{k}.png", seed=k)
    add(lib, media)
    a, b = (files(lib)[f"{k}.png"]["id"] for k in range(2))
    item = {"tags": [], "albums": [], "star": 3, "note": "from Eagle", "url": None}
    op = eagle.apply_import(lib.db, {"name": "E", "matched": [{"file_id": i, **item} for i in (a, b)], "missing": []})["op"]
    bulk.apply(lib.db, [a], "rate", 5)
    with lib.db.write() as c:
        c.execute("UPDATE file_notes SET note='mine', source='user' WHERE file_id=?", (a,))
    fileops.undo(lib.db, op)
    assert state(lib, a)[0] == (5, 0) and state(lib, a)[2] == ("mine",)
    assert state(lib, b)[0] is None and state(lib, b)[2] is None


def test_a_rename_partly_undone_can_be_finished(lib, media):
    for k, n in enumerate("ab"):
        image(media / f"{n}.png", seed=k)
    add(lib, media)
    op = rename.apply(lib.db, [files(lib)[f"{n}.png"]["id"] for n in "ab"], "x_{n}")["op"]
    image(media / "a.png", seed=9)  # in the way
    assert len(fileops.undo(lib.db, op)["failed"]) == 1
    os.remove(media / "a.png")
    r = fileops.undo(lib.db, op)
    assert r["undone"] == 2 and r["failed"] == [] and fileops.history(lib.db)[0]["undone"]
    assert sorted(p.name for p in media.iterdir()) == ["a.png", "b.png"]


# ---------------------------------------------------------------- the Trash
def test_the_trash_of_a_folder_taken_out_and_added_again(lib, media):
    image(media / "sub" / "a.png", seed=1)
    image(media / "b.png", seed=2)
    fid, _ = add(lib, media)
    op = fileops.trash(lib.db, [files(lib)["sub/a.png"]["id"]])["op"]
    lib.remove_folder(fid)
    with pytest.raises(fileops.OpError, match="isn't in the library any more"):
        fileops.undo(lib.db, op)
    fid, _ = add(lib, media)
    (t,) = lib.files(sort="trashed")["items"]
    assert t["rel"] == "sub/a.png" and scan_now(lib, fid)["added"] == 0 and lib.files(sort="trashed")["total"] == 1
    assert fileops.undo(lib.db, op)["undone"] == 1 and (media / "sub" / "a.png").is_file()  # (History works again too)
    # two of one name: the one there keeps it
    fileops.trash(lib.db, [files(lib)["b.png"]["id"]])
    lib.remove_folder(fid)
    image(media / "b.png", seed=3)
    add(lib, media)
    (t,) = lib.files(sort="trashed")["items"]
    assert t["name"] == "b (2).png" and "b.png" in files(lib)
    assert fileops.empty(lib.db)["emptied"] == 1


def test_a_folder_move_is_undone_with_a_file_of_it_in_the_trash(lib, tmp_path):
    m, m2 = tmp_path / "m", tmp_path / "m2"
    for k in (1, 2):
        image(m / "A" / f"{k}.png", seed=k)
    image(m2 / "z.png", seed=3)
    f, g = add(lib, m)[0], add(lib, m2)[0]
    gone = files(lib)["A/1.png"]["id"]
    fileops.trash(lib.db, [gone])
    op = folders.move(lib.db, f, "A", g, "")["op"]
    assert (m2 / "A" / "2.png").is_file()
    fileops.undo(lib.db, op)
    assert (m / "A" / "2.png").is_file() and files(lib)["A/2.png"]["folder_id"] == f
    fileops.restore(lib.db, [gone])
    assert (m / "A" / "1.png").is_file()
    # a file it remembers under the very name of one that comes: refused, as before
    folders.move(lib.db, f, "A", g, "")
    image(m / "A" / "1.png", seed=8)
    scan_now(lib, f)
    os.remove(m / "A" / "1.png")
    os.rmdir(m / "A")
    scan_now(lib, f)
    with pytest.raises(fileops.OpError, match="same names"):
        folders.move(lib.db, g, "A", f, "")


# ---------------------------------------------------------------- sidecars, edits, big pictures
def test_a_sidecar_that_couldnt_be_written_is_tried_again(lib, media, monkeypatch):
    image(media / "a.png")
    add(lib, media)
    lib.settings.update({"xmp_sidecars": True})
    lib.xmp.sync()
    bulk.apply(lib.db, [files(lib)["a.png"]["id"]], "rate", 4)
    now, real, tries = [1000.0], xmp._write_atomic, []

    def full(*a):
        tries.append(1)
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(xmp.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(xmp, "_write_atomic", full)
    while lib.xmp.step():
        pass
    assert len(tries) == 1 and not (media / "a.png.xmp").exists()  # (not over and over at once)
    monkeypatch.setattr(xmp, "_write_atomic", real)
    now[0] += 61
    lib.xmp.step()
    assert xmp.read(str(media / "a.png"))["rating"] == 4 and one(lib, "SELECT COUNT(*) FROM xmp_dirty") == (0,)


@windows
def test_editing_a_read_only_picture(lib, media):
    p = image(media / "a.png")
    add(lib, media)
    i = files(lib)["a.png"]["id"]
    os.chmod(p, stat.S_IREAD)
    try:
        with pytest.raises(fileops.OpError, match="read-only"):
            edit.apply(lib.db, i, rotate=90)
        assert os.listdir(media) == ["a.png"]
        assert edit.apply(lib.db, i, rotate=90, copy=True)["name"] == "a (edited).png"
    finally:
        os.chmod(p, stat.S_IREAD | stat.S_IWRITE)


def test_a_picture_is_what_its_kind_says_and_not_too_big(lib, media, monkeypatch):
    from PIL import Image
    pics._kinds()
    assert Image.MAX_IMAGE_PIXELS * 2 == pics.LIMIT > 16320 * 12240  # (a 200-megapixel phone photo)
    image(media / "ok.png", (300, 200))
    Image.new("RGB", (30, 20)).save(media / "other.png", "PCX")  # (a kind the Gallery doesn't show, under a name it does)
    with pytest.raises(Image.UnidentifiedImageError):
        pics.open(str(media / "other.png"))
    add(lib, media)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10_000)  # (as if 60,000 pixels were over the limit)
    i = files(lib)["ok.png"]["id"]
    assert lib.thumbs.make(lib.thumbs._row(i)) == -3
    with pytest.raises(fileops.OpError, match="400 megapixels"):
        edit.apply(lib.db, i, rotate=90)


def test_a_200_megapixel_photo_has_a_thumbnail(tmp_path):
    from PIL import Image
    from mlgallery.thumbs import image_thumb
    p = str(tmp_path / "big.jpg")
    Image.new("L", (16320, 12240), 90).save(p, "JPEG", quality=30)
    assert scan.image_size(p) == (16320, 12240)
    assert image_thumb(p, 200)[:4] == b"RIFF"


# ---------------------------------------------------------------- the port
def drops(port, n, workers=4):
    """n connections from each worker, dropped at once (a reset, as a device going to sleep may)."""
    def work():
        for _ in range(n):
            with socket.socket() as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh", 1, 0))
                s.settimeout(1)
                try:
                    s.connect(("127.0.0.1", port))
                except OSError:
                    pass
    ts = [threading.Thread(target=work) for _ in range(workers)]
    [t.start() for t in ts]
    [t.join() for t in ts]


def listening(port):
    with socket.socket() as s:
        s.settimeout(3)
        return s.connect_ex(("127.0.0.1", port)) == 0


@windows
def test_the_gallery_goes_on_answering_after_dropped_connections(lib):
    lp = loop.new_loop()
    lp.set_exception_handler(lambda *a: None)
    t = threading.Thread(target=lambda: (asyncio.set_event_loop(lp), lp.run_forever()), daemon=True)
    t.start()
    try:
        runner, port, _ = asyncio.run_coroutine_threadsafe(server.serve(lib, 0), lp).result(20)
        drops(port, 300)
        assert listening(port)
        asyncio.run_coroutine_threadsafe(runner.cleanup(), lp).result(20)
        assert not listening(port)  # (and it closes when it should)
    finally:
        lp.call_soon_threadsafe(lp.stop)
        t.join(10)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def phone(lib, monkeypatch):
    """Phone and tablet on home Wi-Fi, on 127.0.0.1. at["net"]: the network the PC is on."""
    at, port = {"net": "mac:home"}, free_port()
    monkeypatch.setenv("MLG_REMOTE_HOST", "127.0.0.1")
    monkeypatch.setattr(tailnet, "status", lambda fresh=False: None)
    monkeypatch.setattr(remote, "addresses", lambda: [{"ip": "192.168.1.5", "kind": "home"}])
    monkeypatch.setattr(remote, "network", lambda: at["net"])
    monkeypatch.setattr(server, "FOLLOW", 0.1)
    lib.settings.update({"remote_port": port, "remote_mode": "wifi", "remote_wifi_ok": True, "remote_wifi_net": "mac:home"})
    return at, port


def test_phone_access_turned_on_away_from_home_starts_back_there(lib, phone):
    at, port = phone

    async def go(client):
        client.app[server.REMOTE]["runner"] = client.server.runner
        at["net"] = "mac:cafe"
        r = await (await client.post("/api/remote", json={"on": True}, headers=H)).json()
        assert r["on"] and r["waiting"] and not r["running"]
        at["net"] = "mac:home"
        for _ in range(100):
            if server._listening(client.app):
                break
            await asyncio.sleep(0.05)
        assert await asyncio.to_thread(listening, port)
        # its port closed under it: Settings says so, and turning it on again opens it
        for site in client.app[server.REMOTE]["sites"]:
            for s in site._server._sockets if hasattr(site._server, "_sockets") else ():
                asyncio.get_running_loop()._stop_serving(s)
        assert not (await (await client.get("/api/remote", headers=H)).json())["running"]
        r = await (await client.post("/api/remote", json={"on": True}, headers=H)).json()
        assert r["running"] and await asyncio.to_thread(listening, port)
        await server._remote_cleanup(client.app)
    run(lib, go)


def test_phone_access_turned_off_while_it_starts(lib, phone, monkeypatch):
    at, port = phone
    monkeypatch.setattr(remote, "elsewhere", lambda agreed: time.sleep(0.6))

    async def go(client):
        client.app[server.REMOTE]["runner"] = client.server.runner
        on = asyncio.create_task(client.post("/api/remote", json={"on": True}, headers=H))
        await asyncio.sleep(0.3)
        r = await (await client.post("/api/remote", json={"on": False}, headers=H)).json()
        await on
        assert not r["on"] and not r["running"] and lib.settings.get("remote") is False
        assert not await asyncio.to_thread(listening, port)
        await server._remote_cleanup(client.app)
    run(lib, go)


def test_with_a_vpn_on_home_is_still_the_home_network(monkeypatch):
    wifi = {"ip": "192.168.1.5", "gateway": "192.168.1.1", "type": remote.WIFI, "hardware": True, "metric": 35}
    wire = {"ip": "10.8.0.2", "gateway": None, "type": 53, "hardware": False, "metric": 5}  # WireGuard, NordLynx
    tap = {"ip": "10.8.0.2", "gateway": "10.8.0.1", "type": remote.ETHERNET, "hardware": False, "metric": 1}  # OpenVPN, AnyConnect
    ts = {"ip": "100.78.1.2", "gateway": None, "type": 53, "hardware": False, "metric": 5}
    monkeypatch.setattr(remote.socket, "getaddrinfo", lambda *a: [])
    for adapters, main, home in (([wifi], "192.168.1.5", "192.168.1.5"), ([wire, wifi], "10.8.0.2", "192.168.1.5"), ([tap, wifi], "10.8.0.2", "192.168.1.5"),
                                 ([ts, wifi], "192.168.1.5", "192.168.1.5"), ([wire], "10.8.0.2", None), ([], "192.168.1.5", "192.168.1.5")):
        monkeypatch.setattr(remote, "_adapters", lambda a=adapters: a)
        monkeypatch.setattr(remote, "_main", lambda m=main: m)
        assert next((a["ip"] for a in remote.addresses() if a["kind"] == "home"), None) == home, (adapters, main)
    # two network cards: the one the internet's reached through
    wired = {**wifi, "ip": "192.168.1.9", "type": remote.ETHERNET, "metric": 25}
    assert remote._home([wired, wifi], "192.168.1.5")["ip"] == "192.168.1.5" and remote._home([wired, wifi], "10.8.0.2")["ip"] == "192.168.1.9"


@windows
def test_this_pcs_adapters_can_be_read():
    got = remote._adapters()
    assert any(a["ip"].startswith("127.") for a in got) and all(set(a) == {"ip", "gateway", "type", "hardware", "metric"} for a in got)
