"""Changes to many files at once - rating, favourite, tags, albums, characters, the artist - each recorded so it can be undone."""
from __future__ import annotations

import json
import time

from . import characters as chars
from . import charstore
from . import credits, fileops, metadata, private, search
from .db import whole

MAX = fileops.MAX_ITEMS


def album_id(c, name: str, create: bool = True, strict: bool = False) -> int | None:
    """The album of that name (made if there's none); None for a smart album: its search decides what's in it."""
    try:
        name = search.album_name(name, cut=not strict)  # (strict, a name you typed: too long is refused, not cut short without a word)
    except ValueError as ex:
        raise fileops.OpError(str(ex))
    if not name:
        return None
    r = c.execute("SELECT id, query FROM albums WHERE name=? COLLATE NOCASE", (name,)).fetchone()
    if not r:  # (Été for été: folded as the sidebar folds them, past A-Z)
        r = next((x for x in c.execute("SELECT id, query, name FROM albums") if search.album_name(x[2]).casefold() == name.casefold()), None)
    if r:
        return r[0] if r[1] is None else None
    return c.execute("INSERT INTO albums (name, created) VALUES (?,?)", (name, time.time())).lastrowid if create else None


@whole
def apply(db, ids, action: str, value=None) -> dict:
    names = action in ("tag", "untag") and isinstance(value, list) and all(isinstance(v, str) for v in value)  # (several at once)
    if isinstance(value, (list, dict)) and not names:
        raise fileops.OpError("The value is a number or a name.")
    ids = [int(i) for i in list(ids)[:MAX]]
    if not ids:
        raise fileops.OpError("Nothing selected.")
    n = len(ids)
    say = lambda k: f"{k:,} file{'s' if k != 1 else ''}"
    files, changed = say(n), None  # (changed: how many it was new for, of a tag, an album or a character)
    with db.write() as c:
        ids = [r[0] for r in c.execute(f"SELECT id FROM files WHERE id IN ({','.join('?' * len(ids))})", ids)]
        if action in ("rate", "favorite"):
            prev = {r["file_id"]: dict(r) for r in c.execute(
                f"SELECT file_id, rating, favorite, source FROM marks WHERE file_id IN ({','.join('?' * len(ids))})", ids)}
            data = [prev.get(i, {"file_id": i, "rating": None, "favorite": 0, "source": None}) for i in ids]
            v = int(value or 0) if action == "rate" else int(bool(value))
            for d in data:
                d["set"], d["to"] = ("rating", v if 1 <= v <= 5 else None) if action == "rate" else ("favorite", v)
            for i in ids:
                cur = prev.get(i, {"rating": None, "favorite": 0})
                rating = cur["rating"]
                fav = cur["favorite"]
                if action == "rate":
                    v = int(value or 0)
                    rating = v if 1 <= v <= 5 else None
                else:
                    fav = int(bool(value))
                c.execute("INSERT OR REPLACE INTO marks (file_id, rating, favorite, source, updated) VALUES (?,?,?, 'user', ?)", (i, rating, fav, time.time()))
            what = f"Rated {files} {int(value or 0)}" if action == "rate" and value else f"Cleared the rating of {files}" if action == "rate" \
                else f"{'Marked' if value else 'Unmarked'} {files} as favourite{'s' if n != 1 else ''}"
            op = fileops.record(c, "marks", what, data)
        elif action == "flag":  # culling: 1 picked, -1 rejected, 0 neither
            v = int(value or 0)
            if v not in (-1, 0, 1):
                raise fileops.OpError("A flag is 1 (picked), -1 (rejected) or 0.")
            prev = dict(c.execute(f"SELECT file_id, flag FROM flags WHERE file_id IN ({','.join('?' * len(ids))})", ids).fetchall())
            data = [{"file_id": i, "flag": prev.get(i), "to": v or None} for i in ids if prev.get(i) != (v or None)]
            for d in data:
                if v:
                    c.execute("INSERT INTO flags (file_id, flag, at) VALUES (?,?,?) ON CONFLICT (file_id) DO UPDATE SET flag=excluded.flag, at=excluded.at",
                              (d["file_id"], v, time.time()))
                else:
                    c.execute("DELETE FROM flags WHERE file_id=?", (d["file_id"],))
            op = fileops.record(c, "flags", f"{'Picked' if v == 1 else 'Rejected' if v == -1 else 'Cleared the flag of'} {files}", data) if data else None
        elif action in ("tag", "untag"):
            names = metadata._split(value if isinstance(value, list) else [value])
            if not names:
                raise fileops.OpError("Which tag?")
            data = []
            for name in names:
                tid = metadata.tag_id(c, name)
                for i in ids:
                    cur = c.execute("SELECT source, removed FROM file_tags WHERE file_id=? AND tag_id=?", (i, tid)).fetchone()
                    if action == "tag":
                        if cur and not cur["removed"]:
                            continue
                        c.execute("INSERT INTO file_tags (file_id, tag_id, source) VALUES (?, ?, 'user') ON CONFLICT (file_id, tag_id) DO UPDATE SET removed=0", (i, tid))
                        data.append({"file_id": i, "tag": name, "was": dict(cur) if cur else None})
                    elif cur and not cur["removed"]:
                        if cur["source"] in ("workflow", "site"):  # (taken off, it stays off: not found again)
                            c.execute("UPDATE file_tags SET removed=1 WHERE file_id=? AND tag_id=?", (i, tid))
                        else:
                            c.execute("DELETE FROM file_tags WHERE file_id=? AND tag_id=?", (i, tid))
                        data.append({"file_id": i, "tag": name, "was": dict(cur)})
            changed = {d["file_id"] for d in data}
            some = chars.touched_by(c, names)
            for i in changed:
                metadata.refresh_search(c, i)
                chars.match_file(c, i, some)
            c.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM file_tags)")
            op = fileops.record(c, "tags", f"{'Tagged' if action == 'tag' else 'Untagged'} {say(len(changed))} {', '.join(names)}",
                                {"action": action, "items": data}) if data else None
        elif action in ("album", "unalbum"):
            if c.execute("SELECT 1 FROM albums WHERE name=? COLLATE NOCASE AND query IS NOT NULL", (search.album_name(value),)).fetchone():
                raise fileops.OpError("That's a smart album: it holds what its search finds. Change its search instead.")
            aid = album_id(c, value, create=action == "album", strict=action == "album")
            if not aid:
                raise fileops.OpError("Which album?")
            data = []
            for i in ids:
                cur = c.execute("SELECT source, removed FROM album_files WHERE album_id=? AND file_id=?", (aid, i)).fetchone()
                if action == "album":
                    if cur and not cur["removed"]:
                        continue
                    c.execute("INSERT INTO album_files (album_id, file_id, source, added) VALUES (?, ?, 'user', ?)"
                              " ON CONFLICT (album_id, file_id) DO UPDATE SET removed=0", (aid, i, time.time()))
                    data.append({"file_id": i, "was": dict(cur) if cur else None})
                elif cur and not cur["removed"]:
                    if cur["source"] == "workflow":
                        c.execute("UPDATE album_files SET removed=1 WHERE album_id=? AND file_id=?", (aid, i))
                    else:
                        c.execute("DELETE FROM album_files WHERE album_id=? AND file_id=?", (aid, i))
                    data.append({"file_id": i, "was": dict(cur)})
            name = c.execute("SELECT name FROM albums WHERE id=?", (aid,)).fetchone()[0]
            changed = data
            op = fileops.record(c, "albums", f"{'Added' if action == 'album' else 'Took'} {say(len(data))} {'to' if action == 'album' else 'out of'} {name}",
                                {"action": action, "album": aid, "items": data}) if data else None
        elif action == "character":  # these are that character (or person): confirmed, as a yes in To review is
            cid = chars.find(c, value)
            if not cid:
                raise fileops.OpError("Which character?")
            data = []
            now = time.time()
            for i in ids:
                cur = c.execute("SELECT state, source, at FROM file_characters WHERE file_id=? AND character_id=?", (i, cid)).fetchone()
                if cur and cur["state"] == "confirmed":
                    continue
                c.execute("INSERT INTO file_characters (file_id, character_id, state, source, at) VALUES (?,?, 'confirmed', 'user', ?)"
                          " ON CONFLICT (file_id, character_id) DO UPDATE SET state='confirmed', source='user', at=excluded.at", (i, cid, now))
                data.append({"file_id": i, "was": dict(cur) if cur else None})
            name = c.execute("SELECT name FROM characters WHERE id=?", (cid,)).fetchone()[0]
            changed = data
            op = fileops.record(c, "characters", f"Added {say(len(data))} to {name}", {"character": cid, "items": data}) if data else None
        elif action == "artist":  # a name; '' for no artist; None for what was found in them
            if value is not None and not isinstance(value, str):
                raise fileops.OpError("The artist is a name.")
            prev = _credits_of(c, ids)
            for i in ids:
                credits.set_user(c, i, artist=value)
            credits.resolve(c, ids)
            credits.prune(c)
            name = credits.clean_name(value, junk=False) if value else None
            what = f"Set the artist of {files} to {name}" if name else f"Said {files} {'have' if n != 1 else 'has'} no artist" if value == "" \
                else f"Gave {files} the artist found in {'them' if n != 1 else 'it'}"
            gave = _credits_of(c, ids)
            op = fileops.record(c, "credits", what, [{"file_id": i, "was": prev.get(i), "to": gave.get(i)} for i in ids])
        else:
            raise fileops.OpError(f"Unknown action {action}")
    if action in ("artist", "character"):
        db.user_change()
    return {"op": op, "count": len(ids) if changed is None else len(changed)}


