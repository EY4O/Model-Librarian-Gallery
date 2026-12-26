r"""The search box: free text plus filters, turned into SQL.

    lighthouse dusk            words in the file name, prompt, models or tags (each as a prefix: "light" finds "lighthouse")
    "paper cut"                a phrase
    model:krea  lora:aurelia   a checkpoint / LoRA whose name contains this (quote names with spaces: lora:"paper cut")
    tag:dusk                   a tag (exactly)          album:coast   an album (exactly; a smart album: its search)
                               and the albums inside it ("Trips / Coast" is in Trips: album:trips holds both)
    path:"Characters/Aurelia"  the files in that subfolder of a library folder, and in the folders inside it
    character:aurelia          a character (by name or alias; matched or confirmed)   review:aurelia  is:review
    artist:"some name"  site:pixiv   an artist (by name or another name), and where a picture is from (credits.py)
    rating:4  rating:>=3  rating:2-4  rating:0 (unrated)
    is:fav  is:video  is:image  is:ai  is:photo  is:illustration  has:prompt  has:workflow  no:prompt  has:artist  has:source
    sampler:euler  scheduler:karras  (exactly; sampler:dpmpp* for every name starting so)
    seed:1234  steps:8  steps:20-30  cfg:7  size:1024x1024  neg:blurry (words in the negative prompt)
    after:2026-10-01  before:2026-10-23  on:2026-10-23  (by when the file was made, your local time; after:yesterday, on:2026-10 too)
    date:today  date:yesterday  date:7d  date:30d  date:2026-10  date:2026-10-23
    lora:aurelia@0.6-0.8  lora:aurelia@>=0.7  strength:0.7   (a LoRA used at that strength; strength: any LoRA)
    color:#140d17  color:red   a colour that looks like it (5% of the picture or more), or of that family (10%; colors.py)
    -fog  -tag:dusk  -lora:aurelia   (a minus leaves out what follows it: words and filters alike)
    name:INK-*  name:*_final  name:dusk  name:=cat.png  name:/^ink-\d+/   (begins with, ends with, contains, is, a regex)
                               and the same for note: url: (its source page) prompt: negative: dir: (the folder it's in)
    width:>1000  height:500-900  filesize:>2mb  duration:<10 (seconds)  shape:portrait|landscape|square|wide|tall
    created:2026-10  modified:>=2026-10-01  imported:<2026-10-01  imported:7d  created:2026-10-01..2026-10-23
    has:note  has:url  has:album  has:negative   tag:dusk* (a tag beginning so)  cfg:5-7
    (lora:aurelia OR lora:bellamy) rating:>=4   -(tag:wip OR tag:draft)   brackets group, OR (in capitals) is either one

Several lines are several searches, all of which must hold: the window sends the view's own filter (its album, its
subfolder, the filters set as chips) on lines before what's typed, so an OR typed there stays within them.

Unknown keys are treated as text. Every value is passed as a parameter, never pasted into the SQL.
"""
from __future__ import annotations

import datetime
import difflib
import functools
import re
import time
import unicodedata

MAX = 4000  # letters in a search, at most


def fits(q) -> str:
    """A search as text; ValueError when it's too long. Never cut short: the part left could find more than you asked for."""
    q = str(q or "")
    if len(q) > MAX:
        raise ValueError(f"That search is too long ({len(q):,} letters; {MAX:,} at most).")
    return q


def closed(q: str) -> str:
    """A search that can stand between brackets among others: a quote left open closed, an open bracket too. ValueError where a
    ) of its own would end the group it's put in."""
    q += '"' if q.count('"') % 2 else ""
    marks = [x[0] for x in _lex(q)]
    q += " )" * (marks.count("(") - marks.count(")"))
    if _parse(_lex(f"({q})")) != ("and", [_parse(_lex(q))]):
        raise ValueError("That search has a bracket too many: put text with a bracket in it between quotes.")
    return q


TOKEN = re.compile(r'(-?)(?:(\w+):)?(?:"([^"]*)"?|(\S+))')
KEYS = {"model", "lora", "tag", "rating", "is", "has", "no", "sampler", "scheduler", "seed", "steps", "neg", "vae", "ext",
        "cfg", "size", "after", "before", "on", "character", "review", "album", "date", "strength", "color", "colour", "artist", "site", "path",
        "name", "note", "url", "prompt", "negative", "dir", "width", "height", "filesize", "duration", "shape", "created", "modified", "imported",
        "similar", "stack"}


def _token(m) -> tuple[str | None, str] | None:
    neg, key, quoted, bare = m.groups()
    value = quoted if quoted is not None else (bare or "")
    key = key.lower() if key else None
    if key and key not in KEYS:
        value, key = f"{key}:{value}", None
    if neg and not key:
        value = "-" + value
    elif neg:
        key = "-" + key
    return (key, value) if value or key else None


def tokens(q: str) -> list[tuple[str | None, str]]:
    """[(key or None, value)] in order; a left-out filter (-tag:x) has its key as "-tag". A key the search
    doesn't know stays part of the text."""
    return [t for t in map(_token, TOKEN.finditer(q or "")) if t]


