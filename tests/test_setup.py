"""Setup's own steps (tools/installer.cs), stopped at every one of them: a tiny made-up Gallery inside a real setup.exe, installed
only into the test's own folder (its shortcuts there too, no Settings > Apps entry, nothing started). Quick, unlike
test_installer, which installs the real one."""
import os
import shutil
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_installer  # noqa: E402
import build_portable  # noqa: E402

NAME = "Model Librarian Gallery"
WORK = "mlg-setup"


def tree(d):
    """Everything in a folder: {path: its bytes, or None for an empty folder}."""
    out = {}
    for at, dirs, names in os.walk(d):
        for n in names:
            with open(os.path.join(at, n), "rb") as f:
                out[os.path.relpath(os.path.join(at, n), d).replace(os.sep, "/")] = f.read()
        if not dirs and not names and at != str(d):
            out[os.path.relpath(at, d).replace(os.sep, "/")] = None
    return out


def put(d, files):
    for name, data in files.items():
        p = os.path.join(d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """A setup.exe with a tiny Gallery in it (its python.exe is a stand-in that does nothing), what it installs, and an old one."""
    if os.name != "nt":
        pytest.skip("setup is a Windows program")
    try:
        csc = build_portable.csc()
    except SystemExit:
        pytest.skip("no C# compiler (.NET Framework 4)")
    d = tmp_path_factory.mktemp("made")
    (d / "nothing.cs").write_text("static class P { static int Main() { return 0; } }")
    subprocess.run([csc, "/nologo", "/target:exe", f"/out:{d / 'nothing.exe'}", str(d / "nothing.cs")], check=True, capture_output=True)
    nothing = (d / "nothing.exe").read_bytes()
    new = {f"{NAME}.exe": b"MZ new", "README.txt": b"new", "python/python.exe": nothing, "python/Lib/new.py": b"new", "app/start.pyw": b"new",
           "app/mlgallery/__init__.py": b'VERSION = "2.0.0"\n', "ffmpeg/ffmpeg.exe": b"new"}
    put(d / "src", new)
    build_installer.payload(str(d / "src"), str(d / "payload.zip"))
    build_installer.compile_cs(str(d / "uninstall.exe"), str(d), "uninstall", [])
    build_installer.compile_cs(str(d / "setup.exe"), str(d), "setup", [str(d / "payload.zip"), str(d / "uninstall.exe")])
    un = (d / "uninstall.exe").read_bytes()
    new["uninstall.exe"] = un
    old = {f"{NAME}.exe": b"MZ old", "README.txt": b"old", "python/python.exe": b"old", "python/Lib/old.py": b"old", "app/start.pyw": b"old",
           "app/mlgallery/__init__.py": b'VERSION = "1.0.0"\n', "ffmpeg/ffmpeg.exe": b"old", "update/ready": b"1.0.1", "running.lock": b"",
           "uninstall.exe": un, "notes of mine.txt": b"mine"}
    return {"exe": str(d / "setup.exe"), "new": new, "old": old, "updated": dict(new, **{"notes of mine.txt": b"mine"})}


def run(exe, *args, tmp):
    common = [f"--start-menu={tmp / 'start'}", f"--desktop={tmp / 'desk'}", "--no-registry"]
    r = subprocess.run([str(exe), "/S", *args, *common], capture_output=True, text=True, timeout=120)
    return r.returncode, r.stderr.strip()


def setup(made, d, tmp, *args):
    return run(made["exe"], f"--dir={d}", "--no-launch", *args, tmp=tmp)


def failing(made, tmp, files):
    """Setup over `files`, failing at each of its steps in turn, until it gets by -> [(what it said, the folder then)], and the last folder."""
    said = []
    for n in range(1, 60):
        d = tmp / f"at{n}"
        put(d, files)
        code, err = setup(made, d, tmp, f"--stop-at={n}")
        if code == 0:
            return said, d
        assert f"Stopped at step {n}" in err
        said.append((err, tree(d) if d.exists() else {}))
    raise AssertionError("setup never got by")


def test_a_setup_that_fails_at_any_step_leaves_the_old_one(made, tmp_path):
    said, d = failing(made, tmp_path, made["old"])
    assert len(said) > 20  # (unpacking, the old parts aside, the new ones in, and settling it)
    for n, (err, after) in enumerate(said, 1):
        assert after == made["old"] and "Nothing was changed: version 1.0.0 is as it was" in err, n
    # failing after that, at clearing the old one away, it's installed all the same, and the next one clears it
    left = tree(d)
    assert {k: v for k, v in left.items() if not k.startswith(WORK + "/")} == made["updated"] and f"{WORK}/old/README.txt" in left
    assert setup(made, d, tmp_path) == (0, "") and tree(d) == made["updated"]


def test_a_first_install_that_fails_leaves_nothing(made, tmp_path):
    said, d = failing(made, tmp_path, {})
    assert len(said) > 10 and all(after == {} and "Nothing was installed" in err for err, after in said)
    assert setup(made, tmp_path / "gone", tmp_path, "--stop-at=3")[0] == 1 and not (tmp_path / "gone").exists()  # (nor the folder it made)


@pytest.mark.parametrize("before", ["old", "nothing"])
def test_a_setup_that_was_killed_is_put_right_by_the_next(made, tmp_path, before):
    files = made["old"] if before == "old" else {}
    want = made["updated"] if before == "old" else made["new"]
    for n in range(1, 60):
        d = tmp_path / f"d{n}"
        put(d, files)
        code, _ = setup(made, d, tmp_path, f"--die-at={n}")
        if code == 0:
            break
        assert (d / WORK).is_dir(), n  # (killed: what it was at is still there)
        left = tree(d)
        if before == "old" and f"{WORK}/swap.txt" in left:  # until it's settled, all of the old one is still there, in its place or aside
            assert all(files[p] in (left.get(p), left.get(f"{WORK}/old/{p}")) for p in files), n
        if n % 3 == 0:  # the next one is killed too, while putting it back (or at its own first steps)
            assert setup(made, d, tmp_path, "--die-at=2")[0] != 0
        if n % 3 == 1:
            code, err = setup(made, d, tmp_path, "--free=1000")
            assert code == 1 and "enough space" in err
            assert tree(d) in ((files, want) if before == "old" else ({}, want)), n  # the old one whole again (or the new one, once it was settled)
        assert setup(made, d, tmp_path) == (0, ""), n
        assert tree(d) == want, n
    assert n > (20 if before == "old" else 10)


def test_uninstalling_after_a_setup_that_was_killed(made, tmp_path):
    done = 0
    for n in range(1, 25, 3):
        d = tmp_path / f"d{n}"
        put(d, made["old"])
        assert setup(made, d, tmp_path, f"--die-at={n}")[0] != 0
        if not (d / "uninstall.exe").is_file():
            continue  # (aside at that moment: the next setup puts it back)
        assert run(d / "uninstall.exe", f"--data={tmp_path / 'data'}", tmp=tmp_path) == (0, "")
        for _ in range(80):
            if os.listdir(d) == ["notes of mine.txt"]:
                break
            time.sleep(0.25)
        assert os.listdir(d) == ["notes of mine.txt"], n
        done += 1
    assert done >= 6


@pytest.mark.parametrize("held", ["python/Lib/old.py", "ffmpeg/ffmpeg.exe", f"{NAME}.exe"])
def test_a_file_in_use_stops_the_update_not_the_gallery(made, tmp_path, held):
    d = tmp_path / "d"
    put(d, made["old"])
    with open(d / held, "rb"):
        code, err = setup(made, d, tmp_path)
    assert code == 1 and "open" in err and "version 1.0.0 is as it was" in err and held.split("/")[0] in err
    assert tree(d) == made["old"]
    assert setup(made, d, tmp_path) == (0, "") and tree(d) == made["updated"]


def test_too_little_space_is_said_before_anything_is_touched(made, tmp_path):
    d = tmp_path / "d"
    put(d, made["old"])
    code, err = setup(made, d, tmp_path, "--free=5000000")
    assert code == 1 and "There isn't enough space on" in err and "there's 4 MB" in err and tree(d) == made["old"]
    assert setup(made, tmp_path / "new", tmp_path, "--free=0")[0] == 1 and not (tmp_path / "new").exists()


def test_read_only_files_of_the_old_one_go_too(made, tmp_path):
    d = tmp_path / "d"
    put(d, made["old"])
    os.chmod(d / "python/Lib/old.py", 0o444)
    assert setup(made, d, tmp_path) == (0, "") and tree(d) == made["updated"]


def test_what_isnt_setups_own_stays(made, tmp_path):
    # someone's own folder of that name, beside a Gallery: not touched, and said
    d = tmp_path / "d"
    put(d, dict(made["old"], **{f"{WORK}/mine.txt": b"mine"}))
    code, err = setup(made, d, tmp_path)
    assert code == 1 and "a folder called mlg-setup" in err and tree(d) == dict(made["old"], **{f"{WORK}/mine.txt": b"mine"})
    # a first install stopped while unpacking, and then folders called python and app put there: someone's own, never deleted
    d = tmp_path / "e"
    assert setup(made, d, tmp_path, "--die-at=4")[0] != 0 and os.listdir(d) == [WORK]
    mine = {"python/work.py": b"mine", "app/work.py": b"mine"}
    put(d, mine)
    code, err = setup(made, d, tmp_path)
    assert code == 1 and "other things in it" in err and tree(d) == mine
    # a setup at work there now isn't put right by another
    d = tmp_path / "f"
    put(d, dict(made["old"], **{f"{WORK}/setup.txt": b"x", f"{WORK}/new/python/a": b"x"}))
    before = tree(d)
    with open(d / WORK / "setup.txt", "rb"):
        code, err = setup(made, d, tmp_path)
        assert code == 1 and "Another setup" in err
    assert tree(d) == before
