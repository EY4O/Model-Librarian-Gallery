"""History and Undo for what's typed or said of one picture (its note, its artist, who's in it), and for artists and characters
themselves; and a character deleted in one library, with your answers in another."""
import pytest

from conftest import image
from mlgallery import charsync, fileops, metadata, private
from test_charsync import AURELIA, gallery, listed, ml, put  # noqa: F401
from test_private import H, on, world  # noqa: F401
from test_scan import add


@pytest.fixture
def three(lib, media):
    for k in range(3):
        image(media / f"p{k}.png", seed=k + 1)
    add(lib, media)
    return sorted(i["id"] for i in lib.files()["items"])


def last(lib):
    with lib.db.read() as c:
        return dict(c.execute("SELECT * FROM ops ORDER BY id DESC LIMIT 1").fetchone() or {})


def back(lib):
    return fileops.undo(lib.db, next(o["id"] for o in fileops.history(lib.db) if o["undoable"]))


def answers(lib, cid):
    with lib.db.read() as c:
        return {r[0]: r[1] for r in c.execute("SELECT file_id, state FROM file_characters WHERE character_id=? AND source='user'", (cid,))}


def test_a_note(lib, three):
    f = three[0]
    lib.set_note(f, " first ")
    lib.set_note(f, "first")  # (nothing new: no step)
    lib.set_note(f, "second")
    lib.set_note(f, "")
    assert [o["summary"].split(" p0")[0] for o in fileops.history(lib.db)] == ["Took the note off", "Changed the note on", "Wrote a note on"]
    for want in ("second", "first", None):
        assert back(lib)["files"] == [f]
        assert (lib.info(f)["note"] or {}).get("note") == want


def test_a_note_written_again_since_stays(lib, three):
    lib.set_note(three[0], "first")
    step = last(lib)["id"]
    lib.set_note(three[0], "second")
    fileops.undo(lib.db, step)
    assert lib.info(three[0])["note"]["note"] == "second"


def test_a_note_too_long_is_refused(lib, three):
    lib.set_note(three[0], "a" * metadata.NOTE_MAX)

    async def go(c):
        r = await c.post(f"/api/file/{three[0]}/note", json={"note": "b" * (metadata.NOTE_MAX + 1)}, headers=H)
        assert r.status == 422 and "20,001" in (await r.json())["error"]
    on(lib, go)
    assert lib.info(three[0])["note"]["note"] == "a" * metadata.NOTE_MAX


def test_one_pictures_artist_and_source(lib, three):
    f = three[1]
    lib.set_credit(f, artist="Mika Art")
    lib.set_credit(f, url="https://www.pixiv.net/artworks/12345")
    lib.set_credit(f, artist="")
    lib.set_credit(f, artist="")
    assert [o["summary"] for o in fileops.history(lib.db)] == ["Said p1.png has no artist", "Changed the source of p1.png", "Set the artist of p1.png to Mika Art"]
    back(lib)
    assert lib.info(f)["credit"]["artist"]["name"] == "Mika Art" and lib.info(f)["credit"]["post"] == "12345"
    back(lib)
    assert lib.info(f)["credit"]["url"] is None
    back(lib)
    assert lib.info(f)["credit"]["artist"] is None and not lib.artists()["artists"]


def test_merged_artists_come_apart(lib, three):
    for f, n in zip(three, ("Mika Art", "Rin", "Rin")):
        lib.set_credit(f, artist=n)
    ids = {a["name"]: a["id"] for a in lib.artists()["artists"]}
    lib.artist_save(ids["Rin"], "Rin", ["Rinrin"], ["https://example.com/rin"])
    lib.artist_save(ids["Mika Art"], "Mika Art", ["Rin", "Rinrin"])
    assert {a["name"]: a["n"] for a in lib.artists()["artists"]} == {"Mika Art": 3} and last(lib)["summary"] == "Merged Rin into Mika Art"
    back(lib)
    got = {a["name"]: a for a in lib.artists()["artists"]}
    assert {k: a["n"] for k, a in got.items()} == {"Mika Art": 1, "Rin": 2}
    assert got["Rin"]["aliases"] == ["Rinrin"] and got["Rin"]["links"] == ["https://example.com/rin"] and got["Mika Art"]["aliases"] == []
    back(lib)  # Rin's other name and page
    assert next(a for a in lib.artists()["artists"] if a["name"] == "Rin")["aliases"] == []


