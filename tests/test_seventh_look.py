"""What the audit of 26 December 2026 found in 1.45.1: names the index can't hold, a drive pulled out during a scan, pictures
renumbered, a copy whose original is gone, sidecars, long paths, a workflow's seeds, an import cut short."""
import json
import os
import shutil
import threading
import time

import pytest
from aiohttp import web

from conftest import image
from mlgallery import bulk, cardimport, comfy, config, edit, fileops, folders, metadata, recipes, rules, runs, scan, search, server, stats, xmp, yours
from test_cardimport import card, dest, shot, wait  # noqa: F401
from test_comfy import free_port
from test_compare import read_all
from test_recipes import ml  # noqa: F401
from test_runs import SEEN, UPSCALE, fake_comfy, made_by
from test_scan import add, files, scan_now
from test_server import H, run
from test_xmp import drain


def ids(lib):
    return {rel: r["id"] for rel, r in files(lib).items()}


def rated(lib):
    return {rel: r["rating"] for rel, r in files(lib).items()}


def rate(lib, rel, n=5):
    bulk.apply(lib.db, [ids(lib)[rel]], "rate", n)


def long_ago(lib):
    with lib.db.write() as c:
        c.execute("UPDATE files SET gone=gone-1000 WHERE gone IS NOT NULL")


# ---------------------------------------------------------------- the index
@pytest.mark.skipif(os.name != "nt", reason="half an emoji in a name: Windows only")
def test_a_name_that_isnt_text_never_costs_the_folder(lib, media):
    image(media / "a.png")
    image(media / "half \ud83d.png", seed=2)
    os.makedirs(media / "dir \ud83d")
    image(media / "dir \ud83d" / "in.png", seed=3)
    fid, counts = add(lib, media)
    assert set(files(lib)) == {"a.png"} and counts["unnamed"] == 2
    assert not scan.index_files(lib.db, lib.folders()[0], ["half \ud83d.png"])["added"]


def test_a_drive_pulled_out_during_a_scan(lib, tmp_path, monkeypatch):
    a = tmp_path / "A"
    for k in range(4):
        image(a / f"d{k}" / "p.png", seed=k)
    fid, _ = add(lib, a)
    real, went = os.scandir, []

    def gone(p):
        if os.path.basename(str(p)).startswith("d") and not went:
            went.append(os.rename(a, tmp_path / "unplugged"))
        return real(p)
    monkeypatch.setattr(scan.os, "scandir", gone)
    assert scan_now(lib, fid)["offline"]
    monkeypatch.undo()
    with lib.db.read() as c:
        assert went and c.execute("SELECT COUNT(*) FROM files WHERE missing=0").fetchone()[0] == 4
    os.rename(tmp_path / "unplugged", a)
    assert not scan_now(lib, fid).get("offline") and len(files(lib)) == 4


@pytest.mark.parametrize("how", ["rescan", "watcher"])
def test_the_last_of_a_row_deleted_and_the_rest_moved_up(lib, media, how):
    for k in range(1, 5):
        image(media / f"p{k}.png", seed=k)
    fid, _ = add(lib, media)
    was = ids(lib)
    rate(lib, "p4.png")
    os.remove(media / "p4.png")
    for k in (3, 2, 1):
        os.rename(media / f"p{k}.png", media / f"p{k + 1}.png")
    if how == "rescan":
        scan_now(lib, fid)
    else:
        f = lib.folders()[0]
        c = scan.index_files(lib.db, f, [f"p{k}.png" for k in (4, 3, 2, 1)], settle=False)
        if c.get("later"):
            scan.index_files(lib.db, f, [r for r, _ in c["later"]], here={x for _, x in c["later"]}, displaced=set())
    assert not any(rated(lib).values())  # (the five stars were the deleted one's)
    assert {rel: i for rel, i in ids(lib).items()} == {f"p{k + 1}.png": was[f"p{k}.png"] for k in (1, 2, 3)}


