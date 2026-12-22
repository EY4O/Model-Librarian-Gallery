"""Updates from GitHub Releases (against a stand-in for GitHub's API), the release zip, and the launcher's swap.

Everything happens in made-up portable folders: never the real one, never GitHub.
"""
import asyncio
import hashlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import types
import zipfile

import pytest
from aiohttp import web

from mlgallery import VERSION, update
from mlgallery.config import Settings

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_portable  # noqa: E402
import release  # noqa: E402

NEXT = ".".join(map(str, update.version_tuple(VERSION)[:2] + (update.version_tuple(VERSION)[2] + 1,)))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def portable(tmp_path, name="pkg"):
    """A made-up portable folder: the launcher's place, python\\ and the app as build_portable makes it."""
    root = tmp_path / name
    (root / "python").mkdir(parents=True)
    (root / "Model Librarian Gallery.exe").write_bytes(b"MZ")
    build_portable.make_app(str(root / "app"))
    return str(root)


def app_zip(version=NEXT, requirements=None, extra=None):
    """An update zip for `version`, built from this checkout like release.py's."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("start.pyw", build_portable.START)
        z.writestr("mlgallery/__init__.py", f'VERSION = "{version}"\n')
        with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as f:
            z.writestr("requirements.txt", requirements if requirements is not None else f.read())
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


async def fake_github(tag=f"v{NEXT}", blob=None, digest=True, status=200, sha_file=False):
    """GitHub's latest-release answer and the asset downloads."""
    blob = app_zip() if blob is None else blob
    seen = []

    async def latest(request):
        seen.append(request.headers.get("User-Agent", ""))
        if status != 200:
            return web.json_response({"message": "nope"}, status=status)
        base = f"http://127.0.0.1:{request.url.port}"
        v = tag.lstrip("v")
        assets = [{"name": f"mlgallery-{v}.zip", "size": len(blob), "browser_download_url": f"{base}/dl/app.zip",
                   **({"digest": "sha256:" + hashlib.sha256(blob).hexdigest()} if digest else {})}]
        if sha_file:
            assets.append({"name": f"mlgallery-{v}.zip.sha256", "browser_download_url": f"{base}/dl/app.zip.sha256"})
        return web.json_response({"tag_name": tag, "name": v, "body": "What's new: the lighthouse.", "html_url": f"{base}/release",
                                  "published_at": "2026-10-24T10:00:00Z", "assets": assets})

    async def dl(request):
        if request.match_info["name"] == "app.zip.sha256":
            return web.Response(text=f"{hashlib.sha256(blob).hexdigest()}  mlgallery.zip\n")
        if request.match_info["name"] == "app.zip":  # like github.com: a redirect with a huge security header
            raise web.HTTPFound("/dl/stored.zip", headers={"Content-Security-Policy": "default-src 'none'; " + "img-src x.example; " * 800})
        return web.Response(body=blob)
    app = web.Application()
    app.router.add_get(f"/repos/{update.REPO}/releases/latest", latest)
    app.router.add_get("/dl/{name}", dl)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return runner, f"http://127.0.0.1:{port}", seen


def with_github(monkeypatch, fn, **kw):
    async def go():
        runner, url, seen = await fake_github(**kw)
        monkeypatch.setenv("MLG_UPDATE_API", url)
        try:
            return await fn(seen)
        finally:
            await runner.cleanup()
    return asyncio.run(go())


def updater(tmp_path, root=None, on=True):
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    settings = Settings(str(data))
    settings.update({"updates": on})
    return update.Updater(str(data), settings, root=root)


# ---------------------------------------------------------------- checking
def test_versions():
    assert update.version_tuple("v1.10.2") == (1, 10, 2) and update.version_tuple("1.2.3") == (1, 2, 3)
    assert update.version_tuple("v1.2") is None and update.version_tuple("nightly") is None and update.version_tuple("") is None
    assert update.version_tuple("1.10.0") > update.version_tuple("1.9.9")


