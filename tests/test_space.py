"""Free up space (space.py): what's cleared is only what isn't needed, and a run of steps in History undone together."""
import os
import shutil
import sqlite3
import threading
import time

import pytest

from conftest import image
from mlgallery import backups, bulk, fileops, private, space, thumbs
from test_private import H, on
from test_scan import add, scan_now


@pytest.fixture
def six(lib, media):
    for k in range(6):
        image(media / ("in" if k > 3 else "") / f"p{k}.png", seed=k + 1)
    folder = add(lib, media)[0]
    ids = {i["name"]: i["id"] for i in lib.files()["items"]}
    for i in ids.values():
        assert lib.thumbs.get(i) and lib.thumbs.get(i, 512)
    return folder, ids


def clear_gone(lib, mine=False):  # (as the page does it: those it lists)
    g = space.gone(lib)
    return space.clear(lib, "gone", mine, g["plain"]["ids"] + g["yours"]["ids"])["n"]


def cached(lib):
    return sorted(f for d, _, fs in os.walk(lib.thumbs.dir) for f in fs)


def of(lib, i):
    """The thumbnails there are of a file."""
    with lib.db.hide(False), lib.db.read() as c:
        r = c.execute("SELECT * FROM files WHERE id=?", (i,)).fetchone()
    return [f for f in cached(lib) if f.startswith(thumbs.key(r) + "_")]


def went(lib, folder, *paths, ago=3600):
    """Deleted in Explorer a while ago."""
    for p in paths:
        os.remove(p)
    lib_scan(lib, folder)
    with lib.db.write() as c:
        c.execute("UPDATE files SET gone=? WHERE missing=1", (time.time() - ago,))


def lib_scan(lib, folder):
    scan_now(lib, folder)


def test_thumbnails(lib, media, six):
    folder, ids = six
    assert space.overview(lib)["thumbs"]["spare"] == 0 and len(cached(lib)) == 12
    went(lib, folder, media / "p0.png")
    lib.thumbs.make(lib.thumbs._row(ids["p1.png"]), 300)  # (a size from before)
    odd = os.path.join(lib.thumbs.dir, "ab", "notes.txt")
    os.makedirs(os.path.dirname(odd), exist_ok=True)
    open(odd, "w").close()
    t = space.overview(lib)["thumbs"]
    assert t["spare"] == 3 and t["spare_bytes"] > 0
    r = space.clear(lib, "thumbs")
    assert r == {"n": 3, "bytes": t["spare_bytes"]} and not of(lib, ids["p0.png"]) and len(of(lib, ids["p1.png"])) == 2
    assert os.path.exists(odd) and len(cached(lib)) == 11
    image(media / "p0.png", seed=1)  # back again: with its record, and its thumbnail made anew
    lib_scan(lib, folder)
    assert lib.thumbs.get(ids["p0.png"])


def test_a_drive_that_is_away_keeps_its_thumbnails_and_records(lib, media, six):
    folder, ids = six
    went(lib, folder, media / "p0.png")
    os.rename(media, str(media) + "-away")
    assert space.clear(lib, "gone", True, list(ids.values())) == {"n": 0, "bytes": 0}  # (not said to be away yet: its folder isn't there)
    lib_scan(lib, folder)
    assert not lib.folders()[0]["online"]
    assert space.gone(lib)["plain"]["n"] == 0
    space.clear(lib, "thumbs")
    assert len(cached(lib)) == 10


def test_private_ones_are_needed_too_and_not_told_of(lib, media, six):
    folder, ids = six
    private.change(lib, "folder", True, folder=folder, rel="in")
    with lib.db.hide():
        assert lib.files()["total"] == 4
        assert space.overview(lib)["thumbs"]["spare"] == 0
        space.clear(lib, "thumbs")
        assert space.tidy(lib) is True
    assert len(cached(lib)) == 12
    went(lib, folder, media / "in" / "p4.png", media / "p0.png")
    with lib.db.hide():
        assert [i["name"] for i in space.gone(lib)["plain"]["items"]] == ["p0.png"] and space.overview(lib)["gone"]["n"] == 1
        assert space.clear(lib, "gone", True, list(ids.values()))["n"] == 1
    with lib.db.read() as c:
        assert [r[0] for r in c.execute("SELECT name FROM files WHERE missing=1")] == ["p4.png"]