def test_the_marks_of_a_picture_thats_gone_go_to_its_copy(lib, tmp_path):
    image(tmp_path / "A" / "big.png")
    fa, _ = add(lib, tmp_path / "A")
    rate(lib, "big.png")
    bulk.apply(lib.db, [ids(lib)["big.png"]], "tag", "best")
    os.makedirs(tmp_path / "B" / "sub")
    shutil.copy2(tmp_path / "A" / "big.png", tmp_path / "B" / "sub" / "big.png")
    fb, _ = add(lib, tmp_path / "B")
    assert scan.to_copies(lib.db, 0) == 0  # (both there: two pictures)
    os.remove(tmp_path / "A" / "big.png")
    scan_now(lib, fa)
    assert scan.to_copies(lib.db) == 0  # (gone this moment: it may only be on its way)
    long_ago(lib)
    assert scan.to_copies(lib.db) == 1 and scan.to_copies(lib.db) == 0
    assert rated(lib) == {"sub/big.png": 5}
    with lib.db.read() as c:
        assert yours.of(c, [ids(lib)["sub/big.png"]])
    scan_now(lib, fb)
    assert rated(lib) == {"sub/big.png": 5}
    # what's taken off the copy stays off, and the first one has its own when it's back
    rate(lib, "sub/big.png", 0)
    assert scan.to_copies(lib.db) == 0
    shutil.copy2(tmp_path / "B" / "sub" / "big.png", tmp_path / "A" / "big.png")
    scan_now(lib, fa)
    assert rated(lib)["big.png"] == 5 and not rated(lib).get("sub/big.png")


def test_a_rejected_copy_deleted_says_nothing_of_the_one_kept(lib, tmp_path):
    image(tmp_path / "A" / "keep.png")
    shutil.copy2(tmp_path / "A" / "keep.png", tmp_path / "A" / "other.png")
    fa, _ = add(lib, tmp_path / "A")
    bulk.apply(lib.db, [ids(lib)["other.png"]], "flag", -1)
    os.remove(tmp_path / "A" / "other.png")
    scan_now(lib, fa)
    long_ago(lib)
    assert scan.to_copies(lib.db) == 0
    with lib.db.read() as c:
        assert not c.execute("SELECT 1 FROM flags WHERE file_id=?", (ids(lib)["keep.png"],)).fetchone()


def test_a_folder_moved_out_and_back_keeps_its_ratings(lib, tmp_path):
    for k in range(3):
        image(tmp_path / "A" / "ext" / f"{k}.png", seed=k)
    shutil.copytree(tmp_path / "A" / "ext", tmp_path / "A" / "bak")
    fa, _ = add(lib, tmp_path / "A")
    for k in range(3):
        rate(lib, f"ext/{k}.png", 5)
    os.rename(tmp_path / "A" / "ext", tmp_path / "away")
    scan_now(lib, fa)
    long_ago(lib)
    assert scan.to_copies(lib.db) == 3
    os.rename(tmp_path / "away", tmp_path / "A" / "ext")
    scan_now(lib, fa)
    assert [rated(lib)[f"ext/{k}.png"] for k in range(3)] == [5, 5, 5]


def test_an_import_that_falls_over_isnt_left_running(lib, tmp_path, monkeypatch):
    image(tmp_path / "A" / "a.png")
    fid, _ = add(lib, tmp_path / "A")
    job = cardimport.Job()
    monkeypatch.setattr(cardimport, "plan", lambda *a: 1 / 0)
    job.start(lib, str(tmp_path), fid, "day")
    for _ in range(100):
        if not job.busy():
            break
        time.sleep(0.05)
    assert job.status()["state"] == "failed" and not job.busy()


def test_a_copy_with_marks_of_its_own_keeps_them(lib, tmp_path):
    image(tmp_path / "A" / "a.png")
    shutil.copy2(tmp_path / "A" / "a.png", tmp_path / "A" / "b.png")
    fa, _ = add(lib, tmp_path / "A")
    rate(lib, "a.png", 5)
    rate(lib, "b.png", 2)
    os.remove(tmp_path / "A" / "a.png")
    scan_now(lib, fa)
    long_ago(lib)
    assert scan.to_copies(lib.db) == 0 and rated(lib) == {"b.png": 2}


