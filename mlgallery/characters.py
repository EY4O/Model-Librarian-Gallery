"""Characters: a name plus rules that mark the files it's in, and what you confirmed or rejected.

    lora  a LoRA whose name contains this (any version or strength)      strong: counts straight away
    word  words in the positive prompt (a trigger word, as a phrase)    strong
          (the character's own name, two or three words: in any order, as "vale lumen" or "lumen vale";
          and a picture's tags too, as a picture saved from Danbooru has them - it has no prompt - when the
          name is two words or more, or has its series: one word, "sky", is any picture's tag)
    tag   a prompt part or one of your tags, exactly                    weak: waits in To review

A match is stored per file and character with its state: `auto` (a strong rule), `review` (only weak rules),
`confirmed` (you, or the workflow's Gallery Info node named it) or `rejected` (you said no: never suggested
again for that file). Statistics count `auto` and `confirmed`. A weak rule you've mostly said no to (5 or
more, three times as many no as yes) stops sending files to review until you turn it back on.
"""
from __future__ import annotations

import json
import re
import time

COUNTED = ("auto", "confirmed")
MUTE_AFTER = 5


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[_\-]+", " ", str(s or ""))).strip().lower()


def _name_parts(s) -> tuple[str, str]:
    m = re.fullmatch(r"(.*?)\s*(\(.*\))?", norm(s))
    return " ".join(sorted(m.group(1).split())), m.group(2) or ""


def name_key(s) -> str:
    """A name (or a tag) for telling names apart: its words in any order, its series in brackets kept. Danbooru puts a
    family name first ("vale_lumen"), you may not ("Lumen Vale"): one name; Rin (Fate) and Rin (Vocaloid) are two."""
    return " ".join(x for x in _name_parts(s) if x)


tag_key = name_key


def same_name(a, b) -> bool:
    """Whether two names are one: the same words in any order, and the same series or a series on one side only."""
    (wa, sa), (wb, sb) = _name_parts(a), _name_parts(b)
    return bool(wa) and wa == wb and (sa == sb or not sa or not sb)


def _by_tag(s) -> bool:
    """Whether a name tells a picture's tags apart: two words or more, or its series (one word, "sky", is any picture's)."""
    words, series = _name_parts(s)
    return bool(series) or len(words.split()) >= 2


def _own_name(c, rule, memo: dict | None = None) -> bool:
    """Whether a word rule is the character's own name: its name, an alias or its booru tag, in any order."""
    k = ("own", rule["character_id"], rule["value"])
    if memo is not None and k in memo:
        return memo[k]
    row = c.execute("SELECT name, aliases, shared FROM characters WHERE id=?", (rule["character_id"],)).fetchone()
    own = False
    if row:
        names = [row["name"], *json.loads(row["aliases"] or "[]")]
        try:
            names.append((json.loads(row["shared"] or "{}") or {}).get("tag") or "")
        except (ValueError, AttributeError):
            pass
        own = any(same_name(rule["value"], n) for n in names if n)
    if memo is not None:
        memo[k] = own
    return own


def _orders(c, rule, own: bool) -> list[str]:
    """A word rule's phrase, and when it's the character's own name of two or three words, the same words in the other
    orders a name is written in (each word in turn first, its series after them)."""
    phrase = norm(rule["value"]).replace('"', "")
    m = re.fullmatch(r"(.*?)\s*(\(.*\))?", phrase)
    words, series = m.group(1).split(), [m.group(2)] if m.group(2) else []
    if own and 2 <= len(words) <= 3:
        return [" ".join(words[i:] + words[:i] + series) for i in range(len(words))]
    return [phrase] if phrase else []


def _named_tags(c, rule) -> list[int]:
    """The tags (ids) that are a word rule in any order, its series as it says: a saved picture's character tag. (Only
    the tags with its longest word looked through.)"""
    k = tag_key(rule["value"])
    if not k or not _by_tag(rule["value"]):
        return []
    longest = max(_name_parts(rule["value"])[0].split(), key=len).replace("\\", "\\\\").replace("%", "\\%")
    return [r[0] for r in c.execute("SELECT id, name FROM tags WHERE name LIKE ? ESCAPE '\\'", (f"%{longest}%",)) if tag_key(r[1]) == k]


