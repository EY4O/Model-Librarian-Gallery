"""The installer (tools/build_installer.py, tools/installer.cs), end to end: built from the portable zip in dist/, installed
silently into tests/out (its shortcuts there too, no Settings > Apps entry), started, updated over, uninstalled.

Slow (about two minutes) and needs a portable zip in dist/ (release.py --full) and Windows' C# compiler: it runs only
with MLG_TEST_INSTALLER=1. Settings > Apps (the registry) and the real Start menu aren't tried here: check them by hand.
"""
import glob
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ZIPS = sorted(glob.glob(os.path.join(ROOT, "dist", "Model-Librarian-Gallery-*-portable.zip")))
NAME = "Model Librarian Gallery"
pytestmark = pytest.mark.skipif(os.name != "nt" or not ZIPS or os.environ.get("MLG_TEST_INSTALLER") != "1",
                                reason="the installer test: Windows, a portable zip in dist/, and MLG_TEST_INSTALLER=1")


@pytest.fixture(scope="module")
def setup_exe(tmp_path_factory):
    out = tmp_path_factory.mktemp("setup")
    subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_installer.py"), "--portable", ZIPS[-1], "--out", str(out)], check=True)
    from mlgallery import VERSION
    exe = out / f"Model-Librarian-Gallery-{VERSION}-setup.exe"
    assert exe.is_file() and (out / (exe.name + ".sha256")).is_file()
    return str(exe)


@pytest.fixture
def where(tmp_path):
    d = {k: tmp_path / k for k in ("start", "desk", "data")}
    for p in d.values():
        p.mkdir()
    d["dir"] = tmp_path / "Programs" / NAME
    d["common"] = [f"--start-menu={d['start']}", f"--desktop={d['desk']}", "--no-registry"]
    return d


def run(exe, *args):
    r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=300)
    return r.returncode, r.stderr.strip()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def lnk_target(lnk):
    ps = "(New-Object -ComObject WScript.Shell).CreateShortcut($env:L).TargetPath"
    return subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=dict(os.environ, L=str(lnk)), capture_output=True, text=True).stdout.strip()


def gone(path, seconds=20):
    for _ in range(seconds * 4):
        if not os.path.exists(path):
            return True
        time.sleep(0.25)
    return False


def test_install_run_update_uninstall(setup_exe, where):
    d = where["dir"]
    assert run(setup_exe, "/S", f"--dir={d}", "--desktop-shortcut", "--no-launch", *where["common"]) == (0, "")
    for p in (f"{NAME}.exe", "uninstall.exe", "python/pythonw.exe", "app/start.pyw", "app/mlgallery/__init__.py"):
        assert (d / p).is_file(), p
    assert not (d / "mlg-setup").exists()  # (where it was unpacked: moved in, and gone)
    for folder in ("start", "desk"):
        assert lnk_target(where[folder] / f"{NAME}.lnk").lower() == str(d / f"{NAME}.exe").lower()
    # as after an update inside the app: the programs beside app\\ are older (a byte more does it) than the ones in its bin\\
    subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'tools'); import build_installer; build_installer.make_programs(sys.argv[1])",
                    str(d / "app" / "bin")], cwd=ROOT, check=True)
    for p in (f"{NAME}.exe", "uninstall.exe"):
        assert (d / p).read_bytes() == (d / "app" / "bin" / p).read_bytes()  # (the same source: the same program)
        with open(d / p, "ab") as f:
            f.write(b"-")
    # it starts, from its own launcher and Python, with the version just built
    port = free_port()
    env = dict(os.environ, MLG_DATA=str(where["data"]), MLG_ML_DATA=str(where["data"] / "no-ml"), MLG_NO_TAILSCALE="1", MLG_CARD_ROOTS="")
    p = subprocess.Popen([str(d / f"{NAME}.exe"), "--server", "--port", str(port)], env=env, stdout=subprocess.PIPE, text=True)
    url = p.stdout.readline().strip()  # (the Gallery's own line, through the launcher)
    base, token = url.split("/?t=")
    try:
        req = urllib.request.Request(base + "/api/settings", headers={"X-MLG-Token": token})
        st = json.load(urllib.request.urlopen(req, timeout=30))
        from mlgallery import VERSION
        assert st["version"] == VERSION and st["update"]["portable"] is True  # (it can update itself where it's installed)
        for p in (f"{NAME}.exe", "uninstall.exe"):  # (the launcher that started it, too)
            assert (d / p).read_bytes() == (d / "app" / "bin" / p).read_bytes()
        assert os.listdir(d / "update") == []
        # not over a Gallery that's open
        code, err = run(setup_exe, "/S", f"--dir={d}", "--no-launch", *where["common"])
        assert code == 1 and "open from that folder" in err
    finally:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object { $_.CommandLine -like ('*' + $env:D + '*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; $_.ProcessId }"],
                             env=dict(os.environ, D=str(d)), capture_output=True, text=True)
        assert out.stdout.strip()  # (the one started here, stopped)
    time.sleep(1)
    # an update (or repair) over it: the index stays
    (d / "notes of mine.txt").write_text("mine")
    assert run(setup_exe, "/S", f"--dir={d}", "--no-launch", *where["common"]) == (0, "")
    assert (where["data"] / "library.db").is_file()
    assert not (d / "mlg-setup").exists() and not (d / "app" / "bin").exists() and (d / "notes of mine.txt").read_text() == "mine"
    # with a file of its Python open it can't be: the one that's there stays whole
    with open(d / "python" / "python.exe", "rb"):
        code, err = run(setup_exe, "/S", f"--dir={d}", "--no-launch", *where["common"])
    assert code == 1 and "Nothing was changed" in err and not (d / "mlg-setup").exists()
    assert (d / "app" / "mlgallery" / "__init__.py").is_file() and (d / f"{NAME}.exe").is_file()
    # uninstalled: the program and its shortcuts go, the index and anything of yours in the folder stay
    assert run(str(d / "uninstall.exe"), "/S", f"--data={where['data']}", *where["common"]) == (0, "")
    assert gone(d / "python") and gone(d / f"{NAME}.exe")
    assert sorted(os.listdir(d)) == ["notes of mine.txt"]
    assert not (where["start"] / f"{NAME}.lnk").exists() and not (where["desk"] / f"{NAME}.lnk").exists()
    assert (where["data"] / "library.db").is_file()


def test_uninstall_with_the_data_and_only_its_own_shortcuts(setup_exe, where):
    d = where["dir"]
    assert run(setup_exe, "/S", f"--dir={d}", "--no-launch", *where["common"]) == (0, "")
    (where["data"] / "settings.json").write_text("{}")
    # a shortcut by the same name to another Gallery (a checkout, say) stays
    subprocess.run(["powershell", "-NoProfile", "-Command", "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:L); $s.TargetPath=$env:T; $s.Save()"],
                   env=dict(os.environ, L=str(where["desk"] / f"{NAME}.lnk"), T=sys.executable), check=True)
    assert run(str(d / "uninstall.exe"), "/S", "--delete-data", f"--data={where['data']}", *where["common"]) == (0, "")
    assert gone(d) and gone(where["data"])
    assert (where["desk"] / f"{NAME}.lnk").exists()


def test_not_into_a_folder_of_other_things(setup_exe, where, tmp_path):
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "photo.jpg").write_bytes(b"x")
    code, err = run(setup_exe, "/S", f"--dir={busy}", "--no-launch", *where["common"])
    assert code == 1 and "other things in it" in err and os.listdir(busy) == ["photo.jpg"]
    code, err = run(setup_exe, "/S", "--dir=" + os.path.splitdrive(str(tmp_path))[0] + "\\", "--no-launch", *where["common"])
    assert code == 1 and "whole drive" in err


