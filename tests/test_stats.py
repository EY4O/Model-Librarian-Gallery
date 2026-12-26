"""Statistics, prompt tags, the date and size filters, and Model Librarian's library (a fake one, never yours)."""
import json
import os
import random
import time

import pytest

from mlgallery import metadata, mllink, scan, stats
from sample_media import generation, make_image
from test_meta import q, read_all


def library_over_days(lib, media, n=12, days=10):
    """n images, one every days/n days back from now; i%4==3 are JPEG (A1111), i%4==2 have no data."""
    rnd = random.Random(3)
    now = time.time()
    for i in range(n):
        ext = ".jpg" if i % 4 == 3 else ".png"
        p = str(media / f"g{i:02d}{ext}")
        make_image(p, (256, 192) if i % 2 else (192, 256), i, None if i % 4 == 2 else generation(i, rnd, (256, 192)))
        t = now - i * days / n * 86400
        os.utime(p, (t, t))
    with lib.db.write() as c:
        fid = c.execute("INSERT INTO folders (path, added) VALUES (?, ?)", (str(media), now)).lastrowid
    scan.scan_folder(lib.db, {"id": fid, "path": str(media)})
    read_all(lib)


def test_prompt_tags():
    assert metadata.prompt_tags(r"a lighthouse, (paper cut:1.2), ((soft light)), [blurry], BREAK masterpiece, <lora:x:0.8>, score_9:1.1, cute \(cat\), a") == \
        ["a lighthouse", "paper cut", "soft light", "blurry", "masterpiece", "score 9", "cute (cat)"]
    assert metadata.prompt_tags("Dusk, dusk ,DUSK") == ["dusk"]
    assert len(metadata.prompt_tags(", ".join(f"t{i}" for i in range(200)))) == metadata.MAX_PROMPT_TAGS
    assert metadata.prompt_tags("") == [] and metadata.prompt_tags(None) == []


def test_prompt_tags_are_stored_and_backfilled(lib, media):
    library_over_days(lib, media, n=4)
    with lib.db.read() as c:
        n = c.execute("SELECT COUNT(*) FROM prompt_tags").fetchone()[0]
    assert n > 0
    with lib.db.write() as c:
        c.execute("DELETE FROM prompt_tags")
    assert metadata.backfill_prompt_tags(lib.db) == 3  # every file with a prompt, from the stored prompt
    with lib.db.read() as c:
        assert c.execute("SELECT COUNT(*) FROM prompt_tags").fetchone()[0] == n
    assert metadata.backfill_prompt_tags(lib.db) == 0


def test_date_size_and_cfg_filters(lib, media):
    library_over_days(lib, media, n=12, days=12)
    today = time.strftime("%Y-%m-%d")
    week_ago = time.strftime("%Y-%m-%d", time.localtime(time.time() - 7 * 86400))
    assert "g00.png" in q(lib, f"on:{today}") and "g11.png" not in q(lib, f"on:{today}")
    recent = q(lib, f"after:{week_ago}")
    older = q(lib, f"before:{week_ago}")
    assert recent and older and not set(recent) & set(older) and len(recent) + len(older) == 12
    assert "g00.png" in q(lib, "after:yesterday") and q(lib, "on:2026-13-45") == []  # date: words work in after: / before: / on: too
    assert set(q(lib, "size:256x192")) == {f"g{i:02d}{'.jpg' if i % 4 == 3 else '.png'}" for i in range(1, 12, 2)}
    assert q(lib, "size:1x1") == [] and q(lib, "size:big") == []
    assert q(lib, "cfg:5.5") and set(q(lib, "cfg:5.5")) <= set(q(lib, "has:prompt")) and q(lib, "cfg:x") == []


def test_overview(lib, media):
    library_over_days(lib, media, n=12, days=10)
    o = stats.overview(lib, days=None)
    assert o["totals"]["n"] == 12 and o["totals"]["images"] == 12 and o["totals"]["with_data"] == 9
    assert sum(p["images"] for p in o["timeline"]["points"]) == 12 and o["timeline"]["by"] == "week"
    assert stats.overview(lib, days=30)["timeline"]["by"] == "day"
    ck = {c["name"]: c["n"] for c in o["checkpoints"]}
    assert sum(ck.values()) == 9 and set(ck) <= {"sample_xl_base", "dreamy_mix_v3", "turbo_sample_int4"}
    assert o["models_used"] == len(ck) and o["loras_used"] == len(o["loras"])
    assert all(0.4 < l["strength"] <= 1 for l in o["loras"] if "<lora" not in l["name"])
    assert any(t["name"] == "blurry" for t in o["prompt_tags"]) is False  # the negative isn't counted
    assert {s["name"] for s in o["settings"]["sampler"]} <= {"euler", "dpmpp_2m", "euler_ancestral", "dpmpp 2m", "euler ancestral", "euler a"}
    assert {s["name"] for s in o["settings"]["size"]} == {"256x192", "192x256"}
    assert o["folders"][0]["n"] == 12 and o["drives"][0]["n"] == 12
    short = stats.overview(lib, days=3)
    assert 0 < short["totals"]["n"] < 12
    assert "library" not in stats.overview(lib, days=3)  # no Model Librarian asked for


