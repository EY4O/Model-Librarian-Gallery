"""What the second reader of 1.38.2 found: a backup that couldn't be put back in the app as it's shipped, and ratings
that still changed pictures while the Gallery was open."""
import ctypes
import os
import shutil
import sqlite3
import sys

import pytest

from conftest import image
from mlgallery import __main__ as app
from mlgallery import backups, mllink, scan
from mlgallery.library import Library
from test_scan import add, files, scan_now
from test_third_look import rating


# ---------------------------------------------------------------- backups
@pytest.mark.skipif(os.name != "nt", reason="a Windows message box")
def test_asked_with_no_console_at_all(monkeypatch):
    said = []
    monkeypatch.setattr(ctypes.windll.user32, "MessageBoxW", lambda w, text, title, kind: said.append(kind) or 6)
    monkeypatch.setattr(sys, "stderr", None)  # (pythonw, as the launcher starts it)
    monkeypatch.setattr(sys, "stdout", None)
    app._message("already open")
    assert app._ask("put it back?") is True and said == [0x40, 0x50034]


def header(p): open(p, "r+b").write(os.urandom(200))
def pages(p):
    with open(p, "r+b") as f:
        f.seek(4096)
        f.write(os.urandom(os.path.getsize(p) - 4096))
def short(p): os.truncate(p, 5000)
def zeroed(p): open(p, "r+b").write(b"\0" * os.path.getsize(p))
def empty(p): os.truncate(p, 0)


@pytest.mark.parametrize("damage", [header, pages, short, zeroed, empty])
def test_yes_puts_the_backup_back(lib, media, monkeypatch, damage):
    image(media / "a.png", seed=1)
    add(lib, media)
    lib.mark(files(lib)["a.png"]["id"], rating=4)
    lib.backup()
    lib.stop()
    lib.db.close()
    db = os.path.join(lib.data_dir, "library.db")
    for end in ("-wal", "-shm"):
        if os.path.exists(db + end):
            os.remove(db + end)
    damage(db)
    asked, got = [], []
    monkeypatch.setattr(app, "_ask", lambda text: asked.append(text) or True)
    monkeypatch.setattr(app, "_message", lambda text: got.append(text))

    class Opened(BaseException):
        pass

    def opened(lib_):
        got.append(rating(lib_, "a.png"))
        lib_.stop()
        lib_.db.close()
        raise Opened
    monkeypatch.setattr(app.libraries, "prepare", opened)
    monkeypatch.setattr(mllink, "SEARCH", mllink.SEARCH)  # (--data turns it off: on again for the tests after this one)
    with pytest.raises(Opened):
        app.main(["--data", lib.data_dir, "--browser"])
    assert len(asked) == 1 and got == [(4,)]


def test_a_backup_that_cant_go_back_leaves_all_as_it_was(lib, media, monkeypatch):
    image(media / "a.png", seed=1)
    add(lib, media)
    good = lib.backup()
    lib.stop()
    lib.db.close()
    db = os.path.join(lib.data_dir, "library.db")
    for end in ("-wal", "-shm"):
        with open(db + end, "wb") as f:
            f.write(end.encode())
    before = {f: open(os.path.join(lib.data_dir, f), "rb").read() for f in os.listdir(lib.data_dir) if f.startswith("library")}
    real = os.replace
    for held in ("-wal", "-shm", ".db", ".part"):
        def replace(a, b, held=held):
            if a.endswith(held) and "damaged" not in a:
                raise PermissionError(13, "used by another process")
            real(a, b)
        monkeypatch.setattr(backups.os, "replace", replace)
        with pytest.raises(PermissionError):
            backups.restore(lib.data_dir, good)
        monkeypatch.setattr(backups.os, "replace", real)
        assert {f: open(os.path.join(lib.data_dir, f), "rb").read() for f in os.listdir(lib.data_dir) if f.startswith("library")} == before, held


