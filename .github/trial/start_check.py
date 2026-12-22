"""The trial's start check: does the Gallery start here, index made-up pictures and answer? Each step says what it found
and the next goes on, so one that breaks doesn't hide the rest. Everything it uses is in DIR/work, made for it.

    python .github/trial/start_check.py --out DIR

DIR gets start.md (the list), server.txt (what the server printed) and the Gallery's own log.txt. What would open
Explorer or fill the Recycle Bin is left out on Windows, where this is only tried.
"""
import argparse
import importlib
import json
import os
import pkgutil
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
import unicodedata
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
WINDOWS = os.name == "nt"
STEPS = []


def step(name):
    """Runs the function at once: what it returns is what was found, an exception is a failure."""
    def go(fn):
        try:
            ok, said = True, fn() or "yes"
        except Exception as ex:
            ok, said = False, f"{type(ex).__name__}: {ex}"
            traceback.print_exc()
        STEPS.append((name, ok, str(said)))
        print(f"{'ok    ' if ok else 'BROKEN'} {name}: {said}", flush=True)
        return ok
    return go


def until(fn, seconds, what):
    end = time.time() + seconds
    while True:
        got = fn()
        if got:
            return got
        if time.time() > end:
            raise TimeoutError(f"{what}: not after {seconds} s")
        time.sleep(0.25)


