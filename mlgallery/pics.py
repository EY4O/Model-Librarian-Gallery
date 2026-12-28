"""Opening a picture: every one goes through here.

Pillow refuses a very big picture (it could fill the memory), at a size a 200-megapixel phone photo is over. The limit
here is set on purpose, and a picture over it says so. Only the kinds of picture the Gallery shows are read, whatever
a file's name says it is.
"""
from __future__ import annotations

import builtins
import contextlib
import functools
import threading
import warnings

LIMIT = 400_000_000   # pixels: over 1 GB once opened
BIG = 80_000_000      # from here on, opened one at a time
KINDS = ("PNG", "JPEG", "WEBP", "GIF", "HEIF", "AVIF", "TIFF", "BMP")
_big = threading.Lock()


class TooBig(ValueError):
    def __init__(self):
        super().__init__(f"The picture is over {LIMIT // 1_000_000} megapixels, more than the Gallery opens.")


@functools.lru_cache(1)
def _kinds() -> tuple[str, ...]:
    from PIL import Image
    Image.init()
    Image.MAX_IMAGE_PIXELS = LIMIT // 2  # (it warns from here, and refuses twice as many)
    warnings.simplefilter("ignore", Image.DecompressionBombWarning)
    return tuple(k for k in KINDS if k in Image.OPEN)


def open(source):  # noqa: A001 - pics.open, as Image.open
    """Image.open for a file's path or its bytes (io.BytesIO). Raises TooBig, or what Pillow does."""
    from PIL import Image
    kinds = _kinds()
    try:
        return Image.open(source, formats=kinds)
    except Image.DecompressionBombError:
        raise TooBig() from None


def animated(im) -> bool:
    """Does it move? (A phone's JPEG with a second picture inside, for HDR or depth, doesn't: MPO, to Pillow.)"""
    return im.format != "MPO" and getattr(im, "n_frames", 1) > 1


def lossless(path: str) -> bool:
    """Is it a WebP that holds its picture exactly (saved again, it should go on doing so)?"""
    try:
        with builtins.open(path, "rb") as f:
            if f.read(12)[8:] != b"WEBP":
                return False
            while len(head := f.read(8)) == 8:
                if head[:4] in (b"VP8L", b"VP8 "):
                    return head[:4] == b"VP8L"
                size = int.from_bytes(head[4:], "little")
                f.seek(size + (size & 1), 1)
    except OSError:
        pass
    return False


def room(im):
    """`with pics.room(im):` around the work that opens the whole picture: the big ones wait for each other."""
    return _big if im.width * im.height > BIG else contextlib.nullcontext()