def _fts_phrase(c, rule, own: bool) -> str | None:
    return " OR ".join(f'prompt : "{w}"' for w in _orders(c, rule, own)) or None


def rule_files(c, rule) -> set[int]:
    """The files one rule matches (whatever their state)."""
    kind, value = rule["kind"], rule["value"]
    if kind == "lora":
        v = norm(value)
        if not v:
            return set()
        # the LoRA names that match (a few hundred to look through), then their files from the index
        names = [r[0] for r in c.execute("SELECT DISTINCT name FROM uses WHERE kind='lora'") if v in norm(r[0])]
        if not names:
            return set()
        return {r[0] for r in c.execute(f"SELECT file_id FROM uses WHERE kind='lora' AND name IN ({','.join('?' * len(names))})", names)}
    if kind == "word":
        own = _own_name(c, rule)
        q = _fts_phrase(c, rule, own)
        found = {r[0] for r in c.execute("SELECT rowid FROM search WHERE search MATCH ?", (q,))} if q else set()
        if own:  # (its name as one of a picture's tags)
            for part in _chunks(_named_tags(c, rule)):
                found |= {r[0] for r in c.execute(f"SELECT file_id FROM file_tags WHERE removed=0 AND tag_id IN ({','.join('?' * len(part))})", part)}
        return found
    if kind == "tag":
        v = norm(value)
        a = {r[0] for r in c.execute("SELECT file_id FROM prompt_tags WHERE tag = ?", (v,))}
        b = {r[0] for r in c.execute("SELECT ft.file_id FROM file_tags ft JOIN tags t ON t.id=ft.tag_id WHERE ft.removed=0 AND t.name = ? COLLATE NOCASE", (value,))}
        return a | b
    return set()


def _file_matches(c, rule, file_id: int, memo: dict | None = None) -> bool:
    kind, value = rule["kind"], rule["value"]
    if kind == "lora":
        v = norm(value)
        return bool(v) and any(v in norm(r[0]) for r in c.execute("SELECT name FROM uses WHERE file_id=? AND +kind='lora'", (file_id,)))
    if kind == "word":
        own = _own_name(c, rule, memo)
        q = _fts_phrase(c, rule, own)
        if q and c.execute("SELECT 1 FROM search WHERE search MATCH ? AND rowid=?", (q, file_id)).fetchone() is not None:
            return True
        if not own or not _by_tag(value):
            return False
        keys = memo.get(("tags", file_id)) if memo is not None else None
        if keys is None:  # (the file's tags, read once for all its rules)
            keys = {tag_key(r[0]) for r in c.execute("SELECT t.name FROM file_tags ft JOIN tags t ON t.id=ft.tag_id WHERE ft.file_id=? AND ft.removed=0", (file_id,))}
            if memo is not None:
                memo[("tags", file_id)] = keys
        return tag_key(value) in keys
    if kind == "tag":
        v = norm(value)
        return (c.execute("SELECT 1 FROM prompt_tags WHERE file_id=? AND tag=?", (file_id, v)).fetchone() is not None
                or c.execute("SELECT 1 FROM file_tags ft JOIN tags t ON t.id=ft.tag_id WHERE ft.file_id=? AND ft.removed=0 AND t.name=? COLLATE NOCASE",
                             (file_id, value)).fetchone() is not None)
    return False


def _rules(c, character_id: int | None = None) -> list:
    sql = "SELECT id, character_id, kind, value, strength, muted FROM character_rules"
    return c.execute(sql + (" WHERE character_id=?" if character_id else ""), (character_id,) if character_id else ()).fetchall()


def _set(c, file_id: int, cid: int, state: str, source: str) -> None:
    """Record a match, never overriding what you decided (confirmed or rejected)."""
    cur = c.execute("SELECT state FROM file_characters WHERE file_id=? AND character_id=?", (file_id, cid)).fetchone()
    if cur and cur[0] in ("confirmed", "rejected"):
        return
    if cur and cur[0] == "auto" and state == "review":
        return
    c.execute("INSERT INTO file_characters (file_id, character_id, state, source, at) VALUES (?,?,?,?,?)"
              " ON CONFLICT (file_id, character_id) DO UPDATE SET state=excluded.state, source=excluded.source, at=excluded.at",
              (file_id, cid, state, source, time.time()))


