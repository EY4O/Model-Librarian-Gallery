"""Make a release: the update zip (and with --full, the whole portable folder and the installer) in dist/, and a preview of
it; with --publish, the GitHub release.

    python tools/release.py [--full | --portable ZIP | --ready] [--notes FILE] [--publish [--untested]]

  dist/mlgallery-<version>.zip          the portable folder's app\\ (mlgallery\\, start.pyw, requirements.txt), with the
                                        launcher and the uninstaller in bin\\: what a Gallery with Updates on downloads;
                                        the same bytes for the same code
  dist/mlgallery-<version>.zip.sha256   its SHA-256 (the Gallery also takes GitHub's own digest of the asset)
  --full          also dist/Model-Librarian-Gallery-<version>-portable.zip: the whole folder (about 270 MB), for a first
                  install and for a release that needs other packages (the Gallery won't update itself across those);
                  and dist/Model-Librarian-Gallery-<version>-setup.exe (and .sha256), the installer made from it
  --portable ZIP  --full, from an earlier release's portable zip instead of a new build: its Python, packages and ffmpeg
                  with this checkout's app\\ and launcher (refused if it was built on other packages)
  --ready         builds nothing: the five files already in dist/, checked to be this checkout's
  --notes FILE    the release notes (Markdown, UTF-8). Default: HEAD's commit message
  --publish       creates the release v<version> on GitHub with gh and attaches the files (the tree must be clean, HEAD
                  pushed to origin/main, GitHub's tests passed for it, and the tag new). Without it, nothing leaves this PC
  --untested      publishes though GitHub's tests for HEAD failed, haven't ended or never ran (it says which)

Only this version's own files are written in dist/; the others there stay.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import build_installer  # noqa: E402
import build_portable  # noqa: E402
from mlgallery import VERSION  # noqa: E402

DIST = os.path.join(ROOT, "dist")
STAMP = (2020, 1, 1, 0, 0, 0)  # every entry dated the same, so the zip's bytes depend only on its contents


def zip_folder(src: str, out: str, prefix: str = "") -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for d, dirs, names in os.walk(src):
            dirs.sort()
            for n in sorted(names):
                p = os.path.join(d, n)
                info = zipfile.ZipInfo(prefix + os.path.relpath(p, src).replace(os.sep, "/"), STAMP)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                with open(p, "rb") as f:
                    z.writestr(info, f.read())


def sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def update_zip(dist: str = DIST) -> str:
    """dist/mlgallery-<version>.zip and its .sha256 -> the zip's path."""
    os.makedirs(dist, exist_ok=True)
    out = os.path.join(dist, f"mlgallery-{VERSION}.zip")
    with tempfile.TemporaryDirectory() as tmp:
        build_portable.make_app(tmp)
        build_installer.make_programs(os.path.join(tmp, "bin"))
        zip_folder(tmp, out)
    with open(out + ".sha256", "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{sha256(out)}  {os.path.basename(out)}\n")
    return out


def full_zip(dist: str = DIST, portable: str | None = None) -> str:
    """The whole portable folder zipped: built now, or an earlier zip's with this checkout's app\\ and launcher."""
    out = os.path.join(dist, f"Model-Librarian-Gallery-{VERSION}-portable.zip")
    with tempfile.TemporaryDirectory() as tmp:
        pkg = build_installer.stage(portable, tmp) if portable else build_portable.main(["--out", tmp])
        part = os.path.join(tmp, "portable.zip")
        zip_folder(pkg, part, prefix=build_portable.NAME + "/")
        shutil.move(part, out)  # (only once it's whole: the zip it's made from may be this very one)
    return out


def ready(dist: str = DIST) -> list[str]:
    """The five files of this version already in dist/, if they're what this checkout makes."""
    z, setup = os.path.join(dist, f"mlgallery-{VERSION}.zip"), os.path.join(dist, f"Model-Librarian-Gallery-{VERSION}-setup.exe")
    full = os.path.join(dist, f"Model-Librarian-Gallery-{VERSION}-portable.zip")
    files = [z, z + ".sha256", full, setup, setup + ".sha256"]
    missing = [os.path.basename(p) for p in files if not os.path.isfile(p)]
    if missing:
        sys.exit(f"Not in {dist}: {', '.join(missing)}. Build them first (--full or --portable).")
    for p in (z, setup):
        with open(p + ".sha256", encoding="utf-8") as f:
            if f.read().split()[:1] != [sha256(p)]:
                sys.exit(f"{os.path.basename(p)} isn't what its .sha256 says: build it again.")
    with tempfile.TemporaryDirectory() as tmp:
        same = sha256(update_zip(tmp)) == sha256(z)
    with zipfile.ZipFile(z) as a, zipfile.ZipFile(full) as b:
        inside = {i.filename: i.CRC for i in b.infolist()}
        same = same and all(inside.get(f"{build_portable.NAME}/app/{i.filename}") == i.CRC for i in a.infolist() if not i.filename.startswith("bin/"))
    if not same or os.path.getmtime(setup) < os.path.getmtime(full):
        sys.exit("The files in dist/ were made from other code than this checkout's: build them again (--full or --portable).")
    return files