def test_what_the_trash_sends_away_and_once_a_day(lib, media, six, monkeypatch):
    folder, ids = six
    monkeypatch.setattr("mlgallery.inuse.recycle", lambda p, *a: shutil.rmtree(p) if os.path.isdir(p) else os.remove(p))
    shutil.copy(media / "p1.png", media / "p1 copy.png")
    lib_scan(lib, folder)
    fileops.trash(lib.db, [ids["p0.png"], ids["p1.png"], ids["p2.png"]])
    before = of(lib, ids["p0.png"]) + of(lib, ids["p2.png"])
    assert len(before) == 4 and lib.empty_trash([ids["p0.png"], ids["p1.png"]])["emptied"] == 2
    left = cached(lib)
    assert len(left) == 10 and set(before) - set(left) == set(before[:2])  # (p1's copy has the same; p2 is still in the Trash)
    # a picture the index doesn't know at all: gone by itself, once a day; one that's gone from its folder waits for you
    went(lib, folder, media / "p3.png")
    with lib.db.write() as c:
        c.execute("DELETE FROM files WHERE id=?", (ids["p4.png"],))
    lib.looking = True
    assert space.tidy(lib) is False and len(cached(lib)) == 10
    lib.looking = False
    assert space.tidy(lib) is True and len(cached(lib)) == 8 and of(lib, ids["p3.png"])
    # nor when the index knows hardly any (a new one, after the old was lost)
    with lib.db.write() as c:
        c.execute("DELETE FROM library_meta WHERE key='thumbs_tidied'")
        c.execute("DELETE FROM files WHERE name<>'p5.png'")
    assert space.tidy(lib) is True and len(cached(lib)) == 8


def test_the_records_of_what_is_gone(lib, media, six):
    folder, ids = six
    bulk.apply(lib.db, [ids["p1.png"]], "rate", 4)
    bulk.apply(lib.db, [ids["p1.png"], ids["p5.png"]], "tag", "dusk")
    bulk.apply(lib.db, [ids["p1.png"]], "tag", "only there")
    went(lib, folder, media / "p0.png", media / "p1.png", media / "p2.png")
    image(media / "p2.png", seed=3)  # (back, but not looked at yet)
    g = space.gone(lib)
    assert g["plain"]["n"] == 1 and [i["name"] for i in g["yours"]["items"]] == ["p1.png"]
    assert g["yours"]["items"][0]["yours"] == {"marks": 1, "tags": 2} and g["plain"]["items"][0]["folder"] == "media"
    assert clear_gone(lib) == 1 and len(backups.listing(lib.data_dir)) == 1
    with lib.db.read() as c:
        assert {r[0] for r in c.execute("SELECT name FROM files WHERE missing=1")} == {"p1.png", "p2.png"}
        last = c.execute("SELECT MAX(id) FROM files").fetchone()[0]
    assert clear_gone(lib, mine=True) == 1
    with lib.db.read() as c:
        assert [r[0] for r in c.execute("SELECT name FROM tags")] == ["dusk"]  # (the tag only it had is gone too)
    lib_scan(lib, folder)
    image(media / "new.png", seed=50)
    lib_scan(lib, folder)
    with lib.db.read() as c:
        assert c.execute("SELECT id FROM files WHERE name='new.png'").fetchone()[0] > last  # (no number is given out twice)
        assert c.execute("SELECT missing FROM files WHERE name='p2.png'").fetchone()[0] == 0
    # what they were is in the backup made just before
    with sqlite3.connect(backups.listing(lib.data_dir)[-1]) as c:
        assert c.execute("SELECT rating FROM marks").fetchone()[0] == 4