def _lex(q: str) -> list:
    """The search as tokens, with "(" (or "-(", a group left out), ")" and OR between them. A bracket opens a group only
    at the start of a word, and closes one only when one is open (so lora:"char (v2)" and a word like v2) stay as they are)."""
    out, i, depth, q = [], 0, 0, q or ""
    while i < len(q):
        if q[i].isspace():
            i += 1
        elif q[i] == "(" or q.startswith("-(", i):
            neg = q[i] == "-"
            out.append(("(", neg))
            depth += 1
            i += 2 if neg else 1
        elif q[i] == ")" and depth:
            out.append((")",))
            depth -= 1
            i += 1
        else:
            m = TOKEN.match(q, i)
            i = m.end()
            bare = m.group(4)
            close = 0
            if bare and depth and bare.endswith(")"):  # lora:x) - the ) that closes a group, not part of the name
                extra = bare.count(")") - bare.count("(")
                close = min(len(bare) - len(bare.rstrip(")")), max(extra, 0), depth)
                if close:
                    i -= close
            t = _token(m)
            if t and close:
                t = (t[0], t[1][:-close]) if t[1][:-close] or t[0] else None
            if t == (None, "OR"):
                out.append(("OR",))
            elif t:
                out.append(("t", t))
    return out


def _parse(items: list):
    """-> ("or", [alternatives]) / ("and", [tokens and groups]) / ("not", group): AND binds closer than OR."""
    pos = 0

    def expr():
        nonlocal pos
        alts = [seq()]
        while pos < len(items) and items[pos][0] == "OR":
            pos += 1
            alts.append(seq())
        alts = [a for a in alts if a[1]] or alts[:1]  # (an OR with nothing on one side: the other side)
        return alts[0] if len(alts) == 1 else ("or", alts)

    def seq():
        nonlocal pos
        parts = []
        while pos < len(items) and items[pos][0] not in ("OR", ")"):
            it = items[pos]
            pos += 1
            if it[0] == "(":
                g = expr()
                if pos < len(items) and items[pos][0] == ")":
                    pos += 1
                parts.append(("not", g) if it[1] else g)
            else:
                parts.append(it[1])
        return ("and", parts)

    return expr()


def build(q: str, db=None, _depth: int = 0) -> tuple[list[str], list]:
    """-> (SQL conditions on files f, their parameters). Each filter picks its files with one indexed lookup
    (f.id IN (...)), never a lookup per file, so they stay quick on a big library. Without `db` (tests of the
    grammar) names aren't resolved and matching uses LIKE. Brackets and OR (search grouped) are worked out
    here; a plain search is the filters one after another, as it always was. Each line is a search of its own."""
    lines = [x for x in (q or "").split("\n") if x.strip()]
    if len(lines) > 1:
        parts = [build(x, db, _depth) for x in lines]
        return [w for where, _ in parts for w in where], [a for _, args in parts for a in args]
    items = _lex(q)
    if all(it[0] == "t" for it in items):
        return _flat([it[1] for it in items], db, _depth)
    sql, args = _node(_parse(items), db, _depth)
    # (in brackets: the view's own conditions - its folder, not in the Trash - are joined to it with AND, which an OR
    # left bare would let its other side out of)
    return ([f"({sql})"] if sql else []), args


def _node(n, db, depth) -> tuple[str | None, list]:
    """A part of a grouped search as one condition (None: it picks everything)."""
    kind, parts = n
    if kind == "not":
        sql, args = _node(parts, db, depth)
        return (f"({sql}) IS NOT TRUE" if sql else "0"), args  # (not NOT: a picture has no duration, and NOT unknown is unknown)
    if kind == "or":
        sqls, args = [], []
        for p in parts:
            s, a = _node(p, db, depth)
            if s is None:
                return None, []  # (one side picks everything: so does the whole)
            sqls.append(f"({s})")
            args += a
        return " OR ".join(sqls), args
    where, args = _flat([p for p in parts if isinstance(p[1], str)], db, depth)  # (a token's value is text; a group's isn't)
    for p in parts:
        if not isinstance(p[1], str):
            s, a = _node(p, db, depth)
            if s:
                where.append(f"({s})")
                args += a
    return (" AND ".join(where) if where else None), args


def _terms(words: list[str]) -> tuple[list[str], list[str]]:
    """FTS5 terms, (wanted, left out): each word or phrase quoted (so nothing in it is FTS syntax), words as prefixes."""
    want, out = [], []
    for w in words:
        neg = w.startswith("-") and len(w) > 1
        w = (w[1:] if neg else w).replace('"', "").replace("\x00", "").strip()  # (a NUL ends FTS5's string early)
        if w:
            (out if neg else want).append(f'"{w}"' + ("" if " " in w else "*"))
    return want, out