def test_check_finds_a_newer_release(tmp_path, monkeypatch):
    up = updater(tmp_path)

    async def fn(seen):
        info = await up.check()
        assert info["newer"]["version"] == NEXT and info["latest"] == NEXT and info["error"] is None
        assert info["newer"]["notes"] == "What's new: the lighthouse." and info["newer"]["zip"]["sha256"]
        assert seen == [f"Model Librarian Gallery/{VERSION}"]  # who's asking, and nothing else
    with_github(monkeypatch, fn)
    assert up.available() == NEXT
    again = updater(tmp_path)  # remembered across starts
    assert again.available() == NEXT and again.state["checked"] > 0


def test_check_when_this_is_the_newest(tmp_path, monkeypatch):
    up = updater(tmp_path)

    async def fn(_):
        info = await up.check()
        assert info["newer"] is None and info["latest"] == VERSION
    with_github(monkeypatch, fn, tag=f"v{VERSION}")
    assert up.available() is None


@pytest.mark.parametrize("kw,msg", [({"status": 404}, "no releases"), ({"status": 403}, "limiting"), ({"tag": "nightly"}, "no version number")])
def test_check_says_what_went_wrong(tmp_path, monkeypatch, kw, msg):
    up = updater(tmp_path)

    async def fn(_):
        with pytest.raises(update.UpdateError, match=msg):
            await up.check()
    with_github(monkeypatch, fn, **kw)
    assert msg in up.info()["error"] and up.available() is None


def test_check_when_github_cant_be_reached(tmp_path, monkeypatch):
    monkeypatch.setenv("MLG_UPDATE_API", f"http://127.0.0.1:{free_port()}")
    up = updater(tmp_path)
    with pytest.raises(update.UpdateError, match="Couldn't reach GitHub"):
        asyncio.run(up.check())


def test_daily_only_with_the_switch_on(tmp_path):
    assert Settings(str(tmp_path / "new")).get("updates") is False  # off unless you turn it on
    up = updater(tmp_path, on=False)
    assert not up.due()
    up.settings.update({"updates": True})
    assert up.due()
    up.state["checked"] = 1000.0
    assert not up.due(now=1000.0 + 3600) and up.due(now=1000.0 + update.DAY)


def test_nothing_is_asked_of_github_with_updates_off(tmp_path, monkeypatch):
    up = updater(tmp_path, portable(tmp_path))

    async def fn(seen):
        await up.check()  # (on: a newer one is known, and could be installed)
        assert up.available() == NEXT and len(seen) == 1
        up.settings.update({"updates": False})
        before = json.dumps(up.state)

        def session(*a):
            raise AssertionError("asked GitHub with Updates off")
        with monkeypatch.context() as m:
            m.setattr(up, "_session", session)
            for go in (up.check, up.install):
                with pytest.raises(update.UpdatesOff, match="Updates are off"):
                    await go()
        assert len(seen) == 1 and up.staged() is None and not up.busy
        assert json.dumps(up.state) == before and up.available() is None  # (nor mentioned; nothing noted as a failed check)
        up.settings.update({"updates": True})
        assert up.available() == NEXT and (await up.install())["staged"] == NEXT  # (on again: as before)
    with_github(monkeypatch, fn)


# ---------------------------------------------------------------- installing
@pytest.mark.parametrize("kw", [{}, {"digest": False, "sha_file": True}])
def test_install_stages_the_update(tmp_path, monkeypatch, kw):
    root = portable(tmp_path)
    up = updater(tmp_path, root)

    async def fn(_):
        await up.check()
        info = await up.install()
        assert info["staged"] == NEXT
    with_github(monkeypatch, fn, **kw)
    staged = os.path.join(root, "update", "app")
    assert open(os.path.join(root, "update", "ready"), encoding="utf-8").read() == NEXT
    assert os.path.isfile(os.path.join(staged, "start.pyw")) and not os.path.exists(os.path.join(root, "update", "app.part"))
    assert up.available() is None  # already waiting for the next start: not told again
    assert open(os.path.join(root, "app", "mlgallery", "__init__.py"), encoding="utf-8").read().count(VERSION)  # app\ itself untouched