def git(*args: str) -> str:
    # (git writes UTF-8: read as Windows' own code page, a − or ★ in the notes came out as âˆ’ on GitHub)
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


def release_notes(path: str | None = None) -> str:
    """The notes from a file, or HEAD's commit message; never with a line about who or what wrote them."""
    if path:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read().strip()
    else:
        text = git("log", "-1", "--format=%B")
    if not text:
        sys.exit("The release notes are empty.")
    for line in text.splitlines():
        if re.search(r"co-authored-by|generated (with|by)|\bclaude\b|\banthropic\b", line, re.I):
            sys.exit(f"The release notes have an attribution line, which these never carry: {line.strip()}")
    return text


def tests_said(sha: str) -> str | None:
    """What's wrong with GitHub's tests (the Tests workflow) for that commit, or None: the newest run passed."""
    r = subprocess.run(["gh", "run", "list", "--workflow", "tests.yml", "--commit", sha, "--limit", "1", "--json", "status,conclusion,url"],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        return "couldn't be asked about: " + (r.stderr or "").strip()
    runs = json.loads(r.stdout or "[]")
    if not runs:
        return "haven't run"
    if runs[0]["status"] != "completed":
        return f"haven't ended yet ({runs[0]['url']})"
    return None if runs[0]["conclusion"] == "success" else f"didn't pass: {runs[0]['conclusion']} ({runs[0]['url']})"


def publish(files: list[str], notes: str | None = None, untested: bool = False) -> None:
    tag = f"v{VERSION}"
    notes = notes or release_notes()
    if git("status", "--porcelain"):
        sys.exit("Commit everything first: the release is made from HEAD.")
    git("fetch", "-q", "origin", "main")
    if subprocess.run(["git", "merge-base", "--is-ancestor", "HEAD", "origin/main"], cwd=ROOT).returncode:
        sys.exit("Push to origin/main first: the release points at a commit GitHub has.")
    if subprocess.run(["gh", "release", "view", tag], cwd=ROOT, capture_output=True).returncode == 0:
        sys.exit(f"{tag} is already released: bump VERSION in mlgallery/__init__.py.")
    head = git("rev-parse", "HEAD")
    wrong = tests_said(head)
    if wrong and not untested:
        sys.exit(f"GitHub's tests for {head[:7]} {wrong}. Fix that first, or add --untested to publish all the same.")
    if wrong:
        print(f"Publishing all the same (--untested): GitHub's tests for {head[:7]} {wrong}.")
    # (the notes through stdin: as UTF-8 whatever the code page, and as long as they like)
    subprocess.run(["gh", "release", "create", tag, *files, "--title", VERSION, "--notes-file", "-", "--target", head],
                   cwd=ROOT, check=True, input=notes, text=True, encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Make a release's files in dist/ and show it; --publish puts it on GitHub.")
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--full", action="store_true", help="also the whole portable folder, built now, and the installer")
    what.add_argument("--portable", metavar="ZIP", help="--full, from an earlier portable zip on the same packages")
    what.add_argument("--ready", action="store_true", help="build nothing: the files already in dist/")
    ap.add_argument("--notes", metavar="FILE", help="the release notes (default: HEAD's commit message)")
    ap.add_argument("--publish", action="store_true", help="create the GitHub release with gh")
    ap.add_argument("--untested", action="store_true", help="publish though GitHub's tests for this commit didn't pass")
    a = ap.parse_args(argv)
    for out in (sys.stdout, sys.stderr):
        if hasattr(out, "reconfigure"):
            out.reconfigure(encoding="utf-8")
    notes = release_notes(a.notes)  # (first: a wrong one is known before the long build)
    if a.ready:
        files = ready(DIST)
    else:
        z = update_zip(DIST)
        files = [z, z + ".sha256"]
        if a.full or a.portable:
            files.append(full_zip(DIST, a.portable))
            setup = build_installer.main(["--portable", files[-1], "--out", DIST])
            files += [setup, setup + ".sha256"]
    print(f"\nv{VERSION}, from {git('log', '-1', '--format=%h %s')}\n")
    for p in files:
        print(f"  {os.path.getsize(p):>12,}  {p}")
    if len(files) < 5:
        print("  (the update alone: no portable folder or installer. --full or --portable makes those too)")
    print(f"\n{notes}\n")
    if not a.publish:
        print("Nothing is published: this is what it would be. To publish these files: --ready --publish" + (f' --notes "{a.notes}"' if a.notes else ""))
        return
    publish(files, notes, a.untested)
    print(f"released v{VERSION}")


if __name__ == "__main__":
    main()
