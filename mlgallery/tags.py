"""The Tags page: every tag with how many pictures have it, and renaming, merging or deleting tags in all of them at once.

Each change is one History step with Undo. A tag that came with a picture (from its workflow, or the site it's from) is
taken off as you'd take it off yourself: reading the picture again doesn't bring it back. What looks for a renamed tag goes
on finding it: smart albums and folders have the new name in their search, and a character known by the old tag is known by
the new one too.
"""
from __future__ import annotations

import json
import re
import unicodedata

from . import characters as chars
from . import fileops, metadata, private, search
from . import rules as smart_rules


def _key(name: str) -> str:
    """A tag for telling which are one written two ways: soft_light, Soft Light, soft-light."""
    return " ".join(re.sub(r"[_\-]+", " ", unicodedata.normalize("NFKC", name)).casefold().split())


def listing(db) -> dict:
    """{tags: [{name, n, workflow, site, covers}], alike: [[names, most used first]]}: n pictures have it (not those in the
    Trash or gone), in how many of them it came with the picture, and up to three of the last ones tagged with it to show."""
    with db.read() as c:
        tags = [dict(r) for r in c.execute(
            "SELECT t.id, t.name, COUNT(f.id) AS n, COALESCE(SUM(ft.source='workflow' AND f.id IS NOT NULL), 0) AS workflow,"
            " COALESCE(SUM(ft.source='site' AND f.id IS NOT NULL), 0) AS site"
            " FROM tags t JOIN file_tags ft ON ft.tag_id=t.id AND ft.removed=0 LEFT JOIN files f ON f.id=ft.file_id AND f.missing=0"
            " GROUP BY t.id ORDER BY n DESC, t.name COLLATE NOCASE")]
        shown: dict[int, int] = {}  # (how often each picture is on the page already: one with twenty tags isn't on twenty of them)
        for t in tags:
            of = [r[0] for r in c.execute("SELECT f.id FROM file_tags ft CROSS JOIN files f ON f.id=ft.file_id AND f.missing=0"
                                          " WHERE ft.tag_id=? AND ft.removed=0 ORDER BY ft.rowid DESC LIMIT 16", (t.pop("id"),))] if t["n"] else []
            t["covers"] = sorted(of, key=lambda i: shown.get(i, 0))[:3]
            for i in t["covers"]:
                shown[i] = shown.get(i, 0) + 1
    same: dict[str, list] = {}
    for t in tags:
        same.setdefault(_key(t["name"]), []).append(t["name"])
    return {"tags": tags, "alike": [names for k, names in same.items() if k and len(names) > 1]}


def _named(m) -> str:
    return m.group(2) if m.group(2) is not None else m.group(3)


def _follow(c, old: set[str], new: str) -> list:
    """Smart albums and folders that look for one of the tags: for the new one from now on -> [[id, query, query now,
    rules, rules now]], for Undo."""
    def fn(name: str) -> str | None:
        return new if metadata.nocase(name) in old else None

    out = []
    for aid, q, r in c.execute("SELECT id, query, rules FROM albums WHERE query IS NOT NULL").fetchall():
        q2, r2 = search.swap(search.TAG_FILTER, lambda m: smart_rules.renamed(m, fn), q), r
        if r:
            try:
                got = smart_rules.rename_tag(json.loads(r), fn)
                q2, r2 = smart_rules.compile(got), json.dumps(got)
            except ValueError:
                pass  # (rules that no longer make a search: the search alone follows)
        if q2 != q:
            c.execute("UPDATE albums SET query=?, rules=? WHERE id=?", (q2, r2, aid))
            out.append([aid, q, q2, r, r2])
    return out


def _still(c, gone: set[str]) -> list[str]:
    """The smart albums and folders that look for one of the tags."""
    return [name for name, q in c.execute("SELECT name, query FROM albums WHERE query IS NOT NULL ORDER BY name COLLATE NOCASE")
            if any(metadata.nocase(_named(m)) in gone for m in search.filters(search.TAG_FILTER, q))]


