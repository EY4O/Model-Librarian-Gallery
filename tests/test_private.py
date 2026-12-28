"""Private: a folder, an album or a tag out of sight until it's asked for - on every screen, on the phone, in search, in
Statistics and in what Model Librarian is told - and nothing of it lost or changed by being so."""
import asyncio
import json
import os
import re

import pytest
from aiohttp.test_utils import TestClient, TestServer

from conftest import image
from mlgallery import credits, edit, fileops, folders, metadata, modeluse, private, remote, scan, server, stacks, stats, tags
from test_scan import add, files, scan_now
from test_server import H, TOKEN

MARK = "zebra"  # in everything there is about something Private: its name, its prompt, its note...


def one(lib, sql, *args):
    with lib.db.read() as c:
        r = c.execute(sql, args).fetchone()
        return tuple(r) if r else None


def called(lib) -> set:
    return {f["name"] for f in files(lib).values()}


def made(lib, i, prompt, model):
    with lib.db.write() as c:
        metadata.store(c, i, {"source": "comfyui", "positive": prompt, "model": model, "steps": 20, "uses": [{"kind": "checkpoint", "name": model, "file": f"{model}.safetensors"},
                                                                                                              {"kind": "lora", "name": f"{model}-lora", "strength": 0.8}]})


@pytest.fixture
def world(lib, media):
    """Two library folders: open (1-4 there; zebra-5 in a Private album, zebra-6 with a Private tag, zebra-7 in a Private folder
    inside it), and one that's Private whole (zebra-8)."""
    a, b = media / "open", media / "zebra-lib"
    for n in (1, 2, 3, 4):
        image(a / f"plain-{n}.png", seed=n)
    image(a / "zebra-5.png", seed=5)
    image(a / "zebra-6.png", seed=6)
    image(a / "zebra-dir" / "deep" / "zebra-7.png", seed=7)
    image(b / "zebra-8.png", seed=8)
    fa, fb = add(lib, a)[0], add(lib, b)[0]
    got = files(lib)
    ids = {int(re.search(r"(\d)\.png", n).group(1)): f["id"] for n, f in got.items()}
    for n, i in ids.items():
        made(lib, i, f"a {MARK}prompt" if n > 4 else "a plain prompt", f"{MARK}model" if n > 4 else "plainmodel")
        lib.mark(i, rating=5 if n > 4 else 3)
    lib.set_tags(ids[1], ["plain tag"])
    lib.set_tags(ids[6], ["zebra tag", "plain tag"])
    lib.set_tags(ids[8], ["zebra other"])  # (a tag only a Private picture has)
    album = lib.album_save(None, "zebra album / inner")["id"]
    plain = lib.album_save(None, "plain album")["id"]
    lib.album_save(None, "zebra smart", query='tag:"zebra tag"')
    from mlgallery import bulk
    bulk.apply(lib.db, [ids[5]], "album", "zebra album / inner")
    bulk.apply(lib.db, [ids[1], ids[8]], "album", "plain album")
    bulk.apply(lib.db, [ids[2]], "favorite", True)
    girl = lib.character_save(None, "Zebra Girl")
    lib.character_save(None, "Plain Girl")
    bulk.apply(lib.db, [ids[7]], "character", "Zebra Girl")
    bulk.apply(lib.db, [ids[1]], "character", "Plain Girl")
    with lib.db.write() as c:
        credits.set_user(c, ids[7], artist="Zebra Artist")
        credits.set_user(c, ids[1], artist="Plain Artist")
        credits.resolve(c, [ids[1], ids[7]])
        c.execute("INSERT INTO file_notes (file_id, note) VALUES (?, 'zebra note')", (ids[7],))
        c.execute("INSERT INTO views (file_id, at) SELECT id, 1 FROM files")
        artist = c.execute("SELECT id FROM artists WHERE name='Zebra Artist'").fetchone()[0]
    op = one(lib, "SELECT MAX(id) FROM ops WHERE summary LIKE '%zebra%'")[0]
    private.change(lib, "folder", True, folder=fa, rel="zebra-dir")
    private.change(lib, "folder", True, folder=fb, rel="")
    private.change(lib, "album", True, name="Zebra Album")
    private.change(lib, "tag", True, name="ZEBRA tag")
    return {"a": fa, "b": fb, "ids": ids, "album": album, "plain": plain, "girl": girl, "artist": artist, "op": op, "media": media}