class Gallery:
    def __init__(self, out, data):
        self.cmd = [sys.executable, "-m", "mlgallery", "--server", "--data", data]
        self.out, self.p, self.url = out, None, None

    def start(self):
        said = queue.Queue()
        self.p = subprocess.Popen(self.cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")

        def read(p=self.p):
            with open(os.path.join(self.out, "server.txt"), "a", encoding="utf-8") as f:
                for line in p.stdout:
                    f.write(line)
                    f.flush()
                    said.put(line.strip())
            said.put(None)
        threading.Thread(target=read, daemon=True).start()
        end = time.time() + 60
        while time.time() < end:
            try:
                line = said.get(timeout=1)
            except queue.Empty:
                continue
            if line is None:
                raise RuntimeError(f"it ended with {self.p.wait()} before giving its address (server.txt)")
            if "/?t=" in line:
                self.url, self.token = line.split("/?t=")
                return
        raise TimeoutError("no address after 60 s")

    def raw(self, path, body=None):
        req = urllib.request.Request(self.url + path, data=None if body is None else json.dumps(body).encode(), method="GET" if body is None else "POST",
                                     headers={"X-MLG-Token": self.token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as ex:
            return ex.code, ex.read()

    def api(self, path, body=None):
        code, data = self.raw("/api" + path, body)
        if code != 200:
            raise RuntimeError(f"{path} answered {code}: {data[:300].decode('utf-8', 'replace')}")
        return json.loads(data)

    def files(self, folder=None):
        return self.api("/files?limit=500" + (f"&folder={folder}" if folder else ""))["items"]

    def quiet(self):
        s = self.api("/status")
        return s if not (s["scanning"] or s["queued"] or s["thumbs_pending"] or s["meta_pending"] or s["dates_pending"]) else None

    def stop(self):
        if self.p and self.p.poll() is None:
            self.p.terminate()
            try:
                return self.p.wait(20)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait()
                raise TimeoutError("still running 20 s after it was told to end") from None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    out = os.path.abspath(ap.parse_args().out)
    work = os.path.join(out, "work")
    os.makedirs(work)  # (never one that's there already)
    data, media, home, caps = (os.path.join(work, d) for d in ("data", "media", "home", "capitals"))
    os.environ.update(MLG_HOME=home, MLG_ML_DATA=os.path.join(work, "no-model-librarian"), MLG_DOWNLOADS=os.path.join(work, "no-downloads"),
                      MLG_CARD_ROOTS=os.path.join(work, "no-card"), MLG_UPDATE_API="http://127.0.0.1:9", MLG_NO_TAILSCALE="1",
                      PYTHONUNBUFFERED="1", PYTHONUTF8="1")
    from sample_media import make_image, make_library
    g = Gallery(out, data)
    kept = {}

    @step("Every module of the app can be imported")
    def _():
        import mlgallery
        bad, n = [], 0
        for m in pkgutil.walk_packages(mlgallery.__path__, "mlgallery."):
            if m.name.endswith("__main__"):
                continue
            n += 1
            try:
                importlib.import_module(m.name)
            except Exception as ex:
                bad.append(f"{m.name} ({type(ex).__name__}: {ex})")
        if bad:
            raise ImportError("; ".join(bad))
        return f"{n} modules"

    made = make_library(media, images=12, videos=1)
    os.makedirs(caps)
    make_image(os.path.join(caps, "Cat.png"), (320, 240), 1)
    make_image(os.path.join(caps, "cat.png"), (320, 240), 2)
    make_image(os.path.join(caps, "other.png"), (320, 240), 3)
    on_disk = sorted(os.listdir(caps))

    if step("It starts (--server) and gives its address")(lambda: g.start()):
        @step("The page and its script are served")
        def _():
            for path in (f"/?t={g.token}", "/ui/app.js"):
                code, body = g.raw(path)
                if code != 200 or not body:
                    raise RuntimeError(f"{path.split('?')[0]} answered {code}")

        @step("A folder is added and indexed")
        def _():
            g.api("/library/kind", {"kind": "ai"})
            kept["folder"] = g.api("/folders", {"path": media})["folder"]["id"]
            until(lambda: g.api("/status")["files"] >= len(made) and g.quiet(), 120, f"{len(made)} files indexed")
            have = {f["name"] for f in g.files(kept["folder"])}
            if have != {os.path.basename(p) for p in made}:
                raise RuntimeError(f"listed: {sorted(have)}")
            return f"{len(have)} files listed"

        @step("Their thumbnails come")
        def _():
            bad = []
            for f in g.files(kept["folder"]):
                code, body = g.raw(f"/api/thumb/{f['id']}")
                if code != 200 or body[8:12] != b"WEBP":
                    bad.append(f"{f['name']}: {code}")
            if bad:
                raise RuntimeError("; ".join(bad))
            return "for the video too" if any(p.endswith(".mp4") for p in made) else "(no video: no ffmpeg)"

        @step("The prompt and models are read")
        def _():
            one = next(f for f in g.files(kept["folder"]) if f["name"].endswith(".png"))
            gen = g.api(f"/file/{one['id']}/info")["generation"]
            if not (gen and gen.get("positive")):
                raise RuntimeError(f"generation: {gen}")
            return gen["source"]

        @step("A picture saved later shows up by itself (the folder watcher)")
        def _():
            began = time.time()
            make_image(os.path.join(media, "later.png"), (320, 240), 77)
            until(lambda: any(f["name"] == "later.png" for f in g.files(kept["folder"])), 60, "later.png")
            return f"after {time.time() - began:.1f} s"

        @step("One renamed outside the Gallery keeps its rating")
        def _():
            until(g.quiet, 60, "the index at rest")
            i = next(f["id"] for f in g.files(kept["folder"]) if f["name"] == "later.png")
            g.api(f"/file/{i}/mark", {"rating": 4})
            os.rename(os.path.join(media, "later.png"), os.path.join(media, "renamed.png"))
            f = until(lambda: next((f for f in g.files(kept["folder"]) if f["name"] == "renamed.png"), None), 60, "renamed.png")
            if f["id"] != i or f["rating"] != 4:
                raise RuntimeError(f"id {i} is now {f['id']}, its rating {f['rating']}")

        @step("Names with accents, composed and decomposed, are listed and opened")
        def _():
            names = [unicodedata.normalize("NFC", "caf\u00e9 one.png"), unicodedata.normalize("NFD", "caf\u00e9 two.png")]
            for k, n in enumerate(names):
                make_image(os.path.join(media, n), (320, 240), 200 + k)
            want = {unicodedata.normalize("NFC", n) for n in names}

            def there():
                return [f for f in g.files(kept["folder"]) if unicodedata.normalize("NFC", f["name"]) in want]
            until(lambda: len(there()) >= 2, 60, "both of them")
            until(g.quiet, 60, "the index at rest")
            got = there()
            codes = [g.raw(f"/api/thumb/{f['id']}")[0] for f in got]
            if len(got) != 2 or codes != [200, 200]:
                raise RuntimeError(f"{len(got)} rows, thumbnails {codes}")

        @step("Delete puts a file in the Gallery's Trash, and Undo brings it back")
        def _():
            f = next(f for f in g.files(kept["folder"]) if f["name"] == os.path.basename(made[0]))
            r = g.api("/ops/trash", {"selection": [f["id"]]})
            if os.path.exists(made[0]) or g.api("/status")["trash"] != 1:
                raise RuntimeError(f"still there: {r}")
            g.api(f"/ops/{g.api('/ops')['ops'][0]['id']}/undo", {})
            if not os.path.exists(made[0]) or g.api("/status")["trash"]:
                raise RuntimeError("it didn't come back")

        if not WINDOWS:  # (there it would go to the real Recycle Bin)
            @step("Emptying the Trash")
            def _():
                f = next(f for f in g.files(kept["folder"]) if f["name"] == os.path.basename(made[1]))
                g.api("/ops/trash", {"selection": [f["id"]]})
                r = g.api("/ops/empty", {})
                if g.api("/status")["trash"]:
                    raise RuntimeError(f"not emptied: {r}")
                return r

        @step("Cat.png and cat.png in one folder")
        def _():
            fid = g.api("/folders", {"path": caps})["folder"]["id"]
            until(lambda: len(g.files(fid)) >= len(on_disk), 30, f"on the disk {on_disk}, in the index {sorted(f['name'] for f in g.files(fid))}")
            until(g.quiet, 60, "the index at rest")
            got = sorted(f["name"] for f in g.files(fid))
            if got != on_disk:
                raise RuntimeError(f"on the disk {on_disk}, in the index {got}")
            kept["caps"] = fid
            return f"{got} indexed" + ("" if len(on_disk) == 3 else " (this disk takes the two names as one file)")

        if len(on_disk) == 3:
            @step("OTHER.png arriving beside other.png (the folder watcher), and both after a rescan")
            def _():
                make_image(os.path.join(caps, "OTHER.png"), (320, 240), 4)

                def names():
                    return sorted(f["name"] for f in g.files(kept["caps"]))
                until(lambda: "OTHER.png" in names(), 60, "OTHER.png")
                g.api(f"/folders/{kept['caps']}/scan", {})
                time.sleep(2)
                until(g.quiet, 60, "the index at rest")
                if names() != sorted(os.listdir(caps)):
                    raise RuntimeError(f"on the disk {sorted(os.listdir(caps))}, in the index {names()}")

            @step("Deleting cat.png leaves Cat.png, and Undo brings it back beside it")
            def _():
                f = next(f for f in g.files(kept["caps"]) if f["name"] == "cat.png")
                g.api("/ops/trash", {"selection": [f["id"]]})
                left = os.listdir(caps)
                if "Cat.png" not in left or "cat.png" in left:
                    raise RuntimeError(f"on the disk now: {left}")
                g.api(f"/ops/{g.api('/ops')['ops'][0]['id']}/undo", {})
                if not {"Cat.png", "cat.png"} <= set(os.listdir(caps)):
                    raise RuntimeError(f"after Undo: {os.listdir(caps)}")

        if not WINDOWS:  # (there they'd open Explorer)
            @step("Show in Explorer on a folder says it can't, plainly (501)")
            def _():
                code, body = g.raw(f"/api/folders/{kept['folder']}/reveal", {})
                if code != 501:
                    raise RuntimeError(f"it answered {code}: {body[:300].decode('utf-8', 'replace')}")

            @step("Show in Explorer on a file says it can't, plainly (501)")
            def _():
                code, body = g.raw(f"/api/file/{g.files(kept['folder'])[0]['id']}/reveal", {})
                if code != 501:
                    raise RuntimeError(f"it answered {code}: {body[:300].decode('utf-8', 'replace')}")

        @step("A second one on the same library is refused")
        def _():
            if WINDOWS:  # (it would say so in a message box)
                return "not tried on Windows"
            r = subprocess.run(g.cmd, cwd=ROOT, capture_output=True, text=True, timeout=60)
            if r.returncode != 1 or "already open" not in r.stderr:
                raise RuntimeError(f"it ended with {r.returncode}: {(r.stdout + r.stderr)[-300:]}")

        @step("It ends when told to, and starts again with everything there")
        def _():
            before = len(g.files())
            g.stop()
            g.start()
            until(g.quiet, 60, "the index at rest")
            if len(g.files()) != before:
                raise RuntimeError(f"{before} files before, {len(g.files())} after")
            return f"{before} files"
    try:
        g.stop()
    finally:
        for log in ("log.txt", "log.old.txt"):
            if os.path.isfile(os.path.join(data, log)):
                shutil.copy(os.path.join(data, log), out)
    bad = sum(not ok for _, ok, _ in STEPS)
    text = "\n".join([f"## {sys.platform}, start check: {len(STEPS) - bad} fine, {bad} broken", "", "| Step | | What it found |", "|---|---|---|",
                      *("| {} | {} | {} |".format(n, "ok" if ok else "**broken**", said.replace("|", "\\|").replace("<", "&lt;").replace("\n", " ")[:600])
                        for n, ok, said in STEPS)]) + "\n"
    with open(os.path.join(out, "start.md"), "w", encoding="utf-8") as f:
        f.write(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    shutil.rmtree(work, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