def test_an_artist_made_or_renamed(lib, three):
    lib.set_credit(three[0], artist="Mika Art")
    aid = lib.artists()["artists"][0]["id"]
    lib.artist_save(aid, "Mika", ["Mika Art"])
    step = last(lib)
    assert step["summary"] == "Renamed the artist Mika Art to Mika"
    lib.artist_save(None, "Someone New")
    back(lib)
    back(lib)
    assert [(a["name"], a["aliases"], a["n"]) for a in lib.artists()["artists"]] == [("Mika Art", [], 1)]
    lib.artist_save(aid, "Mika", ["Mika Art"])
    old = last(lib)["id"]
    lib.artist_save(aid, "Mika B", ["Mika Art"])
    with pytest.raises(fileops.OpError, match="after this"):
        fileops.undo(lib.db, old)


def test_who_is_in_a_picture(lib, three):
    cid = lib.character_save(None, "Mira")
    f = three[0]
    lib.set_file_character(f, cid, "confirm")
    assert last(lib)["summary"] == "Said Mira is in p0.png"
    lib.set_file_character(f, cid, "confirm")
    lib.set_file_character(f, cid, "reject")
    assert last(lib)["summary"] == "Said Mira isn't in p0.png"
    lib.set_file_character(f, cid, None)
    assert len(fileops.history(lib.db)) == 3
    for want in ("rejected", "confirmed", None):
        back(lib)
        assert answers(lib, cid).get(f) == want
    # Z in To review is about the answers given there; and those don't join one given in a picture's details
    lib.set_file_character(f, cid, "confirm")
    assert lib.review_take_back(cid) is None
    lib.character_review(cid, [three[1]], "confirm")
    assert last(lib)["summary"].startswith("Reviewed 1") and lib.review_take_back(cid) == {"file_id": three[1]}
    assert answers(lib, cid) == {f: "confirmed"}


def test_a_character_changed(lib, three):
    cid = lib.character_save(None, "Mira", ["Mi"], [{"kind": "word", "value": "mira"}], ops=(ops := []))
    lib.character_save(cid, "Mira Vale", ["Mi"], [{"kind": "tag", "value": "vale"}], cover=three[0], ops=ops)
    lib.character_save(cid, "Mira Vale", ["Mi"], None, ops=ops)  # (nothing new)
    assert len(ops) == 2 and last(lib)["summary"] == "Renamed Mira to Mira Vale"
    back(lib)
    ch = lib.character(cid)
    assert ch["name"] == "Mira" and [(r["kind"], r["value"]) for r in ch["rules"]] == [("word", "mira")]
    with lib.db.read() as c:
        assert c.execute("SELECT cover FROM characters WHERE id=?", (cid,)).fetchone()[0] is None
    lib.set_file_character(three[0], cid, "confirm")
    with pytest.raises(fileops.OpError, match="since"):  # (made: not undone over answers given since)
        fileops.undo(lib.db, ops[0])
    back(lib)
    back(lib)
    assert lib.character(cid) is None


def test_a_character_changed_again_since(lib, three):
    ops = []
    cid = lib.character_save(None, "Mira")
    lib.character_save(cid, "Mira B", ["Mi"], ops=ops)
    lib.character_save(cid, "Mira C", ["Mi"], ops=ops)
    fileops.undo(lib.db, ops[0])  # (its other name goes; the name given since stays)
    assert (lib.character(cid)["name"], lib.character(cid)["aliases"]) == ("Mira C", [])
    lib.character_save(None, "Mira B")
    with pytest.raises(fileops.OpError, match="another character called Mira B"):
        fileops.undo(lib.db, ops[1])


