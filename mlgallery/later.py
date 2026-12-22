"""Files the background readers can't get at just now: their drive has gone, they're still syncing, another program has
them locked. They're looked at again a little later, not marked as holding nothing."""
from __future__ import annotations

import os
import time

WAIT = 60   # seconds before a file is tried again (longer each time)
TRIES = 4   # times a file that's there but can't be opened is tried, till the next start


def passing(ex: BaseException) -> bool:
    """An error of the disk's (gone, locked, no permission), not of what the file holds. (Pillow's "not a picture" is an
    OSError too, without a number.)"""
    return isinstance(ex, OSError) and ex.errno is not None


class Later:
    def __init__(self):
        self._files: dict[int, tuple[int, float]] = {}  # file id -> (tries so far, not before)

    def waiting(self) -> list[int]:
        now = time.time()
        return [i for i, (_, until) in list(self._files.items()) if until > now]  # (a copy: asked from the window's threads too)

    def again(self, fid: int, path: str) -> bool:
        """Put it off. False: it's there and has been tried enough. (One that isn't there waits as long as it takes: a
        scan says when it's gone.)"""
        tries = self._files.get(fid, (0, 0))[0] + os.path.exists(path)
        if tries >= TRIES:
            self._files.pop(fid, None)
            return False
        self._files[fid] = (tries, time.time() + WAIT * max(1, tries))
        return True

    def done(self, fid: int) -> None:
        self._files.pop(fid, None)

    def leave_out(self, col: str = "f.id") -> str:
        """SQL: AND not one of the files waiting."""
        ids = self.waiting()
        return f" AND {col} NOT IN ({','.join(map(str, ids))})" if ids else ""
