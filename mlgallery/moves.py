"""Giving a file or a folder another name without ever replacing one that has it already.

Windows' own rename refuses a name that's taken. On a Mac and on Linux it quietly replaces the file there: a picture ComfyUI
saved a moment ago, say. There, the system is asked for a rename that refuses too (renamex_np, renameat2); on a disk that
has none (some memory cards and network folders), the name is looked at right before."""
from __future__ import annotations

import ctypes
import errno
import os
import sys

REFUSES = os.name == "nt"  # does os.rename itself refuse a name that's taken?
NO_SUCH_THING = {errno.ENOSYS, errno.EINVAL, getattr(errno, "ENOTSUP", errno.ENOSYS), getattr(errno, "EOPNOTSUPP", errno.ENOSYS)}


def _exclusive():
    """The system's rename that refuses a name that's taken: f(from, to) -> 0, or -1 with errno set. None: it has none."""
    try:
        lib = ctypes.CDLL(None, use_errno=True)
        if sys.platform == "darwin":
            mac = lib.renamex_np
            mac.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
            return lambda a, b: mac(a, b, 4)  # RENAME_EXCL
        linux = lib.renameat2
        linux.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        return lambda a, b: linux(-100, a, -100, b, 1)  # (AT_FDCWD) RENAME_NOREPLACE
    except (OSError, AttributeError, TypeError):
        return None


_rename = None if REFUSES else _exclusive()


def same_file(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _itself(src: str, dst: str) -> bool:
    """Is what's found at dst src itself, under other capitals? (On a disk that doesn't mind them: no name of its own.)"""
    try:
        return same_file(src, dst) and os.path.basename(dst) not in os.listdir(os.path.dirname(dst) or ".")
    except OSError:
        return False


def rename(src: str, dst: str) -> None:
    """os.rename, with FileExistsError if dst is taken, on every system. Only the capitals changing is fine."""
    if REFUSES:
        os.rename(src, dst)
        return
    if _rename:
        if _rename(os.fsencode(src), os.fsencode(dst)) == 0:
            return
        code = ctypes.get_errno()
        if code != errno.EEXIST and code not in NO_SUCH_THING:
            raise OSError(code, os.strerror(code), src, None, dst)
    if os.path.lexists(dst) and not _itself(src, dst):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), src, None, dst)
    os.rename(src, dst)
