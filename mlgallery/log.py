"""What went wrong, in one small file on this PC, for a bug report.

Much of the Gallery's work runs in the background (new files, thumbnails, prompts, backups), where an error is stepped
over so the rest goes on: oops() notes it here first. The file is log.txt in this PC's own folder (libraries.py: home),
beside settings.json. It is never sent anywhere: Settings, Copy details shows what's in it and puts it on the clipboard.

It's written to be safe to paste in public: an error's kind, where in the Gallery's code it came from, and its message
with every path, address and quoted text (a file's name, a prompt, a search) taken out as it's written.
"""
from __future__ import annotations

import logging
import os
import platform
import re
import sys
import threading
import time
import traceback

from . import APP_NAME, VERSION

MAX_BYTES = 256 * 1024   # then it becomes log.old.txt, and a new one starts
AGAIN = 3600             # the same trouble again within this many seconds is counted, not written again
KINDS_MAX = 500          # kinds of trouble counted at once

_lock = threading.Lock()
_path: str | None = None  # (None: not started, so nothing's written: the tests, a script)
_seen: dict[tuple, list] = {}  # {what it was: [when last written, how often since, how often in all]}


# ---------------------------------------------------------------- what may be written
_ADDRESS = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.I)
_QUOTED = re.compile(r"""(?<!\w)(['"]).*?\1(?!\w)|(?<!\w)(['"]).*""")
_PLACE = re.compile(r"""(?:\\\\|//|\b[A-Za-z]:[\\/]|(?<![\w.])[~/][\w.~-]*[\\/]).*""")  # (to the end: a folder's name can hold spaces)
_FILE = re.compile(r"[^:;,(<>]*\.(?:png|jpe?g|webp|gif|hei[cf]|avif|tiff?|bmp|jxl|mp4|m4v|mov|webm|mkv|avi|3gp|json|xmp|txt|safetensors|ckpt|gguf|pth?)\b", re.I)
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b(?::\d+)?|\b(?:[0-9a-f]{1,4}:){3,}[0-9a-f:]*", re.I)
_LONG = re.compile(r"[\w+/=-]{24,}")  # (a key, a token, a hash)


def clean(text: str, cap: int = 300) -> str:
    """One line with nothing of yours in it: no path, address, quoted text or key."""
    line = " ".join(str(text).split("\n", 1)[0].split())
    line = _ADDRESS.sub("<address>", line)
    line = _QUOTED.sub("<...>", line)
    line = _FILE.sub("<file>", _IP.sub("<address>", _PLACE.sub("<path>", line)))
    return _LONG.sub("<key>", line)[:cap]


def said(ex: BaseException) -> str:
    """An error's kind and message. Windows' own errors by their number and words, never the file they name."""
    if isinstance(ex, OSError) and (ex.errno is not None or getattr(ex, "winerror", None) is not None):
        n = getattr(ex, "winerror", None)
        return f"{type(ex).__name__}: [{f'WinError {n}' if n else f'Errno {ex.errno}'}] {clean(ex.strerror or '')}"
    return f"{type(ex).__name__}: {clean(ex)}".rstrip(": ")


def _where(tb) -> str:
    """Where it came from, the innermost first: file:line function (the files' own names only, never where they are)."""
    frames = traceback.extract_tb(tb)[-6:]
    return " < ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in reversed(frames))


# ---------------------------------------------------------------- the file
def _write(line: str) -> None:
    """One line at the end of the file, opened just for it: another Gallery on this PC (another library) writes there too."""
    if not _path:
        return
    try:
        if os.path.exists(_path) and os.path.getsize(_path) > MAX_BYTES:
            os.replace(_path, _old(_path))
        with open(_path, "a", encoding="utf-8", errors="replace") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{VERSION}] {line}\n")
    except OSError:
        pass  # (a full or read-only disk: there's nowhere to say so)


def _old(path: str) -> str:
    return os.path.join(os.path.dirname(path), "log.old.txt")


def _note(what: str, kind: str, message: str, where: str = "") -> None:
    key = (what, kind, where)
    now = time.time()
    with _lock:
        was = _seen.get(key)
        if was and now - was[0] < AGAIN:
            was[1] += 1
            was[2] += 1
            return
        more = f" ({was[1]:,} more like it since)" if was and was[1] else ""
        if len(_seen) >= KINDS_MAX and not was:
            _seen.clear()
        _seen[key] = [now, 0, (was[2] if was else 0) + 1]
        _write(f"{what}: {message}{f' | {where}' if where else ''}{more}")


def oops(what: str, ex: BaseException | None = None) -> None:
    """An error that's stepped over, noted. `what`: what the Gallery was doing, in its own words, never a file's name."""
    try:
        ex = ex or sys.exc_info()[1]
        if ex is not None:
            _note(what, type(ex).__name__, said(ex), _where(ex.__traceback__))
    except Exception:  # (noting trouble never makes more of it)
        pass