def _range(v: str):
    v = v.strip()
    big = 2 ** 63 - 1
    m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", v)
    if m:
        return ">= ? AND {col} <=", [min(int(m.group(1)), big), min(int(m.group(2)), big)]
    m = re.fullmatch(r"(>=|<=|>|<|=)?\s*(\d+)", v)
    if not m:
        return None
    return (m.group(1) or "="), [min(int(m.group(2)), big)]


def _names(db, kinds: tuple) -> list[str]:
    """Every model name of these kinds (a few hundred at most), so a filter becomes an exact, indexed lookup."""
    def load():
        with db.read() as c:
            return [r[0] for r in c.execute(f"SELECT DISTINCT name FROM uses WHERE kind IN ({','.join('?' * len(kinds))})", kinds)]
    return db.cached(("names", kinds), load)


def _characters(db, name: str) -> list[int]:
    """The characters called this (or with it as an alias)."""
    def load():
        with db.read() as c:
            return [(r[0], r[1], r[2]) for r in c.execute("SELECT id, name, aliases FROM characters")]
    from .characters import same_name  # (its words in any order)
    out = []
    import json
    for cid, n, aliases in db.cached(("characters",), load):
        if same_name(n, name) or any(same_name(a, name) for a in json.loads(aliases or "[]")):
            out.append(cid)
    return out


def _artists(db, name: str) -> list[int]:
    """The artists called this (or with it as another name; case, spaces, _ and - alike)."""
    from .characters import norm
    from .credits import name_map

    def load():
        with db.read() as c:
            return name_map(c)
    got = db.cached(("artist-names",), load).get(norm(name))
    return [got] if got else []


def _site(v: str) -> str:
    """site:Pixiv, site:twitter, site:yande.re -> the site as it's stored."""
    from .credits import SITES
    low = v.strip().lower()
    by_name = {n.lower(): k for k, n in SITES.items()}
    return {"twitter": "x", "twitter.com": "x", "x.com": "x", "da": "deviantart", "bsky": "bluesky", "fa": "furaffinity"}.get(low) or by_name.get(low) or low


def _loose(name: str) -> str:
    """A model name to compare: lower case, with spaces, underscores and dashes alike."""
    return re.sub(r"[\s_\-]+", " ", name.lower()).strip()


def _in(values: list) -> str:
    return ",".join("?" * len(values))


# text filters: where the text is ({cond} on {col})
TEXT = {"name": "{cond}", "dir": "{cond}",
        "note": "f.id IN (SELECT file_id FROM file_notes WHERE {cond})",
        "url": "f.id IN (SELECT file_id FROM credits WHERE {cond})",
        "prompt": "f.id IN (SELECT file_id FROM generations WHERE {cond})",
        "negative": "f.id IN (SELECT file_id FROM generations WHERE {cond})"}
TEXT_COL = {"name": "f.name", "dir": "substr(f.rel, 1, length(f.rel) - length(f.name) - 1)",  # (the folder it's in, inside the library folder)
            "note": "note", "url": "url", "prompt": "positive", "negative": "negative"}
NUMBERS = {"width": ("f.width", 1), "height": ("f.height", 1), "filesize": ("f.size", 1 << 20), "duration": ("f.duration", 1)}
DATES = {"created": "f.shot", "modified": "f.mtime", "imported": "f.first_seen"}  # (created: the date it's shown by - taken, or else modified)
_RATIO = "f.width * 1.0 / f.height"
SHAPES = {"square": f"{_RATIO} BETWEEN 0.95 AND 1.0527", "landscape": f"{_RATIO} > 1.0527", "portrait": f"{_RATIO} < 0.95",
          "wide": f"{_RATIO} >= 2", "panorama": f"{_RATIO} >= 2", "tall": f"{_RATIO} <= 0.5"}


@functools.lru_cache(256)
def pattern(p: str):
    """A regex as typed (any case), or None when it isn't one."""
    try:
        return re.compile(p, re.I)
    except (re.error, RecursionError, OverflowError):
        return None


def regexp(p, s) -> int:
    """SQLite's REGEXP (db.py gives every connection it)."""
    r = pattern(p) if isinstance(p, str) else None
    return 1 if r is not None and isinstance(s, str) and r.search(s) else 0


def _text(v: str) -> tuple[str, list]:
    """name:dusk (holds it), name:INK-* (begins so), name:*-v2 (ends so), name:=cat.png (is it), name:/^ink-\\d+/ (a regex):
    -> (a condition on {col}, its parameters). Any case."""
    v = v.strip()
    if len(v) > 2 and v.startswith("/") and v.endswith("/"):
        return ("{col} REGEXP ?", [v[1:-1]]) if pattern(v[1:-1]) else ("0", [])
    col, v = _folded("{col}", v)
    if len(v) > 1 and v.startswith("="):
        return f"{col} = ? COLLATE NOCASE", [v[1:]]
    if "*" in v:
        return f"{col} LIKE ? ESCAPE '\\'", ["%".join(_like(p) for p in v.split("*"))]
    return f"{col} LIKE ? ESCAPE '\\'", [f"%{_like(v)}%"]