def all_of_it(lib, world) -> list:
    """The index and the disk, to see that nothing changed."""
    with lib.db.read() as c:
        out = [[tuple(r) for r in c.execute(q)] for q in (
            "SELECT id, folder_id, rel, missing FROM files ORDER BY id", "SELECT file_id, rating, favorite FROM marks ORDER BY 1", "SELECT * FROM private ORDER BY 1, 2",
            "SELECT file_id, tag_id, removed FROM file_tags ORDER BY 1, 2", "SELECT album_id, file_id, removed FROM album_files ORDER BY 1, 2",
            "SELECT id, name, query FROM albums WHERE name LIKE '%zebra%' ORDER BY id", "SELECT id, name FROM tags ORDER BY id", "SELECT file_id, character_id, state FROM file_characters ORDER BY 1, 2",
            "SELECT id, name FROM characters ORDER BY id", "SELECT id, name FROM artists ORDER BY id", "SELECT id, path FROM folders ORDER BY id", "SELECT id FROM ops WHERE undone IS NULL ORDER BY id",
            "SELECT * FROM file_notes", "SELECT * FROM reviewed")]
    return out + [sorted(os.path.join(d, f) for d, _, fs in os.walk(world["media"]) for f in fs)]


NOT = object()  # a route that has nothing to do with what's in the library, and does something to this PC or asks the network