def rematch(c, character_id: int) -> None:
    """Match one character against every file again (after its rules changed), as whole sets: a rule that
    matches 50,000 files takes a moment, not minutes."""
    strong, weak, src = set(), set(), {}
    for r in _rules(c, character_id):
        files = rule_files(c, r)
        if r["strength"] == "strong":
            strong |= files
        elif not r["muted"]:
            weak |= files
        else:
            continue
        for f in files:
            src.setdefault(f, r["kind"])
    weak -= strong
    have = dict(c.execute("SELECT file_id, state FROM file_characters WHERE character_id=?", (character_id,)).fetchall())
    now = time.time()
    # matches no rule makes any more go; yours (confirmed, rejected) stay
    c.executemany("DELETE FROM file_characters WHERE file_id=? AND character_id=?",
                  [(f, character_id) for f, s in have.items() if s in ("auto", "review") and f not in strong and f not in weak])
    c.executemany("UPDATE file_characters SET state='review' WHERE file_id=? AND character_id=?",
                  [(f, character_id) for f, s in have.items() if s == "auto" and f in weak])
    c.executemany("INSERT INTO file_characters (file_id, character_id, state, source, at) VALUES (?,?,'auto',?,?)"
                  " ON CONFLICT (file_id, character_id) DO UPDATE SET state='auto', source=excluded.source, at=excluded.at",
                  [(f, character_id, src.get(f, "lora"), now) for f in strong if have.get(f) not in ("confirmed", "rejected", "auto")])
    c.executemany("INSERT INTO file_characters (file_id, character_id, state, source, at) VALUES (?,?,'review',?,?)",
                  [(f, character_id, src.get(f, "tag"), now) for f in weak if f not in have])
    _apply_workflow_names(c, character_id)


def last_id(c) -> int:
    """The highest number a character has had here."""
    last = c.execute("SELECT value FROM library_meta WHERE key='last_character'").fetchone()
    had = [int(last[0]) if last else 0, c.execute("SELECT COALESCE(MAX(id), 0) FROM main.characters").fetchone()[0]]
    if not last:  # (the first since 1.45.5: those History still speaks of)
        for r in c.execute("SELECT data FROM ops WHERE kind IN ('review', 'characters', 'character', 'character_delete', 'carry')"):
            d = json.loads(r[0])
            ch = d.get("character")
            had += [ch["id"] if isinstance(ch, dict) else ch or 0, *(d.get("new_characters") or ()), *(x["character"] or 0 for x in d.get("decided") or ())]
    return max(had)


def new_id(c) -> int:
    """A new character's number: one no character has had, since History goes by it (SQLite gives a deleted one's out again)."""
    i = last_id(c) + 1
    c.execute("INSERT OR REPLACE INTO library_meta (key, value) VALUES ('last_character', ?)", (str(i),))
    return i


def set_rules(c, cid: int, rules: list) -> None:
    """These are the character's rules now (rematch after it)."""
    old = {(r["kind"], r["value"].lower()): r for r in c.execute("SELECT * FROM character_rules WHERE character_id=?", (cid,))}
    seen, kept = set(), set()  # (a rule that's still there keeps its id: an answer in To review knows by it which one it muted)
    for r in rules[:64]:
        kind = r.get("kind")
        value = str(r.get("value") or "").strip()[:200]
        if kind not in ("lora", "word", "tag") or not value or (kind, value.lower()) in seen:
            continue
        seen.add((kind, value.lower()))
        strength = r.get("strength") or ("weak" if kind == "tag" else "strong")
        prev = old.get((kind, value.lower()))
        muted = int(bool(r.get("muted", prev["muted"] if prev else 0)))
        row = (value, "weak" if strength == "weak" else "strong", muted)
        if prev:
            c.execute("UPDATE character_rules SET value=?, strength=?, muted=? WHERE id=?", (*row, prev["id"]))
        kept.add(prev["id"] if prev else c.execute("INSERT INTO character_rules (character_id, kind, value, strength, muted) VALUES (?,?,?,?,?)",
                                                   (cid, kind, *row)).lastrowid)
    c.executemany("DELETE FROM character_rules WHERE id=?", [(r["id"],) for r in c.execute("SELECT id FROM character_rules WHERE character_id=?", (cid,)).fetchall()
                                                             if r["id"] not in kept])