def change(db, names, to: str | None = None) -> dict:
    """names: the tags to rename or merge into `to` (one of them, another tag, or a new one), or to delete (None). In every
    picture, those in the Trash too. -> {count, name, op, smart: the smart albums still looking for a deleted one}."""
    names = [n.strip()[:metadata.TEXT_CAP] for n in names if isinstance(n, str)] if isinstance(names, list) else []
    if to is not None:
        to = " ".join(str(to).split())
        if not to:
            raise fileops.OpError("What should it be called?")
        if "," in to or '"' in to:
            raise fileops.OpError("A tag's name can't have a comma or a quotation mark in it.")
        if len(to) > metadata.TEXT_CAP:
            raise fileops.OpError("That's too long for a tag.")
    with db.write() as c:
        rows = [r for r in (c.execute("SELECT id, name FROM tags WHERE name=? COLLATE NOCASE", (n,)).fetchone() for n in dict.fromkeys(names)) if r]
        if not rows:
            raise fileops.OpError("That tag isn't there any more.")
        have = {r["id"]: r["name"] for r in rows}
        data: dict = {"action": "tag" if to else "untag", "items": []}
        tid = None
        if to:
            tid = metadata.tag_id(c, to)
            now = c.execute("SELECT name FROM tags WHERE id=?", (tid,)).fetchone()[0]
            if now != to:  # (other capitals)
                c.execute("UPDATE tags SET name=? WHERE id=?", (to, tid))
                c.execute("UPDATE file_tags SET removed=removed WHERE tag_id=?", (tid,))  # (the sidecars, where they're on, say it anew)
                data["named"] = [now, to]
            fresh = not c.execute("SELECT 1 FROM file_tags WHERE tag_id=? AND removed=0", (tid,)).fetchone()
            theirs = {r[0]: dict(r) for r in c.execute("SELECT file_id, source, removed FROM file_tags WHERE tag_id=?", (tid,))}
        gone = {i: n for i, n in have.items() if i != tid}
        if to and not gone and not data.get("named"):
            raise fileops.OpError("That's its name already.")
        if to:
            data["to"] = to
        for i, name in gone.items():
            for r in c.execute("SELECT file_id, source FROM file_tags WHERE tag_id=? AND removed=0", (i,)).fetchall():
                fid = r["file_id"]
                data["items"].append({"file_id": fid, "tag": name, "was": {"source": r["source"], "removed": 0}})
                if to and not (theirs.get(fid) and not theirs[fid]["removed"]):
                    was = theirs.get(fid)
                    source = "site" if r["source"] == "site" else "user"  # (not the workflow's: reading the file again would take it off)
                    c.execute("INSERT INTO file_tags (file_id, tag_id, source) VALUES (?,?,?) ON CONFLICT (file_id, tag_id) DO UPDATE SET removed=0", (fid, tid, source))
                    data["items"].append({"file_id": fid, "tag": to, "was": {"source": was["source"], "removed": 1} if was else None})
                    theirs[fid] = {"source": source, "removed": 0}
            c.execute("UPDATE file_tags SET removed=1 WHERE tag_id=? AND source IN ('workflow', 'site')", (i,))
            c.execute("DELETE FROM file_tags WHERE tag_id=? AND source NOT IN ('workflow', 'site')", (i,))
        files = {it["file_id"] for it in data["items"]}
        old = {metadata.nocase(n) for n in gone.values()}
        if to:  # (a Private tag's new name is Private too, whatever it was merged into)
            data["private"] = private.renamed(c, "tag", [(n, to) for n in [*gone.values(), *(data.get("named") or [])[:1]]])
        smart: list[str] = []
        if to:
            if old:
                data["queries"] = _follow(c, old, to)
                data["rules"] = _also(c, old, to)
        else:
            smart = _still(c, old)
        some = chars.touched_by(c, [*gone.values(), *([to] if to else [])])
        for fid in files:
            metadata.refresh_search(c, fid)
            chars.match_file(c, fid, some)
        for cid in {cid for cid, _ in data.get("rules") or []}:  # (known by the new tag too: in the pictures that had it already)
            chars.rematch(c, cid)
        c.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM file_tags)")
        said = ", ".join(gone.values()) if len(gone) <= 4 else f"{len(gone)} tags"
        what = f"Deleted the tag{'s' if len(gone) > 1 else ''} {said}" if not to else f"Renamed the tag {data['named'][0]} to {to}" if not gone else \
            f"Renamed the tag {said} to {to}" if len(gone) == 1 and fresh else f"Merged the tag{'s' if len(gone) > 1 else ''} {said} into {to}"
        op = fileops.record(c, "tag_names", what, data)  # (a kind of its own: a phone may undo tagging a picture, not this)
        have = [r[0] for r in c.execute("SELECT DISTINCT ft.file_id FROM file_tags ft JOIN files f ON f.id=ft.file_id WHERE f.missing=0 AND ft.removed=0 AND ft.tag_id=?", (tid,))] \
            if to else files
    db.user_change()
    return {"count": private.seen(db, have), "name": to, "op": op, "smart": smart, **({"private": True} if data.get("private") else {})}