def test_a_sound_index_isnt_called_damaged(lib, media, monkeypatch):
    image(media / "a.png", seed=1)
    add(lib, media)
    os.makedirs(backups.folder(lib.data_dir), exist_ok=True)
    import time
    with open(os.path.join(backups.folder(lib.data_dir), time.strftime("library-%Y-%m-%d.db.part")), "wb") as f:
        f.write(os.urandom(9000))  # (a power cut, while one was made)
    assert lib.backup() and backups.wrong(lib.data_dir) is None
    assert sorted(os.listdir(backups.folder(lib.data_dir))) == [time.strftime("library-%Y-%m-%d.db")]  # (looked at, and nothing left beside it)
    real = backups._open

    def busy(path, live=False):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(backups, "_open", busy)
    with pytest.raises(RuntimeError, match="tried again"):
        lib.backup(force=True)
    monkeypatch.setattr(backups, "_open", lambda path, live=False: real(path, live) if live else real(__file__, live))  # (the copy came out wrong)
    with pytest.raises(RuntimeError, match="tried again"):
        lib.backup(force=True)
    assert backups.wrong(lib.data_dir) is None and not lib.note


def test_what_was_left_beside_the_backups_goes(lib, media):
    p = lib.backup()
    for end, data in (("-wal", b""), ("-shm", b"x" * 9)):
        with open(p + end, "wb") as f:
            f.write(data)
    backups.prune(lib.data_dir, 7)
    assert os.listdir(os.path.dirname(p)) == [os.path.basename(p)]
    with open(p + "-wal", "wb") as f:
        f.write(b"something")
    backups.prune(lib.data_dir, 7)
    assert os.path.exists(p + "-wal")


# ---------------------------------------------------------------- ratings, while the Gallery watches
def seen(lib, fid, *names):  # as the folder watcher does it, a moment after something changed
    folder = next(f for f in lib.folders() if f["id"] == fid)
    scan.index_files(lib.db, folder, list(names))


def rated(lib, media, n, of=None):
    for i in range(1, n + 1):
        image(media / f"p{i}.png", seed=i)
    fid, _ = add(lib, media)
    for i in of or range(1, n + 1):
        lib.mark(files(lib)[f"p{i}.png"]["id"], rating=i)
    return fid


def ratings(lib, names):
    return [rating(lib, f"p{i}.png")[0] if rating(lib, f"p{i}.png") else None for i in names]


def test_one_deleted_and_the_rest_renumbered_one_by_one(lib, media):
    fid = rated(lib, media, 5)
    os.remove(media / "p2.png")
    seen(lib, fid, "p2.png")
    for i in (3, 4, 5):
        os.rename(media / f"p{i}.png", media / f"p{i - 1}.png")
        seen(lib, fid, f"p{i}.png", f"p{i - 1}.png")
    assert ratings(lib, (1, 2, 3, 4)) == [1, 3, 4, 5]


def test_one_deleted_and_the_rest_renumbered_at_once(lib, media):
    fid = rated(lib, media, 5)
    os.remove(media / "p2.png")
    seen(lib, fid, "p2.png")
    for i in (3, 4, 5):
        os.rename(media / f"p{i}.png", media / f"p{i - 1}.png")
    seen(lib, fid, *(f"p{i}.png" for i in (2, 3, 4, 5)))
    assert ratings(lib, (1, 2, 3, 4)) == [1, 3, 4, 5]


@pytest.mark.parametrize("order", [(4, 3, 2), (2, 3, 4)])
def test_a_rating_doesnt_go_to_the_unrated_one_after_it(lib, media, order):
    """p2 deleted, p3 (rated) and p4 (not) renumbered: p3's rating goes with it, and p4 has none of anyone's."""
    fid = rated(lib, media, 4, of=(2, 3))
    os.remove(media / "p2.png")
    for i in (3, 4):
        os.rename(media / f"p{i}.png", media / f"p{i - 1}.png")
    seen(lib, fid, *(f"p{i}.png" for i in order))
    assert ratings(lib, (2, 3)) == [3, None]


