"""Text from a picture with a long run of one thing in it (spaces, empty lines, commas, dots) is read at once: a pattern that
tries every place in the run takes minutes, with the whole Gallery waiting."""
import json
import os
import subprocess
import sys

import pytest
from PIL import Image, PngImagePlugin

from mlgallery import credits, metadata

N = 100_000
HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = "\nNegative prompt: blurry\nSteps: 20, Sampler: Euler a, CFG scale: 7, Seed: 5, Size: 512x512, Model: sea"
RUNS = {"spaces": " " * N, "tabs": "\t" * N, "lines": "\n" * N, "lines and spaces": "\n " * (N // 2), "commas": "," * N, "commas and spaces": ", " * (N // 2),
        "open tags": "<lora:" * (N // 6), "letters": "a" * N, "brackets": "(" * N}
READ = """
import json, sys
sys.path.insert(0, sys.argv[1])
from mlgallery import credits, metadata
got = []
for kind, text in json.load(sys.stdin):
    if kind == "made":
        r = metadata.made(text)
        metadata.prompt_tags(r["positive"])
        got.append([r["positive"], r["seed"], [u["name"] for u in r["uses"]]])
    else:
        got.append(getattr(credits, kind)(*text))
print(json.dumps(got))
"""


def read(*what):
    """Read in a process of its own: a pattern that hangs can't be stopped from inside."""
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", READ, os.path.join(HERE, "..")], input=json.dumps(what), capture_output=True, text=True, encoding="utf-8", timeout=20)
    assert not r.returncode, r.stderr
    return json.loads(r.stdout)


@pytest.mark.parametrize("run", RUNS)
def test_a_long_run_in_a_prompt_is_read_at_once(run):
    plain, tagged, neg = read(("made", {"parameters": f"a fox{RUNS[run]}snow{SETTINGS}"}),
                              ("made", {"parameters": f"a fox{RUNS[run]}<lora:ink:0.8>{RUNS[run]}snow{SETTINGS}"}),
                              ("made", {"parameters": f"a fox{SETTINGS.replace('blurry', 'x' + RUNS[run] + 'y')}"}))
    assert plain[0].startswith("a fox") and plain[0].endswith("snow") and plain[1:] == [5, ["sea"]]
    assert tagged[0].startswith("a fox") and tagged[0].endswith("snow") and tagged[1:] == [5, ["sea", "ink"]]
    assert neg == ["a fox", 5, ["sea"]]


def test_a_long_run_in_an_artist_or_address_is_read_at_once():
    xmp = "<dc:creator>" * (N // 12)
    assert read(*(("clean_name", ["a" + c * n + "b"]) for c, n in ((",", N), (".", N), (" :", N // 2))),
                ("clean_url", ["http://a" + "." * N + " x"]), ("clean_url", ["http://" + "a." * (N // 2) + " x"]),
                ("_xmp", [xmp, "dc:creator"]), ("_xmp", ["<dc:creator " * (N // 12), "dc:creator"])) == [None] * 7


def test_names_and_addresses_are_read_as_before():
    assert credits.clean_name("© 2024 Vale Lumen. All rights reserved.") == "Vale Lumen"
    assert credits.clean_name("Vale Lumen" + " " * N) == "Vale Lumen"
    assert credits.clean_name("Vale, 2024-2025.") == "Vale"
    for url in ("https://a.b/c", "http://www.example.com/x?y=1.2", "https://a..b", "https://.a.b"):
        assert credits.clean_url(url) == url
    for url in ("https://a", "https://a/b.c", "https://.a", "https://a.", "https://a.b c", "ftp://a.b"):
        assert credits.clean_url(url) is None
    x = "<dc:creator><rdf:Seq><rdf:li xml:lang='x'>Vale &amp; co</rdf:li><rdf:li>B</rdf:li></rdf:Seq></dc:creator>"
    assert credits._xmp(x, "dc:creator") == "Vale & co"
    assert credits._xmp("<dc:source>https://a.b/c</dc:source>", "dc:source") == "https://a.b/c"
    assert credits._xmp('<rdf:Description photoshop:Source="s"/>', "photoshop:Source") == "s"


def test_such_a_picture_is_read_from_its_file(tmp_path):
    p, info = str(tmp_path / "a.png"), PngImagePlugin.PngInfo()
    info.add_text("parameters", f"a fox{' ' * 4000}<lora:ink:0.8>, snow{SETTINGS}")
    Image.new("RGB", (64, 64)).save(p, pnginfo=info)
    got = metadata.parse(p, "image")
    assert got["positive"] == "a fox, snow" and got["seed"] == 5
