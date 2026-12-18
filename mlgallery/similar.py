"""Find visually similar: the pictures that look most like one, by what the index already has of each, its look
(thumbs.look: its colours as a 4 x 4 grid, so how it's laid out and in what colours) and its fingerprint
(thumbs.phash: the same picture saved again lands within a few bits), so nothing is read from the files.
`similar:<id>` in the search; the grid lists them most alike first.

The score is the average difference between the two looks, cell by cell (0 the same, 255 the most unlike), a
little more for each fingerprint bit that differs: the same picture saved again comes first, then the ones laid out
alike in like colours. Only pictures within LOOSE are listed, LIMIT at the most. Comparing one with every other is
pure Python, about a third of a second at 250,000 pictures, and kept until the index changes."""
from __future__ import annotations

import json
import operator

LIMIT = 200    # pictures listed at the most
LOOSE = 16.0   # the score past which pictures aren't alike enough to list
BIT = 0.15     # what each differing fingerprint bit adds (64 of them: about 10 at the most)
FLAT = ("0000000000000000", "ffffffffffffffff")  # all one tone: those fingerprints say nothing


def _hash(h) -> int | None:
    if not h or h in FLAT:
        return None
    try:
        return int(h, 16)
    except ValueError:
        return None


def _signatures(c) -> tuple[list[int], list[bytes], list[int | None]]:
    """Every picture's id, look and fingerprint (as an int, None when it says nothing)."""
    ids, looks, hashes = [], [], []
    for fid, lk, h in c.execute("SELECT id, look, phash FROM files WHERE missing=0 AND look IS NOT NULL"):
        if len(lk) != 48:
            continue
        ids.append(fid)
        looks.append(bytes(lk))
        hashes.append(_hash(h))
    return ids, looks, hashes


def signatures(db):
    """(after a change to the index the last ones are used while fresh ones are made in the background, so rating a
    picture doesn't wait for them)"""
    def load():
        with db.read() as c:
            return _signatures(c)
    return db.cached_lazy(("similar-signatures",), load)[0]


def score(look1: bytes, look2: bytes, h1: int | None = None, h2: int | None = None) -> float:
    s = sum(map(abs, map(operator.sub, look1, look2))) / 48
    if h1 is not None and h2 is not None:
        s += BIT * (h1 ^ h2).bit_count()
    return s


def find(db, fid: int, limit: int = LIMIT) -> list[int]:
    """The pictures most like this one, most alike first, itself first of all; [] when it has no look yet."""
    fid = int(fid)

    def run():
        with db.read() as c:  # (this one's own, fresh: the others' may be a moment old)
            row = c.execute("SELECT look, phash FROM files WHERE id=? AND missing=0", (fid,)).fetchone()
        if not row or not row[0] or len(row[0]) != 48:
            return []
        me, mine = bytes(row[0]), _hash(row[1])
        ids, looks, hashes = signatures(db)
        sub, cut = operator.sub, LOOSE * 48
        near = []
        for i, lk, h in zip(ids, looks, hashes):
            d = sum(map(abs, map(sub, me, lk)))
            if d > cut or i == fid:
                continue
            s = d / 48 + (BIT * (mine ^ h).bit_count() if mine is not None and h is not None else 0)
            if s <= LOOSE:
                near.append((s, i))
        near.sort()
        return [fid, *(i for _, i in near[: max(0, int(limit) - 1)])]
    return db.cached(("similar", fid, int(limit)), run)


def ids_arg(db, value: str) -> str | None:
    """similar:<id> -> the ids it finds, as the JSON list the search's condition reads (None: not an id)."""
    v = value.strip().lstrip("#")
    if not v.isdigit():
        return None
    return json.dumps(find(db, int(v)))