def test_a_character_deleted_comes_back_whole(lib, three):
    cid = lib.character_save(None, "Mira", ["Mi"], [{"kind": "word", "value": "mira", "strength": "weak"}])
    lib.set_file_character(three[0], cid, "confirm")
    lib.set_file_character(three[1], cid, "reject")
    op = lib.character_delete(cid)
    assert lib.character(cid) is None and lib.character_delete(cid) is None
    assert fileops.undo(lib.db, op)["what"] == "Deleted Mira"
    ch = lib.character(cid)
    assert ch["name"] == "Mira" and ch["aliases"] == ["Mi"] and ch["rules"][0]["strength"] == "weak"
    assert answers(lib, cid) == {three[0]: "confirmed", three[1]: "rejected"}


# ---------------------------------------------------------------- with Model Librarian's list
def test_deleted_elsewhere_with_your_answers_here(lib, three, ml):  # noqa: F811
    put(ml, [dict(AURELIA)])
    charsync.sync(lib, ml, now=200.0)
    cid = gallery(lib, "Aurelia")["id"]
    lib.set_file_character(three[0], cid, "confirm")
    put(ml, [], [{"id": AURELIA["id"], "at": 300.0}])
    for now in (310.0, 320.0):
        charsync.sync(lib, ml, now=now)
        assert answers(lib, cid) == {three[0]: "confirmed"} and listed(ml)["characters"] == []  # (kept here, and not put back in the list)
    assert not lib.character(cid)["shared"]["linked"]
    put(ml, [dict(AURELIA, id="chr_b0000002")], [{"id": AURELIA["id"], "at": 300.0}])  # one of that name again: that's the one
    charsync.sync(lib, ml, now=400.0)
    assert lib.character(cid)["shared"]["linked"] and answers(lib, cid) and len(listed(ml)["characters"]) == 1
    charsync.sync(lib, ml, now=410.0)
    put(ml, [], [{"id": "chr_b0000002", "at": 420.0}])
    charsync.sync(lib, ml, now=430.0)
    assert answers(lib, cid) and listed(ml)["characters"] == []


def test_deleted_elsewhere_with_no_answers_here(lib, three, ml):  # noqa: F811
    put(ml, [dict(AURELIA)])
    charsync.sync(lib, ml, now=200.0)
    put(ml, [], [{"id": AURELIA["id"], "at": 300.0}])
    charsync.sync(lib, ml, now=310.0)
    assert not gallery(lib, "Aurelia") and "another of your libraries" in last(lib)["summary"]
    back(lib)
    charsync.sync(lib, ml, now=320.0)  # (new to the list, with its look)
    got = listed(ml)["characters"]
    assert [c["name"] for c in got] == ["Aurelia"] and got[0]["id"] != AURELIA["id"] and got[0]["appearance"] == AURELIA["appearance"]
    assert gallery(lib, "Aurelia") and charsync.sync(lib, ml, now=330.0) == {"list": False, "gallery": 0}


@pytest.mark.parametrize("synced", [False, True])
@pytest.mark.parametrize("person", [False, True])
def test_undone_before_or_after_the_list_heard(lib, three, ml, synced, person):  # noqa: F811
    put(ml, [dict(AURELIA)])
    charsync.sync(lib, ml, now=200.0)
    cid = gallery(lib, "Aurelia")["id"]
    if person:
        lib.character_save(cid, "Aurelia", who="person", ops=[])
    else:
        lib.character_delete(cid)
    if synced:
        charsync.sync(lib, ml, now=300.0)
        assert listed(ml)["characters"] == []
    back(lib)
    charsync.sync(lib, ml, now=310.0)
    got = listed(ml)["characters"]
    assert [c["name"] for c in got] == ["Aurelia"] and (got[0]["id"] == AURELIA["id"]) == (not synced)
    assert got[0]["tag"] == AURELIA["tag"] and gallery(lib, "Aurelia")