def test_install_refuses_a_download_that_doesnt_match(tmp_path, monkeypatch):
    root = portable(tmp_path)
    up = updater(tmp_path, root)
    good = app_zip()

    async def fn(_):
        await up.check()
        up.state["latest"]["zip"]["sha256"] = hashlib.sha256(good + b"x").hexdigest()
        with pytest.raises(update.UpdateError, match="SHA-256"):
            await up.install()
    with_github(monkeypatch, fn, blob=good)
    assert up.staged() is None and not os.path.exists(os.path.join(root, "update", "app"))


@pytest.mark.parametrize("blob,msg", [
    (lambda: app_zip(requirements="aiohttp==9.9.9\n"), "other packages"),
    (lambda: app_zip(version="9.9.9"), "not " + NEXT),
    (lambda: app_zip(extra={"../evil.txt": "x"}), "outside its own folder"),
    (lambda: b"not a zip at all", "isn't a zip"),
])
def test_stage_refuses(tmp_path, blob, msg):
    root = portable(tmp_path)
    b = blob()
    with pytest.raises(update.UpdateError, match=msg):
        update.stage(root, b, hashlib.sha256(b).hexdigest(), NEXT)
    assert not os.path.exists(os.path.join(root, "update", "app")) and not os.path.exists(os.path.join(tmp_path, "evil.txt"))
    assert not os.path.exists(os.path.join(root, "update", "app.part"))


def test_install_only_in_the_portable_folder(tmp_path, monkeypatch):
    up = updater(tmp_path, root=None)

    async def fn(_):
        await up.check()
        with pytest.raises(update.UpdateError, match="git pull"):
            await up.install()
    with_github(monkeypatch, fn)
    assert update.portable_root() is None  # this checkout isn't one


def test_release_notes_keep_their_characters():
    # 1.22.0's notes (its commit message) have a − in them: read as Windows' code page, GitHub showed âˆ’
    notes = release.git("log", "-1", "--format=%B", "3314b6c")
    assert notes.startswith("1.22.0: Smart Folders") and "with − and +" in notes and "â" not in notes


def test_release_zip_is_what_the_updater_takes(tmp_path, launcher):
    z = release.update_zip(str(tmp_path / "dist"))
    blob = open(z, "rb").read()
    names = set(zipfile.ZipFile(z).namelist())
    assert {"start.pyw", "requirements.txt", "mlgallery/__init__.py", "mlgallery/update.py", "mlgallery/ui/index.html"} <= names
    assert not any("__pycache__" in n for n in names)
    assert {n for n in names if n.startswith("bin/")} == {"bin/Model Librarian Gallery.exe", "bin/uninstall.exe", "bin/sha256.txt"}
    time.sleep(1.1)  # (the compiler writes the second into a program: taken out, so the zip below is the same)
    assert open(z + ".sha256", encoding="utf-8").read().split()[0] == hashlib.sha256(blob).hexdigest()
    assert release.update_zip(str(tmp_path / "again")) and open(str(tmp_path / "again" / os.path.basename(z)), "rb").read() == blob  # same bytes
    root = portable(tmp_path)
    update.stage(root, blob, hashlib.sha256(blob).hexdigest(), VERSION)
    assert os.path.isfile(os.path.join(root, "update", "app", "mlgallery", "update.py"))