def fake_ml(tmp_path, models):
    root = tmp_path / "models"
    data = root / ".sm_model_fetcher"
    data.mkdir(parents=True)
    (data / "registry.json").write_text(json.dumps({"version": 1, "entries": {}}))
    (data / "usage.json").write_text(json.dumps({"last_used": {"loras:soft_light_v1": 1700000000.0}}))
    for rel in models:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 100)
    return data


def test_a_picture_for_each_row(lib, media):
    library_over_days(lib, media, n=12, days=10)
    o = stats.overview(lib, None)
    with lib.db.read() as c:
        newest = {r[0]: r[1] for r in c.execute("SELECT u.name, f.shot FROM uses u JOIN files f ON f.id=u.file_id WHERE f.missing=0 ORDER BY f.shot")}
        shot = dict(c.execute("SELECT id, shot FROM files").fetchall())
        having = {(r[0], r[1]) for r in c.execute("SELECT name, file_id FROM uses")}
        last = c.execute("SELECT MAX(shot) FROM files").fetchone()[0]
    assert o["checkpoints"] and o["loras"]
    for r in o["checkpoints"] + o["loras"]:  # (the newest file made with it)
        assert (r["name"], r["cover"]) in having and shot[r["cover"]] == newest[r["name"]]
    assert [shot[f["cover"]] for f in o["folders"]] == [last]


def test_model_librarian_library_and_never_used(lib, media, tmp_path, monkeypatch):
    library_over_days(lib, media, n=8)
    data = fake_ml(tmp_path, ["checkpoints/SDXL/sample_xl_base.safetensors", "checkpoints/never_used_ckpt.safetensors",
                              "diffusion_models/unused_unet.gguf", "loras/paper_cut_style_v2.safetensors", "loras/soft_light_v1.safetensors",
                              "loras/zz_unused.safetensors", "loras/notes.txt", "vae/ignored.safetensors"])
    monkeypatch.setenv("MLG_ML_DATA", str(data))
    lib.models._cache = None
    have = lib.models.models()
    assert have["data_dir"] == os.path.normpath(str(data)) and len(have["models"]) == 6  # .txt and vae/ not counted
    sl = next(m for m in have["models"] if m["name"] == "soft_light_v1")
    assert sl["last_used"] == 1700000000.0 and sl["kind"] == "lora"
    o = stats.overview(lib, days=None, models=lib.models)
    names = {m["name"] for m in o["library"]["unused"]}
    used = {u["name"] for u in lib.info(lib.files()["items"][0]["id"])["uses"]} | {c["name"] for c in o["checkpoints"]} | {l["name"] for l in o["loras"]}
    assert {"never_used_ckpt", "unused_unet", "zz_unused"} <= names and not names & used
    assert o["library"]["unused_count"]["unet"] == 1 and o["library"]["found"] and o["library"]["total"] == 6
    assert o["library"]["unused"][0]["kind"] == "checkpoint"  # checkpoints first


def test_find_only_looks_where_it_is_told(tmp_path, monkeypatch):
    monkeypatch.setenv("MLG_ML_DATA", str(tmp_path / "nothing"))
    assert mllink.find() is None
    data = fake_ml(tmp_path, [])
    monkeypatch.setenv("MLG_ML_DATA", str(data))
    assert mllink.find() == os.path.normpath(str(data))
    assert mllink.stem("loras/Sub/x.v2.safetensors") == "x.v2" and mllink.stem("a.gguf") == "a" and mllink.stem("plain") == "plain"


def test_a_gallery_on_a_data_folder_of_its_own_never_looks_for_model_librarian(tmp_path, monkeypatch):
    data = fake_ml(tmp_path, [])
    monkeypatch.delenv("MLG_ML_DATA", raising=False)
    monkeypatch.setattr(mllink, "_candidates", lambda: [str(data)])  # (where yours would be: never the real places here)
    assert mllink.find() == os.path.normpath(str(data))  # this PC's library: found by itself
    monkeypatch.setattr(mllink, "SEARCH", False)  # --data: never looked for, so a test run can't sync characters into it
    assert mllink.find() is None
    assert mllink.find(str(data)) == os.path.normpath(str(data))  # set in Settings: that one
    monkeypatch.setenv("MLG_ML_DATA", str(data))
    assert mllink.find() == os.path.normpath(str(data))  # or MLG_ML_DATA