def routes(w) -> dict:
    """Every address the app answers, with requests about something Private (or, for a list, plain ones). A new one goes here."""
    i, ids = w["ids"][7], [w["ids"][n] for n in (5, 6, 7, 8)]
    view = [f"?sort={s}" for s in ("newest", "viewed", "trashed", "random")] + ["?group=folder", "?group=model", "?stack=1", f"?folder={w['b']}", "?q=zebra", "?q=tag:%22zebra%20tag%22",
                                                                             "?q=album:%22zebra%20album%22", f"?q=similar:{i}", f"?q=stack:{i}", "?q=rating:5"]
    sel = [{"selection": ids}, {"selection": {"view": {"q": "zebra"}}}, {"selection": {"view": {}, "ids": ids}}]
    adir = {"rel": "zebra-dir"}
    return {
        "GET /": NOT, "GET /m": NOT, "GET /pair": NOT, "GET /sw.js": [""],
        "GET /api/remote": NOT, "POST /api/remote": NOT, "POST /api/remote/code": NOT, "POST /api/remote/code/cancel": NOT, "POST /api/remote/forget": NOT, "POST /api/remote/rename": NOT,
        "GET /api/status": [""], "GET /api/private": [""], "POST /api/private": NOT, "POST /api/private/change": NOT, "POST /api/library/kind": NOT,
        "GET /api/folders": [""], "POST /api/folders": NOT, "POST /api/folders/pick": NOT, "DELETE /api/folders/{fid}": [{}], "POST /api/folders/{fid}/scan": [{}],
        "POST /api/folders/{fid}/look": [{"icon": "star"}], "GET /api/folders/{fid}/dirs": [""], "POST /api/folders/{fid}/dirs/new": [{"parent": "", "name": "x"}],
        "POST /api/folders/{fid}/dirs/rename": [{**adir, "name": "x"}], "POST /api/folders/{fid}/dirs/move": [{**adir, "to_folder": w["a"], "to_parent": ""}],
        "POST /api/folders/{fid}/dirs/delete": [adir], "POST /api/folders/{fid}/copy": [{}], "POST /api/folders/{fid}/copy/dir": [{"parent": "", "name": "x"}], "POST /api/folders/{fid}/copy/done": [{"ids": ids}],
        "POST /api/folders/{fid}/reveal": [{}], "POST /api/scan": NOT,
        "GET /api/shapes": view, "GET /api/files": view, "GET /api/days": view, "GET /api/groups": [v + ("&" if "?" in v else "?") + g for v in view[:2] for g in ("group=folder", "group=model", "group=character")],
        "POST /api/file/{id}/reveal": [{}], "POST /api/file/{id}/edit": [{"rotate": 90}], "GET /api/file/{id}/info": [""], "GET /api/compare": [f"?ids={ids[0]},{ids[1]}", f"?ids={w['ids'][1]},{i}"],
        "GET /api/file/{id}/workflow": ["", "?part=prompt"], "POST /api/file/{id}/mark": [{"rating": 1}], "POST /api/file/{id}/tags": [{"add": ["x"]}, {"tags": ["x"]}], "POST /api/file/{id}/viewed": [{}],
        "GET /api/suggest": [f"?field={k}&q={q}" for k in ("", "tag", "color", "model", "lora", "character", "artist", "site", "sampler") for q in ("", "z", "zebra")],
        "GET /api/stats": ["", "?days=0", "?days=0&parts=ai", "?fresh=1"], "GET /api/characters": [""], "POST /api/characters": NOT, "GET /api/characters/review": [""], "GET /api/characters/words": [""],
        "GET /api/characters/loras": [""], "GET /api/characters/{cid}": [""], "POST /api/characters/{cid}": [{"name": "x"}], "DELETE /api/characters/{cid}": [{}],
        "POST /api/characters/{cid}/review": [{"files": ids, "verdict": "reject"}], "POST /api/characters/{cid}/review/back": [{}], "POST /api/characters/{cid}/presets": [{"tag": "x"}],
        "GET /api/characters/{cid}/picture": [""], "GET /api/characters/{cid}/learn": [""], "POST /api/file/{id}/characters": [{"character": w["girl"], "verdict": "reject"}],
        "GET /api/tags/all": [""], "POST /api/tags/change": [{"names": ["zebra tag"], "to": "x"}, {"names": ["zebra tag"]}, {"names": ["zebra other"]}],
        "GET /api/artists": [""], "POST /api/artists": NOT, "GET /api/artists/{aid}": [""], "POST /api/artists/{aid}": [{"name": "x"}], "DELETE /api/artists/{aid}": [{}], "POST /api/file/{id}/credit": [{"artist": "x"}],
        "GET /api/inbox": [""], "GET /api/inbox/folders": [""], "POST /api/inbox/folders": NOT, "POST /api/inbox/file": [{"keys": [], "folder": w["b"]}], "POST /api/inbox/dismiss": [{"keys": []}],
        "POST /api/inbox/character": [{"key": "x", "tag": "x"}], "POST /api/inbox/undismiss": NOT, "POST /api/inbox/recycle": [{"keys": []}], "GET /api/inbox/thumb/{key}": [""], "GET /api/inbox/file/{key}": [""],
        "POST /api/open-url": NOT, "POST /api/select": sel, "POST /api/ops/move/plan": [{**s, "folder": w["a"], "sub": ""} for s in sel], "POST /api/ops/move": [{**s, "folder": w["a"], "sub": ""} for s in sel],
        "POST /api/ops/trash": sel, "POST /api/ops/restore": sel, "POST /api/ops/empty": [{}, *sel], "POST /api/ops/bulk": [{**s, "action": a, "value": v} for s in sel for a, v in (("rate", 1), ("tag", "x"), ("untag", "zebra tag"))],
        "GET /api/ops": ["", "?runs=1"], "POST /api/ops/undo": [{"ids": [w["op"]]}], "POST /api/ops/{oid}/undo": [{}], "GET /api/albums": [""], "POST /api/albums": NOT, "POST /api/albums/move": [{"path": "zebra album", "to": "x"}, {"path": "zebra album / inner", "to": "x"}],
        "GET /api/albums/mirrors": [""], "POST /api/albums/delete": [{"ids": [w["album"]]}], "POST /api/albums/{aid}": [{"name": "x"}], "POST /api/albums/{aid}/look": [{"icon": "star"}], "DELETE /api/albums/{aid}": [{}],
        "GET /api/smart/fields": [""], "POST /api/smart/count": [{"rules": {"match": "all", "rules": [{"field": "search", "op": "matches", "value": "zebr"}]}}],
        "GET /api/duplicates": [""], "POST /api/duplicates/keep": [{"ids": ids}], "POST /api/duplicates/unkeep": NOT, "POST /api/file/{id}/open-in-comfy": [{}], "POST /api/file/{id}/recipe": [{}],
        "POST /api/file/{id}/get-models": [{}], "POST /api/file/{id}/variations": [{"n": 1}], "POST /api/xmp/bring-in": NOT, "GET /api/file/{id}/strip": [""], "POST /api/file/{id}/frame": [{"at": 0}],
        "GET /api/import/cards": NOT, "POST /api/import/plan": NOT, "POST /api/import": NOT, "GET /api/import": [""], "POST /api/import/stop": [{}],
        "POST /api/export": [{**s, "dest": str(w["media"] / "out")} for s in sel], "GET /api/export": [""], "POST /api/export/stop": [{}],
        "GET /api/recipes": [""], "POST /api/recipes/import": NOT, "POST /api/recipes/from-files": sel, "GET /api/recipes/{rid}": NOT, "POST /api/recipes/{rid}": NOT, "DELETE /api/recipes/{rid}": NOT,
        "GET /api/recipes/{rid}/thumb": NOT, "POST /api/recipes/{rid}/comfy": NOT,  # (recipes are Model Librarian's own list)
        "GET /api/space": [""], "GET /api/space/gone": [""], "POST /api/space/clear": [{"what": x, "mine": True, "ids": ids} for x in ("thumbs", "gone", "backups", "damaged", "index")],
        "GET /api/nuke": [""], "POST /api/nuke": NOT, "POST /api/nuke/copy": NOT,
        "POST /api/backup": NOT, "POST /api/open-data": NOT, "GET /api/details": [""], "POST /api/trouble": NOT, "POST /api/shortcut": NOT, "POST /api/file/{id}/note": [{"note": "x"}],
        "POST /api/eagle/read": NOT, "GET /api/eagle/read": [""], "POST /api/eagle/stop": NOT, "POST /api/eagle/seen": NOT, "POST /api/eagle/apply": NOT, "GET /api/eagle/folders": NOT, "POST /api/eagle/send": NOT,
        "GET /api/sort": ["", *view[:4], "?q=zebra"], "POST /api/sort": [{"file": i, "verdict": "rate", "value": 1}, {"file": str(i), "verdict": "keep"}], "POST /api/sort/undo": [{"file": i, "was": None}], "POST /api/sort/reset": NOT,
        "POST /api/ops/rename/plan": [{**s, "pattern": "x {n}"} for s in sel], "POST /api/ops/rename": [{**s, "pattern": "x {n}"} for s in sel],
        "GET /api/settings": [""], "POST /api/settings": NOT, "POST /api/update/check": NOT, "POST /api/update/install": NOT, "POST /api/update/restart": NOT,
        "GET /api/libraries": [""], "POST /api/libraries/new": NOT, "POST /api/libraries/open": NOT, "POST /api/libraries/forget": NOT, "POST /api/watching": NOT,
        "POST /api/drag": sel, "POST /api/copy": sel, "GET /api/runs": [""], "POST /api/runs": [{**s, "workflow": i, "node": "1", "check": c} for s in sel for c in (True, False)] + [{**s, "workflow": w["ids"][1], "node": "1", "check": True} for s in sel],
        "GET /api/thumb/{id}": ["", "?s=2"], "GET /api/file/{id}": ["", "?save=1"],
    }


