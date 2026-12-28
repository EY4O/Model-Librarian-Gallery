"""The nuclear option (nuke.py): all the library knew is gone, the files aren't, and it's never done by accident."""
import asyncio
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from conftest import image
from mlgallery import backups, fileops, libraries, nuke, private, remote, server
from mlgallery.library import Library
from test_private import H, on
from test_scan import add, scan_now

HERE = os.path.dirname(os.path.abspath(__file__))


def seen(folder):
    """Every file there: its bytes and its date."""
    return {os.path.relpath(p, folder): (open(p, "rb").read(), os.stat(p).st_mtime_ns) for d, _, fs in os.walk(folder) for f in fs for p in [os.path.join(d, f)]}


# someone's own, in a data folder of their choosing: not the Gallery's, whatever it looks like
MINE = ["backups/mine.db", "import.json", "mine.txt", "thumbs/ab/film.part", "thumbs/downloads/holiday/beach.webp", "thumbs/mine.png",
        "thumbs/projects/draft.tmp", "webview/Cache/mine.png"]


@pytest.fixture
def used(lib, media):
    """A library somebody has used: rated, tagged, noted, backed up, with thumbnails, a sidecar and files of others in its folder."""
    for k in range(4):
        image(media / f"p{k}.png", seed=k + 1)
    (media / "p1.png.xmp").write_text("<x/>")
    add(lib, media)
    ids = {i["name"]: i["id"] for i in lib.files()["items"]}
    for i in ids.values():
        assert lib.thumbs.get(i)
    lib.mark(ids["p0.png"], rating=5)
    lib.set_kinds(["photos"])
    lib.backup()
    d = lib.data_dir
    open(os.path.join(d, "library-damaged-2026-01-01-000000.db"), "wb").write(b"x")
    os.makedirs(os.path.join(d, "thumbs", "downloads", "ab"))
    open(os.path.join(d, "thumbs", "downloads", "ab", "ab" * 20 + ".webp"), "wb").write(b"x")
    for mine in MINE:
        os.makedirs(os.path.dirname(os.path.join(d, mine)), exist_ok=True)
        open(os.path.join(d, mine), "w").write("not the Gallery's")
    os.makedirs(os.path.join(d, "thumbs", "my empty folder"))
    return ids


def start(data):
    """What the start does with it (as __main__), without the program."""
    note = nuke.due(data)
    done = nuke.wipe(data, data, note) if note else nuke.done_before(data)
    if not done:
        return None
    lib = Library(data)
    nuke.begin(lib, done)
    nuke.rest(lib)
    return lib


def later(monkeypatch, seconds):
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + seconds)


def asked(lib, word="nuke "):
    nuke.ask(lib, word, nuke.overview(lib)["key"])


def test_all_it_knew_is_gone_and_the_files_are_not(lib, media, used):
    was, d = seen(media), lib.data_dir
    o = nuke.overview(lib)
    assert (o["pictures"], o["rated"], o["backups"], o["trash"], o["unseen"]) == (4, 1, 2, 0, False) and o["bytes"] > 0
    asked(lib)
    assert lib.files()["total"] == 4  # (nothing yet: it's done at the next start)
    lib.stop()
    new = start(d)
    try:
        assert new.wiped and new.note is None and new.files()["total"] == 0 and new.folders() == [] and new.kinds == ["photos"]
        assert not backups.listing(d) and not backups.damaged(d) and not os.path.exists(os.path.join(d, nuke.NOTE))
        left = sorted(os.path.relpath(os.path.join(p, f), d).replace(os.sep, "/") for p, _, fs in os.walk(d) for f in fs if not f.startswith("library.db"))
        assert left == MINE and os.path.isdir(os.path.join(d, "thumbs", "my empty folder"))
        assert seen(media) == was
        with new.db.read() as c:
            assert c.execute("SELECT COUNT(*) FROM ops").fetchone()[0] == 0
        add(new, media)  # (the same folder again: found anew, with nothing of before, and no number used twice)
        items = new.files()["items"]
        assert len(items) == 4 and not any(i.get("rating") for i in items) and not {i["id"] for i in items} & set(used.values())
        assert start(d) is None  # and it's done once
    finally:
        new.stop()