def test_nothing_is_forgotten_when_no_backup_can_be_made(lib, media, six, monkeypatch):
    folder, ids = six
    went(lib, folder, media / "p0.png")
    monkeypatch.setattr(lib, "backup", lambda force=False: (_ for _ in ()).throw(RuntimeError("no room")))

    async def go(c):
        r = await c.post("/api/space/clear", json={"what": "gone", "mine": True, "ids": list(ids.values())}, headers=H)
        assert r.status == 422 and "no room" in (await r.json())["error"]
        for bad in ({"what": "everything"}, {"what": "gone", "mine": True}, {"what": "gone", "ids": ["1"]}):
            assert (await c.post("/api/space/clear", json=bad, headers=H)).status == 422
    on(lib, go)
    assert space.gone(lib)["plain"]["n"] == 1 and of(lib, ids["p0.png"])


def test_a_sidecar_stays_beside_what_is_gone(lib, media, six):
    folder, ids = six
    with lib.db.write() as c:
        c.execute("INSERT INTO library_meta (key, value) VALUES ('xmp_sidecars', '1')")
        c.execute("INSERT INTO xmp_written (file_id, path) VALUES (?, ?)", (ids["p0.png"], str(media / "p0.png.xmp")))
    went(lib, folder, media / "p0.png")
    assert clear_gone(lib, mine=True) == 1
    with lib.db.read() as c:
        assert c.execute("SELECT COUNT(*) FROM xmp_gone").fetchone()[0] == 0


def test_backups(lib, media, six):
    folder, ids = six
    d = backups.folder(lib.data_dir)
    good = lib.backup(force=True)  # (nothing of yours in it)
    bulk.apply(lib.db, [ids["p1.png"]], "rate", 4)
    good = lib.backup(force=True)
    for day in (1, 2, 3):
        shutil.copy(good, os.path.join(d, f"library-2020-01-0{day}.db"))
    damaged = os.path.join(lib.data_dir, "library-damaged-2020-01-01-000000.db")
    open(damaged, "wb").write(b"x" * 5000)
    b = space.overview(lib)["backups"]
    assert (b["n"], b["spare"]) == (4, 3)
    assert space.clear(lib, "backups") == {"n": 3, "bytes": b["spare_bytes"]}
    assert backups.listing(lib.data_dir) == [good] and os.path.exists(damaged)  # (what's in that one may be nowhere else)
    assert space.overview(lib)["damaged"] == {"n": 1, "bytes": 5000} and space.clear(lib, "damaged") == {"n": 1, "bytes": 5000}
    assert not os.path.exists(damaged) and os.path.exists(lib.db.path) and backups.listing(lib.data_dir) == [good]
    # none that's any good: none is deleted
    open(good, "wb").write(b"x" * 5000)
    open(os.path.join(d, "library-2020-01-01.db"), "wb").write(b"y" * 5000)
    assert space.clear(lib, "backups")["n"] == 0 and len(backups.listing(lib.data_dir)) == 2


def test_the_fullest_backup_stays(lib, media, six):
    folder, ids = six
    bulk.apply(lib.db, list(ids.values()), "rate", 4)
    full = os.path.join(backups.folder(lib.data_dir), "library-2020-01-01.db")
    os.replace(lib.backup(force=True), full)
    bulk.apply(lib.db, [i for n, i in ids.items() if n != "p0.png"], "rate", 0)
    new = lib.backup(force=True)
    assert space.clear(lib, "backups")["n"] == 0 and backups.listing(lib.data_dir) == [full, new]


def test_the_index_gets_smaller_while_it_is_read(lib, media, six):
    folder, ids = six
    with lib.db.write() as c:
        c.execute("CREATE TABLE big (x BLOB)")
        c.executemany("INSERT INTO big VALUES (?)", [(b"z" * 9000,)] * 400)
    with lib.db.write() as c:
        c.execute("DROP TABLE big")
    x = space.overview(lib)["index"]
    assert x["free"] > 3e6
    r = space.clear(lib, "index")
    assert r["bytes"] > 3e6 and space.overview(lib)["index"]["free"] == 0
    assert os.path.getsize(lib.db.path) < x["bytes"] - 3e6
    assert lib.files()["total"] == 6 and lib.files(q="p3")["total"] == 1 and backups.sound(lib.db.path, live=True)