def fold(s):
    """Text with its capitals (É, П) and the ways an accent can be written made alike (db.py gives every connection it)."""
    return unicodedata.normalize("NFC", s).casefold() if isinstance(s, str) else s


def _folded(col: str, v: str) -> tuple[str, str]:
    """The column and the text to compare. SQLite ignores the case of A-Z only: past those, both are folded first
    (not always: it's a call back here for every file)."""
    return (col, v) if v.isascii() else (f"fold({col})", fold(v))


# Chinese, Japanese and Thai don't put spaces between words: the word index has a whole sentence as one word
_UNSPACED = re.compile("[\u0e00-\u0eff\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003ffff]")


def _is_tag(db, name: str) -> bool:
    """Is there a tag of exactly this name (5*), rather than ones beginning so?"""
    col, v = _folded("name", name)
    with db.read() as c:
        return c.execute(f"SELECT 1 FROM tags WHERE {col} = ? COLLATE NOCASE", (v,)).fetchone() is not None


def _when(v: str):
    """created:2026-10 (that month), >=2026-10-01 (from that day), <2026-10-01 (before it), 7d, 2026-10-01..2026-10-23
    (the two days and those between) -> [start, end) as timestamps, or None."""
    v, big = v.strip().lower(), 1e18
    m = re.fullmatch(r"(.+?)\.\.(.+)", v)
    if m:
        a, b = _date_span(m.group(1)), _date_span(m.group(2))
        return [a[0], b[1]] if a and b and a[0] < b[1] else None
    m = re.fullmatch(r"(>=|<=|>|<)(.+)", v)
    if m:
        s = _date_span(m.group(2))
        return s and {">=": [s[0], big], ">": [s[1], big], "<": [-big, s[0]], "<=": [-big, s[1]]}[m.group(1)]
    return _date_span(v)


def album_name(name, cut: bool = True) -> str:
    """An album's name with its nesting written one way: "Trips/Coast" and "Trips /Coast" are "Trips / Coast" (in Trips).
    Within 100 letters (never ending in a /), and with ' for " (a search quotes names with "). cut=False, for a name
    you typed: one too long is refused rather than cut short without a word."""
    tidy = lambda s: " / ".join(p.strip() for p in s.split("/") if p.strip())
    out = tidy(str(name or "").replace('"', "'"))
    if len(out) > 100 and not cut:
        raise ValueError(f"That name is too long: {len(out)} letters, with the albums it's in (100 at most).")
    return tidy(out[:100]) if len(out) > 100 else out


TAG_FILTER = re.compile(r'(-?tag:)(?:"([^"]*)"?|([^\s()"]+(?:\([^\s()"]*\)[^\s()"]*)*))', re.I)
ALBUM_FILTER = re.compile(r'(-?album:)(?:"([^"]*)"?|(\S+))', re.I)


def _outside(rx):
    # (a quotation mark opens them only where a word begins, as in the search itself: 24" and foo"bar don't)
    return re.compile(rx.pattern + r'|(?:(?<![^\s(:])|(?<=\s-)|(?<=^-)|(?<=\(-))"[^"]*"?', re.I)  # (words in quotes are passed over: note:"see tag:dusk here" looks for no tag)


_OUTSIDE = {rx: _outside(rx) for rx in (TAG_FILTER, ALBUM_FILTER)}


def filters(rx, q: str) -> list:
    """The tag: (or album:) filters of a search, as matches of TAG_FILTER (or ALBUM_FILTER)."""
    return [m for m in _OUTSIDE[rx].finditer(q) if m.group(1)]


def swap(rx, fn, q: str) -> str:
    """The search with each of those filters through fn(match)."""
    return _OUTSIDE[rx].sub(lambda m: fn(m) if m.group(1) else m.group(0), q)


def _albums_under(db, name: str) -> tuple[list[int], list[str]]:
    """The albums a name covers: it, and every album inside it -> (ids of albums of files put in them, smart albums' searches)."""
    def load():
        with db.read() as c:
            return [(r[0], album_name(r[1]).casefold(), r[2]) for r in c.execute("SELECT id, name, query FROM albums")]
    key = album_name(name).casefold()
    under = [a for a in db.cached(("albums-named",), load) if key and (a[1] == key or a[1].startswith(key + " / "))]
    return [a[0] for a in under if a[2] is None], [a[2] for a in under if a[2] is not None]


def _smart(db, name: str) -> str | None:
    """A smart album's search (None: an album of files you put in it, or none of that name)."""
    def load():
        with db.read() as c:
            return {r[0].lower(): r[1] for r in c.execute("SELECT name, query FROM albums WHERE query IS NOT NULL")}
    return db.cached(("smart-albums",), load).get(name.strip().lower())