# ---------------------------------------------------------------- sidecars
def side(media, name):
    return (media / f"{name}.xmp").read_bytes()


@pytest.fixture
def one(lib, media):
    image(media / "a.png")
    fid, _ = add(lib, media)
    lib.settings.update({"xmp_sidecars": True})
    return fid


def note(lib, i, text):
    with lib.db.write() as c:
        c.execute("INSERT OR REPLACE INTO file_notes (file_id, note, source) VALUES (?, ?, 'user')", (i, text))


def test_a_note_xml_cant_hold(lib, media, one):
    i = ids(lib)["a.png"]
    note(lib, i, "first\x0bsecond\x01")
    drain(lib)
    assert xmp.read(str(media / "a.png")) == {"note": "first\nsecond"}
    (media / "a.png.xmp").write_bytes(side(media, "a.png").replace(b"second", b"\x0bsecond"))  # (as 1.45.1 left it)
    rate(lib, "a.png", 4)
    drain(lib)
    assert xmp.read(str(media / "a.png")) == {"rating": 4, "note": "first\nsecond"}


def test_a_rating_changed_in_lightroom_stays_there(lib, media, one):
    rate(lib, "a.png", 2)
    drain(lib)
    (media / "a.png.xmp").write_bytes(side(media, "a.png").replace(b'Rating="2"', b'Rating="5"'))
    os.makedirs(media / "sub")
    fileops.move(lib.db, [ids(lib)["a.png"]], one, "sub")
    drain(lib)
    assert xmp.read(str(media / "sub" / "a.png"))["rating"] == 5
    rate(lib, "sub/a.png", 3)  # (changed here after it: this one)
    drain(lib)
    assert xmp.read(str(media / "sub" / "a.png"))["rating"] == 3


def test_a_sidecar_waiting_where_a_file_goes_isnt_a_change_of_ours(lib, media, one):
    rate(lib, "a.png", 3)
    drain(lib)
    os.makedirs(media / "sub")
    (media / "sub" / "a.png.xmp").write_bytes(xmp.render({"rating": 1, "tags": ["other"]}))
    fileops.move(lib.db, [ids(lib)["a.png"]], one, "sub")
    drain(lib)
    assert xmp.read(str(media / "sub" / "a.png"))["rating"] == 3


def test_a_deleted_folders_sidecars_go_with_it(lib, media, one):
    for k in range(3):
        image(media / "sub" / f"{k}.png", seed=10 + k)
    scan_now(lib, one)
    for k in range(3):
        rate(lib, f"sub/{k}.png", 4)
    drain(lib)
    r = folders.delete(lib.db, one, "sub")
    drain(lib)
    assert not os.path.isdir(media / "sub") and len(list((media / ".mlg-trash").rglob("*.xmp"))) == 3
    fileops.undo(lib.db, r["op"])
    drain(lib)
    assert sorted(os.listdir(media / "sub")) == sorted(f"{k}.png{x}" for k in range(3) for x in ("", ".xmp"))


def test_another_picture_under_an_old_name_doesnt_get_its_rating(lib, media, one):
    rate(lib, "a.png", 5)
    drain(lib)
    os.remove(media / "a.png")
    scan_now(lib, one)
    long_ago(lib)
    image(media / "a.png", seed=77)
    scan_now(lib, one)
    assert rated(lib) == {"a.png": 0}
    xmp.bring_in(lib)
    drain(lib)
    assert rated(lib) == {"a.png": 0} and not xmp.read(str(media / "a.png")).get("rating")


