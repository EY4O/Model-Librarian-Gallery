"""Build the installer: dist/Model-Librarian-Gallery-<version>-setup.exe (and its .sha256). One file to download and
run: it installs the portable Gallery for the user alone, with no administrator, adds it to the Start menu and to
Settings > Apps (with its uninstaller), and starts it. See tools/installer.cs.

    python tools/build_installer.py [--portable DIR|ZIP] [--out DIR]

  --portable  the portable folder to put inside, or its zip (release.py --full makes one). Its app\\ and launcher are
              this checkout's, put in here, so one built earlier on the same packages serves; one built on other
              packages is refused. Default: build one now (build_portable.py: it copies Python and ffmpeg from this PC)
  --out       where the installer goes (default: dist/)

Built with the C# compiler that comes with Windows (.NET Framework 4.5 or newer), like the launcher: nothing to install.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import build_portable  # noqa: E402
from mlgallery import VERSION  # noqa: E402

NAME = build_portable.NAME
MANIFEST = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity version="1.0.0.0" name="ModelLibrarianGallery.{kind}"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v2">
    <security><requestedPrivileges><requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges></security>
  </trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">
    <application><supportedOS Id="{{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}}"/></application>
  </compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
      <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>
    </windowsSettings>
  </application>
</assembly>
"""  # asInvoker: Windows would otherwise ask for an administrator for any program called "setup"


def _reqs(path: str) -> list[str]:
    with open(path, encoding="utf-8") as f:
        return sorted(line.split("#")[0].strip().lower() for line in f if line.split("#")[0].strip())


def stage(portable: str | None, work: str) -> str:
    """The portable folder, with this checkout's app\\ and launcher, in work/stage -> its path."""
    dst = os.path.join(work, "stage")
    if portable and portable.lower().endswith(".zip"):
        with zipfile.ZipFile(portable) as z:
            z.extractall(os.path.join(work, "unzipped"))
        found = [d for d, _, names in os.walk(os.path.join(work, "unzipped")) if f"{NAME}.exe" in names]
        if not found:
            sys.exit(f"{portable} has no portable Gallery in it ({NAME}.exe).")
        shutil.move(found[0], dst)
    elif portable:
        if not os.path.isfile(os.path.join(portable, f"{NAME}.exe")):
            sys.exit(f"{portable} isn't a portable Gallery ({NAME}.exe).")
        shutil.copytree(portable, dst)
    else:
        shutil.move(build_portable.main(["--out", os.path.join(work, "built")]), dst)
    for p in ("python/python.exe", "python/pythonw.exe", "app/requirements.txt"):
        if not os.path.isfile(os.path.join(dst, p)):
            sys.exit(f"The portable folder has no {p}.")
    if _reqs(os.path.join(dst, "app", "requirements.txt")) != _reqs(os.path.join(ROOT, "requirements.txt")):
        sys.exit("That portable folder was built on other packages than this checkout needs: build a new one (leave out --portable).")
    for p in ("app", "update"):
        shutil.rmtree(os.path.join(dst, p), ignore_errors=True)
    for p in ("running.lock",):
        if os.path.exists(os.path.join(dst, p)):
            os.remove(os.path.join(dst, p))
    build_portable.make_app(os.path.join(dst, "app"))
    build_portable.make_launcher(os.path.join(dst, f"{NAME}.exe"))
    with open(os.path.join(dst, "README.txt"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(build_portable.README)
    return dst


def payload(src: str, out: str) -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for d, dirs, names in os.walk(src):
            dirs[:] = sorted(x for x in dirs if x != "__pycache__")
            for n in sorted(names):
                p = os.path.join(d, n)
                z.write(p, os.path.relpath(p, src).replace(os.sep, "/"))


def make_programs(dst: str) -> None:
    """What an update brings besides the app (app\\bin\\ in its zip): the launcher and the uninstaller, and their SHA-256s. The
    Gallery puts them in place of its own when it next starts, where they differ (mlgallery/update.py, refresh_programs)."""
    os.makedirs(dst, exist_ok=True)
    build_portable.make_launcher(os.path.join(dst, f"{NAME}.exe"))
    with tempfile.TemporaryDirectory() as work:
        compile_cs(os.path.join(dst, "uninstall.exe"), work, "uninstall", [])
    with open(os.path.join(dst, "sha256.txt"), "w", encoding="utf-8", newline="\n") as f:
        for n in (f"{NAME}.exe", "uninstall.exe"):
            with open(os.path.join(dst, n), "rb") as p:
                f.write(f"{hashlib.sha256(p.read()).hexdigest()}  {n}\n")


def compile_cs(out: str, work: str, kind: str, resources: list[str]) -> None:
    man = os.path.join(work, f"{kind}.manifest")
    with open(man, "w", encoding="utf-8") as f:
        f.write(MANIFEST.format(kind=kind))
    build = os.path.join(work, "Build.cs")
    with open(build, "w", encoding="utf-8") as f:
        # (the uninstaller has no use for the version: without it, it's the same program from release to release)
        f.write(f'static class Build {{ public const string Version = "{VERSION if kind == "setup" else ""}"; }}\n')
    args = [build_portable.csc(), "/nologo", "/optimize+", "/target:winexe", f"/out:{out}", f"/win32manifest:{man}",
            "/win32icon:" + os.path.join(ROOT, "mlgallery", "ui", "icon.ico"),
            "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll"]
    if kind == "uninstall":
        args.append("/define:UNINSTALLER")
    args += [f"/resource:{r},{os.path.basename(r)}" for r in resources]
    args += [os.path.join(HERE, "installer.cs"), build]
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode or not os.path.isfile(out):
        sys.exit(f"The {kind} program didn't build:\n" + (r.stdout + r.stderr).strip())
    if kind == "uninstall":
        build_portable.steady(out)


def main(argv=None) -> str:
    ap = argparse.ArgumentParser()
    ap.add_argument("--portable")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    out = os.path.join(a.out, f"Model-Librarian-Gallery-{VERSION}-setup.exe")
    with tempfile.TemporaryDirectory() as work:
        print("the portable folder", "from " + a.portable if a.portable else "(built now)")
        src = stage(a.portable, work)
        print("the payload")
        zp = os.path.join(work, "payload.zip")
        payload(src, zp)
        print("the uninstaller and setup")
        un = os.path.join(work, "uninstall.exe")
        compile_cs(un, work, "uninstall", [])
        compile_cs(out, work, "setup", [zp, un])
    with open(out, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    with open(out + ".sha256", "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{sha}  {os.path.basename(out)}\n")
    print(f"built {out} ({os.path.getsize(out) / 1e6:.0f} MB)")
    return out


if __name__ == "__main__":
    main()
