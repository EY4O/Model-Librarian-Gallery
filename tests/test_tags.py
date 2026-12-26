"""The Tags page (tags.py, ui/tags.js): rename, merge and delete a tag in every picture that has it, with Undo."""
import asyncio
import json
import urllib.error

import pytest

from conftest import image
from edge import Edge, find_edge
from mlgallery import fileops, metadata, private, tags
from test_scan import add, files
from test_ui_places import N, server  # noqa: F401
from test_ui_words import SHOWN, TOAST, button, fill, fine


@pytest.fixture
def some(lib, media):
    """a: sunset; b: sunset and Dusk; c: soft_light from its workflow; d: dusk."""
    for i, n in enumerate("abcd"):
        image(media / f"{n}.png", seed=i)
    add(lib, media)
    ids = {n: files(lib)[f"{n}.png"]["id"] for n in "abcd"}
    lib.set_tags(ids["a"], ["sunset"])
    lib.set_tags(ids["b"], ["sunset", "Dusk"])
    lib.set_tags(ids["d"], ["dusk"])
    from_workflow(lib, ids["c"])
    return ids


def from_workflow(lib, i):
    with lib.db.write() as c:
        metadata.store(c, i, {"source": "comfyui", "uses": [], "info": {"tags": ["soft_light"]}})


def of(lib, ids) -> dict:
    return {n: sorted(t["name"] for t in lib.info(i)["tags"]) for n, i in ids.items()}


def everything(lib) -> list:
    with lib.db.read() as c:
        return [[tuple(r) for r in c.execute(q)] for q in (
            "SELECT ft.file_id, t.name, ft.source, ft.removed FROM file_tags ft JOIN tags t ON t.id=ft.tag_id ORDER BY 1, 2",
            "SELECT character_id, kind, value, strength, muted FROM character_rules ORDER BY id", "SELECT name, query, rules FROM albums ORDER BY id",
            "SELECT file_id, character_id, state FROM file_characters ORDER BY 1, 2")] + [
            [(r[0], sorted(r[1].split())) for r in c.execute("SELECT rowid, tags FROM search ORDER BY rowid")]]


def test_the_list(lib, some):
    lib.set_tags(some["a"], ["Soft Light"])
    got = tags.listing(lib.db)
    assert [(t["name"], t["n"], t["workflow"]) for t in got["tags"]] == [("Dusk", 2, 0), ("sunset", 2, 0), ("Soft Light", 1, 0), ("soft_light", 1, 1)]
    assert got["alike"] == [["Soft Light", "soft_light"]]
    fileops.trash(lib.db, [some["d"]])
    assert next(t["n"] for t in tags.listing(lib.db)["tags"] if t["name"] == "Dusk") == 1


def test_rename_merge_and_delete_with_undo(lib, some):
    cid = lib.character_save(None, "Evening", rules=[{"kind": "tag", "value": "sunset", "strength": "strong"}])
    before = everything(lib)
    for names, to, now, what in (
            (["sunset"], "golden hour", {"a": ["golden hour"], "b": ["Dusk", "golden hour"], "c": ["soft_light"], "d": ["Dusk"]}, "Renamed the tag sunset to golden hour"),
            (["sunset"], "dusk", {"a": ["dusk"], "b": ["dusk"], "c": ["soft_light"], "d": ["dusk"]}, "Merged the tag sunset into dusk"),
            (["sunset", "Dusk", "soft_light"], "light", {k: ["light"] for k in "abcd"}, "Merged the tags sunset, Dusk, soft_light into light"),
            (["dusk"], "DUSK", {"a": ["sunset"], "b": ["DUSK", "sunset"], "c": ["soft_light"], "d": ["DUSK"]}, "Renamed the tag Dusk to DUSK"),
            (["sunset", "soft_light"], None, {"a": [], "b": ["Dusk"], "c": [], "d": ["Dusk"]}, "Deleted the tags sunset, soft_light")):
        r = tags.change(lib.db, names, to)
        assert of(lib, some) == now, to
        assert fileops.history(lib.db)[0]["summary"] == what
        with lib.db.read() as c:  # what they're found by goes with them
            found = {r[0] for r in c.execute("SELECT rowid FROM search WHERE search MATCH 'tags : golden OR tags : light'")}
        assert found == {some[k] for k, v in now.items() if any("golden" in t or "light" in t for t in v)}
        if to:
            assert r["count"] == sum(any(t.lower() == to.lower() for t in v) for v in now.values())
        fileops.undo(lib.db, r["op"])
        assert everything(lib) == before, to
    assert lib.character(cid)["n"] == 2