def _credits_of(c, ids) -> dict:
    """What you said of these files' artist and source: file id -> it."""
    return {r["file_id"]: dict(r) for r in c.execute(
        f"SELECT file_id, artist, site, post, url FROM credits WHERE src='user' AND file_id IN ({','.join('?' * len(ids))})", ids)}


def marks_back(c, fid: int, was: dict | None, gave: dict) -> bool:
    """A file's rating and favourite as they were before a step that gave it these (gave: one of them, or both): what
    you've changed since stays as you left it. -> whether any went back"""
    cur = c.execute("SELECT rating, favorite FROM marks WHERE file_id=?", (fid,)).fetchone()
    cur = {"rating": cur["rating"], "favorite": cur["favorite"]} if cur else {"rating": None, "favorite": 0}
    was = was or {}
    back = {k for k, v in gave.items() if (cur[k] or 0) == (v or 0)}
    if not back:
        return False
    new = {k: was.get(k) if k in back else cur[k] for k in cur}
    yours = any((cur[k] or 0) != (was.get(k) or 0) for k in cur if k not in back)  # (given since)
    if new["rating"] is None and not new["favorite"] and was.get("source") is None and not yours:
        c.execute("DELETE FROM marks WHERE file_id=?", (fid,))
    else:
        c.execute("INSERT OR REPLACE INTO marks (file_id, rating, favorite, source, updated) VALUES (?,?,?,?,?)",
                  (fid, new["rating"], new["favorite"] or 0, "user" if yours else was.get("source") or "user", time.time()))
    return True


