"""A stand-in for ffmpeg (for a PC without it; test_frames tries the real one too, where there is one): frames as flat colours, one per moment, so a test can tell
which frame it got. Writes a PNG where ffmpeg would (stdout for "-"); as ffprobe, a 3 s clip of 320 x 180. The tests'
ffmpeg.cmd and ffprobe.cmd run it."""
import io
import os
import re
import sys

from PIL import Image

W, H = 320, 180


def colour(t: float) -> tuple:
    k = int(round(t * 4))  # (a quarter second apart, a different colour)
    return ((k * 40) % 256, (k * 90 + 30) % 256, (k * 150 + 60) % 256)


def main(argv):
    if os.environ.get("FAKE_FFMPEG_LOG"):
        with open(os.environ["FAKE_FFMPEG_LOG"], "a", encoding="utf-8") as log:  # (what it was asked: a test reads it)
            log.write(" ".join(argv) + "\n")
    if "-show_entries" in argv:  # (as ffprobe: a 3 s clip)
        print("width=320\nheight=180\nduration=3.000000")
        return 0
    if "-i" not in argv:
        return 1
    t = float(argv[argv.index("-ss") + 1]) if "-ss" in argv else 0.0
    vf = argv[argv.index("-vf") + 1] if "-vf" in argv else ""
    shown = re.search(r"gte\(t,([\d.]+)\)", vf)  # (frames.grab: that long after where it starts reading)
    t += float(shown.group(1)) if shown else 0.0
    tile = re.search(r"tile=(\d+)x1", vf)
    if tile:
        n = int(tile.group(1))
        h = int(re.search(r"scale=-2:(\d+)", vf).group(1))
        w = round(h * W / H)
        im = Image.new("RGB", (w * n, h))
        for k in range(n):
            im.paste(Image.new("RGB", (w, h), colour(k)), (k * w, 0))
    else:
        im = Image.new("RGB", (W, H), colour(t))
    out = io.BytesIO()
    im.save(out, "PNG")
    if argv[-1] == "-":
        sys.stdout.buffer.write(out.getvalue())
    else:
        open(argv[-1], "wb").write(out.getvalue())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