def table(app) -> set:
    return {f"{r.method} {r.resource.canonical}" for r in app.router.routes() if r.method != "HEAD" and r.resource and not r.resource.canonical.startswith("/ui")}


async def walked(c, w, headers) -> dict:
    """What each route says -> {route: [(status, body)]}"""
    out = {}
    params = {"{id}": w["ids"][7], "{fid}": w["b"], "{aid}": None, "{cid}": w["girl"], "{oid}": w["op"], "{key}": "x"}
    for route, asked in routes(w).items():
        if asked is NOT:
            continue
        method, path = route.split(" ", 1)
        for k, v in params.items():
            path = path.replace(k, str(v if k != "{aid}" else w["artist"] if "/artists/" in path else w["album"]))
        there = [path] + ([path.replace(f"/{w['b']}/", f"/{w['a']}/")] if route.endswith(("dirs/rename", "dirs/move", "dirs/delete")) else [])  # (and the Private folder inside an open one)
        for p in there:
            for x in asked:
                r = await (c.get(p + x, headers=headers) if method == "GET" else c.request(method, p, json=x, headers=headers))
                out.setdefault(route, []).append((r.status, (await r.read()).decode("utf-8", "replace")))
    return out


COPIED = []


def the_app(lib, ml=None):
    """With what's behind its own window too: dragging out, the clipboard; and Recipes on."""
    if ml:
        os.makedirs(ml, exist_ok=True)
        lib.models.data_dir = lambda: str(ml)
        lib.settings.update({"recipes": True})
    return server.make_app(lib, TOKEN, drag_files=lambda paths: COPIED.append(paths) or "copy", clipboard=COPIED.append)


