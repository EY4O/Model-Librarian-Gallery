"""The index: one SQLite file (WAL, so the grid reads while a scan writes). Rebuilt from your media if lost.

Writes are serialised by one lock, reads run alongside them, each on a connection of its own for as long as it lasts.
The connections are kept a few seconds and used again: opening one took longer than most of what's asked. The schema grows by numbered migrations (PRAGMA user_version).
"""
from __future__ import annotations

import contextvars
import functools
import os
import sqlite3
import threading
import time
import weakref
from contextlib import contextmanager

MIGRATIONS = [
    # 1: folders you added, and the media files found in them
    """
    CREATE TABLE folders (
        id INTEGER PRIMARY KEY,
        path TEXT NOT NULL UNIQUE,
        added REAL NOT NULL,
        last_scan REAL,
        online INTEGER NOT NULL DEFAULT 1,
        file_count INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE files (
        id INTEGER PRIMARY KEY,
        folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
        rel TEXT NOT NULL,              -- path inside the folder, with forward slashes
        name TEXT NOT NULL,
        ext TEXT NOT NULL,
        kind TEXT NOT NULL,             -- image | video
        size INTEGER NOT NULL,
        mtime REAL NOT NULL,
        fp TEXT,                        -- quick fingerprint: size + first and last 64 KB
        width INTEGER,
        height INTEGER,
        duration REAL,
        first_seen REAL NOT NULL,
        last_seen REAL NOT NULL,
        missing INTEGER NOT NULL DEFAULT 0,
        thumb INTEGER NOT NULL DEFAULT 0, -- 0 not made yet, 1 made, -1 couldn't be made, -2 needs ffmpeg
        UNIQUE (folder_id, rel)
    );
    CREATE INDEX files_mtime ON files (missing, mtime DESC);
    CREATE INDEX files_fp ON files (fp);
    CREATE INDEX files_thumb_todo ON files (thumb, mtime DESC) WHERE thumb = 0;
    """,
    # 2: what made each file, the models it used, your own marks and tags, what you viewed, and search
    """
    ALTER TABLE files ADD COLUMN meta INTEGER NOT NULL DEFAULT 0;  -- 0 not read yet, 1 has generation data, 2 none, -1 unreadable
    CREATE INDEX files_meta_todo ON files (meta, mtime DESC) WHERE meta = 0;
    CREATE TABLE generations (
        file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
        source TEXT,                    -- comfyui, a1111, novelai, ...
        positive TEXT, negative TEXT,
        seed INTEGER, steps INTEGER, cfg REAL, sampler TEXT, scheduler TEXT,
        width INTEGER, height INTEGER, denoise REAL, clip_skip INTEGER,
        model TEXT,                     -- the checkpoint or diffusion model's name
        nodes INTEGER,                  -- how many nodes the workflow has
        workflow BLOB,                  -- {"prompt", "workflow"} as zlib-compressed JSON, read only when asked for
        info TEXT                       -- the Gallery Info node's entry (JSON), when the workflow had one
    );
    CREATE INDEX generations_seed ON generations (seed);
    CREATE TABLE uses (
        file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,             -- checkpoint, unet, lora, vae
        name TEXT NOT NULL, file TEXT, hash TEXT,
        strength REAL, clip REAL
    );
    CREATE INDEX uses_name ON uses (kind, name COLLATE NOCASE);
    CREATE INDEX uses_file ON uses (file_id);
    CREATE TABLE marks (
        file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
        rating INTEGER,                 -- 1..5, or NULL
        favorite INTEGER NOT NULL DEFAULT 0,
        source TEXT NOT NULL DEFAULT 'user',  -- 'workflow' while only the Gallery Info node has set them
        updated REAL
    );
    CREATE INDEX marks_rating ON marks (rating);
    CREATE INDEX marks_favorite ON marks (favorite) WHERE favorite = 1;
    CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
    CREATE TABLE file_tags (
        file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
        source TEXT NOT NULL DEFAULT 'user',  -- or 'workflow'
        removed INTEGER NOT NULL DEFAULT 0,   -- a workflow tag you took off: re-reading the file doesn't put it back
        PRIMARY KEY (file_id, tag_id)
    );
    CREATE INDEX file_tags_tag ON file_tags (tag_id) WHERE removed = 0;
    CREATE TABLE views (file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE, at REAL NOT NULL);
    CREATE INDEX views_at ON views (at DESC);
    CREATE VIRTUAL TABLE search USING fts5(name, prompt, negative, models, tags, tokenize = "unicode61 remove_diacritics 2");
    CREATE TRIGGER files_search_gone AFTER DELETE ON files BEGIN DELETE FROM search WHERE rowid = old.id; END;
    """,
    # 3: the prompt split into tags, for statistics
    """
    CREATE TABLE prompt_tags (
        file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        tag TEXT NOT NULL
    );
    CREATE INDEX prompt_tags_tag ON prompt_tags (tag);
    CREATE INDEX prompt_tags_file ON prompt_tags (file_id);
    """,
    # 4: characters, the rules that recognise them, and which files they're in
    """
    CREATE TABLE characters (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE,
        aliases TEXT NOT NULL DEFAULT '[]',
        cover INTEGER REFERENCES files(id) ON DELETE SET NULL,
        created REAL
    );
    CREATE TABLE character_rules (
        id INTEGER PRIMARY KEY,
        character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,                       -- lora, word, tag
        value TEXT NOT NULL,
        strength TEXT NOT NULL DEFAULT 'strong',  -- strong counts at once; weak waits in To review
        muted INTEGER NOT NULL DEFAULT 0          -- a weak rule you mostly said no to
    );
    CREATE TABLE file_characters (
        file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        state TEXT NOT NULL,                      -- auto, review, confirmed, rejected
        source TEXT,                              -- lora, word, tag, workflow, user
        at REAL,
        PRIMARY KEY (file_id, character_id)
    );
    CREATE INDEX file_characters_char ON file_characters (character_id, state);
    """,
    # 5: albums, the Gallery's Trash, every file operation (for Undo), and a picture fingerprint for duplicates
    """
    CREATE TABLE albums (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE,
        cover INTEGER REFERENCES files(id) ON DELETE SET NULL,
        created REAL
    );
    CREATE TABLE album_files (
        album_id INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
        file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        source TEXT NOT NULL DEFAULT 'user',   -- or 'workflow' (a Gallery Info node)
        removed INTEGER NOT NULL DEFAULT 0,    -- a workflow's album you took it out of: reading the file again doesn't put it back
        added REAL,
        PRIMARY KEY (album_id, file_id)
    );
    CREATE INDEX album_files_file ON album_files (file_id);
    ALTER TABLE files ADD COLUMN trashed REAL;      -- when it went to the Gallery's Trash
    ALTER TABLE files ADD COLUMN trash_rel TEXT;    -- where it is meanwhile (inside the folder's .mlg-trash)
    ALTER TABLE files ADD COLUMN phash TEXT;        -- the picture's fingerprint (from its thumbnail): the same picture saved twice
    CREATE INDEX files_trashed ON files (trashed) WHERE trashed IS NOT NULL;
    CREATE INDEX files_phash ON files (phash) WHERE phash IS NOT NULL;
    CREATE TABLE ops (
        id INTEGER PRIMARY KEY,
        at REAL NOT NULL,
        kind TEXT NOT NULL,                     -- move, trash, restore, empty, marks, tags, albums
        summary TEXT NOT NULL,
        data TEXT NOT NULL,                     -- what's needed to undo it (JSON)
        undone REAL
    );
    """,
    # 6: indexes for a big library (the grid's order, filters by model, sampler, steps, review)
    """
    CREATE INDEX files_list ON files (missing, mtime DESC, id DESC);
    CREATE INDEX uses_kind_name ON uses (kind, name, file_id);
    CREATE INDEX generations_sampler ON generations (sampler COLLATE NOCASE);
    CREATE INDEX generations_scheduler ON generations (scheduler COLLATE NOCASE);
    CREATE INDEX generations_steps ON generations (steps);
    CREATE INDEX generations_model ON generations (model);
    CREATE INDEX file_characters_state ON file_characters (state, file_id);
    CREATE INDEX file_tags_file ON file_tags (file_id);
    CREATE INDEX files_name ON files (missing, name COLLATE NOCASE, id);
    CREATE INDEX files_size ON files (missing, size DESC, id DESC);
    CREATE INDEX files_fp_size ON files (fp, size);
    ANALYZE;
    """,
    # 7: a note per file (yours, or brought in from Eagle)
    """
    CREATE TABLE file_notes (
        file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
        note TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT 'user'   -- or 'eagle'
    );
    """,
    # 8: an icon and a colour of your choosing for each folder and album (in the sidebar; nothing on disk changes)
    """
    ALTER TABLE folders ADD COLUMN icon TEXT;
    ALTER TABLE folders ADD COLUMN color TEXT;
    ALTER TABLE albums ADD COLUMN icon TEXT;
    ALTER TABLE albums ADD COLUMN color TEXT;
    """,
    # 9: each picture's colour set (colors.py): its main colours, how much of it each covers, to find it by colour
    """
    CREATE TABLE colors (
        file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        rank INTEGER NOT NULL,          -- 0 covers the most
        hex TEXT NOT NULL,              -- #rrggbb
        ratio REAL NOT NULL,            -- the share of the picture, 0..1
        l REAL NOT NULL, a REAL NOT NULL, b REAL NOT NULL,  -- CIE Lab: colours that look alike are close
        family TEXT NOT NULL,           -- red, orange, yellow, green, cyan, blue, purple, pink, brown, black, gray, white
        cell INTEGER NOT NULL,          -- its cube in a coarse Lab grid: color:#hex looks in the few cubes around it
        PRIMARY KEY (file_id, rank)
    );
    CREATE INDEX colors_family ON colors (family, ratio);
    CREATE INDEX colors_cell ON colors (cell, ratio);
    ALTER TABLE files ADD COLUMN colors INTEGER NOT NULL DEFAULT 0;  -- 0 not worked out yet, 1 done
    CREATE INDEX files_colors_todo ON files (colors) WHERE colors = 0;
    """,
    # 10: photos and illustrations: the date a picture was taken, Live Photos, and what a library is for (dates.py)
    """
    ALTER TABLE files ADD COLUMN taken REAL;        -- when it was taken (EXIF, a video's recorded date, a date in its name), if known
    ALTER TABLE files ADD COLUMN shot REAL;         -- the date it's grouped and sorted by: taken, or else modified
    ALTER TABLE files ADD COLUMN dated INTEGER NOT NULL DEFAULT 0;  -- 0 its date taken not looked for yet, 1 done
    ALTER TABLE files ADD COLUMN motion INTEGER;    -- a Live Photo: the file id of its short video (which has missing = 3)
    UPDATE files SET shot = mtime;
    CREATE TRIGGER files_shot_default AFTER INSERT ON files WHEN NEW.shot IS NULL
    BEGIN UPDATE files SET shot = COALESCE(NEW.taken, NEW.mtime) WHERE id = NEW.id; END;
    CREATE INDEX files_shot ON files (missing, shot DESC, id DESC);  -- the grid's order, ties and all (as files_list was)
    DROP INDEX files_list;   -- the grid went by mtime: nothing lists by it any more
    DROP INDEX files_mtime;
    CREATE INDEX files_dated_todo ON files (dated, mtime DESC) WHERE dated = 0;  -- the date reader's queue, newest first
    CREATE INDEX files_mov ON files (folder_id) WHERE ext = '.mov';  -- Live Photos: the videos that may be one's
    CREATE INDEX files_motion ON files (motion) WHERE motion IS NOT NULL;
    CREATE TABLE library_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);  -- kind: what it's for (ai, photos, illustrations; comma separated)
    ALTER TABLE characters ADD COLUMN who TEXT NOT NULL DEFAULT 'character';  -- character, or person (in photos)
    ANALYZE;  -- the new index has statistics, so the planner keeps using the right one for each sort (name, size...)
    """,
    # 11: artists, and each picture's artist and source, as found or as you typed them (credits.py); downloads you dismissed
    """
    CREATE TABLE artists (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE,
        aliases TEXT NOT NULL DEFAULT '[]',    -- other names (their handle on another site)
        links TEXT NOT NULL DEFAULT '[]',      -- their pages
        cover INTEGER REFERENCES files(id) ON DELETE SET NULL,
        auto INTEGER NOT NULL DEFAULT 1,       -- 1 made by the Gallery from a name it found (gone again with its last picture); 0 yours
        created REAL
    );
    CREATE TABLE credits (
        file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        src TEXT NOT NULL,                     -- user, (note: 1.7.0), file, download, name, folder: for each field, the first of these that has it wins
        artist TEXT,                           -- the name as found or typed ('' from you: no artist)
        site TEXT,                             -- pixiv, x, deviantart, danbooru...
        post TEXT,                             -- the picture's id there
        url TEXT,                              -- the page it's from
        PRIMARY KEY (file_id, src)
    );
    CREATE INDEX credits_site ON credits (site) WHERE site IS NOT NULL;
    CREATE INDEX artists_cover ON artists (cover) WHERE cover IS NOT NULL;  -- (a file deleted: its artist's cover is found at once, not by a scan)
    ALTER TABLE files ADD COLUMN artist_id INTEGER REFERENCES artists(id) ON DELETE SET NULL;  -- the artist the credits come to
    ALTER TABLE files ADD COLUMN credited INTEGER NOT NULL DEFAULT 0;  -- 0 its artist and source not looked for yet, 1 done
    CREATE INDEX files_artist ON files (artist_id) WHERE artist_id IS NOT NULL;
    CREATE INDEX files_credited_todo ON files (credited, mtime DESC) WHERE credited = 0;
    CREATE TABLE inbox_dismissed (path TEXT PRIMARY KEY COLLATE NOCASE, size INTEGER NOT NULL, mtime REAL NOT NULL);  -- a download not to offer again
    """,
    # 12: smart albums (a search kept), the pictures a swipe review kept, and each file's source as it's shown (the one that wins)
    """
    ALTER TABLE albums ADD COLUMN query TEXT;  -- a smart album: this search, always up to date (NULL: the files you put in it)
    CREATE TABLE reviewed (file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE, at REAL NOT NULL);  -- kept in a swipe review
    ALTER TABLE files ADD COLUMN site TEXT;    -- where it's from, as its details show it (credits.py; site: and has:source go by it)
    UPDATE files SET site = (SELECT NULLIF(cr.site, '') FROM credits cr WHERE cr.file_id = files.id AND (cr.url IS NOT NULL OR cr.site IS NOT NULL)
                             ORDER BY CASE cr.src WHEN 'user' THEN 0 WHEN 'file' THEN 1 WHEN 'download' THEN 2 WHEN 'name' THEN 3 ELSE 4 END LIMIT 1)
     WHERE id IN (SELECT file_id FROM credits);
    CREATE INDEX files_site ON files (site) WHERE site IS NOT NULL;
    """,
    # 13: duplicates you kept all of (Keep both): not offered again while the group is those same files
    """
    CREATE TABLE dupes_kept (files TEXT PRIMARY KEY, at REAL NOT NULL);  -- the group's file ids, sorted, with commas
    """,
    # 14: characters shared with Model Librarian (charsync.py): each one's preset tags, outfits and the rest as the shared
    # list has them, with when each part changed; and the ones deleted here that the list hasn't been told about yet
    """
    ALTER TABLE characters ADD COLUMN shared TEXT;  -- JSON: {id (the list's), series, tag, appearance, outfits, lora, image, source, changed, ...}
    CREATE TABLE characters_deleted (shared_id TEXT PRIMARY KEY, at REAL NOT NULL);
    """,
    # 15: empty folders inside library folders (found by a scan, or made in the sidebar): the sidebar lists them too,
    # though no file says they're there
    """
    CREATE TABLE dirs (
        folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
        rel TEXT NOT NULL,              -- path inside the folder, with forward slashes
        PRIMARY KEY (folder_id, rel)
    );
    """,
    # 16: smart folders: a smart album's rules as made in Edit Rules (rules.py), with the search they come to as its query
    """
    ALTER TABLE albums ADD COLUMN rules TEXT;  -- JSON {match, is, rules}; NULL: its search is its one rule
    """,
    # 17: what Find similar compares (similar.py): each picture's colours as a 4 x 4 grid, from its thumbnail
    """
    ALTER TABLE files ADD COLUMN look BLOB;  -- 48 bytes: L, a, b of each cell (thumbs.look)
    """,
    # 18: stacks: the files of a batch of two or more (stacks.py), each with the batch's first file (the tile shown)
    """
    CREATE TABLE stacks (
        file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
        top INTEGER NOT NULL,           -- the batch's first file
        n INTEGER NOT NULL              -- how many the batch holds
    );
    CREATE INDEX stacks_top ON stacks (top);
    """,
    # 19: culling: picked or rejected, apart from the rating and favourite (marks is written whole in many places)
    """
    CREATE TABLE flags (
        file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
        flag INTEGER NOT NULL,          -- 1 picked, -1 rejected
        at REAL
    );
    CREATE INDEX flags_flag ON flags (flag);
    """,
    # 20: XMP sidecars (xmp.py): the files whose sidecar is due, where each was written, and ours of files deleted for good
    """
    CREATE TABLE xmp_dirty (file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE);
    CREATE TABLE xmp_written (
        file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
        path TEXT NOT NULL,
        created INTEGER NOT NULL DEFAULT 1   -- the Gallery made it (else: someone else's, added to)
    );
    CREATE TABLE xmp_gone (path TEXT PRIMARY KEY);
    CREATE TRIGGER xmp_marks_insert AFTER INSERT ON marks WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT new.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=new.file_id); END;
    CREATE TRIGGER xmp_marks_update AFTER UPDATE ON marks WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT new.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=new.file_id); END;
    CREATE TRIGGER xmp_marks_delete AFTER DELETE ON marks WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT old.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=old.file_id); END;
    CREATE TRIGGER xmp_flags_insert AFTER INSERT ON flags WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT new.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=new.file_id); END;
    CREATE TRIGGER xmp_flags_update AFTER UPDATE ON flags WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT new.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=new.file_id); END;
    CREATE TRIGGER xmp_flags_delete AFTER DELETE ON flags WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT old.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=old.file_id); END;
    CREATE TRIGGER xmp_file_tags_insert AFTER INSERT ON file_tags WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT new.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=new.file_id); END;
    CREATE TRIGGER xmp_file_tags_update AFTER UPDATE ON file_tags WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT new.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=new.file_id); END;
    CREATE TRIGGER xmp_file_tags_delete AFTER DELETE ON file_tags WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT old.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=old.file_id); END;
    CREATE TRIGGER xmp_file_notes_insert AFTER INSERT ON file_notes WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT new.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=new.file_id); END;
    CREATE TRIGGER xmp_file_notes_update AFTER UPDATE ON file_notes WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT new.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=new.file_id); END;
    CREATE TRIGGER xmp_file_notes_delete AFTER DELETE ON file_notes WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT old.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=old.file_id); END;
    CREATE TRIGGER xmp_file_characters_insert AFTER INSERT ON file_characters WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT new.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=new.file_id); END;
    CREATE TRIGGER xmp_file_characters_update AFTER UPDATE ON file_characters WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT new.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=new.file_id); END;
    CREATE TRIGGER xmp_file_characters_delete AFTER DELETE ON file_characters WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT old.file_id WHERE EXISTS (SELECT 1 FROM files WHERE id=old.file_id); END;
    CREATE TRIGGER xmp_files_moved AFTER UPDATE OF rel, folder_id, missing, trash_rel ON files WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) VALUES (new.id); END;
    CREATE TRIGGER xmp_files_gone BEFORE DELETE ON files WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_gone (path) SELECT path FROM xmp_written WHERE file_id=old.id; END;
    CREATE TRIGGER xmp_tag_renamed AFTER UPDATE OF name ON tags WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT file_id FROM file_tags WHERE tag_id=new.id; END;
    CREATE TRIGGER xmp_character_renamed AFTER UPDATE OF name ON characters WHEN EXISTS (SELECT 1 FROM library_meta WHERE key='xmp_sidecars') BEGIN INSERT OR IGNORE INTO xmp_dirty (file_id) SELECT file_id FROM file_characters WHERE character_id=new.id; END;
    """,
    # 21: since when a file is gone (a new one under its name isn't it); what the Gallery wrote in a sidecar (so only that
    # is ever taken out again); and read again: the dates a drive going away in the middle may have cost, and photos whose
    # comment was taken for a prompt
    """
    ALTER TABLE files ADD COLUMN gone REAL;
    ALTER TABLE xmp_written ADD COLUMN wrote TEXT;  -- JSON (xmp.said); NULL: from before this, all of ours in it
    UPDATE files SET dated=0 WHERE taken IS NULL AND ext IN ('.jpg', '.jpeg', '.heic', '.heif', '.mov', '.mp4');
    UPDATE files SET meta=0 WHERE id IN (SELECT file_id FROM generations WHERE source='a1111' AND steps IS NULL AND sampler IS NULL);
    """,
    # 22: what's Private (private.py): folders by their path, albums and tags by name
    """
    CREATE TABLE private (
        kind TEXT NOT NULL,                       -- folder, album, tag
        name TEXT NOT NULL COLLATE NOCASE,
        at REAL NOT NULL,
        PRIMARY KEY (kind, name)
    );
    """,
    # 23: a History step made while what's Private was out of sight (private.keeps)
    "ALTER TABLE ops ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0;",
]
_hide = contextvars.ContextVar("mlg-hide", default=False)  # is what's Private left out of what's read here (Database.hide)?
_asked = contextvars.ContextVar("mlg-asked", default=False)  # and is it out of sight for whoever asked for this (kept in `whole` work)?
CACHE = 256  # cached query results kept (each tied to the index as it was)