def test_what_looked_for_the_old_name_finds_the_new(lib, some):
    cid = lib.character_save(None, "Evening", rules=[{"kind": "tag", "value": "Sunset", "strength": "strong"}])
    with lib.db.write() as c:
        rules = {"match": "all", "is": True, "rules": [{"field": "tags", "op": "has", "value": "sunset"}, {"field": "tags", "op": "begins", "value": "sunset"}]}
        from mlgallery import rules as smart
        c.execute("INSERT INTO albums (name, created, query) VALUES ('Mine', 1, ?)", ('rating:4 (tag:sunset OR -tag:"Sunset") tag:sunset_beach',))
        c.execute("INSERT INTO albums (name, created, query, rules) VALUES ('Folder', 1, ?, ?)", (smart.compile(rules), json.dumps(rules)))
    before = everything(lib)
    r = tags.change(lib.db, ["sunset"], "golden hour")
    with lib.db.read() as c:
        got = {n: (q, json.loads(x) if x else None) for n, q, x in c.execute("SELECT name, query, rules FROM albums")}
    assert got["Mine"][0] == 'rating:4 (tag:"golden hour" OR -tag:"golden hour") tag:sunset_beach'
    assert 'tag:"golden hour"' in got["Folder"][0] and got["Folder"][1]["rules"][0]["value"] == "golden hour" and got["Folder"][1]["rules"][1]["value"] == "sunset"
    assert sorted(x["value"] for x in lib.character(cid)["rules"]) == ["Sunset", "golden hour"] and lib.character(cid)["n"] == 2
    fileops.undo(lib.db, r["op"])
    assert everything(lib) == before
    assert tags.change(lib.db, ["sunset"])["smart"] == ["Folder", "Mine"]  # (deleted: said, not changed)


def test_the_pictures_it_shows(lib, media):
    for i in range(9):
        image(media / f"{i}.png", seed=i)
    add(lib, media)
    ids = [files(lib)[f"{i}.png"]["id"] for i in range(9)]
    for i in ids:
        lib.set_tags(i, ["all"])
    for i in ids[:4]:
        lib.set_tags(i, ["all", "few"])
    lib.set_tags(ids[8], ["all", "one"])
    got = {t["name"]: t["covers"] for t in tags.listing(lib.db)["tags"]}
    assert got["one"] == [ids[8]] and len(got["all"]) == 3
    assert len(got["few"]) == 3 and set(got["few"]) <= set(ids[:4]) and got["few"][0] not in got["all"]  # (not the same ones again)
    with lib.db.write() as c:
        c.execute("UPDATE files SET missing=1 WHERE id=?", (ids[8],))
    got = {t["name"]: t for t in tags.listing(lib.db)["tags"]}
    assert (got["one"]["n"], got["one"]["covers"]) == (0, []) and ids[8] not in got["all"]["covers"]  # (nothing that's gone)


def test_a_private_picture_isnt_shown(lib, some):
    tags.change(lib.db, ["dusk"], "sunset")
    lib.set_tags(some["d"], ["sunset", "secret"])
    private.change(lib, "tag", True, name="secret")
    with lib.db.hide():
        got = {t["name"]: t for t in tags.listing(lib.db)["tags"]}
    assert "secret" not in got and got["sunset"]["n"] == 2 and set(got["sunset"]["covers"]) == {some["a"], some["b"]}


def test_a_workflows_tag_stays_renamed_when_its_picture_is_read_again(lib, some):
    tags.change(lib.db, ["soft_light"], "glow")
    from_workflow(lib, some["c"])
    assert of(lib, some)["c"] == ["glow"]
    tags.change(lib.db, ["glow"])
    from_workflow(lib, some["c"])
    assert of(lib, some)["c"] == []


def test_what_it_wont_do(lib, some):
    before = everything(lib)
    for names, to in ((["sunset"], " "), (["sunset"], "a,b"), (["sunset"], 'a"b'), (["sunset"], "sunset"), (["nobody"], "x"), ([], None), (None, None), (["sunset"], "x" * 5000)):
        with pytest.raises(fileops.OpError):
            tags.change(lib.db, names, to)
    assert everything(lib) == before


@pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
def test_the_page(server):  # noqa: F811
    url, api, g = server
    ids = {i["name"]: i["id"] for i in api("/files?limit=50")["items"]}
    for n, t in (("p00", ["sunset", "Soft Light"]), ("p01", ["sunset"]), ("p02", ["soft_light", "wip"])):
        api(f"/file/{ids[n + '.png']}/tags", {"add": t})
    for body, status in (({"names": ["nobody"], "to": "x"}, 409), ({"names": ["wip"], "to": 5}, 400)):  # (said, not a server error)
        with pytest.raises(urllib.error.HTTPError) as ex:
            api("/tags/change", body)
        assert ex.value.code == status and json.load(ex.value)["error"]
    ROWS = "[...document.querySelectorAll('.tg-list li')].map(l => l.dataset.tag + ' ' + l.querySelector('.tg-n').innerText).join('|')"

    async def go():
        async with Edge(url, 1300, 850) as e:
            await e.wait(SHOWN)
            await e.js("document.getElementById('view-tags').click(); true")
            await e.wait(f"{ROWS} === 'sunset 2 pictures|Soft Light 1 picture|soft_light 1 picture|wip 1 picture'")
            await e.shot("tests/out/shots/tags.png")
            await e.js("document.querySelector('.tg-alike .btn').click(); true")
            await e.wait("document.querySelector('dialog')")
            await button(e, "Merge", "document.querySelector('dialog')")
            await e.wait(f"{ROWS} === 'Soft Light 2 pictures|sunset 2 pictures|wip 1 picture' && !document.querySelector('.tg-alike')")
            await e.js("[...document.querySelectorAll('.tg-list input')].slice(1).forEach(i => i.click()); true")
            await e.wait("document.querySelector('.tg-bar').innerText.startsWith('2 tags picked')")
            await button(e, "Delete…", "document.querySelector('.tg-bar')")
            await e.wait("document.querySelector('dialog')")
            await button(e, "Delete", "document.querySelector('dialog')")
            await e.wait(f"{ROWS} === 'Soft Light 2 pictures' && {TOAST}.includes('Deleted 2 tags.')")
            await e.js("[...document.querySelectorAll('.toast button')].at(-1).click(); true")
            await e.wait(f"{ROWS} === 'Soft Light 2 pictures|sunset 2 pictures|wip 1 picture'")
            await e.js("document.querySelector('.tg-list li:last-child .btn').click(); true")
            await e.wait("document.querySelector('.menu')")
            await e.js("[...document.querySelectorAll('.menu-item')].find(b => b.innerText.includes('Rename')).click(); true")
            await e.wait("document.querySelector('dialog')")
            await fill(e, "New name", "SUNSET")
            await button(e, "Rename", "document.querySelector('dialog')")
            await e.wait("document.querySelector('dialog')?.innerText.includes('There\\'s a tag sunset already')")
            await button(e, "Merge", "document.querySelector('dialog')")
            await e.wait(f"{ROWS} === 'sunset 3 pictures|Soft Light 2 pictures'")
            await e.js("document.querySelector('.tg-list .link').click(); true")
            await e.wait("document.querySelectorAll('.tile').length === 3")
            await fine(e)
    asyncio.run(go())
    assert N == 14


@pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
def test_as_pictures_or_a_list(server):  # noqa: F811
    url, api, g = server
    ids = [i["id"] for i in api("/files?limit=50")["items"]]
    for k in range(40):
        api(f"/file/{ids[k % 5]}/tags", {"add": [f"tag {k:02d}"]})
    for i in ids[:4]:
        api(f"/file/{i}/tags", {"add": ["many"]})
    LAST = "document.querySelector('.tg-list li:last-child')"
    PICS = "[...document.querySelectorAll('.tg-list li:first-child .tg-pics img')]"

    async def go():
        async with Edge(url, 1300, 850) as e:
            await e.wait(SHOWN)
            await e.js("document.getElementById('view-tags').click(); true")
            await e.wait(f"document.querySelectorAll('.tg-list.cards li').length === 41 && {PICS}.length === 3 && {PICS}.every(i => i.complete && i.naturalWidth)")
            assert await e.js("[...document.querySelectorAll('.tg-list li')].slice(0, 4).every((l, i, all) => l.offsetTop === all[0].offsetTop)")
            for view in ("cards", "list"):
                if view == "list":
                    await button(e, "List", "document.querySelector('.tg-view')")
                    await e.wait("!document.querySelector('.tg-list.cards')")
                # every one can be got to: the page scrolls, and the list isn't cut off at the window's edge
                await e.js(f"{LAST}.scrollIntoView(); true")
                got = await e.js(f"(() => {{ const r = {LAST}.getBoundingClientRect(), l = document.querySelector('.tg-list').getBoundingClientRect(), p = document.getElementById('stats').getBoundingClientRect();"
                                 " return r.bottom <= l.bottom + 1 && r.bottom <= p.bottom + 1 && r.height > 30; })()")
                assert got, view
            await e.js("document.getElementById('view-all').click(); true")
            await e.wait("document.getElementById('view-tags')")
            await e.js("document.getElementById('view-tags').click(); true")
            await e.wait("document.querySelector('.tg-list li') && !document.querySelector('.tg-list.cards')")  # (remembered)
            await button(e, "Pictures", "document.querySelector('.tg-view')")
            await e.js("document.querySelector('.tg-list.cards li:first-child .tg-pics').click(); true")
            await e.wait("document.querySelectorAll('.tile').length === 4")
            await fine(e)
    asyncio.run(go())