def test_it_can_be_read_and_written_meanwhile(lib, media, six):
    folder, ids = six
    wrong, stop = [], threading.Event()

    def read():
        while not stop.is_set():
            try:
                assert lib.files()["total"] == 6 and lib.files(q="p3")["total"] == 1
            except Exception as ex:
                wrong.append(ex)

    def write():
        n = 0
        while not stop.is_set():
            try:
                n += 1
                lib.set_note(ids["p1.png"], f"note {n}")
            except Exception as ex:
                wrong.append(ex)
    at = [threading.Thread(target=f) for f in (read, read, read, write)]
    for t in at:
        t.start()
    for _ in range(4):
        space.clear(lib, "index")
        time.sleep(0.05)
    stop.set()
    for t in at:
        t.join(20)
    assert not wrong and backups.sound(lib.db.path, live=True)


# ---------------------------------------------------------------- what the second reader found
def test_not_while_folders_are_still_looked_through(lib, media, six):
    folder, ids = six
    went(lib, folder, media / "p0.png")
    lib.looking = True
    with pytest.raises(fileops.OpError, match="still looking"):
        clear_gone(lib)
    lib.looking = False
    assert clear_gone(lib) == 1


def test_busy_from_the_first_folder_to_the_last_step(lib, media, tmp_path, monkeypatch):
    from mlgallery import library
    image(media / "a.png")
    seen, real = [], library.scanner.to_copies
    monkeypatch.setattr(library.scanner, "to_copies", lambda db: (seen.append((lib.busy, lib.scanning)), real(db))[1])
    assert not lib.busy
    lib.add_folder(str(media))
    threading.Thread(target=lib._scan_loop, daemon=True).start()
    end = time.time() + 20
    while (lib.busy or not seen) and time.time() < end:
        time.sleep(0.02)
    assert seen[0] == (True, None) and not lib.busy
    lib.stop()


def test_a_drive_mounted_inside_that_is_away(lib, media, six, monkeypatch):
    folder, ids = six
    real = os.scandir

    def scandir(p="."):
        if os.path.basename(str(p)) == "in":
            raise PermissionError(13, "away")
        return real(p)
    bulk.apply(lib.db, [ids["p4.png"]], "rate", 5)
    monkeypatch.setattr(os, "scandir", scandir)
    with lib.db.write() as c:
        c.execute("UPDATE files SET missing=1, gone=? WHERE rel LIKE 'in/%'", (time.time() - 90000,))
    assert space.gone(lib)["yours"]["n"] == 0 and space.overview(lib)["gone"]["n"] == 0
    assert space.clear(lib, "gone", True, list(ids.values()))["n"] == 0
    monkeypatch.undo()
    shutil.rmtree(media / "in")  # (the folder itself deleted: they're gone)
    assert space.gone(lib)["yours"]["n"] == 1 and space.gone(lib)["plain"]["n"] == 1


def test_only_what_was_listed_is_cleared(lib, media, six):
    folder, ids = six
    went(lib, folder, media / "p0.png")
    listed = space.gone(lib)["plain"]["ids"]
    went(lib, folder, media / "p1.png", media / "p2.png")
    assert space.clear(lib, "gone", True, listed)["n"] == 1 and space.gone(lib)["plain"]["n"] == 2