def whole(fn):
    """Work that goes by the whole index, whoever asked for it: which files is settled by then, and a free name, a file that's
    there already or a record it once had counts though it's Private (else it would be written over, or made anew)."""
    @functools.wraps(fn)
    def run(*a, **k):
        was = _hide.set(False)
        try:
            return fn(*a, **k)
        finally:
            _hide.reset(was)
    return run


def asked_away() -> bool:
    """Is what's Private out of sight for whoever asked for what's being done?"""
    return _asked.get()


class NewerLibrary(RuntimeError):
    """The index is from a newer Gallery (its tables may have changed in ways this one doesn't know)."""


# On a Mac and on Linux: the number the disk knows each file by (scan._number). Not one of the migrations: Windows needs none.
NUMBERS = "CREATE TABLE IF NOT EXISTS disk_numbers (file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE, number INTEGER NOT NULL)"


KEPT = 8        # connections kept for the next one who asks
TIDY = 2.0      # seconds between putting what was written into the file itself (from the -wal beside it)
UNUSED = 5.0    # seconds without use after which the kept ones are closed: the drive can be ejected, the memory is free


class Connection(sqlite3.Connection):
    """One that knows its cursors: a query not read to its end would hold on to the index as it was."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.cursors = weakref.WeakSet()
        self.round = 0

    def cursor(self, *a, **k):
        return self._known(super().cursor(*a, **k))

    def execute(self, *a):  # (these don't go through cursor() above)
        return self._known(super().execute(*a))

    def executemany(self, *a):
        return self._known(super().executemany(*a))

    def executescript(self, *a):
        return self._known(super().executescript(*a))

    def _known(self, cur):
        self.cursors.add(cur)
        return cur


class Database:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._kept: list[Connection] = []
        self._veiled: list[Connection] = []   # (those that leave what's Private out: private.look)
        self.private = False                  # is anything Private? (private.refresh)
        self._kept_lock = threading.Lock()
        self._round = 0                 # goes up when the kept ones are of no more use (_drop)
        self._used = time.monotonic()
        self._wrote = self._tidying = self._closed = False
        self.write_lock = threading.Lock()
        self.version = 0  # goes up with every write: a cached result from an older version is stale
        self._cache: dict = {}
        self._cache_lock = threading.Lock()
        self._lazy: dict = {}           # key -> (version, result): shown at once, recounted behind the scenes
        self._refreshing: set = set()
        self.changes = 0                # what you did (user_change): a count begun before it isn't kept after it
        c = self.connect()
        try:
            c.execute("PRAGMA journal_mode=WAL")
            self._migrate(c)
            self.private = c.execute("SELECT 1 FROM private LIMIT 1").fetchone() is not None
        finally:
            c.close()

    def connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=30, isolation_level=None, factory=Connection,  # autocommit; transactions are explicit
                            check_same_thread=False)  # (one thread at a time, not always the same one)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA cache_size=-32768")    # 32 MB of pages per connection
        c.execute("PRAGMA mmap_size=268435456")  # reads straight from the file's pages
        c.execute("PRAGMA temp_store=MEMORY")
        from .search import fold, regexp
        c.create_function("regexp", 2, regexp, deterministic=True)  # (name:/^ink-\d+/ in a search, and a smart folder's regex rules)
        c.create_function("fold", 1, fold, deterministic=True)      # (É and é alike)
        return c

    @contextmanager
    def hide(self, on: bool = True):
        """What's read inside this (and in the threads asyncio.to_thread starts from it) leaves out what's Private, or (False)
        doesn't. The Gallery's own work goes by the whole index; a page's requests are put in here (server._run)."""
        was, asked = _hide.set(bool(on)), _asked.set(True) if on else None
        try:
            yield
        finally:
            _hide.reset(was)
            if asked:
                _asked.reset(asked)

    @contextmanager
    def as_asked(self):
        """In `whole` work: what's read inside this is what whoever asked for it sees (what they're answered with)."""
        was = _hide.set(_asked.get())
        try:
            yield
        finally:
            _hide.reset(was)

    @property
    def hiding(self) -> bool:
        return self.private and _hide.get()

    def cached_lazy(self, key, fn):
        """For the big counts (Statistics, characters, duplicates): the last result at once, even if the index has
        changed since, while a fresh one is worked out in the background for next time. Only the very first
        call waits. -> (result, fresh)"""
        key = (self.hiding, key)
        v, mine = self.version, self.changes
        with self._cache_lock:
            hit = self._lazy.get(key)
            stale = hit is not None and hit[0] != v
            if stale and key not in self._refreshing:
                self._refreshing.add(key)
                threading.Thread(target=contextvars.copy_context().run, args=(self._refresh, key, fn), daemon=True).start()
        if hit is None:
            out = fn()
            with self._cache_lock:
                if mine == self.changes:
                    self._lazy[key] = (v, out)
            return out, True
        return hit[1], not stale

    def user_change(self) -> None:
        """You changed something: the counts are worked out afresh when next asked for (no stale view of your own change)."""
        with self._cache_lock:
            self.changes += 1
            self._lazy.clear()

    def warm(self, key, fn) -> bool:
        """cached_lazy's result worked out ahead, here and now, unless it's there and up to date. -> whether it was."""
        key = (self.hiding, key)
        with self._cache_lock:
            hit = self._lazy.get(key)
            if (hit is not None and hit[0] == self.version) or key in self._refreshing:
                return False
            self._refreshing.add(key)
        self._refresh(key, fn)
        return True

    def _refresh(self, key, fn) -> None:
        try:
            v, mine = self.version, self.changes
            out = fn()
            with self._cache_lock:
                if mine == self.changes:  # (you changed something meanwhile: counted afresh when next asked for)
                    self._lazy[key] = (v, out)
        finally:
            with self._cache_lock:
                self._refreshing.discard(key)

    def cached(self, key, fn):
        """fn()'s result, reused until the next write (each write makes every cached result stale)."""
        key = (self.hiding, key)
        v = self.version
        with self._cache_lock:
            hit = self._cache.get(key)
        if hit and hit[0] == v:
            return hit[1]
        out = fn()
        with self._cache_lock:
            if len(self._cache) >= CACHE:
                self._cache.clear()
            self._cache[key] = (v, out)
        return out

    def _migrate(self, c: sqlite3.Connection) -> None:
        have = c.execute("PRAGMA user_version").fetchone()[0]
        if have > len(MIGRATIONS):
            raise NewerLibrary("This library was last used by a newer Model Librarian Gallery, which this one can't open. Nothing in it was changed. "
                               "Open it with the newest version: github.com/EY4O/Model-Librarian-Gallery/releases")
        for n, sql in enumerate(MIGRATIONS[have:], start=have + 1):
            try:  # a migration applies whole or not at all
                c.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version={n};\nCOMMIT;")
            except BaseException:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
        if os.name != "nt":
            c.execute(NUMBERS)

    def analyze_if_grown(self, *, at_least: int = 500, by: float = 0.25) -> bool:
        """Measure the index again (ANALYZE) once it has grown or shrunk by a quarter since it was last measured.
        SQLite picks each query's plan from these figures; a library measured while empty (a new one: its migrations
        measure it then) gets plans that scan a whole table per file: minutes for Statistics, +0.1-0.5 s on every
        grid page at 250k. A full ANALYZE takes about half a second at 250k files. -> whether it ran."""
        grown = False
        with self.read() as c:
            for table in ("files", "uses"):  # (the files after a scan; what made them as their metadata is read)
                n = c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                try:  # (the rows counted, as a full index has them: a partial index counts only its own)
                    r = c.execute("SELECT MAX(CAST(stat AS INTEGER)) FROM sqlite_stat1 WHERE tbl=?", (table,)).fetchone()
                except sqlite3.OperationalError:  # (never measured)
                    r = None
                had = int(r[0] or 0) if r else 0
                if n >= at_least and (not had or abs(n - had) > had * by):
                    grown = True
        if not grown:
            return False
        with self.write() as c:
            c.execute("ANALYZE")
        self._drop()  # (a connection reads these figures when it's opened)
        return True

    # ---------------------------------------------------------------- the connections
    def _take(self, veiled: bool = False) -> Connection:
        kept = self._veiled if veiled else self._kept
        with self._kept_lock:
            self._used = time.monotonic()
            if kept:
                return kept.pop()
            n = self._round
        c = self.connect()
        c.round = n
        return c

    def _give(self, c: Connection, ok: bool = True, wrote: bool = False, veiled: bool = False) -> None:
        """Done with it. ok: False after an error of the index's (its drive gone, say): the next one opens it anew."""
        kept = self._veiled if veiled else self._kept
        try:
            for cur in list(c.cursors):
                cur.close()
            if c.in_transaction:
                c.execute("COMMIT" if veiled and ok else "ROLLBACK")  # (veiled: only its own list of what's Private was written)
        except sqlite3.Error:
            ok = False
        if not ok:
            self._drop()
        with self._kept_lock:
            self._used = time.monotonic()
            self._wrote = self._wrote or wrote
            keep = ok and not self._closed and c.round == self._round and len(kept) < KEPT
            if keep:
                kept.append(c)
                if not self._tidying:
                    self._tidying = True
                    threading.Thread(target=self._tidy, name="index-tidy", daemon=True).start()
        if not keep:
            _shut(c)

    def _drop(self) -> None:
        """The kept connections closed, and those in use once they're done with."""
        with self._kept_lock:
            self._round += 1
            was = [*self._kept, *self._veiled]
            self._kept.clear()
            self._veiled.clear()
        for c in was:
            _shut(c)

    def _tidy(self) -> None:
        """While connections are kept: what was written goes into the file itself every little while (closing the last
        one does that too, so it's never far behind: a power cut, a copy made of the file), and they're closed when
        nobody has asked for one in a while."""
        while True:
            time.sleep(TIDY)
            with self._kept_lock:
                idle = time.monotonic() - self._used > UNUSED
                if idle or not (self._kept or self._veiled):
                    self._tidying = False
                    break
                wrote, self._wrote = self._wrote, False
            if wrote:
                c = None
                try:
                    c = self.connect()
                    c.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchall()
                except sqlite3.Error:
                    pass  # (busy, or its drive gone: the next round, or whoever asks next)
                finally:
                    if c:
                        _shut(c)
        if idle:
            self._drop()

    def compact(self) -> None:
        """The index written anew without the room it no longer uses. Reading goes on meanwhile; writing waits."""
        with self.write_lock:
            self._drop()
            c = self.connect()
            try:
                c.execute("PRAGMA temp_store=FILE")  # (a whole copy of it: not in memory)
                c.execute("VACUUM")
                c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            finally:
                _shut(c)
                self._drop()

    def close(self) -> None:
        """No connection stays open from now on (the Gallery ends, or this index was only opened for one job)."""
        with self._kept_lock:
            self._closed = True
        self._drop()

    @contextmanager
    def write(self, quiet: bool = False):
        """A write transaction, one at a time. quiet: nothing kept from before is out of date
        because of it (a picture looked at, say)."""
        with self.write_lock:
            c, ok = self._take(), True
            before = c.total_changes
            try:
                c.execute("BEGIN IMMEDIATE")
                yield c
                c.execute("COMMIT")
                if c.total_changes != before and not quiet:
                    self.version += 1
            except BaseException as ex:
                ok = not isinstance(ex, sqlite3.DatabaseError) or isinstance(ex, sqlite3.IntegrityError)
                if c.in_transaction:  # (a full disk ends it by itself)
                    c.execute("ROLLBACK")
                raise
            finally:
                self._give(c, ok, wrote=True)

    @contextmanager
    def read(self):
        """A connection to read on. Where what's Private is out of sight (hiding), its tables are seen without it."""
        veiled = self.hiding
        c, ok = self._take(veiled), True
        try:
            if veiled:
                from . import private
                private.look(c)
            yield c
        except sqlite3.DatabaseError:
            ok = False
            raise
        finally:
            self._give(c, ok, veiled=veiled)


def _shut(c: sqlite3.Connection) -> None:
    try:
        c.close()
    except sqlite3.Error:
        pass  # (its drive is gone)
