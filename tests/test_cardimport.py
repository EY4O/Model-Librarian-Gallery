"""Import from a camera card (a made-up one: a folder with DCIM, as a card shows up; no real card here, so check it
with one): laid out by the day taken, what the library has already skipped, every copy checked, the card untouched."""
import os
import time

import pytest
from PIL import Image

from mlgallery import cardimport, scan
from test_server import H, run


def shot(path, when=None, colour=(10, 120, 200), size=(64, 48)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im = Image.new("RGB", size, colour)
    ex = Image.Exif()
    if when:
        ex[0x8769] = {0x9003: when}
    im.save(path, exif=ex.tobytes())


@pytest.fixture
def card(tmp_path):
    root = tmp_path / "card"
    d = root / "DCIM" / "100CANON"
    shot(str(d / "IMG_0001.JPG"), "2026:11:30 09:15:00", (200, 10, 10))
    shot(str(d / "IMG_0002.JPG"), "2026:12:01 18:40:00", (10, 200, 10))
    shot(str(root / "DCIM" / "101CANON" / "IMG_0003.JPG"), "2026:12:01 19:00:00", (10, 10, 200))
    shot(str(root / "DCIM" / ".thumbnails" / "IMG_0001.JPG"), "2026:11:30 09:15:00", (1, 1, 1))  # (skipped)
    (d / "._IMG_0001.JPG").write_bytes(b"\x00\x05\x16\x07mac junk")  # (skipped)
    (d / "notes.txt").write_text("x")
    return root


@pytest.fixture
def dest(lib, tmp_path):
    d = tmp_path / "library"
    d.mkdir()
    return lib.add_folder(str(d))


def wait(job):
    for _ in range(200):
        st = job.status()
        if st["state"] not in ("planning", "running"):
            return st
        time.sleep(0.05)
    raise AssertionError(st)


def test_the_plan(lib, card):
    p = cardimport.plan(lib.db, lib.settings, str(card / "DCIM"), "day")
    assert [(os.path.basename(i["path"]), i["sub"]) for i in p["items"]] == [
        ("IMG_0001.JPG", "2026/2026-11-30"), ("IMG_0002.JPG", "2026/2026-12-01"), ("IMG_0003.JPG", "2026/2026-12-01")]
    assert p["already"] == 0 and p["example"] == "2026/2026-11-30/IMG_0001.JPG"
    assert {i["sub"] for i in cardimport.plan(lib.db, lib.settings, str(card), "month")["items"]} == {"2026/2026-11", "2026/2026-12"}
    assert {i["sub"] for i in cardimport.plan(lib.db, lib.settings, str(card), "none")["items"]} == {""}
    with pytest.raises(cardimport.ImportError_, match="isn't there"):
        cardimport.plan(lib.db, lib.settings, str(card / "nope"), "day")


def test_what_stays_behind_is_said(lib, card, dest, monkeypatch):
    d = card / "DCIM" / "100CANON"
    (d / "IMG_0009.CR3").write_bytes(b"raw")
    real = cardimport.scan.fingerprint

    def bad(p, size):
        if p.endswith("IMG_0002.JPG"):
            raise PermissionError(13, "Permission denied", p)
        return real(p, size)
    monkeypatch.setattr(cardimport.scan, "fingerprint", bad)
    p = cardimport.plan(lib.db, lib.settings, str(card), "day")
    assert p["count"] == 2 and p["other"] == {".cr3": 1} and [u["name"] for u in p["unread"]] == ["IMG_0002.JPG"]
    job = cardimport.Job()
    job.start(lib, str(card), dest["id"], "day")
    st = wait(job)
    assert st["copied"] == 2 and st["failed"] == p["unread"] and st["other"] == {".cr3": 1}


def test_a_card_taken_out_while_its_looked_through(lib, card, monkeypatch):
    real = cardimport.media

    def media(src, *a):
        out = real(src, *a)
        os.rename(card, str(card) + "-out")
        return out
    monkeypatch.setattr(cardimport, "media", media)
    with pytest.raises(cardimport.ImportError_, match="went away"):
        cardimport.plan(lib.db, lib.settings, str(card), "day")


def test_scans_with_the_same_edges_are_two(lib, dest, tmp_path):
    src = tmp_path / "scans"
    src.mkdir()
    edge = b"BM" + bytes(scan.CHUNK)
    for k in (1, 2):
        (src / f"s{k}.bmp").write_bytes(edge + bytes([k]) * 1000 + edge)
    assert len({scan.fingerprint(str(p), p.stat().st_size) for p in src.iterdir()}) == 1
    assert cardimport.plan(lib.db, lib.settings, str(src), "none")["count"] == 2


def test_imported_then_again_nothing(lib, card, dest, tmp_path):
    before = {p: os.path.getmtime(p) for p in map(str, card.rglob("*"))}
    job = cardimport.Job()
    job.start(lib, str(card / "DCIM"), dest["id"], "day")
    st = wait(job)
    assert st["state"] == "done" and st["copied"] == 3 and st["failed"] == []
    lib_dir = tmp_path / "library"
    assert sorted(str(p.relative_to(lib_dir)).replace(os.sep, "/") for p in lib_dir.rglob("*.JPG")) == [
        "2026/2026-11-30/IMG_0001.JPG", "2026/2026-12-01/IMG_0002.JPG", "2026/2026-12-01/IMG_0003.JPG"]
    with lib.db.read() as c:
        assert c.execute("SELECT COUNT(*) FROM files WHERE folder_id=?", (dest["id"],)).fetchone()[0] == 3  # (indexed)
    assert {p: os.path.getmtime(p) for p in map(str, card.rglob("*"))} == before  # (the card untouched)
    shot(str(card / "DCIM" / "100CANON" / "IMG_0004.JPG"), "2026:12:02 08:00:00", (90, 90, 9))
    job.start(lib, str(card), dest["id"], "day")  # the card again, after another shot: only that one
    st = wait(job)
    assert (st["copied"], st["already"], st["failed"]) == (1, 3, [])
    assert (lib_dir / "2026" / "2026-12-02" / "IMG_0004.JPG").exists()


def test_a_taken_name_gets_a_number(lib, card, dest, tmp_path):
    shot(str(tmp_path / "library" / "IMG_0001.JPG"), None, (5, 5, 5))  # (another picture, same name)
    job = cardimport.Job()
    job.start(lib, str(card), dest["id"], "none")
    st = wait(job)
    assert st["copied"] == 3
    with Image.open(tmp_path / "library" / "IMG_0001 (2).JPG") as im:
        assert im.getpixel((1, 1))[0] > 150  # (the card's red one)


def test_not_into_itself_and_one_at_a_time(lib, card, dest, tmp_path):
    job = cardimport.Job()
    with pytest.raises(cardimport.ImportError_, match="inside the library folder"):
        job.start(lib, str(tmp_path / "library" / "sub"), dest["id"], "day")
    with pytest.raises(cardimport.ImportError_, match="Which"):
        job.start(lib, str(card), 99999, "day")


def test_cards_found_by_their_dcim(card, tmp_path, monkeypatch):
    (tmp_path / "usb").mkdir()
    monkeypatch.setattr(cardimport, "_removable_drives", lambda: [str(card), str(tmp_path / "usb")])
    monkeypatch.setattr(cardimport, "_label", lambda root: "EOS_DIGITAL")
    assert cardimport.cards(fresh=True) == [{"path": str(card / "DCIM"), "drive": str(card), "label": "EOS_DIGITAL"}]


def test_the_routes(lib, card, dest, monkeypatch):
    monkeypatch.setattr(cardimport, "_removable_drives", lambda: [str(card)])
    cardimport.cards(fresh=True)

    async def fn(c):
        st = await (await c.get("/api/status", headers=H)).json()
        assert st["cards"] == [str(card)]
        r = await (await c.post("/api/import/plan", json={"src": str(card / "DCIM"), "layout": "day"}, headers=H)).json()
        assert r["count"] == 3 and "items" not in r
        assert (await c.post("/api/import/plan", json={"src": str(card), "layout": "year"}, headers=H)).status == 422
        r = await (await c.post("/api/import", json={"src": str(card / "DCIM"), "folder": dest["id"], "layout": "month"}, headers=H)).json()
        assert r["state"] == "planning"
        for _ in range(200):
            st = await (await c.get("/api/import", headers=H)).json()
            if st["state"] not in ("planning", "running"):
                break
            time.sleep(0.05)
        assert st["state"] == "done" and st["copied"] == 3
    run(lib, fn)
