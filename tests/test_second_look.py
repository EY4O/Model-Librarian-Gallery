"""What the second bug hunt found (1.35.4): searches that reached past the folder they were made in, marks a new file took
over, files left behind in the Trash, dates and prompts lost to a drive that went away, and Undo undoing too much."""
import os
import shutil
import stat
import time

import pytest
from PIL import Image

from conftest import image
from mlgallery import bulk, edit, fileops, later, moves, scan, search, stacks
from test_compare import a1111, read_all
from test_edges import rel, rescan, setup
from test_photos import T2021, photo
from test_server import H, run
from test_stacks import batches, names  # noqa: F401 - batches is a fixture


# ---------------------------------------------------------------- searching
def test_or_stays_in_its_folder_and_out_of_the_trash(lib, tmp_path):
    for d in ("one", "two"):
        for n in ("cat", "dog", "bird"):
            image(tmp_path / d / f"{n}-{d}.png", (32, 32), seed=len(n) + len(d) * ord(n[0]))
    one = lib.add_folder(str(tmp_path / "one"))["id"]
    lib.add_folder(str(tmp_path / "two"))
    rescan(lib)
    assert names(lib, folder=one, q="cat OR dog") == ["cat-one.png", "dog-one.png"]
    assert names(lib, folder=one, q="(cat OR dog)") == ["cat-one.png", "dog-one.png"]
    assert lib.files(kind="video", q="cat OR dog")["total"] == 0
    assert len(lib.resolve({"view": {"folder": one, "q": "cat OR dog"}})) == 2
    fileops.trash(lib.db, [i["id"] for i in lib.files(folder=one, q="cat")["items"]])
    assert names(lib, folder=one, q="cat OR dog") == ["dog-one.png"]
    assert [i["name"] for i in lib.files(sort="trashed", q="cat OR dog")["items"]] == ["cat-one.png"]


def test_minus_keeps_the_files_that_dont_say(lib, tmp_path):
    a1111(tmp_path / "g" / "made.png", "a robot", seed=1)
    image(tmp_path / "g" / "plain.png", (32, 32), seed=9)
    read_all(lib, lib.add_folder(str(tmp_path / "g")))
    with lib.db.read() as c:
        model = c.execute("SELECT model FROM generations WHERE model IS NOT NULL").fetchone()[0]
    assert names(lib, q=f'-model:"{model}"') == ["plain.png"]


def test_capitals_and_words_of_other_alphabets(lib, tmp_path):
    for k, n in enumerate(("École.png", "ПРИВЕТ мир.png", "東京タワーの夜景.png")):
        image(tmp_path / "g" / n, (32, 32), seed=k)
    lib.add_folder(str(tmp_path / "g"))
    rescan(lib)
    assert names(lib, q="name:école") == ["École.png"]
    assert names(lib, q="name:привет") == ["ПРИВЕТ мир.png"]
    assert names(lib, q="タワー") == ["東京タワーの夜景.png"]


def test_a_search_too_long_is_said_not_cut(lib, media):
    with pytest.raises(ValueError, match="too long"):
        search.fits("x" * (search.MAX + 1))
    long = " OR ".join(f"tag:word{i}" for i in range(250))  # (over 2,000 letters: once cut off in the middle)
    assert 2000 < len(long) < search.MAX and search.fits(long) == long

    async def fn(c):
        r = await c.get("/api/files", params={"q": "x" * (search.MAX + 1)}, headers=H)
        assert r.status == 400 and "too long" in (await r.json())["error"]
        assert (await c.get("/api/files", params={"q": long}, headers=H)).status == 200
    run(lib, fn)