def now(c, cid: int) -> dict | None:
    """A character as it is, for its History step: its name, other names, portrait, who it is, what's shared, its rules."""
    r = c.execute("SELECT id, name, aliases, cover, created, who, shared FROM characters WHERE id=?", (int(cid),)).fetchone()
    return {**dict(r), "rules": [dict(x) for x in c.execute("SELECT kind, value, strength, muted FROM character_rules WHERE character_id=? ORDER BY id", (int(cid),))]} if r else None


def forget(c, cid: int, how: str = "") -> int | None:
    """A character deleted, as a History step (Undo brings it back with its rules and your answers) -> the step."""
    from . import fileops
    ch = now(c, cid)
    if not ch:
        return None
    rows = c.execute("SELECT file_id, state, source, at FROM file_characters WHERE character_id=?", (ch["id"],)).fetchall()
    c.execute("DELETE FROM characters WHERE id=?", (ch["id"],))
    return fileops.record(c, "character_delete", f"Deleted {ch['name']}{how}", {
        "character": ch, "answers": [[r["file_id"], r["state"], r["at"]] for r in rows if r["source"] == "user"], "files": [r["file_id"] for r in rows]})


def touched_by(c, tags) -> list:
    """The rules (all of them) of the characters that a change of these tags can concern: one of theirs is such a tag, or
    a word that is one (its own name, in any order)."""
    low, keys = {str(t).lower() for t in tags}, {tag_key(t) for t in tags}
    rules = _rules(c)
    who = {r["character_id"] for r in rules
           if (r["kind"] == "tag" and r["value"].lower() in low) or (r["kind"] == "word" and tag_key(r["value"]) in keys)}
    return [r for r in rules if r["character_id"] in who]


def match_file(c, file_id: int, rules: list | None = None) -> None:
    """Match one (newly read) file against every character. rules: against these only (touched_by)."""
    every = rules is None
    rules = _rules(c) if every else rules
    memo: dict = {}
    if rules:
        by_char: dict[int, list] = {}
        for r in rules:
            by_char.setdefault(r["character_id"], []).append(r)
        for cid, rs in by_char.items():
            hit_strong = next((r for r in rs if r["strength"] == "strong" and _file_matches(c, r, file_id, memo)), None)
            if hit_strong:
                _set(c, file_id, cid, "auto", hit_strong["kind"])
                continue
            hit_weak = next((r for r in rs if r["strength"] != "strong" and not r["muted"] and _file_matches(c, r, file_id, memo)), None)
            if hit_weak:
                _set(c, file_id, cid, "review", hit_weak["kind"])
            else:
                c.execute("DELETE FROM file_characters WHERE file_id=? AND character_id=? AND state IN ('auto', 'review')", (file_id, cid))
    if every:
        _workflow_names_for_file(c, file_id)


def find(c, name) -> int | None:
    """The character (or person) called this, by name or another name (its words in any order)."""
    return _lookup(_names(c), name) if isinstance(name, str) and name.strip() else None


def _lookup(names: dict, name) -> int | None:
    """A name in _names: as it's written, else the only one that's the same name (a series on one side only)."""
    hit = names.get(name_key(name))
    if hit is not None:
        return hit
    ids = {cid for k, cid in names.items() if same_name(k, name)}
    return ids.pop() if len(ids) == 1 else None


def _names(c) -> dict[str, int]:
    """Every name and alias (name_key) -> its character."""
    out = {}
    for r in c.execute("SELECT id, name, aliases FROM characters ORDER BY id"):
        out.setdefault(name_key(r["name"]), r["id"])
    for r in c.execute("SELECT id, aliases FROM characters ORDER BY id"):
        for a in json.loads(r["aliases"] or "[]"):
            out.setdefault(name_key(a), r["id"])
    return out


def _workflow_names_for_file(c, file_id: int) -> None:
    g = c.execute("SELECT info FROM generations WHERE file_id=?", (file_id,)).fetchone()
    if not g or not g[0]:
        return
    names = _names(c)
    for n in json.loads(g[0]).get("characters") or []:
        cid = _lookup(names, n)
        if cid:
            _set(c, file_id, cid, "confirmed", "workflow")


