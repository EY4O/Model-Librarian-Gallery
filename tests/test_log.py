"""The log of what went wrong (log.py) and Copy details: enough for a bug report, nothing of yours in it."""
import logging
import os
import threading

import pytest

from mlgallery import log, scan, server
from mlgallery.library import Library

from test_server import H, run


@pytest.fixture
def logged(tmp_path, monkeypatch):
    """log.txt in a folder of the test's own, as if the Gallery had just started."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(log, "_path", str(home / "log.txt"))
    monkeypatch.setattr(log, "_seen", {})
    return home / "log.txt"


def fail(ex):
    try:
        raise ex
    except Exception:
        log.oops("Doing something")


@pytest.mark.parametrize("text", [
    r"can't open 'E:\Pictures\secret trip\beach.png'", r"can't open E:\Pictures\secret trip\beach.png", r"no file \\nas\secret trip\beach.png",
    'fts5: syntax error near "secret beach"', "it's in 'bob's secret beach.png' now", "cut off: 'secret beach", "/home/secret/beach is gone",
    "GET http://127.0.0.1:8188/view?secret=beach failed", "secret beach.png isn't a picture", "secret beach.safetensors: bad header",
    "key secretbeachsecretbeachsecretbeach refused", "one\nsecret beach"])
def test_nothing_of_yours_is_written(logged, text):
    fail(ValueError(text))
    got = logged.read_text(encoding="utf-8")
    assert "Doing something: ValueError" in got and "test_log.py" in got
    assert "secret" not in got and "beach" not in got


def test_addresses_of_devices_are_left_out(logged):
    fail(ValueError("192.168.1.20:8766 and fd7a:115c:a1e0::1 said no"))
    got = logged.read_text(encoding="utf-8")
    assert "192.168" not in got and "fd7a" not in got and "said no" in got


def test_windows_errors_say_which_without_the_file(logged, tmp_path):
    try:
        open(tmp_path / "secret beach.png", "rb")
    except OSError:
        log.oops("Reading")
    got = logged.read_text(encoding="utf-8")
    assert "Reading: FileNotFoundError: [Errno 2]" in got and "beach" not in got and str(tmp_path) not in got


def test_the_same_trouble_is_counted_not_repeated(logged, monkeypatch):
    for _ in range(50):
        fail(KeyError("x"))
    assert len(logged.read_text(encoding="utf-8").splitlines()) == 1
    now = log.time.time()
    monkeypatch.setattr(log.time, "time", lambda: now + log.AGAIN + 5)
    fail(KeyError("x"))
    fail(KeyError("x"))
    assert len(logged.read_text(encoding="utf-8").splitlines()) == 2
    assert "(49 more like it since)" in logged.read_text(encoding="utf-8")


def test_the_file_stays_small(logged, monkeypatch):
    monkeypatch.setattr(log, "MAX_BYTES", 2000)
    for i in range(100):
        log.page(f"Error number {i} happened in the page")
    assert logged.stat().st_size < 2200 and (logged.parent / "log.old.txt").stat().st_size < 2200
    assert sorted(os.listdir(logged.parent)) == ["log.old.txt", "log.txt"]
    last = log.last(40)
    assert len(last) == 40 and last[-1].endswith("number 99 happened in the page")


def test_nothing_is_written_when_it_isnt_started(tmp_path, monkeypatch):
    monkeypatch.setattr(log, "_path", None)
    monkeypatch.setattr(log, "_seen", {})
    fail(ValueError("x"))
    assert log.last() == []


def test_uncaught_errors_and_the_libraries_own_are_in_it(tmp_path, monkeypatch):
    monkeypatch.setattr(log, "_path", None)
    monkeypatch.setattr(log, "_seen", {})
    hooks = log.sys.excepthook, threading.excepthook
    handlers = list(logging.getLogger().handlers)
    monkeypatch.setattr(log.sys, "excepthook", lambda *a: None)
    monkeypatch.setattr(threading, "excepthook", lambda a: None)
    try:
        p = log.start(str(tmp_path / "home"))

        def boom():
            raise RuntimeError("in a thread")
        t = threading.Thread(target=boom, name="worker")
        t.start()
        t.join()
        logging.getLogger("asyncio").error("Task exception was never retrieved")
        logging.getLogger("asyncio").warning("slow")
        got = open(p, encoding="utf-8").read()
        assert "The thread worker: RuntimeError: in a thread" in got and "asyncio: Task exception was never retrieved" in got and "slow" not in got
    finally:
        log.sys.excepthook, threading.excepthook = hooks
        logging.getLogger().handlers[:] = handlers


# ---------------------------------------------------------------- in the Gallery
def test_a_background_error_is_noted_and_the_work_goes_on(lib, logged, monkeypatch):
    monkeypatch.setattr(lib.inbox, "count", lambda: 1 / 0)
    monkeypatch.setattr(type(lib), "kinds", property(lambda self: ["illustrations"]))
    assert lib.status()["inbox"] == 0
    assert "Counting new downloads: ZeroDivisionError" in logged.read_text(encoding="utf-8")


def test_a_failing_request_says_so_and_is_noted(lib, logged, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("near 'secret beach'")
    monkeypatch.setattr(lib, "files", broken)

    async def fn(c):
        r = await c.get("/api/files?q=secret+beach", headers=H)
        assert r.status == 500 and "Copy details" in (await r.json())["error"]
        assert (await c.get("/api/thumb/abc", headers=H)).status == 400
    run(lib, fn)
    got = logged.read_text(encoding="utf-8")
    assert "GET /api/files: RuntimeError" in got and "secret" not in got
    assert len(got.splitlines()) == 1  # (a request that makes no sense isn't trouble of ours)


def test_copy_details(lib, logged, media, monkeypatch):
    (media / "secret beach.png").write_bytes(b"not a picture")
    with lib.db.write() as c:
        fid = c.execute("INSERT INTO folders (path, added) VALUES (?, 0)", (str(media),)).lastrowid
    scan.scan_folder(lib.db, {"id": fid, "path": str(media)})
    lib.settings.update({"eagle_token": "hunter2", "recipes": True})
    fail(ValueError("x"))

    async def fn(c):
        assert (await c.post("/api/trouble", headers=H, json={"text": "TypeError: x is null app.js:12"})).status == 200
        d = await (await c.get("/api/details", headers=H)).json()
        t = d["text"]
        assert d["log"] == str(logged)
        assert server.VERSION in t and ": 1 file (0 videos) in 1 folder (0 not reachable)" in t and "On: Recipes" in t
        assert "Doing something: ValueError: x" in t and "The window: TypeError: x is null" in t
        for mine in ("secret", "beach", "hunter2", str(media), str(lib.data_dir), os.environ.get("USERNAME") or "no name"):
            assert mine not in t, mine
    run(lib, fn)


def test_a_phone_has_no_way_to_it():
    from mlgallery import remote
    assert not remote.allowed("GET", "/api/details") and not remote.allowed("POST", "/api/trouble")