def alive(c, items: list, key: str = "file_id") -> list:
    """The items whose file is still in the index (one emptied from the Trash since is gone: nothing to put back)."""
    ids = sorted({int(it[key]) for it in items})
    have = set()
    for part in chars._chunks(ids):
        have |= {r[0] for r in c.execute(f"SELECT id FROM files WHERE id IN ({','.join('?' * len(part))})", part)}
    return [it for it in items if int(it[key]) in have]


def review_restore(c, cid: int, items: list) -> None:
    """Answers in To review taken back, last first: each file as it was, and a rule they muted suggesting again."""
    if not c.execute("SELECT 1 FROM characters WHERE id=?", (cid,)).fetchone():
        return
    gave = {"confirm": "confirmed", "reject": "rejected", None: None}  # (None: an answer taken back)
    unmute = set()
    for it in reversed(items):
        cur = c.execute("SELECT state, source FROM file_characters WHERE file_id=? AND character_id=?", (it["file_id"], cid)).fetchone()
        if (cur["state"] if cur and cur["source"] == "user" else None) != gave.get(it["verdict"]):
            continue  # (decided otherwise since, in the details panel say: that stays)
        c.execute("DELETE FROM file_characters WHERE file_id=? AND character_id=?", (it["file_id"], cid))
        was = it["was"]
        if was and was["source"] == "user" and was["state"] in ("confirmed", "rejected"):  # a decision of yours from before
            c.execute("INSERT INTO file_characters (file_id, character_id, state, source, at) VALUES (?,?,?,?,?)",
                      (it["file_id"], cid, was["state"], was["source"], was["at"]))
        unmute |= set(it.get("muted") or [])
    if unmute:  # a rule the answers muted suggests again
        c.execute(f"UPDATE character_rules SET muted=0 WHERE character_id=? AND id IN ({','.join('?' * len(unmute))})", (cid, *sorted(unmute)))
    chars.rematch(c, cid)  # (the rules say again what the rest are: all of them at once, not file by file)


