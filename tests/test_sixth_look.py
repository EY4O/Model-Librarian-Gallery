"""What the reader of 1.38.3 to 1.42.0 found: tags whose capitals only we tell apart, characters after a rename, Undo out of
order, text in quotes, a folder copied into itself, and asking the ComfyUI on this PC."""
import asyncio
import json
import os
import socket
import threading
import time

import pytest

from edge import Edge, find_edge
from mlgallery import fileops, mllink, modeluse, private, remote, search, tags
from test_scan import files
from test_tags import everything, of, some  # noqa: F401
from test_together import made, ml, read  # noqa: F401
from test_ui_places import server, until  # noqa: F401
from test_ui_words import SHOWN, TOAST, fine


# ---------------------------------------------------------------- the Tags page
def test_tags_only_accents_make_two(lib, some):  # noqa: F811
    lib.set_tags(some["a"], ["été"])
    lib.set_tags(some["c"], ["Été"])
    cid = lib.character_save(None, "Summer", rules=[{"kind": "tag", "value": "été", "strength": "strong"}])
    before = everything(lib)
    assert ["Été", "été"] in [sorted(names) for names in tags.listing(lib.db)["alike"]]
    r = tags.change(lib.db, ["été", "Été"], "Été")
    now = of(lib, some)
    assert now["a"] == ["sunset", "Été"] and now["c"] == ["soft_light", "Été"] and r["count"] == 2
    assert lib.character(cid)["n"] == 2 and "Été" in [x["value"] for x in lib.character(cid)["rules"]]
    fileops.undo(lib.db, r["op"])
    assert everything(lib) == before
    r = tags.change(lib.db, ["été", "Été"])  # deleted: both of them
    assert not any("t" == n[1:2] for names in of(lib, some).values() for n in names if n[0] in "éÉ")
    fileops.undo(lib.db, r["op"])
    assert everything(lib) == before


def test_a_private_tag_merged_into_one_written_with_other_accents_stays_private(lib, some):  # noqa: F811
    lib.set_tags(some["a"], ["été"])
    lib.set_tags(some["c"], ["Été"])
    private.change(lib, "tag", True, name="été")
    r = tags.change(lib.db, ["été", "Été"], "Été")
    with lib.db.hide():
        assert set(files(lib)) == {"b.png", "d.png"}
    fileops.undo(lib.db, r["op"])
    with lib.db.hide():
        assert set(files(lib)) == {"b.png", "c.png", "d.png"}


def test_undo_takes_only_its_own_rule_from_a_character_saved_since(lib, some):  # noqa: F811
    lora = {"kind": "lora", "value": "ann-v2", "strength": "strong"}
    cid = lib.character_save(None, "Ann", rules=[{"kind": "tag", "value": "sunset", "strength": "strong"}])
    r = tags.change(lib.db, ["sunset"], "golden hour")
    lib.character_save(cid, "Ann", rules=[lora, *lib.character(cid)["rules"]])
    lib.character_save(cid, "Ann", rules=[*lib.character(cid)["rules"], {"kind": "word", "value": "ann"}])
    fileops.undo(lib.db, r["op"])
    assert sorted((x["kind"], x["value"]) for x in lib.character(cid)["rules"]) == [("lora", "ann-v2"), ("tag", "sunset"), ("word", "ann")]


def test_a_characters_rules_keep_their_ids(lib):
    cid = lib.character_save(None, "Ann", rules=[{"kind": "tag", "value": v} for v in ("one", "two", "three")])
    was = {x["value"]: x["id"] for x in lib.character(cid)["rules"]}
    lib.character_save(cid, "Ann", rules=[{"kind": "tag", "value": "four"}, {"kind": "tag", "value": "THREE", "strength": "strong"}, {"kind": "tag", "value": "one"}])
    now = {x["value"]: (x["id"], x["strength"]) for x in lib.character(cid)["rules"]}
    assert now["one"] == (was["one"], "weak") and now["THREE"] == (was["three"], "strong") and now["four"][0] not in was.values() and len(now) == 3


def test_merged_into_a_tag_that_was_there_already(lib, some):  # noqa: F811
    """The character is in the pictures that had the other tag before too, and not any more after Undo."""
    cid = lib.character_save(None, "Ann", rules=[{"kind": "tag", "value": "soft_light", "strength": "strong"}])
    before = everything(lib)
    r = tags.change(lib.db, ["soft_light"], "sunset")
    assert lib.character(cid)["n"] == 3  # (c, and a and b)
    fileops.undo(lib.db, r["op"])
    assert lib.character(cid)["n"] == 1 and everything(lib) == before


def test_undone_out_of_order(lib, some):  # noqa: F811
    before = everything(lib)
    r1 = tags.change(lib.db, ["sunset"], "dawn")
    r2 = tags.change(lib.db, ["dawn"], "morning")
    with pytest.raises(fileops.OpError, match="undo that first"):
        fileops.undo(lib.db, r1["op"])
    assert of(lib, some)["a"] == ["morning"]
    fileops.undo(lib.db, r2["op"])
    lib.set_tags(some["a"], remove=["dawn"])  # (taken off one of them since: that one stays without)
    fileops.undo(lib.db, r1["op"])
    assert of(lib, some)["a"] == [] and of(lib, some)["b"] == ["Dusk", "sunset"]
    lib.set_tags(some["a"], ["sunset"])
    assert everything(lib) == before