def test_deleted_then_another_unrated_one_given_its_name(lib, media):
    fid = rated(lib, media, 3, of=(2,))
    os.remove(media / "p2.png")
    seen(lib, fid, "p2.png")
    with lib.db.write() as c:
        c.execute("UPDATE files SET gone=gone-8 WHERE missing=1")
    os.rename(media / "p3.png", media / "p2.png")
    seen(lib, fid, "p2.png", "p3.png")
    assert ratings(lib, (2,)) == [None]


@pytest.mark.parametrize("first", ["a", "b"])
def test_a_rating_follows_its_picture_to_another_library_folder(lib, media, first):
    """With the Gallery closed: a rated picture moved to another library folder, and an unrated one given its name."""
    a, b = media / "a", media / "b"
    for d in (a, b):
        d.mkdir(parents=True)
    image(a / "p2.png", seed=2)
    image(a / "p3.png", seed=3)
    image(b / "other.png", seed=9)
    ids = [add(lib, d)[0] for d in ((a, b) if first == "a" else (b, a))]
    lib.mark(files(lib)["p2.png"]["id"], rating=2)
    os.rename(a / "p2.png", b / "q.png")
    os.rename(a / "p3.png", a / "p2.png")
    later = {}
    for f in lib.folders():
        got = scan.scan_folder(lib.db, f, settle=False)
        later[f["id"]] = got.get("later", [])
    here = {fp for some in later.values() for _, fp in some}
    for f in lib.folders():
        scan.index_files(lib.db, f, [rel for rel, _ in later[f["id"]]], here=here)
    assert len(ids) == 2 and rating(lib, "q.png") == (2,) and rating(lib, "p2.png") is None


@pytest.mark.parametrize("order", [("p2.png", "q.png", "p3.png"), ("q.png", "p2.png", "p3.png")])
def test_its_own_picture_back_under_another_name_at_the_same_moment(lib, media, order):
    fid = rated(lib, media, 3, of=(2,))
    os.rename(media / "p2.png", media.parent / "p2.png")
    seen(lib, fid, "p2.png")
    os.rename(media / "p3.png", media / "p2.png")
    os.rename(media.parent / "p2.png", media / "q.png")
    seen(lib, fid, *order)
    assert rating(lib, "q.png") == (2,) and rating(lib, "p2.png") is None
    got = files(lib)
    folder = str(media)
    for n in ("p2.png", "q.png"):  # each record says what its file is
        with lib.db.read() as c:
            size, fp = c.execute("SELECT size, fp FROM files WHERE id=?", (got[n]["id"],)).fetchone()
        assert scan.fingerprint(os.path.join(folder, n), size) == fp


def test_what_a_cut_short_backup_left_goes(lib, media):
    at = backups.folder(lib.data_dir)
    os.makedirs(at, exist_ok=True)
    left = [f"library-2026-01-02.db.part{x}" for x in ("", "-wal", "-shm")]
    for f in (*left, "mine.db.part"):
        open(os.path.join(at, f), "wb").write(b"x")
    lib.backup()
    assert [f for f in os.listdir(at) if ".part" in f] == ["mine.db.part"]


def test_better_versions_put_in_the_place_of_several(lib, media):
    fid = rated(lib, media, 3)
    for i in (1, 2, 3):
        image(media / "up" / f"p{i}.png", (64, 48), seed=10 + i)
    scan_now(lib, fid)
    with lib.db.write() as c:
        c.execute("UPDATE files SET first_seen=first_seen-7200")
    for i in (1, 2, 3):
        shutil.move(media / "up" / f"p{i}.png", media / "p.tmp")
        os.replace(media / "p.tmp", media / f"p{i}.png")
    scan_now(lib, fid)
    assert ratings(lib, (1, 2, 3)) == [1, 2, 3]
    assert Library and all(r["width"] == 64 for n, r in files(lib).items() if n.startswith("p"))
