"""The grid grouped by checkpoint, LoRA, character or folder: the order, the headings and their counts, paging, shapes."""
import pytest

from mlgallery import scan
from test_compare import a1111, read_all


@pytest.fixture
def lib3(lib, tmp_path):
    root = tmp_path / "g"
    a1111(root / "a.png", "a robot, <lora:Ink:0.8>", seed=1)
    a1111(root / "sub" / "b.png", "a robot, <lora:grain:1>, <lora:ink:0.5>", seed=2, size=(64, 128))
    a1111(root / "sub" / "c.png", "a robot", seed=3)
    from conftest import image
    image(root / "deeper" / "x" / "plain.png", seed=4)
    ids = read_all(lib, lib.add_folder(str(root)))
    with lib.db.write() as c:  # two of them made with another checkpoint
        c.execute("UPDATE generations SET model='zeta_model' WHERE file_id IN (?, ?)", (ids["b.png"], ids["c.png"]))
    return ids


def names(lib, **kw):
    return [i["name"] for i in lib.files(limit=100, **kw)["items"]]


def test_by_checkpoint(lib, lib3):
    groups = lib.groups("model")
    assert [(g["label"], g["n"]) for g in groups] == [("sample_model", 1), ("zeta_model", 2), (None, 1)]  # (none last)
    assert names(lib, group="model") == ["a.png", "c.png", "b.png", "plain.png"]  # newest first within a group
    assert names(lib, group="model", sort="oldest") == ["a.png", "b.png", "c.png", "plain.png"]
    assert sum(g["n"] for g in groups) == lib.files(group="model")["total"] == 4


def test_by_first_lora_and_case_folded(lib, lib3):
    groups = lib.groups("lora")
    assert [(g["label"], g["n"]) for g in groups] == [("grain", 1), ("Ink", 1), (None, 2)]
    # (b's first LoRA is grain; "Ink" and "ink" would be one group, by its first spelling)


def test_by_folder(lib, lib3):
    groups = lib.groups("folder")
    assert [(g["label"], g["n"]) for g in groups] == [("g", 1), ("g / deeper / x", 1), ("g / sub", 2)]
    assert names(lib, group="folder") == ["a.png", "plain.png", "c.png", "b.png"]


def test_by_character(lib, lib3):
    lib.character_save(None, "Zed", [], [{"kind": "lora", "value": "ink"}])  # a and b
    lib.character_save(None, "Aurelia", [], [{"kind": "lora", "value": "grain"}])  # b: under Aurelia, its first by name
    groups = lib.groups("character")
    assert [(g["label"], g["n"]) for g in groups] == [("Aurelia", 1), ("Zed", 1), (None, 2)]


def test_paging_and_shapes_follow_the_groups(lib, lib3):
    every = names(lib, group="model")
    assert [i["name"] for i in lib.files(offset=1, limit=2, group="model")["items"]] == every[1:3]
    shapes = lib.shapes(group="model")
    assert len(shapes) == 4 and shapes[every.index("b.png")] == 200  # (64 x 128: twice as tall as wide)


def test_no_grouping_for_the_trash_or_an_unknown_group(lib, lib3):
    assert lib.groups("nope") == []
    assert lib.files(group="nope")["total"] == 4
    assert lib.days(group="model") == []  # (days only when grouped by day)


def test_the_route(lib, lib3):
    from test_server import H, run

    async def go(client):
        r = await client.get("/api/groups?group=model&sort=newest", headers=H)
        assert [g["n"] for g in (await r.json())["groups"]] == [1, 2, 1]
        r = await client.get("/api/files?group=model&limit=2&offset=2", headers=H)
        assert [i["name"] for i in (await r.json())["items"]] == ["b.png", "plain.png"]
        assert (await client.get("/api/sort?group=model", headers=H)).status == 200  # (Swipe ignores it)
    run(lib, go)