def on(lib, fn, app=None):
    async def go():
        c = TestClient(TestServer(app or server.make_app(lib, TOKEN), host="127.0.0.1"))
        await c.start_server()
        try:
            return await fn(c)
        finally:
            await c.close()
    return asyncio.run(go())


def test_every_route_is_known(lib, world):
    app = server.make_app(lib, TOKEN)
    assert table(app) == set(routes(world)), "a new route: say above how it's asked about something Private"


def said(got) -> list:
    return [(route, status, body[max(0, body.lower().find(MARK) - 80):][:200]) for route, rs in got.items() for status, body in rs if MARK in body.lower()]


def test_nothing_private_from_any_route_on_this_pc(lib, world, tmp_path):
    was = all_of_it(lib, world)
    COPIED.clear()
    got = on(lib, lambda c: walked(c, world, H), the_app(lib, tmp_path / "ml"))
    assert not said(got) and not COPIED
    assert {json.loads(b)["n"] for s, b in got["POST /api/runs"][-3:]} == {0}
    assert [(r, s) for r, rs in got.items() for s, _ in rs if s >= 500 and s not in (501, 502)] == []
    assert all(s == 404 for r in ("GET /api/thumb/{id}", "GET /api/file/{id}", "GET /api/file/{id}/info", "GET /api/albums/{aid}", "GET /api/characters/{cid}", "GET /api/artists/{aid}")
               for s, _ in got.get(r, []))
    assert json.loads(got["GET /api/files"][0][1])["total"] == 4 and json.loads(got["GET /api/status"][0][1])["files"] == 4
    assert all_of_it(lib, world) == was  # and nothing of it was changed


def test_nor_on_a_phone_even_while_the_pc_shows_it(lib, world, monkeypatch):
    peer = {"ip": "192.168.1.50"}
    monkeypatch.setattr(server, "_peer", lambda request: peer["ip"])
    lib.settings.update({"remote": True, "remote_mode": "wifi", "remote_wifi_ok": True})
    lib.private_shown = True
    app = server.make_app(lib, TOKEN)
    was = all_of_it(lib, world)

    async def go(c):
        r = await c.get(f"/pair?c={app[server.DEVICES].new_code()}", allow_redirects=False)
        dev = {"Cookie": f"{remote.cookie_name()}={r.cookies[remote.cookie_name()].value}", "X-MLG-Token": "device"}
        c.session.cookie_jar.clear()
        got = await walked(c, world, dev)
        assert (await c.post("/api/private", json={"show": True}, headers=dev)).status == 403
        assert (await c.get("/api/private", headers=dev)).status == 403
        return got
    got = on(lib, go, app)
    assert not said(got) and json.loads(got["GET /api/files"][0][1])["total"] == 4
    assert "private" not in json.loads(got["GET /api/status"][0][1])
    assert all_of_it(lib, world) == was