def _flat(toks: list, db=None, _depth: int = 0) -> tuple[list[str], list]:
    """Filters and words one after another (all of them): -> (SQL conditions, their parameters)."""
    where, args, words, neg_words = [], [], [], []
    for key, v in toks:
        if key and not v.strip():
            continue  # "lora:" being typed: no filter yet
        if key and key.startswith("-"):  # -tag:x: everything but what tag:x picks
            w, a = build(f'{key[1:]}:"{v}"' if " " in v else f"{key[1:]}:{v}", db, _depth)
            if w:
                where.append(f"({' AND '.join(w)}) IS NOT TRUE")  # (a file with no value there isn't one of them)
                args += a
            continue
        if key is None:
            words.append(v)
        elif key in ("model", "lora", "vae"):
            kinds = {"model": ("checkpoint", "unet"), "lora": ("lora",), "vae": ("vae",)}[key]
            strength = ""
            if key == "lora" and "@" in v:  # lora:name@0.6-0.8: used at that strength (but the @ may be the name's own: style@v1)
                name, _, sv = v.rpartition("@")
                r = _frange(sv)
                if r and not (db is not None and any(_loose(v) == _loose(n) for n in _names(db, kinds))):
                    v, strength = name, " AND strength BETWEEN ? AND ?"
                else:
                    r = None
            if db is None:
                where.append(f"f.id IN (SELECT file_id FROM uses WHERE kind IN ({_in(kinds)}) AND name LIKE ? ESCAPE '\\'{strength})")
                args += [*kinds, f"%{_like(v)}%", *(r if strength else ())]
                continue
            low = _loose(v)
            hits = [n for n in _names(db, kinds) if low in _loose(n)]
            if not hits:
                where.append("0")
                continue
            where.append(f"f.id IN (SELECT file_id FROM uses WHERE kind IN ({_in(kinds)}) AND name IN ({_in(hits)}){strength})")
            args += [*kinds, *hits, *(r if strength else [])]
        elif key == "strength":  # any LoRA at that strength
            r = _frange(v)
            if not r:
                where.append("0")
                continue
            where.append("f.id IN (SELECT file_id FROM uses WHERE kind = 'lora' AND strength BETWEEN ? AND ?)")
            args += r
        elif key == "date":
            span = _date_span(v)
            if not span:
                where.append("0")
                continue
            where.append("f.shot >= ? AND f.shot < ?")
            args += span
        elif key in ("character", "review"):
            states = ("auto", "confirmed") if key == "character" else ("review",)
            ids = _characters(db, v) if db is not None else None
            if ids is None:
                where.append(f"f.id IN (SELECT fc.file_id FROM file_characters fc JOIN characters ch ON ch.id=fc.character_id"
                             f" WHERE fc.state IN ({_in(states)}) AND ch.name = ? COLLATE NOCASE)")
                args += [*states, v]
            elif not ids:
                where.append("0")
            else:
                where.append(f"f.id IN (SELECT file_id FROM file_characters WHERE character_id IN ({_in(ids)}) AND state IN ({_in(states)}))")
                args += [*ids, *states]
        elif key == "artist":
            if db is None:
                where.append("f.artist_id IS NOT NULL AND f.artist_id IN (SELECT id FROM artists WHERE name = ? COLLATE NOCASE)")
                args.append(v)
                continue
            ids = _artists(db, v)
            if not ids:
                where.append("0")
                continue
            where.append(f"f.artist_id IS NOT NULL AND f.artist_id IN ({_in(ids)})")  # (so -artist:x keeps the files with no artist)
            args += ids
        elif key == "site":  # where it's from as its details show it (not a source you, or a better one, overrode)
            where.append("f.site IS NOT NULL AND f.site = ?")  # (so -site:x keeps the files with no source)
            args.append(_site(v))
        elif key in ("color", "colour"):
            from . import colors
            cond = colors.condition(v)
            if not cond:
                where.append("0")
                continue
            where.append(cond[0])
            args += cond[1]
        elif key == "album" and db is not None:  # it and the albums inside it; a smart one: what its search finds
            ids, smart = _albums_under(db, v)
            if smart and _depth > 4:  # a smart album whose search names itself (or one that does): nothing, rather than forever
                where.append("0")
                continue
            parts = []
            if ids:
                parts.append(f"f.id IN (SELECT file_id FROM album_files WHERE removed=0 AND album_id IN ({_in(ids)}))")
                args += ids
            for sq in smart:
                w, a = build(sq, db, _depth + 1)
                parts.append("(" + " AND ".join(w) + ")" if w else "1")
                args += a
            where.append("(" + " OR ".join(parts) + ")" if parts else "0")
        elif key == "path":  # a subfolder (rel paths use /), with the folders inside it
            p = "/".join(x.strip() for x in v.replace("\\", "/").split("/") if x.strip())
            if p:
                col, p = _folded("f.rel", p)
                where.append(f"{col} LIKE ? ESCAPE '\\'")
                args.append(f"{_like(p)}/%")
        elif key == "album":
            where.append("f.id IN (SELECT af.file_id FROM album_files af JOIN albums al ON al.id=af.album_id WHERE af.removed=0 AND al.name = ? COLLATE NOCASE)")
            args.append(v)
        elif key in TEXT:  # name:INK-*, note:=x, url:pixiv, prompt:/regex/...
            cond, a = _text(v)
            where.append(TEXT[key].format(cond=cond.format(col=TEXT_COL[key])))
            args += a
        elif key in NUMBERS:
            col, scale = NUMBERS[key]
            r = _frange(v[:-2] if key == "filesize" and v.lower().rstrip().endswith(("kb", "mb", "gb")) else v)
            if not r:
                where.append("0")
                continue
            if key == "filesize":  # (megabytes, unless it says kb or gb)
                scale = {"kb": 1 << 10, "gb": 1 << 30}.get(v.lower().strip()[-2:], 1 << 20)
            where.append(f"{col} BETWEEN ? AND ?")
            args += [r[0] * scale, r[1] * scale]
        elif key == "shape":
            cond = SHAPES.get(v.strip().lower())
            where.append(f"f.width > 0 AND f.height > 0 AND ({cond})" if cond else "0")
        elif key in DATES:
            span = _when(v)
            if span is None:
                where.append("0")
                continue
            where.append(f"{DATES[key]} >= ? AND {DATES[key]} < ?")
            args += span
        elif key == "tag" and "*" in v and not (db is not None and _is_tag(db, v)):  # tag:dusk*: the tags beginning so (*dusk, *dusk*: ending, holding)
            col, v = _folded("t.name", v)
            where.append(f"f.id IN (SELECT ft.file_id FROM file_tags ft JOIN tags t ON t.id=ft.tag_id WHERE ft.removed=0 AND {col} LIKE ? ESCAPE '\\')")
            args.append("%".join(_like(p) for p in v.split("*")))
        elif key == "tag":
            col, v = _folded("t.name", v)
            # (a search quotes a name with ", so one with those in it is looked for without them)
            where.append(f"f.id IN (SELECT ft.file_id FROM file_tags ft WHERE ft.removed=0 AND ft.tag_id IN (SELECT t.id FROM tags t WHERE {col} = ? COLLATE NOCASE"
                         f" UNION SELECT t.id FROM tags t WHERE instr(t.name, '\"') AND replace({col}, '\"', '') = ? COLLATE NOCASE))")
            args += [v, v]
        elif key == "rating":
            if v.strip() in ("0", "none"):
                where.append("f.id NOT IN (SELECT file_id FROM marks WHERE rating > 0)")
                continue
            r = _range(v if any(ch in v for ch in "<>=-") else f">={v}")
            if r:
                op, vals = r
                if len(vals) == 2:
                    where.append("f.id IN (SELECT file_id FROM marks WHERE rating >= ? AND rating <= ?)")
                else:
                    where.append(f"f.id IN (SELECT file_id FROM marks WHERE rating {op} ?)")
                args += vals
            else:
                where.append("0")
        elif key == "is":
            v = v.lower()
            if v in ("fav", "favorite", "favourite"):
                where.append("f.id IN (SELECT file_id FROM marks WHERE favorite = 1)")
            elif v in ("picked", "pick", "rejected", "reject"):  # culling (the viewer's up and down arrows)
                where.append("f.id IN (SELECT file_id FROM flags WHERE flag = ?)")
                args.append(1 if v.startswith("pick") else -1)
            elif v in ("unflagged", "unculled"):
                where.append("f.id NOT IN (SELECT file_id FROM flags)")
            elif v in ("image", "video"):
                where.append("f.kind = ?")
                args.append(v)
            elif v in ("ai", "photo", "illustration", "photos", "illustrations", "generated"):  # what each file is (library.FILE_IS)
                from .library import FILE_IS
                where.append("(" + FILE_IS[{"photos": "photo", "illustrations": "illustration", "generated": "ai"}.get(v, v)] + ")")
            elif v == "rated":
                where.append("f.id IN (SELECT file_id FROM marks WHERE rating > 0)")
            elif v == "review":
                where.append("f.id IN (SELECT file_id FROM file_characters WHERE state = 'review')")
            else:
                where.append("0")  # is:something it doesn't know: nothing, rather than everything
        elif key in ("has", "no"):
            v = v.lower()
            cond = {"prompt": "f.id IN (SELECT file_id FROM generations WHERE COALESCE(positive, '') <> '')",
                    "workflow": "f.id IN (SELECT file_id FROM generations WHERE workflow IS NOT NULL)",
                    "meta": "f.meta = 1", "data": "f.meta = 1",
                    "tags": "f.id IN (SELECT file_id FROM file_tags WHERE removed = 0)",
                    "lora": "f.id IN (SELECT file_id FROM uses WHERE kind = 'lora')",
                    "artist": "f.artist_id IS NOT NULL",
                    "source": "f.site IS NOT NULL",
                    "note": "f.id IN (SELECT file_id FROM file_notes WHERE note <> '')",
                    "url": "f.id IN (SELECT file_id FROM credits WHERE COALESCE(url, '') <> '')",
                    "album": "f.id IN (SELECT file_id FROM album_files WHERE removed = 0)",
                    "negative": "f.id IN (SELECT file_id FROM generations WHERE COALESCE(negative, '') <> '')"}.get(v)
            if cond:
                where.append(cond if key == "has" else f"NOT ({cond})")
            else:
                where.append("0")
        elif key in ("sampler", "scheduler"):
            if v.endswith("*"):
                where.append(f"f.id IN (SELECT file_id FROM generations WHERE {key} LIKE ? ESCAPE '\\')")
                args.append(f"{_like(v[:-1])}%")
            else:
                where.append(f"f.id IN (SELECT file_id FROM generations WHERE {key} = ? COLLATE NOCASE)")
                args.append(v)
        elif key == "cfg":
            try:
                cfg = float(v)
                span = [cfg - 0.001, cfg + 0.001]
            except ValueError:
                span = _frange(v)  # cfg:5-7, cfg:>=6
            if not span:
                where.append("0")
                continue
            where.append("f.id IN (SELECT file_id FROM generations WHERE cfg BETWEEN ? AND ?)")
            args += span
        elif key == "size":
            m = re.fullmatch(r"(\d+)\s*[x×*]\s*(\d+)", v.strip().lower())
            if m:
                where.append("f.width = ? AND f.height = ?")
                args += [min(int(m.group(1)), 2 ** 31), min(int(m.group(2)), 2 ** 31)]
            else:
                where.append("0")
        elif key in ("after", "before", "on"):  # a day, or anything date: takes (yesterday, 7d, 2026-10)
            span = _date_span(v)
            if span is None:
                where.append("0")
            elif key == "after":
                where.append("f.shot >= ?")
                args.append(span[0])
            elif key == "before":
                where.append("f.shot < ?")
                args.append(span[0])
            else:
                where.append("f.shot >= ? AND f.shot < ?")
                args += span
        elif key in ("seed", "steps"):
            r = _range(v)
            if r:
                op, vals = r
                sql = f"{key} >= ? AND {key} <= ?" if len(vals) == 2 else f"{key} {op} ?"
                where.append(f"f.id IN (SELECT file_id FROM generations WHERE {sql})")
                args += vals
            else:
                where.append("0")
        elif key == "neg":
            neg_words.append(v)
        elif key == "stack":  # stack:<id>: the batch that file is in (stacks.py), or the file alone
            vid = v.strip().lstrip("#")
            if vid.isdigit():
                where.append("f.id IN (SELECT file_id FROM stacks WHERE top=(SELECT COALESCE((SELECT top FROM stacks WHERE file_id=?), ?)) UNION SELECT ?)")
                args += [int(vid)] * 3
            else:
                where.append("0")
        elif key == "similar":  # similar:<id>: the pictures that look most like it (similar.py)
            from . import similar
            found = similar.ids_arg(db, v) if db is not None else None
            if found is None:
                where.append("0")
            else:
                where.append("f.id IN (SELECT value FROM json_each(?))")
                args.append(found)
        elif key == "ext":
            ext = "." + v.lower().lstrip(".")
            same = next((x for x in ((".jpg", ".jpeg"), (".tif", ".tiff")) if ext in x), (ext,))  # (one kind, written two ways)
            where.append(f"f.ext IN ({', '.join('?' * len(same))})")
            args += same
    for words_, col, cols in ((words, "{name prompt models tags}", ("name", "prompt", "models", "tags")), (neg_words, "negative", ("negative",))):
        for w in [w for w in words_ if _UNSPACED.search(w)]:  # looked for anywhere in the text, not as a word of it
            words_ = [x for x in words_ if x is not w]
            neg = w.startswith("-") and len(w) > 1
            where.append(f"f.id {'NOT ' if neg else ''}IN (SELECT rowid FROM search WHERE {' OR '.join(f'{x} LIKE ?' for x in cols)})".replace(
                "LIKE ?", "LIKE ? ESCAPE '\\'"))
            args += [f"%{_like(w[1:] if neg else w)}%"] * len(cols)
        want, out = _terms(words_)
        if want:
            where.append("f.id IN (SELECT rowid FROM search WHERE search MATCH ?)")
            args.append(f"{col} : ({' '.join(want)})")
        elif any(not w.startswith("-") for w in words_):
            where.append("0")  # only punctuation: nothing matches, rather than everything
        if out:  # -fog: whatever has none of these
            where.append("f.id NOT IN (SELECT rowid FROM search WHERE search MATCH ?)")
            args.append(f"{col} : ({' OR '.join(out)})")
    return where, args