def test_two_clearings_a_day_leave_both_backups(lib, media, six):
    folder, ids = six
    bulk.apply(lib.db, [ids["p0.png"], ids["p1.png"]], "rate", 4)
    lib.backup(force=True)
    went(lib, folder, media / "p0.png")
    assert clear_gone(lib, mine=True) == 1
    assert len(backups.listing(lib.data_dir)) == 1
    lib.backup(force=True)  # (Back up now)
    went(lib, folder, media / "p1.png")
    assert clear_gone(lib, mine=True) == 1
    lib.backup(force=True)
    there = backups.listing(lib.data_dir)
    assert [backups.said(p) for p in there] == [2, 1, 0] and there[-1].endswith(time.strftime("%Y-%m-%d.db"))
    lib.backup(force=True)
    assert backups.listing(lib.data_dir) == there and backups.day(there[0]) == backups.day(there[-1])
    # the last 7 days are kept, however many a day has
    for d in range(1, 10):
        shutil.copy(there[0], os.path.join(backups.folder(lib.data_dir), f"library-2020-01-0{d}.db"))
    backups.prune(lib.data_dir, 7)
    left = [os.path.basename(p) for p in backups.listing(lib.data_dir)]
    assert left[-3:] == [os.path.basename(p) for p in there] and len({x[:18] for x in left}) in (7, 8)


def test_the_same_picture_gone_twice(lib, media, six):
    folder, ids = six
    shutil.copy(media / "p0.png", media / "twin.png")
    lib_scan(lib, folder)
    bulk.apply(lib.db, [ids["p0.png"]], "rate", 4)
    went(lib, folder, media / "p0.png", media / "twin.png")
    assert clear_gone(lib) == 1 and len(of(lib, ids["p0.png"])) == 2  # (the rated one is still listed, with its thumbnail)


def test_one_at_a_time(lib, six):
    with lib.space_lock:
        with pytest.raises(fileops.OpError):
            space.clear(lib, "thumbs")
    space.clear(lib, "thumbs")


# ---------------------------------------------------------------- a run of steps in History
def runs(lib):
    return fileops.history(lib.db, runs=True)


def test_a_run_of_deletes_and_rejects(lib, media, six):
    folder, ids = six
    p = [ids[f"p{k}.png"] for k in range(6)]
    for i in p[:3]:
        fileops.trash(lib.db, [i])
        bulk.apply(lib.db, [p[5]], "rate", 1 + p.index(i))  # (something else in between)
    lines = runs(lib)
    assert [o["summary"] for o in lines if o["kind"] == "trash"] == ["Moved 3 files to the Trash"] and len(lines) == 4
    assert len(fileops.history(lib.db)) == 6  # (Ctrl+Z goes by the steps)
    t = next(o for o in lines if o["kind"] == "trash")
    r = fileops.undo_run(lib.db, [s["id"] for s in t["steps"]])
    assert r["undone"] == 3 and lib.files()["total"] == 6 and all(os.path.exists(media / f"p{k}.png") for k in range(3))
    assert next(o for o in runs(lib) if o["kind"] == "trash")["undone"]
    with pytest.raises(fileops.OpError):
        fileops.undo_run(lib.db, [s["id"] for s in t["steps"]])
    # picked, then rejected, then neither: back to what each was before the run
    bulk.apply(lib.db, [p[0]], "flag", 1)
    with lib.db.write() as c:
        c.execute("UPDATE ops SET at=at-5000")
    for i, v in ((p[0], -1), (p[1], 1), (p[1], -1), (p[2], -1), (p[0], 0)):
        bulk.apply(lib.db, [i], "flag", v)
    f = [o for o in runs(lib) if o["kind"] == "flags"]
    assert [o["summary"] for o in f] == ["Rejected 3 files, picked 1 file and cleared the flag of 1 file", "Picked p0.png"]
    assert f[0]["steps"][0]["summary"] == "Cleared the flag of p0.png" and fileops.history(lib.db)[0]["summary"] == "Cleared the flag of 1 file"
    fileops.undo_run(lib.db, [s["id"] for s in f[0]["steps"]])
    with lib.db.read() as c:
        assert dict(c.execute("SELECT file_id, flag FROM flags").fetchall()) == {p[0]: 1}