def test_shown_it_is_all_there(lib, world):
    """(And the walk above would have seen it.)"""
    async def go(c):
        r = await (await c.post("/api/private", json={"show": True}, headers=H)).json()
        assert r == {"on": True, "shown": True}
        got = {}
        for route, asked in routes(world).items():
            if route.startswith("GET /api/") and asked is not NOT and "{key}" not in route:
                path = route[4:].replace("{id}", str(world["ids"][7])).replace("{fid}", str(world["b"])).replace("{cid}", str(world["girl"])).replace("{aid}", str(world["artist"]))
                got[route] = [((r := await c.get(path + x, headers=H)).status, (await r.read()).decode("utf-8", "replace")) for x in asked]
        # opened anew: out of sight
        assert (await c.get(f"/?t={TOKEN}")).status == 200
        assert (await (await c.get("/api/files", headers=H)).json())["total"] == 4
        return got
    got = on(lib, go)
    assert json.loads(got["GET /api/files"][0][1])["total"] == 8
    seen = {route for route, *_ in said(got)}
    assert {"GET /api/files", "GET /api/folders", "GET /api/groups", "GET /api/file/{id}/info", "GET /api/suggest", "GET /api/stats", "GET /api/characters", "GET /api/characters/{cid}", "GET /api/tags/all",
            "GET /api/artists", "GET /api/artists/{aid}", "GET /api/albums", "GET /api/ops", "GET /api/private", "GET /api/compare", "GET /api/sort"} <= seen


# ---------------------------------------------------------------- what's Private is worked out, not kept
def shown(lib) -> list:
    with lib.db.hide():
        return sorted(f["name"] for f in lib.files()["items"])


def test_what_comes_into_it_is_private_at_once(lib, world):
    ids = world["ids"]
    assert shown(lib) == [f"plain-{n}.png" for n in (1, 2, 3, 4)]
    lib.set_tags(ids[2], ["zebra tag"])
    assert "plain-2.png" not in shown(lib)
    lib.set_tags(ids[2], remove=["zebra tag"])
    assert "plain-2.png" in shown(lib)
    image(world["media"] / "open" / "zebra-dir" / "new.png", seed=20)
    image(world["media"] / "open" / "zebra-directory" / "other.png", seed=21)  # (a folder that only begins alike isn't it)
    scan_now(lib, world["a"])
    assert "new.png" not in shown(lib) and "other.png" in shown(lib)
    fileops.trash(lib.db, [ids[7]])
    with lib.db.hide():
        assert lib.files(sort="trashed")["total"] == 0 and lib.status()["trash"] == 0


def test_a_live_photos_video_goes_with_its_photo(lib, world):
    ids = world["ids"]
    with lib.db.write() as c:
        c.execute("UPDATE files SET motion=? WHERE id=?", (ids[3], ids[6]))
    assert "plain-3.png" not in shown(lib)


def test_a_batch_partly_private_shows_the_rest(lib, world):
    ids = world["ids"]
    with lib.db.write() as c:
        c.execute("DELETE FROM stacks")
        c.executemany("INSERT INTO stacks (file_id, top, n) VALUES (?, ?, 3)", [(ids[n], ids[5]) for n in (5, 1, 2)])
        c.executemany("INSERT INTO stacks (file_id, top, n) VALUES (?, ?, 2)", [(ids[n], ids[6]) for n in (6, 3)])
    with lib.db.hide():
        got = {f["name"]: f.get("stack") for f in lib.files(stacked=True)["items"]}
    top = "plain-1.png" if "plain-1.png" in got else "plain-2.png"
    assert got == {top: 2, "plain-3.png": None, "plain-4.png": None}
    assert stacks.rebuild(lib.db) is not None


def test_counts_statistics_and_covers_leave_it_out(lib, world):
    ids = world["ids"]
    with lib.db.write() as c:
        c.execute("UPDATE albums SET cover=? WHERE id=?", (ids[8], world["plain"]))
    with lib.db.hide():
        a = next(x for x in lib.albums() if x["id"] == world["plain"])
        assert (a["n"], a["cover"], a["latest"]) == (1, None, ids[1]) and [x["name"] for x in lib.albums()] == ["plain album"]
        assert [(f["file_count"]) for f in lib.folders()] == [4]
        assert next(t for t in tags.listing(lib.db)["tags"] if t["name"] == "plain tag")["n"] == 1
        assert MARK not in json.dumps(stats.overview(lib, None, fresh=True)).lower()
    assert MARK in json.dumps(stats.overview(lib, None, fresh=True)).lower()
    assert [f["file_count"] for f in lib.folders()] == [7, 1]