def character_parts(ch: dict) -> dict:
    """What you can change of a character (characters.now), each to compare on its own; a rule muted by your answers isn't your change."""
    return {"name": ch["name"], "aliases": json.loads(ch["aliases"] or "[]"), "who": ch["who"], "cover": ch["cover"],
            "rules": sorted((r["kind"], r["value"], r["strength"]) for r in ch["rules"])}


def _prompt(ch: dict) -> dict:
    """What its Prompt card says: series, tag, looks, outfits."""
    return {k: v for k, v in (json.loads(ch["shared"] or "{}") or {}).items() if k in ("series", "tag", "appearance", "outfits") and v}


def _in_list(c, raw: str | None) -> str | None:
    """What a character shares with Model Librarian's list, for one that comes back: as itself when the list hasn't heard it
    was deleted, else as new to it."""
    sh = json.loads(raw or "null")
    if not sh:
        return None
    if sh.get("id") and not c.execute("DELETE FROM characters_deleted WHERE shared_id=?", (sh["id"],)).rowcount:
        sh.pop("id")
    sh.pop("cover_sent", None)
    return json.dumps(sh)


def _out_of_list(c, raw: str | None) -> None:
    sid = (json.loads(raw or "{}") or {}).get("id")
    if sid:
        c.execute("INSERT OR REPLACE INTO characters_deleted (shared_id, at) VALUES (?,?)", (sid, time.time()))


def _named(c, table: str, name: str, i: int) -> None:
    """Refuses when another one has that name now."""
    if c.execute(f"SELECT 1 FROM {table} WHERE name=? COLLATE NOCASE AND id<>?", (name, i)).fetchone():
        raise fileops.OpError(f"There's another {table[:-1]} called {name} now: rename or delete that one first.")


def _cover(c, fid) -> int | None:
    return fid if fid and c.execute("SELECT 1 FROM files WHERE id=?", (fid,)).fetchone() else None