# ---------------------------------------------------------------- files
@pytest.mark.skipif(os.name != "nt", reason="Windows' longest path")
def test_a_long_path_is_deleted_and_edited(lib, tmp_path):
    m = tmp_path / "media"
    name = "x" * (246 - len(str(m)) - 5) + ".png"
    image(m / name)
    add(lib, m)
    i = ids(lib)[name]
    edit.apply(lib.db, i, rotate=90)
    assert not fileops.trash(lib.db, [i])["failed"] and not files(lib)
    assert fileops.restore(lib.db, [i])["restored"] == 1
    assert set(files(lib)) == {name} and (m / name).is_file()


def test_sixteen_bit_colour_isnt_edited_down_to_eight(lib, media):
    import struct
    import zlib

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\0" + b"".join(struct.pack(">HHH", x * 997 % 65536, y * 1001 % 65536, 77) for x in range(40)) for y in range(30))
    whole = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 40, 30, 16, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    (media / "deep.png").write_bytes(whole)
    add(lib, media)
    with pytest.raises(Exception, match="16"):
        edit.apply(lib.db, ids(lib)["deep.png"], rotate=90)
    assert (media / "deep.png").read_bytes() == whole
    edit.apply(lib.db, ids(lib)["deep.png"], rotate=90, copy=True)
    assert (media / "deep.png").read_bytes() == whole and len(os.listdir(media)) >= 2


# ---------------------------------------------------------------- ComfyUI
def sampler(i, seed, *rest):
    return {"id": i, "type": "KSampler", "widgets_values": [seed, "fixed", *rest]}


class Next:
    def randint(self, a, b):
        return 900


def prepared(prompt, workflow, node="1"):
    p, w = runs.prepare({"prompt": prompt, "workflow": workflow}, node, "new.png", "new", Next())
    return p, w


LOAD = {"class_type": "LoadImage", "inputs": {"image": "old.png"}}
SEEN_LOAD = {"id": 1, "type": "LoadImage", "widgets_values": ["old.png", "image"]}


def test_only_the_seed_changes_in_the_workflow():
    ks = {"class_type": "KSampler", "inputs": {"seed": 1, "steps": 1, "cfg": 1, "denoise": 1}}
    p, w = prepared({"1": LOAD, "2": ks}, {"nodes": [SEEN_LOAD, sampler(2, 1, 1, 1, "euler", "simple", 1)]})
    assert p["2"]["inputs"] == {**ks["inputs"], "seed": 900} and w["nodes"][1]["widgets_values"] == [900, "fixed", 1, 1, "euler", "simple", 1]
    odd = {"nodes": [{"id": 2, "type": "Other", "widgets_values": [1, 5, "randomize"], "widgets_values_named": {"seed": 1, "steps": 1}}]}
    comfy.swap(odd, "2", "seed", 1, 900)  # (by name where there are names; the place not known: left)
    assert odd["nodes"][0] == {"id": 2, "type": "Other", "widgets_values": [1, 5, "randomize"], "widgets_values_named": {"seed": 900, "steps": 1}}


def test_inside_a_subgraph():
    inner = {"id": "u-1", "nodes": [dict(SEEN_LOAD), dict(sampler(3, 77, 20), inputs=[{"name": "seed", "link": 9, "widget": {"name": "seed"}}])],
             "links": [{"id": 9, "origin_id": -10, "origin_slot": 0, "target_id": 3}], "inputs": [{"name": "the seed"}]}
    seen = {"nodes": [{"id": 12, "type": "u-1", "widgets_values": [77], "widgets_values_named": {"the seed": 77}}], "definitions": {"subgraphs": [inner]}}
    _, w = prepared({"12:1": LOAD, "12:3": {"class_type": "KSampler", "inputs": {"seed": 77, "steps": 20}}}, seen, "12:1")
    nodes = w["definitions"]["subgraphs"][0]["nodes"]
    assert nodes[0]["widgets_values"][0] == "new.png" and nodes[1]["widgets_values"] == [900, "fixed", 20]
    assert w["nodes"][0]["widgets_values_named"] == {"the seed": 900} and w["nodes"][0]["widgets_values"] == [900]
    assert seen["nodes"][0]["widgets_values"] == [77]  # (a copy: the picture's own stays)