# what a filter takes, for one whose value can't be read (unclear)
_DAY = "a day (2026-10-05), a month (2026-10), yesterday or 7d"
_NUMBER = "a number, a range (512-1024) or >= and <="
TAKES = {"rating": "0 to 5, a range (3-5) or >= and <=",
         "is": "fav, picked, rejected, unflagged, rated, review, image, video, ai, photo or illustration",
         **dict.fromkeys(("has", "no"), "prompt, negative, workflow, data, tags, lora, artist, source, url, note or album"),
         "cfg": _NUMBER, "seed": _NUMBER, "steps": _NUMBER, "width": _NUMBER, "height": _NUMBER, "duration": "seconds: " + _NUMBER,
         "filesize": "megabytes (5), >=500kb or 1gb", "strength": "0.8, a range (0.6-0.8) or >= and <=",
         "lora": "a name, or a name and its strength (name@0.6-0.8)", "size": "width x height (1024x1536)",
         "shape": ", ".join(list(SHAPES)[:-1]) + f" or {list(SHAPES)[-1]}",
         **dict.fromkeys(("color", "colour"), "a colour's name (red, cyan) or #ff8800"),
         **dict.fromkeys(("date", "on", "before", "after", "created", "modified", "imported"), _DAY)}


def unclear(q: str) -> list[str]:
    """The parts of a search that say nothing the Gallery can look for (rating:abc), or that look like a filter it hasn't
    got (modle:x, looked for as words): each as a sentence, for a search that found nothing."""
    out = []
    for key, v in (it[1] for line in (q or "").split("\n") for it in _lex(line) if it[0] == "t"):
        if key is None:
            m = re.fullmatch(r"-?(\w+):(?!//)(\S+)", v)
            near = m and difflib.get_close_matches(m.group(1).lower(), sorted(KEYS), 1, 0.7)
            if near:
                out.append(f"There's no filter called {m.group(1)}. Did you mean {near[0]}:{m.group(2)}?")
            continue
        name = key.lstrip("-")
        # (a LoRA's @ that isn't a strength is looked for as part of its name)
        odd = name == "lora" and "@" in v and not _frange(v.rpartition("@")[2])
        if name in TAKES and v.strip() and (odd or _flat([(name, v)])[0] == ["0"]):
            out.append(f"{name}:{v} isn't something to look for: {name} takes {TAKES[name]}.")
    return list(dict.fromkeys(out))