def character_back(c, data: dict) -> dict:
    """A character's change taken back: each part of it that's still as that step left it."""
    cid, was, to, cur = data["character"], data["was"], data["to"], chars.now(c, data["character"])
    if not cur:
        raise fileops.OpError(f"{to['name']} has been deleted since: undo that first.")
    if not was:  # made then
        if c.execute("SELECT 1 FROM file_characters WHERE character_id=? AND source='user' LIMIT 1", (cid,)).fetchone():
            raise fileops.OpError(f"You've said which pictures {cur['name']} is in since: delete it on its page, if you still want to.")
        if character_parts(cur) != character_parts(to) or _prompt(cur) != _prompt(to):
            raise fileops.OpError(f"{cur['name']} was changed after this: undo that first, or delete it on its page.")
        _out_of_list(c, cur["shared"])
        c.execute("DELETE FROM characters WHERE id=?", (cid,))
        return {"undone": 1, "list": True}
    a, b, x = character_parts(was), character_parts(to), character_parts(cur)
    back = {k for k in a if a[k] != b[k] and x[k] == b[k]}
    if not back:
        raise fileops.OpError(f"{cur['name']} was changed again after this: undo the later change first.")
    if "name" in back:
        _named(c, "characters", was["name"], cid)
        c.execute("UPDATE characters SET name=? WHERE id=?", (was["name"], cid))
    if "aliases" in back:
        c.execute("UPDATE characters SET aliases=? WHERE id=?", (was["aliases"], cid))
    if "cover" in back:
        c.execute("UPDATE characters SET cover=? WHERE id=?", (_cover(c, was["cover"]), cid))
    if "rules" in back:
        still = {(r["kind"], r["value"].lower()) for r in cur["rules"]}  # (one that's still there stays muted, or not, by your answers since)
        chars.set_rules(c, cid, [{k: v for k, v in r.items() if k != "muted" or (r["kind"], r["value"].lower()) not in still} for r in was["rules"]])
    if "who" in back:
        if was["who"] == "person":
            _out_of_list(c, cur["shared"])
        c.execute("UPDATE characters SET who=?, shared=? WHERE id=?", (was["who"], None if was["who"] == "person" else _in_list(c, was["shared"]), cid))
    elif cur["shared"] and back & {"name", "aliases"}:  # (for the list: changed now)
        sh = json.loads(cur["shared"])
        charstore.stamp(sh, sorted(back & {"name", "aliases"}), time.time())
        c.execute("UPDATE characters SET shared=? WHERE id=?", (json.dumps(sh), cid))
    chars.rematch(c, cid)
    return {"undone": 1, "list": True}


def character_undelete(c, data: dict) -> dict:
    ch = data["character"]
    _named(c, "characters", ch["name"], -1)
    free = not c.execute("SELECT 1 FROM characters WHERE id=?", (ch["id"],)).fetchone()
    cid = c.execute("INSERT INTO characters (id, name, aliases, cover, created, who, shared) VALUES (?,?,?,?,?,?,?)",
                    (ch["id"] if free else None, ch["name"], ch["aliases"], _cover(c, ch["cover"]), ch["created"], ch["who"], _in_list(c, ch["shared"]))).lastrowid
    chars.set_rules(c, cid, ch["rules"])
    c.executemany("INSERT INTO file_characters (file_id, character_id, state, source, at) SELECT id, ?, ?, 'user', ? FROM files WHERE id=?",
                  [(cid, state, at, fid) for fid, state, at in data["answers"]])  # (a file gone since has none)
    chars.rematch(c, cid)
    return {"undone": 1, "list": True}


def artist_back(c, data: dict) -> dict:
    """An artist's change taken back; those merged into it are themselves again, each with the pictures credited to them."""
    aid, was, to = data["artist"], data["was"], data["to"]
    get = lambda: c.execute("SELECT id, name, aliases, links, cover, auto, created FROM artists WHERE id=?", (aid,)).fetchone()
    cur = get()
    if not cur or {k: cur[k] for k in ("name", "aliases", "links")} != {k: to[k] for k in ("name", "aliases", "links")}:
        raise fileops.OpError(f"The artist {to['name']} was changed or deleted after this: undo that first.")
    ids = [r[0] for r in c.execute("SELECT id FROM files WHERE artist_id=?", (aid,))]
    if was:
        _named(c, "artists", was["name"], aid)
        cover = _cover(c, was["cover"]) if cur["cover"] == to["cover"] else cur["cover"]
        c.execute("UPDATE artists SET name=?, aliases=?, links=?, cover=?, auto=? WHERE id=?", (was["name"], was["aliases"], was["links"], cover, was["auto"], aid))
    else:
        c.execute("DELETE FROM artists WHERE id=?", (aid,))
    for o in data["merged"]:
        _named(c, "artists", o["name"], -1)
        free = not c.execute("SELECT 1 FROM artists WHERE id=?", (o["id"],)).fetchone()
        c.execute("INSERT INTO artists (id, name, aliases, links, cover, auto, created) VALUES (?,?,?,?,?,?,?)",
                  (o["id"] if free else None, o["name"], o["aliases"], o["links"], _cover(c, o["cover"]), o["auto"], o["created"]))
    credits.resolve(c, ids)
    credits.prune(c)
    return {"undone": 1}