def test_a_seed_from_a_number_node():
    prompt = {"1": LOAD, "2": {"class_type": "KSampler", "inputs": {"seed": ["6", 0], "steps": 20}}, "6": {"class_type": "Reroute", "inputs": {"in": ["5", 0]}},
              "7": {"class_type": "KSampler", "inputs": {"seed": ["5", 0]}}, "5": {"class_type": "PrimitiveInt", "inputs": {"value": 77}}}
    seen = {"nodes": [SEEN_LOAD, {"id": 5, "type": "PrimitiveInt", "widgets_values": [77, "randomize"]}]}
    assert comfy.seed_inputs(prompt) == [("5", "value", 77)]
    p, w = prepared(prompt, seen)
    assert p["5"]["inputs"]["value"] == 900 and w["nodes"][1]["widgets_values"] == [900, "randomize"]
    assert len({json.dumps(v) for v in comfy.variations(prompt, 3)}) == 3
    primitive = {"nodes": [dict(sampler(2, 77, 20), inputs=[{"name": "seed", "link": 4}]), {"id": 5, "type": "PrimitiveNode", "widgets_values": [77, "fixed"]}], "links": [[4, 5, 0, 2, 0, "INT"]]}
    comfy.swap(primitive, "2", "seed", 77, 900)
    assert [n["widgets_values"][0] for n in primitive["nodes"]] == [900, 900]


def test_round_and_round_ends():
    loop = {"nodes": [{"id": 1, "type": "Reroute", "inputs": [{"name": "in", "link": 1}]}, {"id": 2, "type": "Reroute", "inputs": [{"name": "in", "link": 2}]}], "links": [[1, 2, 0, 1, 0], [2, 1, 0, 2, 0]]}
    comfy.swap(loop, "1", "in", 1, 2)
    comfy.seed_inputs({"1": {"inputs": {"seed": ["2", 0]}}, "2": {"inputs": {"a": ["3", 0]}}, "3": {"inputs": {"a": ["2", 0]}}})
    comfy.swap({"nodes": "x", "definitions": 3}, "1:2", "seed", 1, 2)


def test_each_variation_carries_its_own_workflow(lib, media):
    made_by(str(media / "up.png"), UPSCALE, SEEN)
    fid = read_all(lib, lib.add_folder(str(media)))["up.png"]

    async def go(c):
        runner, url, got = await fake_comfy()
        lib.settings.update({"comfy_url": url})
        assert (await c.post(f"/api/file/{fid}/variations", json={"count": 3}, headers=H)).status == 200
        await runner.cleanup()
        sent = [(p["prompt"]["3"]["inputs"]["seed"], p["extra_data"]["extra_pnginfo"]["workflow"]["nodes"][1]["widgets_values"]) for p in got["prompts"]]
        assert len({s for s, _ in sent}) == 3 and all(w == [s, "randomize", 4] for s, w in sent)
    run(lib, go)


@pytest.mark.parametrize("answer", [lambda: web.Response(text="<html>", content_type="text/html"), lambda: web.json_response([1]), lambda: web.json_response(None),
                                    lambda: web.Response(status=500, text="<html>", content_type="text/html"), lambda: web.json_response({"error": {"message": "no"}}, status=400)])
def test_something_else_at_comfyuis_address(lib, media, answer):
    made_by(str(media / "up.png"), UPSCALE, SEEN)
    fid = read_all(lib, lib.add_folder(str(media)))["up.png"]

    async def go(c):
        async def any_(request):
            return answer()
        app = web.Application()
        app.router.add_route("*", "/{x:.*}", any_)
        runner = web.AppRunner(app)
        await runner.setup()
        port = free_port()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        lib.settings.update({"comfy_url": f"http://127.0.0.1:{port}"})
        r = await c.post(f"/api/file/{fid}/open-in-comfy", json={}, headers=H)
        said = (await r.json())["error"]
        await runner.cleanup()
        assert r.status == 502 and "Something went wrong" not in said
    run(lib, go)


