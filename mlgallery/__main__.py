"""Start the Gallery: python -m mlgallery [--library DIR | --local | --data DIR] [--browser | --server | --tray] [--port N]

  (default)   its own window (Edge WebView2, part of Windows), with the library opened last
  --tray      in the tray, its window hidden until you open it (how it starts at sign-in: tray.py)
  --library   open this library (a folder with a .mlgallery folder in it; see libraries.py)
  --local     open this PC's library (the index in %LOCALAPPDATA%)
  --data      a data folder of its own, settings included (a throwaway, the tests)
  --browser   in your web browser instead
  --server    the server only: prints its address (tests, or another device's browser via a tunnel of your own)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import threading
import webbrowser

from . import APP_NAME, VERSION, libraries, log, update
from .library import Library
from .loop import new_loop
from .server import serve

_Instance = libraries.Lock  # one Gallery per data folder


def _box() -> bool:
    """Is a message box how you hear of it? (Under pythonw, as the Gallery's launcher starts it, there's no stderr at all.)"""
    return os.name == "nt" and not (sys.stderr and sys.stderr.isatty())


def _message(text: str) -> None:
    print(text, file=sys.stderr)
    if _box():
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x40)
        except Exception:
            pass


def _ask(text: str) -> bool:
    """A yes or no, before there's a window or as it closes."""
    print(text, file=sys.stderr)
    if _box():
        try:
            import ctypes
            return ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x4 | 0x30 | 0x50000) == 6  # (Yes and No, the warning sign; in front)
        except Exception:
            return False
    try:
        return sys.stdin is not None and sys.stdin.isatty() and input("[y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, OSError):
        return False


def _offer_backup(data: str, why: str) -> bool:
    """The index is damaged or missing: put a backup in its place, if there's a good one and you say so."""
    from . import backups
    path = backups.best(data)
    if not path or not _ask(backups.question(why, path)):
        backups.unmark(data)  # (asked once; the daily check says it again while it's so)
        return False
    try:
        backups.restore(data, path)
        return True
    except OSError as ex:
        log.oops("Putting back a backup", ex)
        _message(f"The backup couldn't be put back: {ex.strerror or ex}. It's {path}.")
        return False


ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui", "icon.ico")


def _own_taskbar_entry() -> None:
    """Group under the Gallery's own name on the taskbar, not under Python's."""
    if os.name == "nt":
        try:
            import ctypes
            from .winshell import APP_ID
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass


SIZE = {"width": 1440, "height": 920}  # the first time, or when the last place isn't on a screen any more
MIN_SIZE = (900, 600)


def _window_place(home: str) -> dict:
    """Where the window was last time on this PC (window.json): create_window's width, height, x, y, maximized."""
    try:
        with open(os.path.join(home, "window.json"), encoding="utf-8") as f:
            w = json.load(f)
        x, y, width, height = (int(w[k]) for k in ("x", "y", "width", "height"))
    except (OSError, ValueError, KeyError, TypeError):
        return dict(SIZE)
    width, height = max(width, MIN_SIZE[0]), max(height, MIN_SIZE[1])
    place = {"width": width, "height": height, "maximized": bool(w.get("maximized"))}
    try:
        from .winshell import on_screen
        if on_screen(x, y, width):
            place.update(x=x, y=y)
    except Exception:
        pass  # centred, at its last size
    return place


def _save_window_place(hwnd, home: str) -> None:
    if os.name != "nt" or not hwnd:
        return
    try:
        from .config import write_atomic
        from .winshell import placement
        write_atomic(os.path.join(home, "window.json"), json.dumps(placement(hwnd)).encode("utf-8"))
    except Exception:
        pass


def _pin_as_gallery(hwnd, pkg: str | None) -> None:
    """Pinning the window pins the portable folder's launcher, under the Gallery's name and icon (not "Python")."""
    if os.name != "nt" or not hwnd:
        return
    try:
        from . import winshell
        exe = os.path.join(pkg, f"{APP_NAME}.exe") if pkg else None
        if exe and os.path.isfile(exe):
            winshell.window_identity(hwnd, f'"{exe}"', APP_NAME, f"{exe},0")
        else:  # a checkout: no launcher to pin, but the window still groups as the Gallery
            winshell.window_identity(hwnd)
    except Exception:
        pass


def _set_window_icon(hwnd=None) -> None:
    """pywebview sets no icon on Windows (the window would show Python's), so set it here."""
    if os.name != "nt" or not os.path.exists(ICON):
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = ctypes.c_void_p
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
        hwnd = hwnd or user32.FindWindowW(None, APP_NAME)
        if not hwnd:
            return
        IMAGE_ICON, LR_LOADFROMFILE, WM_SETICON = 1, 0x10, 0x80
        for which, size in ((0, user32.GetSystemMetrics(49)), (1, user32.GetSystemMetrics(11))):  # small, big
            h = user32.LoadImageW(None, ICON, IMAGE_ICON, size, size, LR_LOADFROMFILE)
            if h:
                user32.SendMessageW(hwnd, WM_SETICON, which, h)
    except Exception:
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mlgallery", description=f"{APP_NAME} {VERSION}")
    which = ap.add_mutually_exclusive_group()
    which.add_argument("--library", help="open this library (a folder with a .mlgallery folder in it)")
    which.add_argument("--local", action="store_true", help="open this PC's library")
    which.add_argument("--data", help="a data folder of its own: index, thumbnails and settings (a throwaway, the tests)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--browser", action="store_true", help="open in your web browser instead of its own window")
    mode.add_argument("--server", action="store_true", help="run the server only and print its address")
    mode.add_argument("--tray", action="store_true", help="start in the tray, the window hidden (Settings, Keep running in the tray)")
    ap.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free one)")
    args = ap.parse_args(argv)

    pkg = update.portable_root()
    if pkg:
        update.note_installed(pkg)  # (installed with the installer and updated since: Settings > Apps shows this version)
    try:
        pick = libraries.choose(args.library, args.data, pkg, args.local)
    except ValueError as ex:
        _message(str(ex))
        return 1
    data, root = pick["data"], pick["root"]
    try:
        log.start(pick["home"])  # what goes wrong from here on, for a bug report (Settings, Copy details)
    except OSError:
        pass
    own = bool(args.data or os.environ.get("MLG_DATA"))  # a data folder of its own: never yours
    if own:
        from . import mllink
        mllink.SEARCH = False  # (Model Librarian's folder only when it's named: MLG_ML_DATA, or Settings)
    lock = _Instance(data)
    from . import nuke
    if not lock.acquire() and not nuke.wait(lock, data):  # (to be wiped: the one that asked for it is just closing)
        from . import tray
        if args.tray or tray.wake(data):  # in the tray: its window opens (at sign-in, it's simply there already)
            return 0
        _message(f"{APP_NAME} is already open with {'the library ' + root if root else 'this library'}.")
        return 1
    running = None
    if pkg:  # while this is open, the launcher won't swap a downloaded update into this portable folder
        try:
            running = open(os.path.join(pkg, "running.lock"), "a+")
        except OSError:
            pass

    from . import backups
    from .db import NewerLibrary
    wiped, asked, kept = None, nuke.due(data), False
    if asked:  # (Settings, Nuclear option: said there, three times over)
        try:
            wiped = nuke.wipe(data, pick["home"], asked)
        except nuke.Off as ex:  # (it opens as it was)
            log.oops("Wiping the library", ex)
            pick["note"], kept = str(ex), True
        except OSError as ex:
            log.oops("Wiping the library", ex)
            _message(f"Wiping the library was cut short: {ex.strerror or ex}. Part of it is gone: start the Gallery again to do the rest.")
            lock.release()
            return 1
    else:
        wiped = nuke.done_before(data)
        if not wiped and (said := nuke.dropped(data)):  # (the restart never came, or another library is there now)
            pick["note"], kept = said, True
    why = None if wiped else backups.wrong(data)
    offered = bool(why) or args.server  # (the server alone has no one to ask)
    if why and not args.server:
        _offer_backup(data, why)
    while True:
        try:
            lib = Library(data, pick["home"], root)
            break
        except NewerLibrary as ex:
            _message(str(ex))
            lock.release()
            return 1
        except Exception as ex:  # (a damaged index, a full disk: it said nothing at all, and no window came)
            log.oops("Opening the library", ex)
            said, damaged = log.said(ex), isinstance(ex, sqlite3.DatabaseError) and not isinstance(ex, sqlite3.OperationalError)
        # (out of the except: while it's being handled, the error holds the connection that failed, and that the file)
        if damaged and not offered:
            offered = True
            if _offer_backup(data, "damaged"):
                continue
        _message(f"{APP_NAME} couldn't open this library: {said}."
                 + (f" What happened is in {log.path()}." if log.path() else ""))
        lock.release()
        return 1
    lib.note = pick["note"]
    if wiped:
        nuke.begin(lib, wiped)
    elif kept:
        nuke.off(lib)
    try:
        libraries.prepare(lib)  # opened from another drive letter or place: its folders follow it
    except Exception as ex:  # it still opens, and says so
        log.oops("Following a library to where it is now", ex)
        lib.note = f"This library's folders couldn't be brought up to where it is now ({ex}): some may show as not reachable."
    if pick["remember"]:
        libraries.remember(root)
    # how to open this same library again (Restart now, after an update)
    lib.reopen = ["--library", root] if root else ["--data", data] if own else ["--local"]
    window = {"w": None, "quitting": False, "told": False}
    stop = threading.Event()
    icon = None  # the tray icon (in its own window, on Windows)

    def pick_folder():
        w = window["w"]
        if not w:
            return None
        import webview
        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or getattr(webview, "FOLDER_DIALOG")
        chosen = w.create_file_dialog(kind)
        return chosen[0] if chosen else None

    dragging = threading.Lock()

    def drag_files(paths: list[str]):
        """Windows' own file drag from the window, with these files: Explorer and the desktop copy them, a browser page
        (ComfyUI) gets them as files. Runs on the window's thread while the mouse button is still down. -> what the drop did."""
        w = window["w"]
        if not w or not paths:
            return None
        from System import Action, Array, String  # (pythonnet: what pywebview's window is made with)
        from System.Windows.Forms import Control, DataFormats, DataObject, DragDropEffects, MouseButtons
        if not dragging.acquire(blocking=False):
            return "None"  # (one at a time: a second waiting for the first would start once its button was long let go)
        try:
            form = w.native
            data = DataObject()
            data.SetData(DataFormats.FileDrop, Array[String](paths))
            done = {"effect": "None"}

            def go():
                if Control.MouseButtons & MouseButtons.Left:  # (let go already: no drop wherever the pointer happens to be)
                    done["effect"] = str(form.DoDragDrop(data, DragDropEffects.Copy))
            form.Invoke(Action(go))
            return done["effect"]
        finally:
            dragging.release()

    def hwnd_of():
        try:
            return int(window["w"].native.Handle.ToInt64())  # the WinForms window itself
        except Exception:
            return None

    def may_end() -> bool:
        """An import or export running: the Gallery is only ended if you say so."""
        from .server import at_work
        try:
            busy = at_work(info["runner"].app)
        except Exception:  # (not up yet)
            busy = None
        if not busy or not _box():  # (no box to ask with: ended, as you said)
            return True
        return _ask(f"{busy} Close the Gallery all the same?\n\nWhat's been copied so far stays, and nothing is taken from where it came from."
                    + (" Import again later and only the rest is copied." if "import is" in busy else ""))

    def quit_app(sure: bool = False):
        if not sure and not may_end():
            return
        window["quitting"] = True
        if window["w"]:
            _save_window_place(hwnd_of(), pick["home"])  # destroy() isn't a close: the closing event doesn't come
            window["w"].destroy()
        else:
            stop.set()

    def relaunch(target: list[str]) -> None:
        """Start a Gallery with `target` (another library, or this one after an update); quit_app() follows."""
        if os.name == "nt":
            try:
                from .winshell import allow_next_to_front
                allow_next_to_front()  # this window is in front now: the next one may take its place
            except Exception:
                pass
        cmd, cwd = libraries.launch_command(target, browser=args.browser)
        subprocess.Popen(cmd, cwd=cwd, close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))

    loop = new_loop()
    ready = threading.Event()
    info = {}
    hooks = {}  # the server alone has no window to close, so it can't switch libraries or restart
    if not args.server:
        hooks.update(quit=lambda: quit_app(True), relaunch=relaunch)
        from . import clip
        if clip.available():
            hooks.update(clipboard=clip.put)
    if not (args.browser or args.server):
        hooks.update(pick_folder=pick_folder)
        if os.name == "nt":
            hooks.update(drag_files=drag_files)

    # ---------------------------------------------------------------- the tray (Settings, Keep running in the tray)
    def in_tray() -> bool:
        return bool(lib.settings.get("tray") or (args.tray and icon and icon.wanted))  # (--tray: until the tray's turned off)

    def open_window(view: str | None = None):
        w = window["w"]
        if not w:
            return
        try:
            w.show()
            w.restore()
            hwnd = hwnd_of()
            if hwnd and os.name == "nt":
                from .winshell import to_front
                to_front(hwnd)
            if view:
                w.evaluate_js(f"window.mlgOpen && window.mlgOpen({json.dumps(view)})")
        except Exception:
            pass

    def tray_menu() -> list:
        items = [{"label": "Open the Gallery", "do": open_window, "default": True}]
        if lib.inbox.offered():
            try:
                n = lib.inbox.count()
            except Exception:
                n = 0
            items.append({"label": f"New downloads ({n:,})" if n else "New downloads", "do": lambda: open_window("downloads")})
        items += [None,
                  {"label": "Phone and tablet" + (" (not listening)" if lib.settings.get("remote") and not remote_running() else ""),
                   "checked": bool(lib.settings.get("remote")), "do": lambda: switch_remote(not lib.settings.get("remote"))},
                  {"label": "Pause watching folders", "checked": lib.watcher.paused, "do": lambda: lib.pause_watching(not lib.watcher.paused)},
                  None, {"label": "Quit", "do": quit_app}]
        return items

    def remote_running() -> bool:
        from .server import REMOTE
        try:
            return bool(info["runner"].app[REMOTE]["sites"])
        except Exception:
            return False

    def switch_remote(on: bool):
        from .server import remote_switch
        try:
            why = asyncio.run_coroutine_threadsafe(remote_switch(info["runner"].app, on), loop).result(120)
        except Exception as ex:
            why = str(ex) or "It took too long to start. Look in Settings, Phone and tablet."
        from .remote import NEED_WIFI_OK
        if why == NEED_WIFI_OK:  # (no Tailscale here: Settings asks before the unencrypted Wi-Fi is used)
            open_window("settings")
        elif why and os.name == "nt":
            from .winshell import notify
            notify("Phone and tablet didn't start", why)

    if not (args.browser or args.server) and os.name == "nt":
        from .tray import Tray
        icon = Tray(data, ICON, tray_menu, open_window, tip=f"{APP_NAME}{' - ' + os.path.basename(root) if root else ''}")
        if icon.start():
            icon.show(bool(args.tray or lib.settings.get("tray")))
            hooks.update(tray=icon)
        else:
            icon = None

    def run_server():
        asyncio.set_event_loop(loop)
        runner, port, token = loop.run_until_complete(serve(lib, args.port, **hooks))
        info.update(runner=runner, port=port, token=token)
        ready.set()
        loop.run_forever()
        loop.run_until_complete(runner.cleanup())

    t = threading.Thread(target=run_server, name="server", daemon=True)
    t.start()
    ready.wait(30)
    lib.start()
    threading.Thread(target=nuke.rest, args=(lib,), name="wiped-thumbs", daemon=True).start()
    if root:
        threading.Thread(target=libraries.bring_when_scanned, args=(lib, root), name="bring-marks", daemon=True).start()
    url = f"http://127.0.0.1:{info['port']}/?t={info['token']}"
    try:
        if args.server:
            print(url, flush=True)
            threading.Event().wait()
        elif args.browser:
            webbrowser.open(url)
            print(f"{APP_NAME} is open in your browser. Close this window to quit.", flush=True)
            stop.wait()
        else:
            import webview
            _own_taskbar_entry()
            hidden = bool(args.tray and icon)  # (started at sign-in: only the tray icon, until it's opened)
            window["w"] = webview.create_window(APP_NAME, url, min_size=MIN_SIZE, background_color="#282623", hidden=hidden, **_window_place(pick["home"]))

            def shown():
                hwnd = hwnd_of()
                _set_window_icon(hwnd)
                _pin_as_gallery(hwnd, pkg)
                if hwnd and os.name == "nt" and not hidden:
                    try:
                        from .winshell import to_front
                        to_front(hwnd)  # opened by another Gallery (switching libraries) Windows would leave it behind
                    except Exception:
                        pass

            def closing():
                _save_window_place(hwnd_of(), pick["home"])
                if icon and in_tray() and not window["quitting"]:  # into the tray: the Gallery keeps running
                    lib.private_shown = False  # (out of sight again when it's opened)
                    threading.Thread(target=window["w"].hide, daemon=True).start()
                    if not window["told"]:
                        window["told"] = True
                        try:
                            from .winshell import notify
                            notify(f"{APP_NAME} is still running", "In the tray, by the clock: click its icon to open it, or Quit from its menu.")
                        except Exception:
                            pass
                    return False
                return None if window["quitting"] or may_end() else False
            window["w"].events.shown += shown
            window["w"].events.closing += closing
            webview.start(private_mode=False, storage_path=os.path.join(pick["home"], "webview"))
    except KeyboardInterrupt:
        pass
    finally:
        if icon:
            icon.stop()
        lib.stop()
        loop.call_soon_threadsafe(loop.stop)
        t.join(5)
        lock.release()
        if running:
            running.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