def _also(c, old: set[str], new: str) -> list:
    """A character known by one of the tags is known by the new one too (the old stays: it may be in prompts) -> the rules
    added: [[character, value]] (not their ids: a character that's saved again may give those to others)."""
    out = []
    rules = c.execute("SELECT character_id, value, strength, muted FROM character_rules WHERE kind='tag' ORDER BY id").fetchall()
    key = metadata.nocase
    has = {(r["character_id"], key(r["value"])) for r in rules}
    for r in rules:
        if key(r["value"]) in old and (r["character_id"], key(new)) not in has:
            has.add((r["character_id"], key(new)))
            c.execute("INSERT INTO character_rules (character_id, kind, value, strength, muted) VALUES (?, 'tag', ?, ?, ?)", (r["character_id"], new, r["strength"], r["muted"]))
            out.append([r["character_id"], new])
    return out


def still(c, data: dict) -> list:
    """What Undo has to put back in pictures: not in one the new name was taken off since. Taken off all of them (renamed
    again, say), that's to be undone first."""
    to, items = data.get("to"), data["items"]
    if not to or not items:
        return items
    have = {r[0] for r in c.execute("SELECT file_id FROM file_tags WHERE removed=0 AND tag_id=(SELECT id FROM tags WHERE name=? COLLATE NOCASE)", (to,))}
    kept = [it for it in items if it["file_id"] in have]
    if not kept:
        raise fileops.OpError(f"The tag {to} was changed again since: undo that first.")
    return kept


def undo_names(c, data: dict) -> None:
    """The parts of a rename that aren't in pictures: the tag's own capitals, and what followed the new name."""
    if data.get("named"):
        was, now = data["named"]
        c.execute("UPDATE file_tags SET removed=removed WHERE tag_id=(SELECT id FROM tags WHERE name=?)", (now,))
        c.execute("UPDATE tags SET name=? WHERE name=?", (was, now))
    for aid, q, q2, r, _ in data.get("queries") or []:  # (changed again since: as it is)
        c.execute("UPDATE albums SET query=?, rules=? WHERE id=? AND query=?", (q, r, aid, q2))
    for cid, what in data.get("rules") or []:  # (a step from before 1.44.1 has the rule's id)
        c.execute(f"DELETE FROM character_rules WHERE character_id=? AND kind='tag' AND {'id=?' if isinstance(what, int) else 'value=? COLLATE NOCASE'}", (cid, what))
    private.put_back(c, data.get("private"))