def test_a_very_long_run_of_letters_is_read_at_once():
    t0 = time.time()
    text = {"parameters": "a fox\nSteps: 20, Sampler: Euler, " + "a b/c-" * 20000}
    got = metadata.recipe_parse.from_text({k: metadata._short_runs(v) for k, v in text.items()})
    assert time.time() - t0 < 3 and got["settings"]["steps"] == 20
    prompt = "x" * 5000 + "\nSteps: 20"
    assert metadata._short_runs(prompt) == prompt  # (what's before the settings is kept whole)


# ---------------------------------------------------------------- searches and rules
def comes_to(field, op, value=""):
    return rules.rule({"field": field, "op": op, "value": value})


def test_rules_that_say_what_was_typed():
    assert comes_to("seed", "is", "1125899906842623") == "seed:1125899906842623"
    assert comes_to("width", "between", ["", ""]) is None
    for bad in (("width", "between", ["2000", ""]), ("steps", "is", "8.5"), ("color", "like", "blurple"), ("seed", "is", "9" * 25), ("search", "matches", "a ) OR (b")):
        with pytest.raises(ValueError):
            comes_to(*bad)
    assert comes_to("search", "matches", '"red hair') == '("red hair")'
    assert search.closed("(a OR b") == "(a OR b )" and search.closed('name:":)"') == 'name:":)"'


def test_jpg_is_jpeg_and_names_with_signs_in_them(lib, media):
    for k, n in enumerate(("a.jpg", "b.jpeg", "c.png")):
        image(media / n, seed=k)
    add(lib, media)
    i = ids(lib)
    find = lambda q: {r["rel"] for r in lib.files(q=q)["items"]}  # noqa: E731
    assert find("ext:jpg") == find("ext:jpeg") == {"a.jpg", "b.jpeg"} and find("-ext:jpg") == {"c.png"}
    lib.set_tags(i["a.jpg"], ['say "hi"', "5*"])
    lib.set_tags(i["b.jpeg"], ["5 stars", "say hi there"])
    assert find('tag:"say hi"') == {"a.jpg"} and find("tag:5*") == {"a.jpg"} and find("tag:5*s") == {"b.jpeg"} and find("tag:say*") == {"a.jpg", "b.jpeg"}
    assert "red" in search.unclear("color:teal")[0] and "teal" not in search.unclear("color:zzz")[0]
    with lib.db.write() as c:
        for name, rel, s in (("style@v1", "a.jpg", 0.8), ("style", "b.jpeg", 0.7), ("ink@0.6", "c.png", 1)):
            c.execute("INSERT INTO uses (file_id, kind, name, strength) VALUES (?, 'lora', ?, ?)", (i[rel], name, s))
    assert find("lora:style@v1") == {"a.jpg"} and find("lora:style@v1@0.8") == {"a.jpg"} and find("lora:ink@0.6") == {"c.png"} and find("lora:style@0.7") == {"b.jpeg"}


def test_deleting_a_smart_folder_others_look_for(lib, media):
    aid = lib.album_save(None, "Red ones", query="color:red")["id"]
    lib.album_save(None, "Best reds", query='album:"red ones" is:fav')
    lib.album_save(None, "Blue", query="color:blue")
    lib.album_save(None, "Kept to myself", query='album:"red ones" tag:secret')
    from mlgallery import private
    with lib.db.write() as c:
        private.add(c, "tag", "secret")
    lib.db.private = True  # (as the server's route does)
    with lib.db.hide():
        assert "Kept to myself" not in [a["name"] for a in lib.albums()]
        assert lib.album_delete(aid)["smart"] == ["Best reds"]