def test_looking_at_a_picture_keeps_whats_counted(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    v = lib.db.version
    lib.viewed(ids["f1.png"])
    assert lib.db.version == v and [i["name"] for i in lib.files(sort="viewed")["items"]] == ["f1.png"]
    lib.viewed(ids["f2.png"])
    assert [i["name"] for i in lib.files(sort="viewed")["items"]] == ["f2.png", "f1.png"] and lib.files(sort="viewed")["total"] == 2


# ---------------------------------------------------------------- stacks
def test_the_rest_of_a_batch_stays_when_its_tile_goes(lib, batches):  # noqa: F811
    fileops.trash(lib.db, [batches["run1-a.png"]])
    assert "run1-b.png" in names(lib, stacked=True)  # (at once, not at the next rebuild)
    assert {i["name"]: i.get("stack") for i in lib.files(limit=50, stacked=True)["items"]}["run1-b.png"] == 2
    fileops.trash(lib.db, [batches["run1-b.png"]])
    assert {i["name"]: i.get("stack") for i in lib.files(limit=50, stacked=True)["items"]}["run1-c.png"] is None
    before = names(lib, stacked=True)
    assert stacks.rebuild(lib.db) == 1 and names(lib, stacked=True) == before


# ---------------------------------------------------------------- a drive that goes away in the middle
def test_a_date_is_read_when_the_drive_is_back(lib, media, tmp_path):
    p = media / "camera.jpg"
    photo(p, taken=T2021)
    scan.scan_folder(lib.db, lib.add_folder(str(media)))
    os.rename(media, tmp_path / "away")
    lib.dater.run_once()
    with lib.db.read() as c:
        assert tuple(c.execute("SELECT taken, dated FROM files").fetchone()) == (None, 0)
    assert lib.dater.pending() == 0  # (it's waiting: nothing to do about it now)
    os.rename(tmp_path / "away", media)
    lib.dater._later = later.Later()  # (a minute later)
    lib.dater.run_once()
    with lib.db.read() as c:
        assert tuple(c.execute("SELECT taken, dated FROM files").fetchone()) == (T2021, 1)


def test_a_prompt_is_read_when_the_drive_is_back(lib, tmp_path):
    g = tmp_path / "g"
    a1111(g / "made.png", "a robot", seed=1)
    f = lib.add_folder(str(g))
    scan.scan_folder(lib.db, f)
    with lib.db.read() as c:
        row = c.execute("SELECT f.id, f.rel, f.kind, f.fp, d.path FROM files f JOIN folders d ON d.id=f.folder_id").fetchone()
    os.rename(g, tmp_path / "away")
    lib.meta.read_one(row)
    with lib.db.read() as c:
        assert c.execute("SELECT meta FROM files").fetchone()[0] == 0
    os.rename(tmp_path / "away", g)
    lib.meta.read_one(row)
    assert lib.info(row["id"])["generation"]["positive"] == "a robot"


# ---------------------------------------------------------------- a new file under an old one's name
def gone_since(lib, fid, seconds):
    with lib.db.write() as c:
        c.execute("UPDATE files SET gone=gone-? WHERE id=?", (seconds, fid))


def test_a_new_file_under_a_gone_ones_name_starts_afresh(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    lib.mark(ids["f0.png"], rating=5)
    kept = (a / "f0.png").read_bytes()
    os.remove(a / "f0.png")
    rescan(lib)
    gone_since(lib, ids["f0.png"], 3600)
    image(a / "f0.png", (64, 64), seed=77)  # (ComfyUI counts from 00001 again)
    rescan(lib)
    new = next(i for i in lib.files()["items"] if i["name"] == "f0.png")
    assert new["id"] != ids["f0.png"] and not new["rating"]
    (a / "back.png").write_bytes(kept)  # the old one turns up again: its rating with it
    rescan(lib)
    assert next(i for i in lib.files()["items"] if i["name"] == "back.png")["rating"] == 5


def test_a_file_saved_by_deleting_it_first_keeps_its_marks(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    lib.mark(ids["f0.png"], rating=5)
    os.remove(a / "f0.png")
    rescan(lib)
    image(a / "f0.png", (64, 64), seed=77)
    rescan(lib)
    assert next(i for i in lib.files()["items"] if i["name"] == "f0.png")["rating"] == 5


def test_a_copy_doesnt_take_an_away_drives_record(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    lib.mark(ids["f0.png"], rating=5)
    shutil.copy2(a / "f0.png", b / "copy.png")
    os.rename(a, tmp_path / "A-away")
    scan.scan_folder(lib.db, next(f for f in lib.folders() if f["id"] == fb))
    os.rename(tmp_path / "A-away", a)
    assert rel(lib, ids["f0.png"])["folder_id"] == fa and lib.files(folder=fb)["total"] == 1


# ---------------------------------------------------------------- the Trash
def test_ended_in_the_middle_of_deleting(lib, tmp_path, monkeypatch):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    real, n = moves.rename, []

    def rename(x, y):
        n.append(x)
        if len(n) == 3:
            raise KeyboardInterrupt  # (the PC goes off)
        return real(x, y)
    monkeypatch.setattr(moves, "rename", rename)
    with pytest.raises(KeyboardInterrupt):
        fileops.trash(lib.db, list(ids.values()))
    monkeypatch.setattr(moves, "rename", real)
    rescan(lib)
    assert lib.files()["total"] == 2 and lib.files(sort="trashed")["total"] == 2
    assert fileops.restore(lib.db, [i["id"] for i in lib.files(sort="trashed")["items"]])["restored"] == 2


def test_a_file_stranded_in_the_trash_folder_is_found(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    lib.mark(ids["f0.png"], rating=4)
    os.makedirs(a / ".mlg-trash" / "20260101-000000")
    os.rename(a / "f0.png", a / ".mlg-trash" / "20260101-000000" / "f0.png")  # (as an older Gallery, ended then, left one)
    rescan(lib)
    assert rel(lib, ids["f0.png"])["missing"] == 2
    fileops.restore(lib.db, [ids["f0.png"]])
    assert (a / "f0.png").is_file() and lib.info(ids["f0.png"])["rating"] == 4


def test_a_file_deleted_while_its_change_is_read_stays_in_the_trash(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    fid = ids["f0.png"]
    fileops.trash(lib.db, [fid])
    scan._flush(lib.db, time.time(), [], [("change", (1, 1.0, "x", 1, 1, time.time(), fid))])
    assert rel(lib, fid)["missing"] == 2 and fileops.restore(lib.db, [fid])["restored"] == 1


def test_a_copy_put_where_a_trashed_one_was(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    fileops.trash(lib.db, [ids["f0.png"]])
    shutil.copy2(next((a / ".mlg-trash").rglob("f0.png")), a / "f0.png")
    rescan(lib)
    assert rel(lib, ids["f0.png"])["missing"] == 2 and lib.files()["total"] == 4


def test_renamed_while_a_scan_goes_on(lib, tmp_path, monkeypatch):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    seen = list(scan.walk(str(a)))

    def past(root, skip, empty, unnamed):
        os.rename(a / "f0.png", a / "new name.png")
        fileops._relocate(lib.db, ids["f0.png"], fa, "new name.png")
        yield from (s for s in seen if s[1] != "f0.png")
    monkeypatch.setattr(scan, "walk", past)
    scan.scan_folder(lib.db, next(f for f in lib.folders() if f["id"] == fa))
    assert rel(lib, ids["f0.png"]) == {"folder_id": fa, "rel": "new name.png", "missing": 0}


def test_a_read_only_file_moves_to_another_drive_once(lib, tmp_path, monkeypatch):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    monkeypatch.setattr(fileops, "_same_drive", lambda x, y: False)
    os.chmod(a / "f0.png", stat.S_IREAD)
    r = fileops.move(lib.db, [ids["f0.png"]], fb)
    assert r["moved"] == 1 and not (a / "f0.png").exists() and [p.name for p in b.iterdir()] == ["f0.png"]
    os.chmod(b / "f0.png", stat.S_IREAD | stat.S_IWRITE)


# ---------------------------------------------------------------- Undo
def test_undo_keeps_what_was_marked_since(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    x, y, z = ids["f0.png"], ids["f1.png"], ids["f2.png"]
    fav = bulk.apply(lib.db, [x, y], "favorite", 1)["op"]
    lib.mark(x, rating=4)
    fileops.undo(lib.db, fav)
    assert lib.info(x)["rating"] == 4 and not lib.info(x)["favorite"] and not lib.info(y)["favorite"]
    rated = bulk.apply(lib.db, [y, z], "rate", 2)["op"]
    lib.mark(y, rating=5)
    fileops.undo(lib.db, rated)
    assert lib.info(y)["rating"] == 5 and not lib.info(z)["rating"]


def test_one_files_rating_and_tags_are_in_history(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    x = ids["f0.png"]
    lib.mark(x, rating=3)
    assert fileops.history(lib.db)[0]["summary"] == "Rated f0.png 3"
    lib.mark(x, rating=3)  # (nothing changed: no step)
    assert len(fileops.history(lib.db)) == 1
    fileops.undo(lib.db, fileops.history(lib.db)[0]["id"])
    assert not lib.info(x)["rating"]
    lib.set_tags(x, add=["dusk"])
    assert fileops.history(lib.db)[0]["summary"] == "Tagged f0.png dusk"
    fileops.undo(lib.db, fileops.history(lib.db)[0]["id"])
    assert lib.info(x)["tags"] == []


def test_undoing_an_edit_never_costs_later_work(lib, tmp_path):
    a, b, fa, fb, ids = setup(lib, tmp_path)
    op = edit.apply(lib.db, ids["f0.png"], rotate=90)["op"]
    with Image.open(a / "f0.png") as im:
        im.convert("L").save(a / "f0.png")  # (in another program)
    now = (a / "f0.png").read_bytes()
    with pytest.raises(fileops.OpError, match="changed again"):
        fileops.undo(lib.db, op)
    assert (a / "f0.png").read_bytes() == now and list((a / ".mlg-trash" / "edits").rglob("f0.png"))


def test_an_edited_jpeg_keeps_its_xmp(lib, media):
    xmp = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><!-- mine --></x:xmpmeta>'
    Image.new("RGB", (60, 40)).save(media / "a.jpg", xmp=xmp)
    scan.scan_folder(lib.db, lib.add_folder(str(media)))
    edit.apply(lib.db, lib.files()["items"][0]["id"], rotate=90)
    with Image.open(media / "a.jpg") as im:
        assert im.info["xmp"] == xmp and im.size == (40, 60)


def test_scans_alike_at_the_edges_arent_duplicates(lib, media):
    edge = bytes(scan.CHUNK)
    for k in (1, 2, 3):
        (media / f"s{k}.bmp").write_bytes(b"BM" + edge + bytes([min(k, 2)]) * 999 + edge)
    scan.scan_folder(lib.db, lib.add_folder(str(media)))
    got = [sorted(f["name"] for f in g["files"]) for g in lib._duplicates()["groups"] if g["kind"] == "copies"]
    assert got == [["s2.bmp", "s3.bmp"]]


def test_a_year_is_a_date():
    a, b = search._date_span("2026")
    assert time.localtime(a)[:3] == (2026, 1, 1) and time.localtime(b)[:3] == (2027, 1, 1)
    assert search._date_span("0000") is None and search._date_span("9999") is None


def test_animatediffs_motion_module_isnt_the_model():
    """(ComfyUI-Model-Librarian's own tests have the rest of the reader's cases.) And a styler's negative isn't the prompt."""
    import json
    from mlgallery import metadata

    def n(kind, **inputs):
        return {"class_type": kind, "inputs": inputs}
    ks = dict(seed=1, steps=20, cfg=7, sampler_name="euler", scheduler="normal", denoise=1, latent_image=["5", 0])
    g = {"4": n("CheckpointLoaderSimple", ckpt_name="real_checkpoint.safetensors"), "5": n("EmptyLatentImage", width=512, height=512, batch_size=16),
         "6": n("CLIPTextEncode", text="a fox", clip=["4", 1]), "7": n("CLIPTextEncode", text="blurry", clip=["4", 1]),
         "9": n("ADE_AnimateDiffLoaderGen1", model=["4", 0], model_name="mm_sd_v15_v2.ckpt", beta_schedule="sqrt_linear (AnimateDiff)"),
         "3": n("KSampler", model=["9", 0], positive=["6", 0], negative=["7", 0], **ks)}
    got = metadata.made({"prompt": json.dumps(g)})
    assert got["model"] == "real_checkpoint" and got["positive"] == "a fox" and got["negative"] == "blurry"
    assert "mm_sd_v15_v2" not in [u["name"] for u in got["uses"] if u["kind"] in ("checkpoint", "unet")]
    g["20"] = n("SDXLPromptStylerAdvanced", text_positive_g="a boat at dawn", text_positive_l="a boat", text_negative="watermark", style="base")
    g["6"]["inputs"]["text"], g["7"]["inputs"]["text"] = ["20", 0], ["20", 1]
    got = metadata.made({"prompt": json.dumps(g)})
    assert (got["positive"], got["negative"]) == ("a boat at dawn", "watermark")


def test_workflows_in_the_index_are_read_again_by_a_newer_parser(lib, media, monkeypatch):
    """From the copy in the index: the file isn't opened, what you marked stays, and it's done once."""
    import json, random, zlib
    from mlgallery import metadata
    from sample_media import generation, make_image
    g = generation(5, random.Random(5), (320, 256))
    p = str(media / "wf.png")
    make_image(p, (320, 256), 5, g)
    lib.add_folder(str(media))
    scan.scan_folder(lib.db, lib.folders()[0])
    with lib.db.read() as c:
        row = c.execute("SELECT f.id, f.rel, f.kind, f.fp, d.path FROM files f JOIN folders d ON d.id=f.folder_id").fetchone()
    lib.meta.read_one(row)
    fid = row["id"]

    def read():
        with lib.db.read() as c:
            return dict(c.execute("SELECT * FROM generations WHERE file_id=?", (fid,)).fetchone())
    was = read()
    assert was["source"] == "comfyui" and was["positive"]
    lib.mark(fid, rating=4)
    with lib.db.write() as c:  # as an older parser left it: the prompt in the wrong place
        c.execute("UPDATE generations SET positive=negative, negative='', steps=NULL WHERE file_id=?", (fid,))
        c.execute("DELETE FROM uses WHERE file_id=?", (fid,))
    os.remove(p)  # (a drive that's off)
    assert metadata.reread_stored(lib.db) == 1
    got = read()
    assert {k: v for k, v in got.items() if k != "workflow"} == {k: v for k, v in was.items() if k != "workflow"}
    assert json.loads(zlib.decompress(got["workflow"])) == json.loads(zlib.decompress(was["workflow"]))
    assert lib.info(fid)["rating"] == 4 and lib.files(kind=None, q="rating:4")["total"] == 1
    monkeypatch.setattr(metadata, "made", None)  # (not again)
    assert metadata.reread_stored(lib.db) == 0