def test_families_and_made_with(lib, media, tmp_path, monkeypatch):
    from mlgallery import families
    assert families.from_text("waiIllustriousSDXL_v15") == "Illustrious" and families.from_text("qwen_image_fp8") == "Qwen"
    assert families.from_text("flux2_dev") == "Flux.2" and families.from_text("mystery") is None
    known = families.known_folders({"SD1.5": "SD15-models"})
    assert families.from_folder("IL", known) == "Illustrious" and families.from_folder("SD15-models", known) == "SD1.5"
    assert families.from_folder("Moss", known) == "Moss"  # a folder of your own is a family too
    assert families.from_folder("checkpoints", known) is None
    assert families.color("Qwen") == "#818cf8" and families.color("Moss") == families.OTHER
    library_over_days(lib, media, n=12, days=4)
    # without Model Librarian: only names to go by (sample_xl_base reads as SDXL)
    o = stats.overview(lib, days=None)
    names = [s["name"] for s in o["made_with"]["series"]]
    assert names[0] == "SDXL" or "SDXL" in names
    assert "No model recorded" in names and sum(s["n"] for s in o["made_with"]["series"]) == 12
    assert sum(sum(v for k, v in p.items() if k != "at") for p in o["made_with"]["points"]) == 12
    # with it: the organizer's folders decide, including a folder of your own
    data = fake_ml(tmp_path, ["checkpoints/Illustrious/dreamy_mix_v3.safetensors", "checkpoints/Moss/turbo_sample_int4.safetensors",
                              "checkpoints/sample_xl_base.safetensors"])
    monkeypatch.setenv("MLG_ML_DATA", str(data))
    lib.models._cache = None
    o = stats.overview(lib, days=None, models=lib.models)
    by = {s["name"]: s for s in o["made_with"]["series"]}
    assert {"Illustrious", "Moss", "SDXL"} <= set(by) and by["Illustrious"]["color"] == "#c084fc" and by["Moss"]["color"] == families.OTHER
    ck = {c["name"]: c["family"] for c in o["checkpoints"]}
    assert ck == {"dreamy_mix_v3": "Illustrious", "turbo_sample_int4": "Moss", "sample_xl_base": "SDXL"}


def test_the_range_last_looked_at_is_counted_ahead(lib, media, monkeypatch):
    """What's counted while nothing else goes on is what the screen then shows, with nothing left to count."""
    library_over_days(lib, media, n=8)
    counted = []
    real = stats._overview
    monkeypatch.setattr(stats, "_overview", lambda lib, days, models, parts: counted.append((days, parts)) or real(lib, days, models, parts))
    assert stats.warm(lib, lib.models) and counted == [(30, ())]  # (never opened: the range it opens with)
    assert not stats.warm(lib, lib.models) and len(counted) == 1  # (up to date: not again)
    assert not stats.overview(lib, 30, lib.models)["stale"] and len(counted) == 1

    stats.looked_at(lib, None, ["illustration", "ai"])
    assert lib.settings.get("stats_last") == "0:ai,illustration"
    lib.db.user_change()  # (you rated something)
    assert stats.warm(lib, lib.models) and counted[-1] == (None, ("ai", "illustration"))
    n = len(counted)
    assert stats.overview(lib, None, lib.models, parts=["ai", "illustration"])["totals"]["n"] == 8 and len(counted) == n

    stats.looked_at(lib, 90, ["ai", "photo", "illustration"])  # (every kind: no filter)
    assert lib.settings.get("stats_last") == "90"
    lib.settings.update({"stats_last": "nonsense:x"})
    assert stats.warm(lib, lib.models) and counted[-1] == (None, ())


def test_a_count_begun_before_you_changed_something_isnt_kept(lib):
    assert lib.db.warm(("k",), lambda: lib.db.user_change() or "before")
    assert lib.db.cached_lazy(("k",), lambda: "after") == ("after", True)
    assert lib.db.cached_lazy(("k2",), lambda: lib.db.user_change() or "before")[0] == "before"
    assert lib.db.cached_lazy(("k2",), lambda: "after") == ("after", True)


def test_the_screen_says_which_range(lib, media):
    from test_server import H, run

    async def fn(c):
        assert (await c.get("/api/stats?days=0&parts=ai", headers=H)).status == 200
        assert lib.settings.get("stats_last") == "0:ai"
        await c.get("/api/stats?days=365", headers=H)
        assert lib.settings.get("stats_last") == "365"
    run(lib, fn)