def test_model_librarian_isnt_told(lib, world):
    lib.private_shown = True  # (whether or not it's shown here)
    assert MARK not in json.dumps(modeluse.count(lib.db)) and "plainmodel" in json.dumps(modeluse.count(lib.db))
    for r in private.listing(lib):
        private.change(lib, r["kind"], False, name=r["path"] or r["name"])
    assert not lib.db.private and MARK in json.dumps(modeluse.count(lib.db))
    assert len(shown(lib)) == 8


def test_how_many_it_would_be_is_said_first(lib, world):
    assert private.change(lib, "tag", True, name="plain tag", check=True) == {"kind": "tag", "name": "plain tag", "n": 2}
    assert len(private.listing(lib)) == 4
    assert private.change(lib, "folder", True, folder=world["a"], rel="", check=True)["n"] == 7
    for kw in ({"kind": "tag", "name": "nope"}, {"kind": "album", "name": "zebra smart"}, {"kind": "folder", "folder": 999}, {"kind": "file", "name": "x"},
               {"kind": "folder", "folder": world["a"], "rel": "../zebra-lib"}, {"kind": "album", "name": ""}):
        with pytest.raises(ValueError):
            private.change(lib, on=True, **kw)


# ---------------------------------------------------------------- and it stays so under another name
def names(lib) -> set:
    return {(r["kind"], r["name"]) for r in private.listing(lib)}


def test_renamed_moved_merged_and_undone_it_stays_private(lib, world):
    ids = world["ids"]
    r = folders.rename(lib.db, world["a"], "zebra-dir", "other name")
    assert ("folder", "other name") in names(lib) and "zebra-7.png" not in shown(lib)
    m = folders.make(lib.db, world["a"], "", "inside")
    r2 = folders.move(lib.db, world["a"], "other name", world["a"], "inside")
    assert "zebra-7.png" not in shown(lib)
    fileops.undo(lib.db, r2["op"])
    fileops.undo(lib.db, m["op"])
    fileops.undo(lib.db, r["op"])
    assert ("folder", "zebra-dir") in names(lib) and ("folder", "other name") not in names(lib) and "zebra-7.png" not in shown(lib)

    r = lib.album_move("zebra album", "Trips")
    assert ("album", "Trips") in names(lib) and "zebra-5.png" not in shown(lib)
    fileops.undo(lib.db, r["op"])
    assert ("album", "Zebra Album") in names(lib) and ("album", "Trips") not in names(lib) and "zebra-5.png" not in shown(lib)
    lib.album_save(world["album"], "zebra album / renamed")
    assert "zebra-5.png" not in shown(lib)

    r = tags.change(lib.db, ["zebra tag"], "plain tag")  # merged into an open one: that's Private now, and it says so
    assert r["private"] and ("tag", "plain tag") in names(lib) and shown(lib) == [f"plain-{n}.png" for n in (2, 3, 4)]
    fileops.undo(lib.db, r["op"])
    assert ("tag", "plain tag") not in names(lib) and shown(lib) == [f"plain-{n}.png" for n in (1, 2, 3, 4)]
    r = tags.change(lib.db, ["zebra tag"])  # deleted: they come out of it, and Undo puts them back
    assert "zebra-6.png" in shown(lib)
    fileops.undo(lib.db, r["op"])
    assert "zebra-6.png" not in shown(lib) and lib.info(ids[6])


