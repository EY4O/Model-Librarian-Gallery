"""Find visually similar: similar:<id> lists the pictures that look most like one, most alike first."""
import random

import pytest
from PIL import Image, ImageDraw

from mlgallery import scan, search, similar


def scene(path, sky, ground, sun=(200, 60), tweak=0, size=(160, 120)):
    """A made-up landscape: sky, ground, a sun; tweak moves the horizon a little."""
    im = Image.new("RGB", size, sky)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 70 + tweak, size[0], size[1]], fill=ground)
    d.ellipse([sun[0] - 30, sun[1] - 30, sun[0] - 10, sun[1] - 10], fill=(250, 230, 160))
    im.save(path)


def noise(path, seed, size=(160, 120)):
    r = random.Random(seed)
    im = Image.new("RGB", size)
    im.putdata([(r.randrange(256), r.randrange(256), r.randrange(256)) for _ in range(size[0] * size[1])])
    im.save(path)


@pytest.fixture
def pics(lib, tmp_path):
    root = tmp_path / "s"
    root.mkdir()
    scene(root / "a.png", (90, 140, 220), (60, 120, 50))
    scene(root / "a-again.png", (95, 145, 225), (60, 125, 50), tweak=2)  # the same scene, nudged
    scene(root / "a-dusk.png", (230, 120, 70), (70, 50, 40))             # its layout, other colours
    for n in range(3):
        noise(root / f"noise{n}.png", n)
    folder = lib.add_folder(str(root))
    scan.scan_folder(lib.db, folder)
    ids = {r["name"]: r["id"] for r in lib.files(limit=50)["items"]}
    for i in ids.values():
        lib.thumbs.get(i)  # (the thumbnail brings its fingerprint and colours)
    return ids


def names(lib, q, **kw):
    return [i["name"] for i in lib.files(limit=50, q=q, **kw)["items"]]


def test_most_alike_first(lib, pics):
    found = names(lib, f"similar:{pics['a.png']}")
    assert found[:2] == ["a.png", "a-again.png"]  # itself, then the nudged copy
    assert not any(n.startswith("noise") for n in found)
    if "a-dusk.png" in found:  # (the same layout in other colours: after the nudged one)
        assert found.index("a-dusk.png") > 1
    assert lib.files(q=f"similar:{pics['a.png']}")["total"] == len(found)


def test_its_order_and_other_filters(lib, pics):
    q = f"similar:{pics['a.png']}"
    assert names(lib, q, sort="oldest")[:2] == ["a.png", "a-again.png"]  # (a date sort: most alike first)
    by_name = names(lib, q, sort="name")
    assert by_name == sorted(by_name, key=str.lower)  # (another sort stays yours)
    assert names(lib, q + " -name:again")[:1] == ["a.png"] and "a-again.png" not in names(lib, q + " -name:again")
    assert lib.days(q=q) == []  # (no day headings over it)
    assert len(lib.shapes(q=q)) == lib.files(q=q)["total"]
    assert search.similar_to(q) == pics["a.png"] and search.similar_to("tag:x") is None


def test_nothing_yet_or_not_an_id(lib, pics, tmp_path):
    assert lib.files(q="similar:abc")["total"] == 0
    assert lib.files(q="similar:999999")["total"] == 0
    with lib.db.write() as c:  # (no look yet)
        c.execute("UPDATE files SET look=NULL WHERE id=?", (pics["noise0.png"],))
    assert similar.find(lib.db, pics["noise0.png"]) == []


def test_score_and_look():
    from mlgallery.thumbs import look
    a = look(Image.new("RGB", (64, 64), (90, 140, 220)))
    assert len(a) == 48 and similar.score(a, a) == 0
    b = look(Image.new("RGB", (64, 64), (95, 145, 225)))
    c = look(Image.new("RGB", (64, 64), (230, 120, 70)))
    assert similar.score(a, b) < 5 < similar.score(a, c)
    assert similar.score(a, a, 0, 0xF) == similar.BIT * 4  # (each differing fingerprint bit adds a little)
    assert similar.score(a, a, None, 0xF) == 0  # (one without a fingerprint: the look alone)
