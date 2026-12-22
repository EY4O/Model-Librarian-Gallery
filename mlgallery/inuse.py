"""Moving a file that's being read. Windows won't rename (or delete) a file somebody has open, and the Gallery itself is
often the one: the viewer loading a picture, a video playing, a thumbnail being made.

Patience(...)(fn, path, ...) tries fn(path, ...) and, while path is in use, lets go of it where the Gallery is sending it
(Sent, below), then tries again for a moment. Meanwhile it's `leaving`: whoever asks for it again waits (server.original),
so a video that plays carries on from the file's new place instead of taking hold of the old one.
"""
from __future__ import annotations

import asyncio
import os
import threading
import time

from aiohttp import web

EACH = 2.0    # seconds to wait for one file
TOTAL = 8.0   # and for all of one operation's: a selection of files in use doesn't take minutes to say so
SHARING = (32, 33)  # Windows' "being used by another process", "another process has locked a portion of the file"
DENIED = 5          # what it says of a folder with a file open in it, or of replacing an open file (else: no permission, which waiting won't change)

_lock = threading.Lock()
_sending: dict[int, tuple[str, object, object]] = {}  # id(response): (path, its event loop, its connection)
_leaving: dict[str, int] = {}


def _key(path) -> str:
    return os.path.normcase(os.path.abspath(path))


def in_use(ex: OSError) -> bool:
    return getattr(ex, "winerror", None) in SHARING


def why(ex: Exception) -> str:
    """An error as the Gallery says it: one for a file in use, else its own words."""
    return "it's in use, perhaps by another program; try again in a moment" if isinstance(ex, OSError) and in_use(ex) else str(ex)


def _within(path: str, top: str) -> bool:
    return path == top or path.startswith(top + os.sep)


def leaving(path) -> bool:
    k = _key(path)
    with _lock:
        return any(_within(k, top) for top in _leaving)


def let_go(path) -> None:
    """End what the Gallery is sending of that file (or of any in that folder)."""
    top = _key(path)
    with _lock:
        ours = [(loop, conn) for p, loop, conn in _sending.values() if _within(p, top)]
    for loop, conn in ours:
        try:
            loop.call_soon_threadsafe(conn.abort)
        except RuntimeError:
            pass  # (its loop is closed: so is the file)


class Sent(web.FileResponse):
    """A file of the library being sent: let_go can end it."""

    def __init__(self, path, **kw):
        super().__init__(path, **kw)
        self._mlg_path = _key(path)

    async def prepare(self, request):
        if request.transport is None:
            return await super().prepare(request)
        with _lock:
            _sending[id(self)] = (self._mlg_path, asyncio.get_running_loop(), request.transport)
        try:
            return await super().prepare(request)
        finally:
            with _lock:
                _sending.pop(id(self), None)


class Patience:
    """One operation's waiting, shared by all its files."""

    def __init__(self, denied: bool = False):
        self.left = TOTAL
        self.codes = SHARING + ((DENIED,) if denied else ())

    def __call__(self, fn, path, *args):
        try:
            return fn(path, *args)
        except OSError as ex:
            if getattr(ex, "winerror", None) not in self.codes or self.left <= 0:
                raise
        key = _key(path)
        with _lock:
            _leaving[key] = _leaving.get(key, 0) + 1
        start = time.monotonic()
        until = start + min(EACH, self.left)
        pause = 0.02
        try:
            while True:
                let_go(path)  # (each time: one that had only just been asked for may have opened it since)
                time.sleep(pause)
                pause = min(pause * 1.5, 0.2)
                try:
                    return fn(path, *args)
                except OSError as ex:
                    if getattr(ex, "winerror", None) not in self.codes or time.monotonic() >= until:
                        raise
        finally:
            self.left -= time.monotonic() - start
            with _lock:
                _leaving[key] -= 1
                if not _leaving[key]:
                    del _leaving[key]


def has_bin(path: str) -> bool:
    """Does the drive this is on have a Recycle Bin? (Network and removable ones don't: what's sent there from them is gone.)
    Asked of Windows, not of the drive, so one that doesn't answer isn't waited for."""
    if os.name != "nt":
        return True
    import ctypes
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    return ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive + os.sep)) not in (2, 4)  # DRIVE_REMOVABLE, DRIVE_REMOTE


def recycle(path: str, wait: Patience) -> None:
    """To the Windows Recycle Bin, waiting for it like a move does."""
    from send2trash import send2trash

    def go(p):
        os.rename(p, p)  # (changes nothing, and says at once when it's in use: the Recycle Bin takes a second to, each time)
        send2trash(p)
    wait(go, path)