def test_only_when_it_was_meant(lib, used, monkeypatch):
    key = nuke.overview(lib)["key"]
    for word, k in (("", key), ("nuk", key), ("NUKE", None), ("NUKE", "x"), ("NUKE", key)):  # (a key is good for one try with the word)
        with pytest.raises(fileops.OpError):
            nuke.ask(lib, word, k)
    assert nuke.due(lib.data_dir) is None
    asked(lib)
    assert nuke.due(lib.data_dir)
    later(monkeypatch, nuke.SOON + 5)  # (the restart never came: not days later, and that's said)
    assert nuke.due(lib.data_dir) is None and "wasn't wiped" in nuke.dropped(lib.data_dir)
    assert nuke.dropped(lib.data_dir) is None  # (once)


def test_not_with_files_in_the_trash(lib, media, used):
    fileops.trash(lib.db, [used["p2.png"]])
    assert nuke.overview(lib)["trash"] == 1
    with pytest.raises(fileops.OpError, match="Trash"):
        asked(lib)
    assert nuke.due(lib.data_dir) is None


def test_what_is_out_of_sight_in_the_trash_is_said_but_not_what(lib, media, used):
    image(media / "zebra" / "z.png", seed=9)
    folder = lib.folders()[0]["id"]
    scan_now(lib, folder)
    z = next(i["id"] for i in lib.files()["items"] if i["name"] == "z.png")
    fileops.trash(lib.db, [z])
    private.change(lib, "folder", True, folder=folder, rel="zebra")
    with lib.db.hide():
        o = nuke.overview(lib)
        assert o["trash"] == 0 and o["unseen"] and "zebra" not in json.dumps(o)
        with pytest.raises(fileops.OpError, match="out of sight"):
            nuke.ask(lib, "NUKE", o["key"])