def _frange(v: str):
    """'0.6-0.8', '>=0.7', '<0.5', '0.7' (give or take 0.005) -> [low, high]."""
    v = v.strip().replace(" ", "")
    num = r"-?\d+(?:\.\d+)?"
    m = re.fullmatch(f"({num})-({num})", v)
    if m:
        lo, hi = sorted((float(m.group(1)), float(m.group(2))))
        return [lo - 1e-9, hi + 1e-9]
    m = re.fullmatch(f"(>=|<=|>|<|=)?({num})", v)
    if not m:
        return None
    x, op = float(m.group(2)), m.group(1) or "="
    return {"=": [x - 0.005, x + 0.005], ">=": [x - 1e-9, 1e9], ">": [x + 1e-9, 1e9], "<=": [-1e9, x + 1e-9], "<": [-1e9, x - 1e-9]}[op]


def _date_span(v: str):
    """date:today / yesterday / 7d / 30d / 2026 / 2026-10 / 2026-10-23 -> [start, end) as timestamps, in local time."""
    try:
        return _span(v.strip().lower())
    except (OverflowError, ValueError):  # date:0000-01, date:9999-12, date:99999d: no such days
        return None


def _span(v: str):
    today = datetime.date.today()
    start = lambda d: time.mktime((d.year, d.month, d.day, 0, 0, 0, 0, 0, -1))  # noqa: E731
    if v == "today":
        return [start(today), start(today + datetime.timedelta(days=1))]
    if v == "yesterday":
        return [start(today - datetime.timedelta(days=1)), start(today)]
    m = re.fullmatch(r"(\d{1,4})d", v)
    if m:  # the last N days, today included
        return [start(today - datetime.timedelta(days=int(m.group(1)) - 1)), start(today + datetime.timedelta(days=1))]
    if re.fullmatch(r"\d{4}", v):
        return [start(datetime.date(int(v), 1, 1)), start(datetime.date(int(v) + 1, 1, 1))]
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", v)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if not 1 <= mo <= 12:
            return None
        nxt = datetime.date(y + (mo == 12), mo % 12 + 1, 1)
        return [start(datetime.date(y, mo, 1)), start(nxt)]
    d = _day(v)
    return [d, _day(v, 1)] if d is not None else None


def _day(v: str, plus: int = 0) -> float | None:
    """'2026-10-23' -> the start of that day (plus some days) in local time, as a timestamp."""
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", v.strip())
    if not m:
        return None
    try:
        d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))) + datetime.timedelta(days=plus)
        return time.mktime((d.year, d.month, d.day, 0, 0, 0, 0, 0, -1))
    except (OverflowError, ValueError):  # 2026-13-45 is no day
        return None


def _like(v: str) -> str:
    return v.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def similar_to(q: str) -> int | None:
    """The file a search's similar:<id> is about, when it has one (not inside brackets or negated): its results
    are listed most alike first."""
    for key, v in tokens(q or ""):
        if key == "similar" and v.strip().lstrip("#").isdigit():
            return int(v.strip().lstrip("#"))
    return None
