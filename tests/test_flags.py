"""Culling: picked or rejected (the viewer's up and down arrows), searchable, undoable, apart from the rating."""
from mlgallery import bulk, fileops
from test_compare import a1111, read_all


def made(lib, tmp_path, n=4):
    for k in range(n):
        a1111(tmp_path / "c" / f"p{k}.png", f"a robot {k}", seed=k)
    return read_all(lib, lib.add_folder(str(tmp_path / "c")))


def names(lib, q):
    return sorted(i["name"] for i in lib.files(limit=50, q=q)["items"])


def test_pick_reject_search_and_undo(lib, tmp_path):
    ids = made(lib, tmp_path)
    r = bulk.apply(lib.db, [ids["p0.png"], ids["p1.png"]], "flag", 1)
    bulk.apply(lib.db, [ids["p2.png"]], "flag", -1)
    assert r["count"] == 2
    assert names(lib, "is:picked") == ["p0.png", "p1.png"] and names(lib, "is:rejected") == ["p2.png"]
    assert names(lib, "is:unflagged") == ["p3.png"] and names(lib, "-is:rejected") == ["p0.png", "p1.png", "p3.png"]
    flags = {i["name"]: i["flag"] for i in lib.files(limit=50)["items"]}
    assert flags == {"p0.png": 1, "p1.png": 1, "p2.png": -1, "p3.png": None}
    assert lib.info(ids["p2.png"])["flag"] == -1
    # a rating doesn't touch it, nor it the rating
    lib.mark(ids["p2.png"], rating=4)
    assert lib.info(ids["p2.png"])["flag"] == -1 and lib.info(ids["p2.png"])["rating"] == 4
    # rejecting a picked one, then Undo: picked again
    r = bulk.apply(lib.db, [ids["p0.png"]], "flag", -1)
    assert names(lib, "is:rejected") == ["p0.png", "p2.png"]
    fileops.undo(lib.db, r["op"])
    assert names(lib, "is:picked") == ["p0.png", "p1.png"]
    # cleared; the same flag again changes nothing (no History step)
    bulk.apply(lib.db, [ids["p1.png"]], "flag", 0)
    assert names(lib, "is:picked") == ["p0.png"]
    assert bulk.apply(lib.db, [ids["p0.png"]], "flag", 1)["op"] is None


def test_a_bad_flag(lib, tmp_path):
    ids = made(lib, tmp_path, 1)
    import pytest
    with pytest.raises(fileops.OpError):
        bulk.apply(lib.db, [ids["p0.png"]], "flag", 2)


def test_the_route(lib, tmp_path):
    ids = made(lib, tmp_path, 2)
    from test_server import H, run

    async def go(c):
        r = await (await c.post("/api/ops/bulk", json={"selection": [ids["p1.png"]], "action": "flag", "value": -1}, headers=H)).json()
        assert r["count"] == 1
        r = await (await c.get("/api/files?q=is:rejected", headers=H)).json()
        assert [i["name"] for i in r["items"]] == ["p1.png"]
    run(lib, go)