# ---------------------------------------------------------------- where something is Private
def test_nothing_private_is_named(lib, world):  # noqa: F811
    with lib.db.hide(False):
        every = {i["id"]: i["name"] for i in lib.files(limit=200)["items"]}
    with lib.db.hide():
        seen = {i["id"] for i in lib.files(limit=200)["items"]}
    hidden = [i for i in every if i not in seen]
    assert hidden
    lib.set_note(hidden[0], "quiet words")
    lib.set_credit(hidden[0], artist="Quiet Hand")
    cid = lib.character_save(None, "Quiet One", ops=[])
    lib.set_file_character(hidden[0], cid, "confirm")
    lib.artist_save(None, "Loud Hand")
    lib.artist_save(next(a["id"] for a in lib.artists()["artists"] if a["name"] == "Loud Hand"), "Loud Hand", ["Quiet Hand"])
    lib.character_save(cid, "Quiet Two", ops=[])
    lib.character_delete(cid)

    async def go(c):
        r = await c.get("/api/ops", headers=H)
        assert "uiet" not in await r.text()
    on(lib, go)


# ---------------------------------------------------------------- the second look at 1.45.5
def test_undo_never_reaches_another_character(lib, three):
    """A deleted character's number isn't given to the next one: History's steps about it stay about it."""
    ops = []
    a = lib.character_save(None, "Alpha", rules=[{"kind": "word", "value": "alpha"}], ops=ops)
    lib.set_file_character(three[0], a, "confirm")
    said = last(lib)["id"]
    lib.character_delete(a)
    b = lib.character_save(None, "Beta", rules=[{"kind": "word", "value": "beta"}], ops=ops)
    lib.set_file_character(three[0], b, "confirm")
    assert b != a
    with pytest.raises(fileops.OpError):
        fileops.undo(lib.db, ops[0])
    fileops.undo(lib.db, said)
    assert [c["name"] for c in lib.characters()["characters"]] == ["Beta"] and answers(lib, b) == {three[0]: "confirmed"}


def test_numbers_history_speaks_of_from_before(lib, three):
    """A library from before 1.45.5: the first new character isn't given the number of one that was deleted there."""
    a = lib.character_save(None, "Alpha")
    lib.character_review(a, three, "confirm")
    with lib.db.write() as c:
        c.execute("DELETE FROM characters")
        c.execute("DELETE FROM library_meta WHERE key='last_character'")
    assert lib.character_save(None, "Beta") > a


def test_added_then_changed(lib, three):
    ops = []
    a = lib.character_save(None, "Alpha", ops=ops)
    lib.character_save(a, "Alpha", ["Al"], rules=[{"kind": "word", "value": "one"}], ops=ops)
    with pytest.raises(fileops.OpError, match="changed after this"):
        fileops.undo(lib.db, ops[0])
    fileops.undo(lib.db, ops[1])
    fileops.undo(lib.db, ops[0])
    assert lib.characters()["characters"] == []


def test_a_rule_muted_since_stays_muted(lib, three):
    ops = []
    red = {"kind": "tag", "value": "red"}
    a = lib.character_save(None, "Alpha", rules=[red], ops=ops)
    lib.character_save(a, "Alpha", rules=[red, {"kind": "word", "value": "zz"}], ops=ops)
    with lib.db.write() as c:
        c.execute("UPDATE character_rules SET muted=1 WHERE value='red'")
    fileops.undo(lib.db, ops[1])
    with lib.db.read() as c:
        assert [tuple(r) for r in c.execute("SELECT value, muted FROM character_rules")] == [("red", 1)]


def test_names_only_private_pictures_have_stay_out_of_history(lib, three):
    lib.set_tags(three[1], ["hush"])
    lib.set_credit(three[1], artist="Quietname")
    a = lib.character_save(None, "Quietchar", ops=[])
    lib.set_file_character(three[1], a, "confirm")
    lib.set_file_character(three[0], a, "confirm")
    lib.set_file_character(three[0], a, None)
    lib.set_credit(three[0], artist="Quietname")
    lib.set_credit(three[0], artist="Other")
    with lib.db.write() as c:
        private.add(c, "tag", "hush")
    private.refresh(lib.db)
    lib.character_delete(a)
    with lib.db.hide(True):
        told = " / ".join(o["summary"] for o in fileops.history(lib.db))
    assert "Quiet" not in told
    with lib.db.hide(False):
        assert "Quietchar" in " / ".join(o["summary"] for o in fileops.history(lib.db))