def test_its_folder_renamed_in_explorer(lib, world):
    top = world["media"] / "open"
    os.rename(top / "zebra-dir", top / "moved by hand")
    scan_now(lib, world["a"])
    assert "zebra-7.png" not in shown(lib) and "zebra-7.png" in called(lib) and ("folder", "moved by hand") in names(lib)
    # only its pictures taken out of it: those are out, and the folder they went to isn't Private
    os.rename(top / "moved by hand" / "deep" / "zebra-7.png", top / "zebra-7.png")
    os.rmdir(top / "moved by hand" / "deep")
    os.rmdir(top / "moved by hand")
    scan_now(lib, world["a"])
    assert "zebra-7.png" in shown(lib) and "plain-1.png" in shown(lib)


def test_taken_out_of_the_library_and_added_again(lib, world):
    lib.remove_folder(world["b"])
    assert "zebra-8.png" not in files(lib)
    add(lib, world["media"] / "zebra-lib")
    assert "zebra-8.png" in files(lib) and "zebra-8.png" not in shown(lib)


def test_a_copy_of_a_private_picture_is_private(lib, world):
    ids = world["ids"]
    for n in (5, 6):
        r = edit.apply(lib.db, ids[n], rotate=90, copy=True)
        assert r["name"] not in shown(lib) and r["name"] in called(lib)
    assert edit.apply(lib.db, ids[2], rotate=90, copy=True)["name"] in shown(lib)


# ---------------------------------------------------------------- what's done while it's out of sight loses nothing of it
def test_deleting_a_folder_that_holds_something_private_is_refused(lib, world):
    was = all_of_it(lib, world)

    async def go(c):
        image(world["media"] / "open" / "mixed" / "a.png", seed=30)
        image(world["media"] / "open" / "mixed" / "b.png", seed=31)
        scan_now(lib, world["a"])
        lib.set_tags(files(lib)["mixed/b.png"]["id"], ["zebra tag"])
        for r in (await c.delete(f"/api/folders/{world['a']}", headers=H), await c.post(f"/api/folders/{world['a']}/dirs/delete", json={"rel": "mixed"}, headers=H)):
            assert r.status == 409 and "Private" in (await r.json())["error"]
        assert os.path.exists(world["media"] / "open" / "mixed" / "a.png")
        # renamed, it takes them along, unseen
        r = await c.post(f"/api/folders/{world['a']}/dirs/rename", json={"rel": "mixed", "name": "mixed 2"}, headers=H)
        assert r.status == 200
        # the Trash emptied: what's Private in it stays
        fileops.trash(lib.db, [world["ids"][5], world["ids"][4]])
        r = await (await c.post("/api/ops/empty", json={}, headers=H)).json()
        assert r["emptied"] == 1
    on(lib, go)
    assert was != all_of_it(lib, world) and one(lib, "SELECT missing FROM files WHERE id=?", world["ids"][5]) == (2,)


def test_a_selection_with_private_ones_in_it_is_the_others(lib, world):
    ids = world["ids"]

    async def go(c):
        r = await c.post("/api/ops/bulk", json={"selection": [ids[1], ids[5], ids[7]], "action": "rate", "value": 2}, headers=H)
        assert r.status == 200
        r = await c.post("/api/ops/trash", json={"selection": [ids[1], ids[8]]}, headers=H)
        assert (await r.json())["trashed"] == 1
    on(lib, go)
    assert [one(lib, "SELECT m.rating, f.missing FROM files f JOIN marks m ON m.file_id=f.id WHERE f.id=?", ids[n]) for n in (1, 5, 7, 8)] == [(2, 2), (5, 0), (5, 0), (5, 0)]


def test_a_free_name_isnt_one_a_private_picture_has(lib, world):
    """(Moved, scanned or filed where a Private one has the name: its record is seen, so it's neither written over nor made anew.)"""
    top = world["media"] / "open"
    image(top / "sub" / "zebra-6.png", seed=40)
    scan_now(lib, world["a"])
    i = files(lib)["sub/zebra-6.png"]["id"]
    with lib.db.hide():
        r = fileops.move(lib.db, [i], world["a"], "")
        scan.index_files(lib.db, next(f for f in lib.folders() if f["id"] == world["a"]), ["zebra-6.png", "zebra-5.png"])
    assert r["moved"] == 1 and files(lib)["zebra-6.png"]["id"] == world["ids"][6] and "zebra-6 (2).png" in files(lib)