@whole
def undo(db, kind: str, data) -> dict:
    with db.write() as c:
        if kind == "character":
            return character_back(c, data)
        if kind == "character_delete":
            return character_undelete(c, data)
        if kind == "artist":
            return artist_back(c, data)
        if kind == "notes":
            back = 0
            for it in alive(c, data):
                cur = c.execute("SELECT note FROM file_notes WHERE file_id=?", (it["file_id"],)).fetchone()
                if (cur["note"] if cur else "") != it["to"]:
                    continue  # (written again since: that stays)
                back += 1
                if it["was"]:
                    c.execute("INSERT OR REPLACE INTO file_notes (file_id, note, source) VALUES (?,?,?)", (it["file_id"], it["was"]["note"], it["was"]["source"]))
                else:
                    c.execute("DELETE FROM file_notes WHERE file_id=?", (it["file_id"],))
            return {"undone": back}
        if kind == "flags":
            now = {r[0]: r[1] for r in c.execute("SELECT file_id, flag FROM flags")}
            data = [d for d in alive(c, data) if "to" not in d or now.get(d["file_id"]) == d["to"]]  # (picked or rejected otherwise since: that stands)
            for d in data:
                if d.get("flag"):
                    c.execute("INSERT INTO flags (file_id, flag, at) VALUES (?,?,?) ON CONFLICT (file_id) DO UPDATE SET flag=excluded.flag, at=excluded.at",
                              (d["file_id"], d["flag"], time.time()))
                else:
                    c.execute("DELETE FROM flags WHERE file_id=?", (d["file_id"],))
            return {"undone": len(data)}
        if kind == "marks":
            data, back = alive(c, data), 0
            for m in data:
                if m.get("set"):  # (History from before 1.35.4 doesn't say: both go back)
                    back += marks_back(c, m["file_id"], m, {m["set"]: m["to"]})
                    continue
                back += 1
                if m.get("source") is None and m.get("rating") is None and not m.get("favorite"):
                    c.execute("DELETE FROM marks WHERE file_id=?", (m["file_id"],))
                else:
                    c.execute("INSERT OR REPLACE INTO marks (file_id, rating, favorite, source, updated) VALUES (?,?,?,?,?)",
                              (m["file_id"], m.get("rating"), m.get("favorite") or 0, m.get("source") or "user", time.time()))
            return {"undone": back}
        if kind in ("tags", "tag_names"):
            from . import tags
            data = {**data, "items": alive(c, data["items"])}
            data["items"] = tags.still(c, data)
            some = chars.touched_by(c, {it["tag"] for it in data["items"]})  # (with the rules a rename added: it takes them away)
            tags.undo_names(c, data)
            for it in data["items"]:
                tid = metadata.tag_id(c, it["tag"])
                was = it["was"]
                if was is None:
                    c.execute("DELETE FROM file_tags WHERE file_id=? AND tag_id=?", (it["file_id"], tid))
                else:
                    c.execute("INSERT OR REPLACE INTO file_tags (file_id, tag_id, source, removed) VALUES (?,?,?,?)",
                              (it["file_id"], tid, was["source"], was["removed"]))
            some = [r for r in some if c.execute("SELECT 1 FROM character_rules WHERE id=?", (r["id"],)).fetchone()] if data.get("rules") else some
            for i in {it["file_id"] for it in data["items"]}:
                metadata.refresh_search(c, i)
                chars.match_file(c, i, some)
            for cid in {cid for cid, _ in data.get("rules") or []}:  # (not known by the new tag any more, in the pictures that had it before either)
                if c.execute("SELECT 1 FROM characters WHERE id=?", (cid,)).fetchone():
                    chars.rematch(c, cid)
            c.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM file_tags)")
            return {"undone": len(data["items"]) or 1}
        if kind == "album_move":  # the names they had (one taken since by another album: that one stays as it is)
            back, failed = 0, []
            rows = {r[0]: r[1] for r in c.execute("SELECT id, name FROM albums")}
            mine = {aid for aid, _, after in data["names"] if aid in rows and rows[aid] == after}  # (renamed again since: left alone)
            failed += [aid for aid, _, _ in data["names"] if aid not in mine]
            for aid in mine:  # out of the way first: names change places
                c.execute("UPDATE albums SET name=? WHERE id=?", (f"~moving {aid}~", aid))
            used = {search.album_name(n).casefold() for i, n in rows.items() if i not in mine}  # (Été and été alike)
            for aid, before, after in data["names"]:
                if aid not in mine:
                    continue
                name = before if before.casefold() not in used else after if after.casefold() not in used else \
                    next(f"{after} ({k})" for k in range(2, 1000) if f"{after} ({k})".casefold() not in used)
                c.execute("UPDATE albums SET name=? WHERE id=?", (name, aid))
                used.add(name.casefold())
                if name == before:
                    back += 1
                else:
                    failed.append(aid)  # (its old name is another album's now)
            if not failed:  # (a search names the old names: only right if they're all back)
                for aid, q, q2, *r in data.get("queries") or []:  # (and a smart folder's rules, as they were)
                    if r:
                        c.execute("UPDATE albums SET query=?, rules=? WHERE id=? AND query=?", (q, r[0], aid, q2))
                    else:
                        c.execute("UPDATE albums SET query=? WHERE id=? AND query=?", (q, aid, q2))
                private.put_back(c, data.get("private"))
            for k, was, *_ in (data.get("private") or []) if back else []:  # (some of them back: Private under either name)
                private.add(c, k, was)
            return {"undone": back, "failed": failed}
        if kind == "review":
            review_restore(c, data["character"], data["items"])
            return {"undone": len(data["items"])}
        if kind == "dupes_kept":  # offered again
            c.executemany("DELETE FROM dupes_kept WHERE files=?", [(k,) for k in data["keys"]])
            return {"undone": len(data["keys"])}
        if kind == "dupes_unkept":  # kept again
            c.executemany("INSERT OR IGNORE INTO dupes_kept (files, at) VALUES (?, ?)", [(k, time.time()) for k in data["keys"]])
            return {"undone": len(data["keys"])}
        if kind == "album_delete":  # the albums back, with their files (into one of the same name, if one's been made since)
            for a in data["albums"]:
                have = c.execute("SELECT id FROM albums WHERE name=? COLLATE NOCASE", (a["name"],)).fetchone()
                if have:
                    aid = have[0]
                else:
                    free = not c.execute("SELECT 1 FROM albums WHERE id=?", (a["id"],)).fetchone()
                    cover = a.get("cover") if a.get("cover") and c.execute("SELECT 1 FROM files WHERE id=?", (a["cover"],)).fetchone() else None
                    aid = c.execute("INSERT INTO albums (id, name, cover, created, icon, color, query, rules) VALUES (?,?,?,?,?,?,?,?)",
                                    (a["id"] if free else None, a["name"], cover, a.get("created"), a.get("icon"), a.get("color"), a.get("query"),
                                     a.get("rules"))).lastrowid
                for f in a["files"]:
                    if c.execute("SELECT 1 FROM files WHERE id=?", (f["file_id"],)).fetchone():
                        c.execute("INSERT OR IGNORE INTO album_files (album_id, file_id, source, removed, added) VALUES (?,?,?,?,?)",
                                  (aid, f["file_id"], f["source"], f["removed"], f["added"]))
            return {"undone": len(data["albums"])}
        if kind == "artist_delete":  # the artist back (as the one of that name, if one's been made since), and each picture's credit
            a = data["artist"]
            have = c.execute("SELECT id FROM artists WHERE name=? COLLATE NOCASE", (a["name"],)).fetchone()
            if not have:
                free = not c.execute("SELECT 1 FROM artists WHERE id=?", (a["id"],)).fetchone()
                cover = a.get("cover") if a.get("cover") and c.execute("SELECT 1 FROM files WHERE id=?", (a["cover"],)).fetchone() else None
                c.execute("INSERT INTO artists (id, name, aliases, links, cover, auto, created) VALUES (?,?,?,?,?,?,?)",
                          (a["id"] if free else None, a["name"], a["aliases"], a["links"], cover, a["auto"], a.get("created")))
            items = alive(c, data["items"])
            back = []
            for it in items:
                cur = c.execute("SELECT artist FROM credits WHERE file_id=? AND src='user'", (it["file_id"],)).fetchone()
                if not cur or cur["artist"] != "":
                    continue  # (given an artist since: that stays)
                c.execute("DELETE FROM credits WHERE file_id=? AND src='user'", (it["file_id"],))
                was = it["was"]
                if was:
                    c.execute("INSERT INTO credits (file_id, src, artist, site, post, url) VALUES (?, 'user', ?,?,?,?)",
                              (it["file_id"], was["artist"], was["site"], was["post"], was["url"]))
                back.append(it["file_id"])
            credits.resolve(c, back)
            credits.prune(c)
            return {"undone": 1}
        if kind == "albums":
            data = {**data, "items": alive(c, data["items"])}
            aid = data["album"]
            if not c.execute("SELECT 1 FROM albums WHERE id=?", (aid,)).fetchone():
                return {"undone": 0}
            for it in data["items"]:
                was = it["was"]
                if was is None:
                    c.execute("DELETE FROM album_files WHERE album_id=? AND file_id=?", (aid, it["file_id"]))
                else:
                    c.execute("INSERT OR REPLACE INTO album_files (album_id, file_id, source, removed, added) VALUES (?,?,?,?,?)",
                              (aid, it["file_id"], was["source"], was["removed"], time.time()))
            return {"undone": len(data["items"])}
        if kind == "characters":
            cid = data["character"]
            if not c.execute("SELECT 1 FROM characters WHERE id=?", (cid,)).fetchone():
                return {"undone": 0}
            yes = {r[0] for r in c.execute("SELECT file_id FROM file_characters WHERE character_id=? AND state='confirmed'", (cid,))}
            data = {**data, "items": [it for it in data["items"] if it["file_id"] in yes]}  # (said not to be them since: that stands)
            for it in data["items"]:
                was = it["was"]
                if was is None:  # not theirs before: what its rules say again
                    c.execute("DELETE FROM file_characters WHERE file_id=? AND character_id=?", (it["file_id"], cid))
                    if c.execute("SELECT 1 FROM files WHERE id=?", (it["file_id"],)).fetchone():
                        chars.match_file(c, it["file_id"])
                else:
                    c.execute("UPDATE file_characters SET state=?, source=?, at=? WHERE file_id=? AND character_id=?",
                              (was["state"], was["source"], was["at"], it["file_id"], cid))
            return {"undone": len(data["items"])}
        if kind == "credits":
            data = [it for it in alive(c, data) if "to" not in it or _credits_of(c, [it["file_id"]]).get(it["file_id"]) == it["to"]]  # (changed since: that stands)
            for it in data:
                was = it["was"]
                c.execute("DELETE FROM credits WHERE file_id=? AND src='user'", (it["file_id"],))
                if was:
                    c.execute("INSERT INTO credits (file_id, src, artist, site, post, url) VALUES (?, 'user', ?,?,?,?)",
                              (it["file_id"], was["artist"], was["site"], was["post"], was["url"]))
            credits.resolve(c, [it["file_id"] for it in data if c.execute("SELECT 1 FROM files WHERE id=?", (it["file_id"],)).fetchone()])
            credits.prune(c)
            return {"undone": len(data)}
    return {"undone": 0}