# ---------------------------------------------------------------- the server
def test_update_routes(lib, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer
    from mlgallery.server import make_app
    H = {"X-MLG-Token": "t"}

    async def fn(seen):
        client = TestClient(TestServer(make_app(lib, "t"), host="127.0.0.1"))
        await client.start_server()
        try:
            s = await (await client.get("/api/settings", headers=H)).json()
            assert s["settings"]["updates"] is False and s["update"]["current"] == VERSION and s["update"]["can_restart"] is False
            for path in ("check", "install"):  # off, as it comes: refused here, not only in the page
                r = await client.post(f"/api/update/{path}", headers=H)
                assert r.status == 409 and "Updates are off" in (await r.json())["error"]
            assert not seen
            assert (await client.post("/api/settings", json={"updates": True}, headers=H)).status == 200
            r = await client.post("/api/update/check", headers=H)
            assert r.status == 200 and (await r.json())["update"]["newer"]["version"] == NEXT
            assert (await (await client.get("/api/status", headers=H)).json())["update"] == NEXT
            r = await client.post("/api/update/install", headers=H)
            assert r.status == 502 and "git pull" in (await r.json())["error"]  # a checkout: no self-update
            assert (await client.post("/api/update/restart", headers=H)).status == 409
        finally:
            await client.close()
    with_github(monkeypatch, fn)


# ---------------------------------------------------------------- the launcher
@pytest.fixture(scope="module")
def launcher(tmp_path_factory):
    if os.name != "nt":
        pytest.skip("the launcher is a Windows program")
    try:
        build_portable.csc()
    except SystemExit:
        pytest.skip("no C# compiler (.NET Framework 4)")
    exe = str(tmp_path_factory.mktemp("launcher") / "Model Librarian Gallery.exe")
    build_portable.make_launcher(exe)
    return exe


def run_launcher(exe, root, data, *args):
    shutil.copy2(exe, os.path.join(root, "Model Librarian Gallery.exe"))
    r = subprocess.run([os.path.join(root, "Model Librarian Gallery.exe"), "--apply-update-only", "--data", str(data), *args],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_launcher_swaps_in_the_update(tmp_path, launcher):
    root = portable(tmp_path)
    b = app_zip()
    update.stage(root, b, hashlib.sha256(b).hexdigest(), NEXT)
    (tmp_path / "data").mkdir()
    assert run_launcher(launcher, root, tmp_path / "data") == NEXT
    assert f'VERSION = "{NEXT}"' in open(os.path.join(root, "app", "mlgallery", "__init__.py"), encoding="utf-8").read()
    assert sorted(os.listdir(os.path.join(root, "update"))) == []  # the old app, the marker and the staged copy all gone
    assert run_launcher(launcher, root, tmp_path / "data") == "nothing applied"


def test_launcher_waits_while_a_gallery_is_open(tmp_path, launcher):
    from mlgallery.__main__ import _Instance
    root = portable(tmp_path)
    b = app_zip()
    update.stage(root, b, hashlib.sha256(b).hexdigest(), NEXT)
    lock = _Instance(str(tmp_path / "data"))
    assert lock.acquire()
    try:
        assert run_launcher(launcher, root, tmp_path / "data") == "nothing applied"
        assert VERSION in open(os.path.join(root, "app", "mlgallery", "__init__.py"), encoding="utf-8").read()
    finally:
        lock.f.close()
    assert run_launcher(launcher, root, tmp_path / "data") == NEXT  # once it's closed


def test_shortcut_points_at_the_launcher(tmp_path, monkeypatch):
    from mlgallery import shortcut
    root = portable(tmp_path)
    monkeypatch.setattr(shortcut, "HERE", os.path.join(root, "app", "mlgallery"))
    prog, args, wd = shortcut.target()
    assert prog == os.path.join(root, "Model Librarian Gallery.exe") and args == "" and wd == root


def test_the_installers_entry_follows_the_version(monkeypatch, tmp_path):
    """Settings > Apps shows the version an installed Gallery updated itself to: only its own entry (a stand-in for the
    registry here: the tests never touch it)."""
    import types
    from mlgallery import VERSION, update as upd
    values = {"InstallLocation": str(tmp_path / "Gallery"), "DisplayVersion": "1.0.0"}
    opened = []

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def open_key(root, path, reserved, access):
        opened.append(path)
        if path != upd.UNINSTALL_KEY:
            raise OSError("no such key")
        return Key()
    fake = types.SimpleNamespace(HKEY_CURRENT_USER=1, KEY_READ=1, KEY_SET_VALUE=2, REG_SZ=1, OpenKey=open_key,
                                 QueryValueEx=lambda k, n: (values[n], 1), SetValueEx=lambda k, n, r, t, v: values.__setitem__(n, v))
    monkeypatch.setitem(sys.modules, "winreg", fake)
    upd.note_installed(str(tmp_path / "Other"))  # (another folder's entry: left alone)
    assert values["DisplayVersion"] == "1.0.0"
    upd.note_installed(str(tmp_path / "Gallery"))
    assert values["DisplayVersion"] == VERSION and opened == [upd.UNINSTALL_KEY] * 2
    monkeypatch.setattr(upd, "UNINSTALL_KEY", "not there")
    upd.note_installed(str(tmp_path / "Gallery"))  # (no entry: unzipped by hand) - nothing happens


def test_launcher_puts_back_the_app_after_a_cut_short_swap(tmp_path, launcher):
    """The PC went off between "the old one aside" and "the new one in": there's no app\\ at all."""
    root = portable(tmp_path)
    (tmp_path / "data").mkdir()
    os.makedirs(os.path.join(root, "update"))
    shutil.move(os.path.join(root, "app"), os.path.join(root, "update", "app.old"))
    assert run_launcher(launcher, root, tmp_path / "data") == "nothing applied"
    assert VERSION in open(os.path.join(root, "app", "mlgallery", "__init__.py"), encoding="utf-8").read()
    # and with the update still waiting: it goes in
    b = app_zip()
    update.stage(root, b, hashlib.sha256(b).hexdigest(), NEXT)
    shutil.move(os.path.join(root, "app"), os.path.join(root, "update", "app.old"))
    assert run_launcher(launcher, root, tmp_path / "data") == NEXT
    assert f'VERSION = "{NEXT}"' in open(os.path.join(root, "app", "mlgallery", "__init__.py"), encoding="utf-8").read()


# ---------------------------------------------------------------- the programs beside app\ (the launcher, uninstall.exe)
LAUNCHER = "Model Librarian Gallery.exe"


def read(*p):
    with open(os.path.join(*p), "rb") as f:
        return f.read()


def bring(root, **programs):
    """app\\bin as an update brings it, with these for the launcher and the uninstaller."""
    d = os.path.join(root, "app", "bin")
    os.makedirs(d, exist_ok=True)
    named = {LAUNCHER: programs.get("launcher", b"MZ new"), "uninstall.exe": programs.get("uninstall", b"MZ new un")}
    for n, b in named.items():
        with open(os.path.join(d, n), "wb") as f:
            f.write(b)
    with open(os.path.join(d, "sha256.txt"), "w", encoding="utf-8") as f:
        f.writelines(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in named.items())


def test_the_programs_an_update_brings_take_the_place_of_the_old_ones(tmp_path, monkeypatch):
    root = portable(tmp_path)
    assert update.refresh_programs(root) == []  # (nothing brought: a full build, or an update from before this)
    bring(root)
    assert update.refresh_programs(root) == [LAUNCHER]
    assert read(root, LAUNCHER) == b"MZ new" and not os.path.exists(os.path.join(root, "uninstall.exe"))  # (none here: none added)
    with open(os.path.join(root, "uninstall.exe"), "wb") as f:
        f.write(b"MZ old un")
    assert update.refresh_programs(root) == ["uninstall.exe"] and read(root, "uninstall.exe") == b"MZ new un"
    with monkeypatch.context() as m:  # the same: nothing written again
        m.setattr(update.os, "replace", lambda *a: pytest.fail("replaced once more"))
        assert update.refresh_programs(root) == []
    assert os.listdir(os.path.join(root, "update")) == []


def test_a_program_that_cant_be_replaced_stays_and_the_gallery_starts(tmp_path, monkeypatch):
    root = portable(tmp_path)
    bring(root)
    monkeypatch.setattr(update, "UNINSTALL_KEY", r"Software\EY4O tests\not there")
    # damaged on its way here, or nothing to check it against
    with open(os.path.join(root, "app", "bin", LAUNCHER), "wb") as f:
        f.write(b"\0" * 6)
    assert update.refresh_programs(root) == [] and read(root, LAUNCHER) == b"MZ"
    bring(root)
    os.remove(os.path.join(root, "app", "bin", "sha256.txt"))
    assert update.refresh_programs(root) == [] and read(root, LAUNCHER) == b"MZ"
    # Windows won't have it, at either step
    bring(root)
    for name, ex in (("replace", PermissionError("in use")), ("replace", OSError("gone")), ("fsync", OSError("disk full")), ("makedirs", PermissionError("read-only"))):
        with monkeypatch.context() as m:
            def no(*a, ex=ex, **k):
                raise ex
            m.setattr(update.os, name, no)
            update.note_installed(root)  # (what each start calls)
        assert read(root, LAUNCHER) == b"MZ" and os.listdir(root + "/update" if os.path.isdir(root + "/update") else root + "/python") == []
    update.note_installed(root)  # the next start
    assert read(root, LAUNCHER) == b"MZ new"


def test_a_checkout_keeps_its_programs(tmp_path):
    """No start.pyw: not a portable folder, whatever lies beside it."""
    assert update.portable_root() is None and not os.path.exists(os.path.join(ROOT, "app"))
    assert update.refresh_programs(ROOT) == [] and update.refresh_programs(str(tmp_path / "missing")) == []


def test_a_running_launcher_is_replaced_once_its_ended(tmp_path, launcher):
    root = portable(tmp_path)
    b = app_zip()
    update.stage(root, b, hashlib.sha256(b).hexdigest(), NEXT)
    shutil.copy2(launcher, os.path.join(root, LAUNCHER))
    old = read(root, LAUNCHER)
    bring(root)
    (tmp_path / "data").mkdir()
    from mlgallery.__main__ import _Instance
    lock = _Instance(str(tmp_path / "data"))
    assert lock.acquire()
    p = subprocess.Popen([os.path.join(root, LAUNCHER), "--wait", "--apply-update-only", "--data", str(tmp_path / "data")], stdout=subprocess.PIPE, text=True)
    try:  # (it waits for the Gallery that's open: running all the while)
        time.sleep(1)
        assert p.poll() is None
        assert update.refresh_programs(root) == [] and read(root, LAUNCHER) == old
    finally:
        lock.release()
        out = p.communicate(timeout=60)[0]
    assert out.strip() == NEXT  # (and it went on with its own work)
    bring(root)  # (the app it swapped in had none)
    assert update.refresh_programs(root) == [LAUNCHER] and read(root, LAUNCHER) == b"MZ new"


def test_an_old_gallery_updates_to_this_one_launcher_and_all(tmp_path, launcher):
    """1.4.0's own update code and launcher take this release's zip; the app it brings then replaces that launcher."""
    old = types.ModuleType("mlgallery.update_1_4_0")
    old.__package__, old.__file__ = "mlgallery", update.__file__
    exec(compile(release.git("show", "v1.4.0:mlgallery/update.py"), "update-1.4.0.py", "exec"), old.__dict__)
    (tmp_path / "launcher.cs").write_text(release.git("show", "v1.4.0:tools/launcher.cs"), encoding="utf-8")
    root = portable(tmp_path)
    exe = os.path.join(root, LAUNCHER)
    r = subprocess.run([build_portable.csc(), "/nologo", "/target:winexe", f"/out:{exe}", "/r:System.Windows.Forms.dll", str(tmp_path / "launcher.cs")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    with open(os.path.join(root, "app", "mlgallery", "__init__.py"), "w", encoding="utf-8") as f:
        f.write('VERSION = "1.4.0"\n')
    blob = read(release.update_zip(str(tmp_path / "dist")))
    old.stage(root, blob, hashlib.sha256(blob).hexdigest(), VERSION)
    (tmp_path / "data").mkdir()
    was = read(exe)
    r = subprocess.run([exe, "--apply-update-only", "--data", str(tmp_path / "data")], capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == VERSION and read(exe) == was
    assert f'VERSION = "{VERSION}"' in read(root, "app", "mlgallery", "__init__.py").decode()
    # its first start, by its own code
    go = "import sys; sys.path.insert(0, sys.argv[1]); from mlgallery import update; print(update.refresh_programs(update.portable_root()))"
    r = subprocess.run([sys.executable, "-c", go, os.path.join(root, "app")], capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == str([LAUNCHER]), r.stderr
    assert read(exe) == read(launcher)  # (the one this checkout makes, byte for byte)
    r = subprocess.run([exe, "--apply-update-only", "--data", str(tmp_path / "data")], capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "nothing applied"  # (and it runs)


# ---------------------------------------------------------------- making a release (tools/release.py; nothing here asks GitHub)
@pytest.fixture
def github(monkeypatch, tmp_path):
    """release.py with a dist/ of its own, and git and gh replaced by a stand-in that notes what they're asked."""
    if os.name != "nt":
        pytest.skip("releases are made on Windows")
    gh = types.SimpleNamespace(asked=[], notes=None, runs=[{"status": "completed", "conclusion": "success", "url": "https://run"}], dirty="", released=False)

    def run(cmd, input=None, **kw):
        gh.asked.append(cmd)
        out, code = "", 0
        if cmd[:2] == ["git", "status"]:
            out = gh.dirty
        elif cmd[:2] == ["git", "log"]:
            out = "abc1234 a commit" if "--format=%h %s" in cmd else "9.9.9: From the commit"
        elif cmd[:2] == ["git", "rev-parse"]:
            out = "abc1234def"
        elif cmd[:3] == ["gh", "run", "list"]:
            assert cmd[cmd.index("--commit") + 1] == "abc1234def"
            out = json.dumps(gh.runs)
        elif cmd[:3] == ["gh", "release", "view"]:
            code = 0 if gh.released else 1
        elif cmd[:3] == ["gh", "release", "create"]:
            gh.notes = input
        else:
            assert cmd[:2] in (["git", "fetch"], ["git", "merge-base"]), cmd
        return subprocess.CompletedProcess(cmd, code, out, "")
    monkeypatch.setattr(release, "subprocess", types.SimpleNamespace(run=run))
    monkeypatch.setattr(release, "DIST", str(tmp_path / "dist"))
    gh.created = lambda: [c for c in gh.asked if c[:3] == ["gh", "release", "create"]]
    gh.dist = tmp_path / "dist"
    return gh


def test_a_release_is_only_shown_until_told_to_publish(github, tmp_path, capsys, launcher):
    github.dist.mkdir()
    (github.dist / "mlgallery-1.0.0.zip").write_bytes(b"an earlier release")
    notes = tmp_path / "notes.md"
    notes.write_bytes("\ufeff**New:** ratings − and ★".encode())
    release.main(["--notes", str(notes)])
    said = capsys.readouterr().out
    assert "**New:** ratings − and ★" in said and f"mlgallery-{VERSION}.zip" in said and "Nothing is published" in said
    assert not any(c[0] == "gh" or c[1] == "fetch" for c in github.asked)
    assert (github.dist / "mlgallery-1.0.0.zip").read_bytes() == b"an earlier release"  # (dist/ isn't emptied)
    release.main(["--notes", str(notes), "--publish"])
    (c,) = github.created()
    assert c[3] == f"v{VERSION}" and [os.path.basename(p) for p in c[4:6]] == [f"mlgallery-{VERSION}.zip", f"mlgallery-{VERSION}.zip.sha256"]
    assert c[c.index("--target") + 1] == "abc1234def" and github.notes == "**New:** ratings − and ★"
    release.main(["--publish"])  # no file: the commit's message, as before
    assert github.notes == "9.9.9: From the commit"


@pytest.mark.parametrize("runs,why", [([], "haven't run"), ([{"status": "in_progress", "conclusion": "", "url": "u"}], "haven't ended"),
                                      ([{"status": "completed", "conclusion": "failure", "url": "u"}], "didn't pass: failure")])
def test_not_published_unless_githubs_tests_passed(github, capsys, runs, why):
    github.runs = runs
    with pytest.raises(SystemExit, match=why):
        release.publish(["x.zip"], "notes")
    assert not github.created()
    release.publish(["x.zip"], "notes", untested=True)
    assert len(github.created()) == 1 and why in capsys.readouterr().out  # (told to, and it says so)


def test_what_else_stops_a_release(github, tmp_path):
    for bad in ("Fixes\n\nCo-Authored-By: Someone <a@b.c>", "Fixes\n\nGenerated with a tool", "  \n"):
        (tmp_path / "bad.md").write_text(bad, encoding="utf-8")
        with pytest.raises(SystemExit, match="release notes"):
            release.main(["--notes", str(tmp_path / "bad.md"), "--publish"])
    github.dirty = " M README.md"
    with pytest.raises(SystemExit, match="Commit everything"):
        release.publish(["x.zip"], "notes")
    github.dirty, github.released = "", True
    with pytest.raises(SystemExit, match="already released"):
        release.publish(["x.zip"], "notes")
    assert not github.created()


def test_a_release_from_an_earlier_portable_zip(github, tmp_path, capsys, launcher):
    old = tmp_path / "old"
    for name, data in {LAUNCHER: b"MZ old", "python/python.exe": b"py", "python/pythonw.exe": b"pyw", "ffmpeg/ffmpeg.exe": b"ff", "app/gone.py": b"old"}.items():
        (old / name).parent.mkdir(parents=True, exist_ok=True)
        (old / name).write_bytes(data)
    shutil.copy2(os.path.join(ROOT, "requirements.txt"), old / "app")
    release.zip_folder(str(old), str(tmp_path / "old.zip"), prefix="Model Librarian Gallery/")
    with pytest.raises(SystemExit, match="Not in"):
        release.main(["--ready"])
    release.main(["--portable", str(tmp_path / "old.zip")])
    names = sorted(os.listdir(github.dist))
    assert names == sorted([f"mlgallery-{VERSION}.zip", f"mlgallery-{VERSION}.zip.sha256", f"Model-Librarian-Gallery-{VERSION}-portable.zip",
                            f"Model-Librarian-Gallery-{VERSION}-setup.exe", f"Model-Librarian-Gallery-{VERSION}-setup.exe.sha256"])
    with zipfile.ZipFile(github.dist / f"Model-Librarian-Gallery-{VERSION}-portable.zip") as z:
        inside = {n.split("/", 1)[1]: z.read(n) for n in z.namelist()}
    assert inside["python/python.exe"] == b"py" and inside["ffmpeg/ffmpeg.exe"] == b"ff" and "app/gone.py" not in inside
    assert inside[LAUNCHER] == read(launcher) and "app/mlgallery/update.py" in inside
    before = {n: read(str(github.dist), n) for n in names}
    release.main(["--ready", "--publish"])  # what was built (and tried) is what goes up, not a new build
    assert {n: read(str(github.dist), n) for n in names} == before
    assert sorted(os.path.basename(p) for p in github.created()[0][4:9]) == names
    # other code than this checkout's
    z = github.dist / f"mlgallery-{VERSION}.zip"
    release.zip_folder(str(old), str(z))
    (github.dist / f"mlgallery-{VERSION}.zip.sha256").write_text(hashlib.sha256(z.read_bytes()).hexdigest())
    with pytest.raises(SystemExit, match="other code"):
        release.main(["--ready", "--publish"])
    z.write_bytes(b"damaged")
    with pytest.raises(SystemExit, match="its .sha256 says"):
        release.main(["--ready", "--publish"])
    assert len(github.created()) == 1