def test_a_run_partly_emptied_or_mixed_up(lib, media, six, monkeypatch):
    folder, ids = six
    monkeypatch.setattr("mlgallery.inuse.recycle", lambda p, *a: os.remove(p))
    p = [ids[f"p{k}.png"] for k in range(6)]
    for i in p[:3]:
        fileops.trash(lib.db, [i])
    lib.empty_trash([p[1]])
    t = next(o for o in runs(lib) if o["kind"] == "trash")
    r = fileops.undo_run(lib.db, [s["id"] for s in t["steps"]])
    assert r["undone"] == 2 and r["gone"] == [p[1]]
    for i in p[3:5]:
        fileops.trash(lib.db, [i])
    ops = [o["id"] for o in fileops.history(lib.db) if not o["undone"]]
    for bad in (ops, [], "1", [True], ["1"], None):  # (an Emptied step among them; not a list of steps)
        with pytest.raises(fileops.OpError):
            fileops.undo_run(lib.db, bad)
    lib.empty_trash()
    ops = [o["id"] for o in fileops.history(lib.db) if o["kind"] == "trash" and not o["undone"]]
    with pytest.raises(fileops.OpError, match="Recycle Bin"):
        fileops.undo_run(lib.db, ops)
    assert all(o["undone"] for o in fileops.history(lib.db) if o["kind"] == "trash")


def test_a_run_with_a_folder_that_was_taken_out(lib, media, six, tmp_path, monkeypatch):
    folder, ids = six
    other = tmp_path / "other"
    image(other / "x.png", seed=70)
    fid = add(lib, other)[0]
    x = next(i["id"] for i in lib.files()["items"] if i["name"] == "x.png")
    fileops.trash(lib.db, [x])
    fileops.trash(lib.db, [ids["p1.png"]])
    lib.remove_folder(fid)
    steps = [s["id"] for s in next(o for o in runs(lib) if o["kind"] == "trash")["steps"]]
    r = fileops.undo_run(lib.db, steps)
    assert (r["undone"], r["failed"], r["gone"], r["out"]) == (1, [x], [], 1)
    left = [o["id"] for o in fileops.history(lib.db) if o["kind"] == "trash" and not o["undone"]]
    assert left == [steps[1]]  # (that one is still there to undo)
    # added again, but it can't be put back just now: still there to undo
    fileops.trash(lib.db, [ids["p2.png"]])
    add(lib, other)
    real = fileops.moves.rename

    def rename(a, b):
        if str(a).endswith("x.png"):
            raise PermissionError(13, "no")
        return real(a, b)
    monkeypatch.setattr(fileops.moves, "rename", rename)
    monkeypatch.setattr(fileops.inuse, "Patience", lambda *a: lambda fn, *b: fn(*b))
    todo = [o["id"] for o in fileops.history(lib.db) if o["kind"] == "trash" and not o["undone"]]
    r = fileops.undo_run(lib.db, todo)
    assert r["undone"] == 1 and r["failed"] == [x]
    assert [o["id"] for o in fileops.history(lib.db) if o["kind"] == "trash" and not o["undone"]] == left
    monkeypatch.undo()
    assert fileops.undo_run(lib.db, left)["undone"] == 1 and os.path.exists(other / "x.png")


def test_a_run_with_something_private_in_it(lib, media, six):
    folder, ids = six
    for n in ("p0.png", "p4.png", "p1.png"):
        fileops.trash(lib.db, [ids[n]])
    ops = [o["id"] for o in fileops.history(lib.db)]
    private.change(lib, "folder", True, folder=folder, rel="in")

    async def go(c):
        t = (await (await c.get("/api/ops?runs=1", headers=H)).json())["ops"][0]
        assert len(t["steps"]) == 2 and t["summary"] == "Moved 2 files to the Trash"
        assert (await c.post("/api/ops/undo", json={"ids": ops}, headers=H)).status == 404
        r = await c.post("/api/ops/undo", json={"ids": [s["id"] for s in t["steps"]]}, headers=H)
        assert r.status == 200 and (await r.json())["undone"] == 2
    on(lib, go)


def test_a_phone_has_none_of_it():
    from mlgallery import remote
    assert not any(remote.allowed(m, p) for m, p in (("GET", "/api/space"), ("GET", "/api/space/gone"), ("POST", "/api/space/clear"), ("POST", "/api/ops/undo")))