def _apply_workflow_names(c, character_id: int) -> None:
    """Files whose Gallery Info node named this character (by name or alias): confirmed."""
    row = c.execute("SELECT name, aliases FROM characters WHERE id=?", (character_id,)).fetchone()
    if not row:
        return
    names = _names(c)
    for fid, value in c.execute("SELECT g.file_id, j.value FROM generations g, json_each(g.info, '$.characters') j WHERE g.info IS NOT NULL").fetchall():
        if _lookup(names, value) == character_id:
            _set(c, fid, character_id, "confirmed", "workflow")


def decide(c, character_id: int, file_ids: list[int], verdict: str) -> None:
    state = {"confirm": "confirmed", "reject": "rejected"}[verdict]
    now = time.time()
    for f in file_ids:
        c.execute("INSERT INTO file_characters (file_id, character_id, state, source, at) VALUES (?,?,?, 'user', ?)"
                  " ON CONFLICT (file_id, character_id) DO UPDATE SET state=excluded.state, source='user', at=excluded.at",
                  (int(f), character_id, state, now))
    _learn(c, character_id)


def undecide(c, character_id: int, file_id: int) -> None:
    """Forget what you decided for one file (it's matched by the rules again)."""
    c.execute("DELETE FROM file_characters WHERE file_id=? AND character_id=? AND state IN ('confirmed', 'rejected')", (file_id, character_id))
    match_file(c, file_id)


def _learn(c, character_id: int) -> None:
    """A weak rule whose matches you've mostly rejected stops suggesting files."""
    for r in _rules(c, character_id):
        if r["strength"] == "strong" or r["muted"]:
            continue
        files = rule_files(c, r)
        if not files:
            continue
        n = _states(c, character_id, files)
        no, yes = n.get("rejected", 0), n.get("confirmed", 0)
        if no >= MUTE_AFTER and no >= 3 * yes:
            c.execute("UPDATE character_rules SET muted=1 WHERE id=?", (r["id"],))
            waiting = []
            for part in _chunks(files):
                at = f"character_id=? AND state='review' AND file_id IN ({','.join('?' * len(part))})"
                waiting += [x[0] for x in c.execute(f"SELECT file_id FROM file_characters WHERE {at}", (character_id, *part))]
                c.execute(f"DELETE FROM file_characters WHERE {at}", (character_id, *part))
            for i in waiting:  # (one that another rule finds too still waits for your answer)
                match_file(c, i)


def _chunks(ids, size: int = 30000):
    """ids in parts an IN (...) list can take (SQLite stops at 32,766 parameters)."""
    ids = list(ids)
    return [ids[i:i + size] for i in range(0, len(ids), size)]


def _states(c, character_id: int, files) -> dict:
    """{state: count} of this character's marks on these files."""
    n: dict = {}
    for part in _chunks(files):
        for state, k in c.execute(f"SELECT state, COUNT(*) FROM file_characters WHERE character_id=? AND file_id IN ({','.join('?' * len(part))})"
                                  " GROUP BY state", (character_id, *part)):
            n[state] = n.get(state, 0) + k
    return n


def rule_stats(c, character_id: int) -> list[dict]:
    out = []
    for r in _rules(c, character_id):
        files = rule_files(c, r)
        counts = _states(c, character_id, files)
        out.append({"id": r["id"], "kind": r["kind"], "value": r["value"], "strength": r["strength"], "muted": bool(r["muted"]),
                    "matches": len(files), "confirmed": counts.get("confirmed", 0), "rejected": counts.get("rejected", 0)})
    return out


def suggestions(c) -> list[dict]:
    """Names the workflow's Gallery Info node used that aren't characters yet."""
    known = _names(c)
    rows = c.execute("SELECT j.value AS name, COUNT(*) AS n FROM generations g, json_each(g.info, '$.characters') j"
                     " WHERE g.info IS NOT NULL GROUP BY lower(j.value) ORDER BY n DESC LIMIT 20").fetchall()
    return [dict(r) for r in rows if _lookup(known, r["name"]) is None]