def test_cut_short_it_goes_on_and_never_onto_another_library(lib, used, monkeypatch, tmp_path):
    d = lib.data_dir
    copy = nuke.copy(lib, str(tmp_path))
    asked(lib)
    lib.stop()
    real = nuke._names
    monkeypatch.setattr(nuke, "_names", lambda top: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        nuke.wipe(d, d, nuke.due(d))
    monkeypatch.setattr(nuke, "_names", real)
    assert not os.path.exists(os.path.join(d, "library.db"))
    later(monkeypatch, 90000)
    note = nuke.due(d)
    assert note and note["begun"]  # (tomorrow too: what's left is the rest of it)
    os.replace(copy, os.path.join(d, "library.db"))  # (the copy put back instead)
    assert nuke.due(d) is None and nuke.dropped(d) and backups.listing(d)
    back = Library(d)
    assert back.files()["total"] == 4
    back.stop()


def test_begun_with_nothing_gone_is_over_in_ten_minutes_too(lib, used, monkeypatch):
    d = lib.data_dir
    asked(lib)
    lib.stop()
    monkeypatch.setattr(nuke, "_index_gone", lambda data: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):  # (the power went, say)
        nuke.wipe(d, d, nuke.due(d))
    assert nuke.due(d)["begun"]
    later(monkeypatch, nuke.SOON + 5)
    assert nuke.due(d) is None and "cut short" in nuke.dropped(d)


def test_the_thumbnails_go_on_at_the_next_start(lib, used, media):
    d = lib.data_dir
    asked(lib)
    lib.stop()
    nuke.wipe(d, d, nuke.due(d))  # (and it's ended here, before the new library's there)
    done = nuke.done_before(d)
    assert done["keep"]["kind"] and nuke.due(d) is None and nuke.dropped(d) is None and [1 for f in nuke.space._kept(os.path.join(d, "thumbs")) if f[0]]
    new = Library(d)
    nuke.begin(new, done)
    new._stop.set()  # (closed again at once)
    nuke.rest(new)
    new.stop()
    assert nuke.done_before(d) is None and nuke.dropped(d) is None  # (it's not wiped twice)
    new = Library(d)
    add(new, media)
    assert new.thumbs.get(new.files()["items"][0]["id"])
    fresh = os.path.join(d, "thumbs", "cd", "cd" * 16 + "_400.webp")
    os.makedirs(os.path.dirname(fresh), exist_ok=True)
    open(fresh, "wb").write(b"x")
    os.utime(fresh, (time.time() + 5,) * 2)
    nuke.rest(new)
    assert [f[2] for f in nuke.space._kept(new.thumbs.dir) if f[0] or f[1]] == [fresh]  # (one of the new library's)
    assert not os.path.exists(os.path.join(d, nuke.NOTE)) and new.files()["total"] == 4
    new.stop()


def test_a_file_put_in_the_trash_at_the_last_moment(lib, used):
    d = lib.data_dir
    asked(lib)
    fileops.trash(lib.db, [used["p3.png"]])  # (from a phone, say, as the Gallery closes)
    lib.stop()
    with pytest.raises(nuke.Off, match="Trash"):
        nuke.wipe(d, d, nuke.due(d))
    assert nuke.due(d) is None and backups.listing(d)
    again = Library(d)
    nuke.off(again)
    assert again.files()["total"] == 3 and fileops.restore(again.db, [used["p3.png"]])["restored"] == 1
    again.stop()


@pytest.mark.parametrize("what", ["the index is in use", "the note can't be written"])
def test_when_it_cannot_be_done_the_library_is_whole(lib, used, monkeypatch, what):
    d = lib.data_dir
    asked(lib)
    lib.stop()
    note = nuke.due(d)

    def no(*a, **k):
        raise PermissionError(13, "in use")
    monkeypatch.setattr(nuke, *(("_index_gone", no) if what.startswith("the index") else ("_write", no)))
    with pytest.raises(nuke.Off, match="as it was"):
        nuke.wipe(d, d, note)
    assert nuke.due(d) is None and backups.listing(d)
    again = Library(d)
    nuke.off(again)
    assert again.files()["total"] == 4
    again.stop()
    monkeypatch.undo()
    nuke._write(d, note)  # (even a note that couldn't be taken away counts for nothing once it's been opened)
    assert nuke.due(d) is None


def test_a_second_start_never_calls_off_one_that_runs(lib, used, monkeypatch):
    d = lib.data_dir
    asked(lib)
    lib.stop()
    first = libraries.Lock(d)
    assert first.acquire()
    try:
        nuke._write(d, {**nuke.due(d), "begun": True})
        assert not nuke.wait(libraries.Lock(d), d, 0.3) and nuke.due(d)
        nuke._write(d, {k: v for k, v in nuke.due(d).items() if k != "begun"})
        assert not nuke.wait(libraries.Lock(d), d, 0.3) and nuke.due(d) is None  # (one that stayed open: off)
    finally:
        first.release()


@pytest.mark.skipif(os.name != "nt", reason="a junction is Windows' own")
def test_a_backups_folder_that_is_a_link_elsewhere(lib, used, tmp_path):
    import _winapi
    d, mine = lib.data_dir, tmp_path / "elsewhere"
    lib.stop()
    os.rename(os.path.join(d, "backups"), mine)
    (mine / "2024" / "to sort").mkdir(parents=True)
    _winapi.CreateJunction(str(mine), os.path.join(d, "backups"))
    lib = Library(d)
    asked(lib)
    lib.stop()
    start(d).stop()
    assert sorted(os.listdir(mine)) == ["2024", "mine.db"] and (mine / "2024" / "to sort").is_dir() and os.path.isjunction(os.path.join(d, "backups"))


def test_a_copy_first_is_the_library_again(lib, media, used, tmp_path):
    out, d = tmp_path / "out", lib.data_dir
    out.mkdir()
    for bad in ("", str(tmp_path / "nowhere"), d, os.path.join(d, "thumbs")):
        with pytest.raises(fileops.OpError):
            nuke.copy(lib, bad)
    one, two = nuke.copy(lib, str(out)), nuke.copy(lib, f'"{out}"')
    assert one != two and sorted(os.listdir(out)) == sorted(os.path.basename(p) for p in (one, two))
    asked(lib)
    lib.stop()
    start(d).stop()
    os.replace(one, os.path.join(d, "library.db"))  # (as the guide says, with the Gallery closed)
    back = Library(d)
    try:
        assert back.files()["total"] == 4 and next(i for i in back.files()["items"] if i["name"] == "p0.png")["rating"] == 5
    finally:
        back.stop()


def test_a_library_that_travels(tmp_path, media, monkeypatch):
    monkeypatch.setenv("MLG_HOME", str(tmp_path / "home"))
    image(media / "a.png")
    libraries.create(str(media), "Trip", {"data": str(tmp_path / "other"), "name": "Other"})
    d = libraries.data_dir(str(media))
    lib = Library(d, str(tmp_path / "home"), str(media))
    libraries.prepare(lib)
    with lib.db.write() as c:
        c.execute("INSERT INTO characters (id, name) VALUES (7, 'Vex')")
    asked(lib)
    lib.stop()
    os.chmod(os.path.join(d, libraries.INFO), 0o444)  # (from a card or a disc)
    done = nuke.wipe(d, str(tmp_path / "home"), nuke.due(d))
    assert done["keep"]["last_character"] == "7"
    info = libraries.info(str(media))
    assert info["name"] == "Trip" and "bring_from" not in info and libraries.is_library(str(media)) and (media / "a.png").exists()
    new = Library(d, str(tmp_path / "home"), str(media))
    libraries.prepare(new)
    assert new.folders() == []
    new.stop()


def test_the_window_cache_goes_and_the_rest_of_it_stays(tmp_path):
    (tmp_path / "Cache" / "webview" / "Cache").mkdir(parents=True)
    (tmp_path / "Cache" / "webview" / "Cache" / "mine.png").write_text("x")
    top = tmp_path / "Cache" / "webview" / "EBWebView" / "Default"  # (a folder of that name above it says nothing)
    for p in ("Cache/Cache_Data/f_1", "Local Storage/x", "Code Cache/js/y"):
        (top / p).parent.mkdir(parents=True, exist_ok=True)
        (top / p).write_text("x")
    assert [os.path.basename(p) for p in nuke._window_cache(str(tmp_path / "Cache"))] == ["f_1"]


def test_asked_of_the_server(lib, used, monkeypatch):
    started, closed = [], []

    async def go(c):
        o = await (await c.get("/api/nuke", headers=H)).json()
        assert o["can"]
        assert (await c.post("/api/nuke", headers=H, json={"word": "no", "key": o["key"]})).status == 422 and not started
        assert (await c.post("/api/nuke", headers=H, json={"word": "NUKE", "key": o["key"]})).status == 200
        assert started == [lib.reopen] and nuke.due(lib.data_dir)
        assert (await c.post("/api/ops/trash", headers=H, json={"selection": [used["p1.png"]]})).status == 503  # (nothing changes any more)
        assert (await c.get("/api/status", headers=H)).status == 200
        await asyncio.sleep(0.5)
        assert closed == [1]
    on(lib, go, server.make_app(lib, H["X-MLG-Token"], quit=lambda: closed.append(1), relaunch=started.append))
    nuke.forget(lib.data_dir)

    def broken(target):
        raise OSError("no launcher")

    async def fails(c):  # (it can't start again: not done, now or later)
        o = await (await c.get("/api/nuke", headers=H)).json()
        assert (await c.post("/api/nuke", headers=H, json={"word": "NUKE", "key": o["key"]})).status >= 400
        assert (await c.post("/api/ops/bulk", headers=H, json={"selection": [used["p1.png"]], "action": "rate", "value": 3})).status == 200  # (and it goes on)
    on(lib, fails, server.make_app(lib, H["X-MLG-Token"], quit=lambda: closed.append(2), relaunch=broken))
    assert closed == [1] and nuke.due(lib.data_dir) is None

    async def alone(c):
        o = await (await c.get("/api/nuke", headers=H)).json()
        assert not o["can"] and (await c.post("/api/nuke", headers=H, json={"word": "NUKE", "key": o["key"]})).status == 422
    on(lib, alone)
    assert nuke.due(lib.data_dir) is None


def test_never_from_a_phone():
    assert not any(remote.allowed(m, p) for m, p in (("GET", "/api/nuke"), ("POST", "/api/nuke"), ("POST", "/api/nuke/copy")))


# ---------------------------------------------------------------- the program itself, restart and all
class Program:
    def __init__(self, folder):
        self.folder, self.data = folder, str(folder / "data")
        env = {**os.environ, "MLG_HOME": str(folder / "home")}
        self.log = open(folder / "out.txt", "w")
        self.first = subprocess.Popen([sys.executable, os.path.join(HERE, "run_app.py"), str(folder), "--data", self.data, "--browser"], stdout=self.log, stderr=self.log, env=env)

    def starts(self):
        try:
            return [(int(a), b) for a, b in (x.split(" ", 1) for x in open(self.folder / "starts.txt").read().splitlines())]
        except FileNotFoundError:
            return []

    def url(self, n, seconds=60):
        """The address of its nth start."""
        end = time.time() + seconds
        while len(self.starts()) < n:
            assert time.time() < end, open(self.folder / "out.txt").read()
            time.sleep(0.1)
        return self.starts()[n - 1][1]

    def api(self, n, path, body=None):
        base, token = self.url(n).split("/?t=")
        req = urllib.request.Request(base + "/api" + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-MLG-Token": token, "Content-Type": "application/json"}, method="GET" if body is None else "POST")
        with urllib.request.urlopen(req) as r:
            return json.load(r)

    def stop(self):
        for pid, _ in self.starts():
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:  # (closed already)
                pass
        self.first.kill()
        self.first.wait(10)
        self.log.close()


@pytest.fixture
def program(tmp_path):
    p = Program(tmp_path)
    yield p
    p.stop()


def fill(program, media, n=6):
    for k in range(n):
        image(media / f"p{k}.png", seed=k + 1)
    program.api(1, "/library/kind", {"kind": "ai"})
    program.api(1, "/folders", {"path": str(media)})
    end = time.time() + 60
    while (s := program.api(1, "/status"))["files"] != n or s["thumbs_pending"]:
        assert time.time() < end
        time.sleep(0.2)
    program.api(1, "/backup", {})


def test_the_program_closes_and_comes_back_empty(program, media):
    fill(program, media)
    was = seen(media)
    key = program.api(1, "/nuke")["key"]
    assert program.api(1, "/nuke", {"word": "NUKE", "key": key}) == {"ok": True}
    program.url(2)
    assert program.first.wait(20) == 0
    s = program.api(2, "/status")
    assert s["files"] == 0 and s["kinds"] == ["ai"] and program.api(2, "/folders")["folders"] == []
    assert seen(media) == was
    end = time.time() + 30
    while os.path.exists(os.path.join(program.data, nuke.NOTE)):  # (the old thumbnails go with the new library open)
        assert time.time() < end
        time.sleep(0.1)
    assert not [f for f in nuke.space._kept(os.path.join(program.data, "thumbs")) if f[0] or f[1]]
    assert 'data-wiped="1"' in urllib.request.urlopen(program.url(2)).read().decode()
    assert "SAID" not in open(program.folder / "out.txt").read()
