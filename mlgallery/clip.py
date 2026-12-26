"""Copy (Ctrl+C): pictures on the Windows clipboard, as files (Explorer, a chat, a mail or ComfyUI pastes the files
themselves, with their workflow) or one as an image (a picture editor pastes what it shows, without anything about how it
was made). One or the other: a program offered both can paste a picture twice.
"""
from __future__ import annotations

import ctypes
import io
import os
import struct
import time

from . import pics

CF_DIB, CF_HDROP = 8, 15
EFFECT, PNG = "Preferred DropEffect", "PNG"  # registered formats, by name
MAX_PIXELS = 100_000_000


def available() -> bool:
    return os.name == "nt"


def as_files(paths: list[str]) -> list[tuple[int | str, bytes]]:
    """DROPFILES: where the names start (20), no point, wide letters; then each path and an empty one. To copy, not move."""
    names = "".join(p + "\0" for p in paths) + "\0"
    return [(CF_HDROP, struct.pack("<IiiII", 20, 0, 0, 0, 1) + names.encode("utf-16-le")), (EFFECT, struct.pack("<I", 1))]


def _srgb(im, profile: bytes | None):
    """Its colours as most programs take a pasted picture's to be."""
    if not profile:
        return im
    from PIL import ImageCms
    try:
        out = ImageCms.profileToProfile(im.convert("RGB"), ImageCms.ImageCmsProfile(io.BytesIO(profile)), ImageCms.createProfile("sRGB"))
    except (ImageCms.PyCMSError, OSError, ValueError):
        return im  # (a profile that isn't one)
    if im.mode == "RGBA":
        out.putalpha(im.getchannel("A"))
    return out


def as_image(path: str) -> list[tuple[int | str, bytes]]:
    """The picture as it's shown (upright, an animation's first frame), as a bitmap and as a PNG with nothing else in it."""
    from PIL import ImageOps
    from .thumbs import _flatten, _profile
    with pics.open(path) as im, pics.room(im):
        if im.width * im.height > MAX_PIXELS:
            raise ValueError("That picture is too large to copy as an image: copy the file instead.")
        im.seek(0)
        im = ImageOps.exif_transpose(im)
        profile = _profile(im)
        clear = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
        png = im.convert("RGBA") if clear else _flatten(im)
        flat = _flatten(im)
    png, flat = _srgb(png, profile), _srgb(flat, profile)
    png.info.clear()
    a, b = io.BytesIO(), io.BytesIO()
    png.save(a, "PNG", compress_level=1)
    flat.save(b, "BMP")
    return [(PNG, a.getvalue()), (CF_DIB, b.getvalue()[14:])]  # (a bitmap on the clipboard has no file header)


def put(formats: list[tuple[int | str, bytes]]) -> None:
    """These on the clipboard, in place of what was there. OSError when Windows won't (another program has it open)."""
    from ctypes import wintypes
    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    k.GlobalAlloc.restype = k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    for fn in (k.GlobalLock, k.GlobalUnlock, k.GlobalFree):
        fn.argtypes = [ctypes.c_void_p]
    u.OpenClipboard.argtypes = [wintypes.HWND]
    u.SetClipboardData.argtypes, u.SetClipboardData.restype = [wintypes.UINT, ctypes.c_void_p], ctypes.c_void_p
    u.RegisterClipboardFormatW.argtypes, u.RegisterClipboardFormatW.restype = [wintypes.LPCWSTR], wintypes.UINT
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.DestroyWindow.argtypes = [wintypes.HWND]

    # an owner of its own (a message-only window): without one, EmptyClipboard leaves nobody to give the data to
    hwnd = u.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, wintypes.HWND(-3), None, None, None)
    if not hwnd:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        for n in range(20):  # (a clipboard manager may be reading it just now)
            if u.OpenClipboard(hwnd):
                break
            time.sleep(0.05)
        else:
            raise OSError("another program is using the clipboard")
        try:
            if not u.EmptyClipboard():
                raise ctypes.WinError(ctypes.get_last_error())
            for fmt, data in formats:
                mem = k.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
                if not mem:
                    raise MemoryError
                at = k.GlobalLock(mem)
                if not at:
                    k.GlobalFree(mem)
                    raise MemoryError
                ctypes.memmove(at, data, len(data))
                k.GlobalUnlock(mem)
                if not u.SetClipboardData(u.RegisterClipboardFormatW(fmt) if isinstance(fmt, str) else fmt, mem):  # (it's Windows' from then on)
                    err = ctypes.get_last_error()
                    k.GlobalFree(mem)
                    raise ctypes.WinError(err)
        finally:
            u.CloseClipboard()
    finally:
        u.DestroyWindow(hwnd)