def test_text_in_quotes_isnt_a_filter(lib, some):  # noqa: F811
    q = 'note:"see tag:dusk here" "a tag:dusk" tag:dusk -tag:"Dusk"'
    with lib.db.write() as c:
        c.execute("INSERT INTO albums (name, created, query) VALUES ('Mine', 1, ?)", (q,))
    tags.change(lib.db, ["dusk"], "night")
    with lib.db.read() as c:
        assert c.execute("SELECT query FROM albums").fetchone()[0] == 'note:"see tag:dusk here" "a tag:dusk" tag:"night" -tag:"night"'
    assert [m.group(3) for m in search.filters(search.ALBUM_FILTER, '"album:x" album:y')] == ["y"]


def test_a_phone_doesnt_undo_it(lib, some):  # noqa: F811
    r = tags.change(lib.db, ["sunset"], "dawn")
    with lib.db.read() as c:
        kinds = [x[0] for x in c.execute("SELECT kind FROM ops WHERE id=?", (r["op"],))]
    assert kinds == ["tag_names"] and not set(kinds) & remote.UNDO


# ---------------------------------------------------------------- asking the ComfyUI on this PC
def answers(reply):
    """Something listening on this PC that says this to anyone (reply(socket)) -> its port."""
    s = socket.create_server(("127.0.0.1", 0))

    def serve():
        while True:
            try:
                con, _ = s.accept()
            except OSError:
                return
            with con:
                try:
                    con.recv(4096)
                    reply(con)
                except OSError:
                    pass
    threading.Thread(target=serve, daemon=True).start()
    return s, s.getsockname()[1]


def test_what_else_may_be_listening_there(ml, monkeypatch):  # noqa: F811
    d, _ = ml
    body = json.dumps({"v": 1, "data_dir": str(d), "folders": {}, "archive": {}}).encode()
    asked = []

    def good(con):
        asked.append(1)
        con.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))

    def drips(con):
        con.sendall(b"HTTP/1.1 200 OK\r\n")
        for _ in range(100):
            con.sendall(b"X-A: b\r\n")
            time.sleep(0.2)
    right, port = answers(good)
    others = [answers(lambda con: con.sendall(b"SSH-2.0-other\r\n")), answers(lambda con: con.sendall(b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:%d/\r\n\r\n" % port)),
              answers(lambda con: con.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 90000\r\n\r\n[" + b"[" * 9000)), answers(drips)]
    try:
        monkeypatch.setattr(mllink, "PORTS", [p for _, p in others[:2]])
        assert mllink.ask() is None and not asked  # (sent on elsewhere: not gone to)
        monkeypatch.setattr(mllink, "PORTS", [p for _, p in others] + [port])
        t = time.monotonic()
        assert mllink.ask() == os.path.normpath(str(d)) and time.monotonic() - t < 8
    finally:
        for s in (right, *(s for s, _ in others)):
            s.close()


def test_the_counts_go_from_a_folder_it_isnt_any_more(lib, ml, media, tmp_path, monkeypatch):  # noqa: F811
    d, _ = ml
    made(lib, media, [("mia", 0.7, 5)])
    use = modeluse.ModelUse(lib)
    assert use.write() and read(d)
    e = tmp_path / "elsewhere" / ".sm_model_fetcher"
    e.mkdir(parents=True)
    (e / "registry.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("MLG_ML_DATA", str(e))
    assert use.write() and read(e) and read(d) is None
    # changed, and turned off before it's written again: gone from both
    monkeypatch.setenv("MLG_ML_DATA", str(d))
    lib.settings.update({"model_use": False})
    assert use.write() and read(e) is None and read(d) is None


# ---------------------------------------------------------------- a folder dropped into itself
LIVE = """(() => {  // what Explorer hands over: read as it is at that moment
  const head = {headers: {'X-MLG-Token': document.querySelector('meta[name=token]')?.content || new URLSearchParams(location.search).get('t')}};
  window.__made = 0;
  const dir = (rel) => ({ isFile: false, name: rel.split('/').pop(), createReader: () => { let done = false; return { readEntries: async (ok) => {
    if (done) return ok([]);
    done = true;
    const d = await (await fetch('/api/folders/FID/dirs', head)).json();
    ok(d.dirs.filter((x) => x.rel.startsWith(rel + '/') && !x.rel.slice(rel.length + 1).includes('/')).map((x) => dir(x.rel)));
  } }; } });
  const e = new Event('drop', {bubbles: true, cancelable: true});
  Object.defineProperty(e, 'dataTransfer', {value: {types: ['Files'], files: [], items: [{kind: 'file', webkitGetAsEntry: () => dir('Trips')}]}});
  [...document.querySelectorAll('#folders .nav-item')].find((r) => r.querySelector('.label').innerText === 'Trips').dispatchEvent(e);
})(); true"""


@pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")
def test_a_folder_dropped_into_itself_is_copied_once(server):  # noqa: F811
    url, api, g = server
    fid = api("/folders")["folders"][0]["id"]
    for parent, name in (("", "Trips"), ("Trips", "Coast")):
        api(f"/folders/{fid}/dirs/new", {"parent": parent, "name": name})

    async def go():
        async with Edge(url, 1300, 850) as e:
            await e.wait(SHOWN)
            await e.js("document.querySelector('#folders .twist').click(); true")
            await e.wait("document.querySelectorAll('#folders .nav-item').length === 2")
            await e.js(LIVE.replace("FID", str(fid)))
            await e.wait("document.querySelector('.toast') && !document.querySelector('.toast').innerText.includes('Getting ready')")
            await asyncio.sleep(1)
            await fine(e)
    asyncio.run(go())
    got = sorted(os.path.relpath(os.path.join(p, x), g).replace("\\", "/") for p, ds, _ in os.walk(g) for x in ds if not x.startswith("."))
    assert got == ["Trips", "Trips/Coast", "Trips/Trips", "Trips/Trips/Coast"]