# ---------------------------------------------------------------- Statistics, recipes
def test_all_of_a_long_library_fits_its_chart(lib, media):
    at = lambda y: time.mktime((y, 6, 15, 12, 0, 0, 0, 0, -1))  # noqa: E731
    for k, y in enumerate((2004, 2015, 2026)):
        os.utime(image(media / f"{y}.png", seed=k), (at(y), at(y)))
    fid, _ = add(lib, media)
    with lib.db.write() as c:
        c.execute("UPDATE files SET shot=mtime")
    got = stats._overview(lib, None)
    assert got["timeline"]["by"] == "month" and [p["at"] for p in got["timeline"]["points"]] == ["2004-06-01", "2015-06-01", "2026-06-01"]
    with lib.db.write() as c:
        c.execute("UPDATE files SET shot=? WHERE rel='2004.png'", (-1e9,))
    got = stats._overview(lib, None)
    assert got["timeline"]["by"] == "year" == got["made_with"]["by"] and got["timeline"]["points"][-1]["at"] == "2026-01-01"
    assert stats._overview(lib, 365)["timeline"]["by"] == "week"


def test_two_changes_to_a_recipe_at_once(ml):  # noqa: F811
    rid = recipes.save(ml, {"schema": "recipe/1", "title": "x"})["id"]
    lost = []

    def do(patch):
        try:
            for _ in range(20):
                recipes.update(ml, rid, patch)
                recipes.get(ml, rid)
        except Exception as ex:
            lost.append(ex)
    ts = [threading.Thread(target=do, args=(p,)) for p in ({"notes": "keep"}, {"fav": True}, {"tags": ["a"]})]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    r = recipes.get(ml, rid)
    assert not lost and (r["notes"], r["fav"], r["tags"]) == ("keep", True, ["a"])


@pytest.mark.skipif(os.name != "nt", reason="a file being read can be replaced elsewhere")
def test_a_file_being_read_is_written_a_moment_later(tmp_path):
    p = tmp_path / "x.json"
    p.write_bytes(b"old")
    f = open(p, "rb")
    threading.Timer(0.1, f.close).start()
    config.write_atomic(str(p), b"new")
    assert p.read_bytes() == b"new" and os.listdir(tmp_path) == ["x.json"]


# ---------------------------------------------------------------- an import cut short
def test_an_import_cut_short_is_said_and_carried_on(lib, card, dest, tmp_path, monkeypatch):  # noqa: F811
    real, note_ = cardimport._copy_checked, os.path.join(lib.data_dir, "import.json")
    go_on, there = threading.Event(), threading.Event()

    def slow(src, d, name, size, fp, on_part):
        if name != "IMG_0001.JPG":
            part = os.path.join(d, name + ".mlg-part")
            on_part(part)
            os.makedirs(d, exist_ok=True)
            open(part, "wb").write(b"half")
            there.set()
            go_on.wait(10)
            os.remove(part) if os.path.exists(part) else None
        return real(src, d, name, size, fp, on_part)
    monkeypatch.setattr(cardimport, "_copy_checked", slow)
    job = cardimport.Job()
    job.start(lib, str(card / "DCIM"), dest["id"], "none")
    assert there.wait(10) and "running" in job.busy()
    note = open(note_, "rb").read()  # (what's on the disk as the Gallery ends)
    part = json.loads(note)["part"]
    assert os.path.isfile(part)

    app = server.make_app(lib, "t")
    app[server.IMPORT] = job
    assert server.at_work(app) == job.busy()
    go_on.set()
    wait(job)
    assert job.busy() is None and not os.path.exists(note_)
    open(part, "wb").write(b"half")
    open(note_, "wb").write(note)
    again = cardimport.Job()
    again.was_cut_short(lib.data_dir)
    st = again.status()
    assert st["state"] == "cut" and st["done"] < st["total"] == 3 and not os.path.exists(part)
    again.stop()  # (said)
    assert again.status()["state"] == "idle" and not os.path.exists(note_)
    open(note_, "wb").write(b"[]")  # (spoilt: nothing said, and it goes)
    cardimport.Job().was_cut_short(lib.data_dir)
    assert not os.path.exists(note_)
