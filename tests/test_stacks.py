"""Stacks: a batch (same folder, prompt, checkpoint and settings, saved minutes apart at most) as one tile."""
import os

import pytest

from mlgallery import stacks
from test_compare import a1111, read_all


@pytest.fixture
def batches(lib, tmp_path):
    root = tmp_path / "b"
    t0 = 1_760_000_000
    plan = [  # name, prompt, seed, seconds after t0, subfolder
        ("run1-a.png", "a robot in rain", 1, 0, ""), ("run1-b.png", "a robot in rain", 2, 20, ""), ("run1-c.png", "a robot in rain", 3, 40, ""),
        ("later.png", "a robot in rain", 4, 4000, ""),            # the same prompt an hour later: a run of its own
        ("other.png", "a cat on a roof", 5, 30, ""),               # another prompt meanwhile
        ("sub-a.png", "a robot in rain", 6, 10, "sub"),            # the same run, saved in another folder: its own
        ("sub-b.png", "a robot in rain", 7, 15, "sub"),
    ]
    for name, prompt, seed, dt, sub in plan:
        p = root / sub / name
        a1111(p, prompt, seed)
        os.utime(p, (t0 + dt, t0 + dt))
    ids = read_all(lib, lib.add_folder(str(root)))
    stacks.rebuild(lib.db)
    return ids


def names(lib, **kw):
    return sorted(i["name"] for i in lib.files(limit=50, **kw)["items"])


def test_batches(lib, batches):
    with lib.db.read() as c:
        rows = {r[0]: (r[1], r[2]) for r in c.execute("SELECT file_id, top, n FROM stacks")}
    top = batches["run1-a.png"]
    assert {i for i, (t, n) in rows.items() if t == top} == {batches[n] for n in ("run1-a.png", "run1-b.png", "run1-c.png")}
    assert rows[batches["run1-b.png"]] == (top, 3)
    assert rows[batches["sub-b.png"]] == (batches["sub-a.png"], 2)
    assert batches["later.png"] not in rows and batches["other.png"] not in rows  # (alone: not stacked)
    assert stacks.rebuild(lib.db) == 2


def test_stacked_view(lib, batches):
    shown = names(lib, stacked=True)
    assert shown == ["later.png", "other.png", "run1-a.png", "sub-a.png"]
    items = {i["name"]: i for i in lib.files(limit=50, stacked=True)["items"]}
    assert items["run1-a.png"]["stack"] == 3 and items["sub-a.png"]["stack"] == 2 and "stack" not in items["other.png"]
    assert lib.files(stacked=True)["total"] == 4 and len(lib.shapes(stacked=True)) == 4
    assert sum(d["n"] for d in lib.days(stacked=True)) == 4
    assert len(lib.resolve({"view": {"stacked": True}})) == 4 and len(lib.resolve({"view": {}})) == 7
    assert "stack" not in {k for i in lib.files(limit=50)["items"] for k in i}  # (not stacked: no counts)


def test_a_batch_and_its_details(lib, batches):
    assert names(lib, q=f"stack:{batches['run1-b.png']}") == ["run1-a.png", "run1-b.png", "run1-c.png"]  # (from any of its files)
    assert names(lib, q=f"stack:{batches['other.png']}") == ["other.png"]  # (alone: itself)
    assert lib.files(q="stack:x")["total"] == 0
    assert lib.info(batches["run1-c.png"])["stack"] == {"top": batches["run1-a.png"], "n": 3}
    assert lib.info(batches["other.png"])["stack"] is None


def test_follows_deletes(lib, batches):
    with lib.db.write() as c:
        c.execute("UPDATE files SET missing=1 WHERE id=?", (batches["sub-b.png"],))
    stacks.rebuild(lib.db)
    with lib.db.read() as c:
        assert not c.execute("SELECT 1 FROM stacks WHERE top=?", (batches["sub-a.png"],)).fetchone()  # (one left: not a stack)


def test_the_route(lib, batches):
    from test_server import H, run

    async def go(client):
        r = await (await client.get("/api/files?stack=1", headers=H)).json()
        assert r["total"] == 4
        r = await (await client.get("/api/files", headers=H)).json()
        assert r["total"] == 7
    run(lib, go)