def test_folders_called_python_and_app_are_someones_own(setup_exe, where, tmp_path):
    mine = tmp_path / "mine"
    for k in ("python", "app"):
        (mine / k).mkdir(parents=True)
        (mine / k / "work.py").write_text("mine")
    code, err = run(setup_exe, "/S", f"--dir={mine}", "--no-launch", *where["common"])
    assert code == 1 and "other things in it" in err
    assert [(mine / k / "work.py").read_text() for k in ("app", "python")] == ["mine", "mine"]
    # an install cut short (the program and some of the rest) is gone on with
    cut = tmp_path / "cut"
    (cut / "python").mkdir(parents=True)
    (cut / f"{NAME}.exe").write_bytes(b"MZ")
    assert run(setup_exe, "/S", f"--dir={cut}", "--no-launch", *where["common"]) == (0, "")
    assert (cut / "app" / "mlgallery" / "__init__.py").is_file() and (cut / "python" / "python.exe").is_file()


def test_only_the_gallerys_own_data_is_deleted(setup_exe, where, tmp_path):
    """A data folder that holds other things too (MLG_DATA can be any folder): those stay, and so does the folder."""
    d, data = where["dir"], where["data"]
    assert run(setup_exe, "/S", f"--dir={d}", "--no-launch", *where["common"]) == (0, "")
    for p in ("library.db", "library.db-wal", "settings.json", "libraries.json", "thumbs/ab/x.webp", "backups/library-2026-01-01.db", "webview/x",
              "tailscale-cert/pc.example.ts.net.key", "photo.jpg", "My things/a.txt"):
        (data / p).parent.mkdir(parents=True, exist_ok=True)
        (data / p).write_text("x")
    assert run(str(d / "uninstall.exe"), "/S", "--delete-data", f"--data={data}", *where["common"]) == (0, "")
    assert gone(d) and gone(data / "library.db")
    time.sleep(1)
    assert sorted(os.listdir(data)) == ["My things", "photo.jpg"]
    # the program alone among other things (a copy in Downloads) isn't a Gallery folder: nothing of it is replaced
    busy = tmp_path / "busy"
    (busy / "python").mkdir(parents=True)
    (busy / "python" / "mine.py").write_text("mine")
    (busy / f"{NAME}.exe").write_bytes(b"MZ")
    (busy / "photo.jpg").write_bytes(b"x")
    code, err = run(setup_exe, "/S", f"--dir={busy}", "--no-launch", *where["common"])
    assert code == 1 and "other things in it" in err and (busy / "python" / "mine.py").read_text() == "mine"