def page(text: str) -> None:
    """An error in the window's own page (ui/app.js sends it)."""
    line = clean(text)
    if line:
        _note("The window", line, line)


class _Others(logging.Handler):
    """The errors the libraries underneath report (aiohttp, asyncio): noted like ours."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            ex = record.exc_info[1] if record.exc_info else None
            if ex is not None:
                oops(record.name, ex)
            else:
                _note(record.name, str(record.msg)[:80], clean(record.getMessage()))
        except Exception:
            pass


def start(home: str) -> str:
    """Write to log.txt in `home` from here on, uncaught errors too. -> its path."""
    global _path
    first = _path is None
    os.makedirs(home, exist_ok=True)
    _path = os.path.join(home, "log.txt")
    if first:
        logging.getLogger().addHandler(_Others(level=logging.ERROR))
        was, was_thread = sys.excepthook, threading.excepthook

        def uncaught(kind, ex, tb):
            if not issubclass(kind, KeyboardInterrupt):
                oops("It stopped", ex)
            was(kind, ex, tb)

        def in_thread(args):
            if args.exc_value is not None:
                oops(f"The thread {args.thread.name if args.thread else '?'}", args.exc_value)
            was_thread(args)

        sys.excepthook, threading.excepthook = uncaught, in_thread
    return _path


def path() -> str | None:
    return _path


def last(n: int = 40) -> list[str]:
    """The newest `n` lines, oldest first."""
    if not _path:
        return []
    got: list[str] = []
    for p in (_path, _old(_path)):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                got = f.read().splitlines() + got
        except OSError:
            pass
        if len(got) >= n:
            break
    return got[-n:]


# ---------------------------------------------------------------- Copy details
def _versions() -> str:
    from importlib import metadata
    out = []
    for name in ("aiohttp", "pillow", "pillow-heif", "watchdog", "pywebview", "send2trash"):
        try:
            out.append(f"{name} {metadata.version(name)}")
        except metadata.PackageNotFoundError:
            pass
    return ", ".join(out)


def details(lib, portable: bool = False) -> str:
    """What a bug report needs to say about this Gallery, and nothing about what's in it: versions, how big the library
    is, which of the things that are off by default are on, and what went wrong lately."""
    from .thumbs import find_ffmpeg
    with lib.db.read() as c:
        files, videos, unread, unseen, missing = c.execute(
            "SELECT COALESCE(SUM(missing=0),0), COALESCE(SUM(missing=0 AND kind='video'),0), COALESCE(SUM(missing=0 AND meta<0),0), "
            "COALESCE(SUM(missing=0 AND thumb<0),0), COALESCE(SUM(missing<>0),0) FROM files").fetchone()
        folders, away = c.execute("SELECT COUNT(*), COALESCE(SUM(online=0),0) FROM folders").fetchone()
    try:
        index = os.path.getsize(lib.db.path) / 1e6
    except OSError:
        index = 0
    s = lib.settings.get
    on = [name for key, name in (("recipes", "Recipes"), ("remote", f"Phone and tablet ({s('remote_mode') or 'not chosen'})"), ("tray", "tray"),
                                 ("tray_login", "tray at sign-in"), ("xmp_sidecars", "sidecars"), ("updates", "updates"),
                                 ("inbox_notify", "download notifications")) if s(key)]
    with _lock:
        again = sorted(((k, v[2]) for k, v in _seen.items() if v[2] > 1), key=lambda x: -x[1])[:10]
    lines = [
        f"{APP_NAME} {VERSION} ({'portable' if portable else 'checkout'})",
        f"{platform.platform()}, Python {platform.python_version()}",
        _versions(),
        f"Library for {', '.join(lib.kinds or []) or 'nothing chosen yet'}: {files:,} file{'s' if files != 1 else ''} ({videos:,} videos) in {folders:,} "
        f"folder{'s' if folders != 1 else ''} ({away:,} not reachable), {missing:,} missing or in the Trash, index {index:,.0f} MB",
        f"Couldn't be read: {unread:,} files' details, {unseen:,} thumbnails",
        f"On: {', '.join(on) or 'nothing extra'}; thumbnails {s('thumb_size')} px, {s('thumb_workers')} at once; "
        f"ffmpeg {'found' if find_ffmpeg(s('ffmpeg')) else 'not found'}; Model Librarian {'found' if lib.models.data_dir() else 'not found'}",
        "",
        "What went wrong lately (paths, names and quoted text are taken out):",
        *(last() or ["Nothing."]),
    ]
    if again:
        lines += ["", "Often since it started:", *(f"{n:,} times: {k[0]}: {k[1]}" for k, n in again)]
    return "\n".join(lines)
