"""The Gallery's local web server: the interface and its API, on 127.0.0.1 only.

Every API request must carry this session's token (made fresh at each start), and the Host must be
127.0.0.1 or localhost: a web page you visit can't reach the Gallery, even though it's a local server
(and it will move and delete files once you ask it to).
"""
from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import secrets
import sqlite3
import time

from aiohttp import web

from . import APP_NAME, VERSION
from . import inuse, log, private, remote, search, tailnet
from .library import Library
from .update import Updater

UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")
mimetypes.init()  # first: a later init() would drop the types added below (and Windows' registry can map .webp oddly)
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("video/webm", ".webm")
mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("video/mp4", ".m4v")
mimetypes.add_type("video/mp4", ".mov")  # QuickTime is the same container family: WebView2 plays it when it's called mp4 (Live Photos)
mimetypes.add_type("image/avif", ".avif")
mimetypes.add_type("image/bmp", ".bmp")
mimetypes.add_type("text/javascript", ".js")


LIB = web.AppKey("lib", Library)
TOKEN = web.AppKey("token", str)
PICK = web.AppKey("pick_folder", object)
UPDATER = web.AppKey("updater", Updater)
QUIT = web.AppKey("quit", object)
RELAUNCH = web.AppKey("relaunch", object)
DAILY = web.AppKey("daily", object)
DEVICES = web.AppKey("devices", remote.Devices)
EXPORT = web.AppKey("export", object)  # the export running (export.Job), one at a time
CLOSING = web.AppKey("closing", dict)  # {on}: it's about to start again to wipe the library, and changes nothing more
IMPORT = web.AppKey("import", object)  # the import from a card running (cardimport.Job), one at a time
REMOTE = web.AppKey("remote", dict)        # Phone and tablet: {runner: the server's, for its sites to join; sites: those listening; mode, ts, https...}
AWAY = web.RequestKey("away", bool) if hasattr(web, "RequestKey") else "away"  # what's Private is out of sight for this request
WHO = web.RequestKey("tailnet", dict) if hasattr(web, "RequestKey") else "tailnet"  # a device over Tailscale: its account and name
CLIP = web.AppKey("clipboard", object)    # clip.put: what the Windows clipboard gets; None where the Gallery isn't on your desktop
DRAG = web.AppKey("drag_files", object)   # the window's own file drag (out to Explorer, the desktop, ComfyUI); None in a browser
TRAY = web.AppKey("tray", object)          # the window's tray icon: shown again as Settings change (None: no window, or not Windows)


def _err(msg: str, status: int = 400) -> web.Response:
    return web.json_response({"error": msg}, status=status)


def make_app(lib: Library, token: str | None = None, *, pick_folder=None, quit=None, relaunch=None, tray=None, drag_files=None, clipboard=None) -> web.Application:
    """The aiohttp application. `pick_folder()`: the window's folder dialog, when there is one; `quit()` closes the
    Gallery and `relaunch(args)` starts another one (switching libraries, Restart now), when it can."""
    token = token or secrets.token_urlsafe(24)
    app = web.Application(middlewares=[_guard], client_max_size=4 * 1024 * 1024)  # (_guard: this PC, or a paired device)
    app[LIB], app[TOKEN], app[PICK], app[QUIT], app[RELAUNCH] = lib, token, pick_folder, quit, relaunch
    app[UPDATER] = Updater(lib.home, lib.settings)
    app[DEVICES] = remote.Devices(lib.settings)
    from . import export as _export
    app[EXPORT] = _export.Job()
    from . import cardimport as _cardimport
    app[CLOSING] = {"on": False}
    app[IMPORT] = _cardimport.Job()
    app[IMPORT].was_cut_short(lib.data_dir)
    app[REMOTE] = {"runner": None, "sites": [], "mode": None, "ts": None, "https": False, "https_error": None, "renew": None,
                   "watch": None, "hosts": set(), "lock": asyncio.Lock(), "boot": None, "why": None, "away": False}  # (filled in as it runs)
    app.on_cleanup.append(_remote_cleanup)
    app[TRAY] = tray
    app[DRAG] = drag_files
    app[CLIP] = clipboard
    app.on_startup.append(_start_daily)
    app.on_cleanup.append(_stop_daily)
    r = app.router
    r.add_get("/", index)
    r.add_get("/m", phone_page)
    r.add_get("/pair", pair)
    r.add_get("/api/remote", remote_get)
    r.add_post("/api/remote", remote_set)
    r.add_post("/api/remote/code", remote_code)
    r.add_post("/api/remote/code/cancel", remote_code_cancel)
    r.add_post("/api/remote/forget", remote_forget)
    r.add_post("/api/remote/rename", remote_rename)
    r.add_static("/ui/", UI_DIR, show_index=False)
    r.add_get("/api/status", status)
    r.add_get("/api/private", private_get)
    r.add_post("/api/private", private_show)
    r.add_post("/api/private/change", private_change)
    r.add_post("/api/library/kind", library_kind)
    r.add_get("/api/folders", folders)
    r.add_post("/api/folders", add_folder)
    r.add_post("/api/folders/pick", pick)
    r.add_delete("/api/folders/{fid}", remove_folder)
    r.add_post("/api/folders/{fid}/scan", scan_folder)
    r.add_post("/api/folders/{fid}/look", folder_look)
    r.add_get("/api/folders/{fid}/dirs", folder_dirs)
    r.add_post("/api/folders/{fid}/dirs/new", dir_new)
    r.add_post("/api/folders/{fid}/dirs/rename", dir_rename)
    r.add_post("/api/folders/{fid}/dirs/move", dir_move)
    r.add_post("/api/folders/{fid}/dirs/delete", dir_delete)
    r.add_post("/api/folders/{fid}/copy", copy_in)
    r.add_post("/api/folders/{fid}/copy/dir", copy_dir)
    r.add_post("/api/folders/{fid}/copy/done", copy_done)
    r.add_post("/api/albums/{aid}/look", album_look)
    r.add_get("/api/shapes", shapes)
    r.add_post("/api/scan", scan_all)
    r.add_get("/api/files", files)
    r.add_get("/api/days", days)
    r.add_get("/api/groups", groups)
    r.add_post("/api/file/{id}/reveal", reveal)
    r.add_post("/api/folders/{fid}/reveal", reveal_folder)
    r.add_post("/api/file/{id}/edit", file_edit)
    r.add_get("/api/file/{id}/info", file_info)
    r.add_get("/api/compare", compare_files)
    r.add_get("/api/file/{id}/workflow", file_workflow)
    r.add_post("/api/file/{id}/mark", file_mark)
    r.add_post("/api/file/{id}/tags", file_tags)
    r.add_post("/api/file/{id}/viewed", file_viewed)
    r.add_get("/api/suggest", suggest)
    r.add_get("/api/stats", stats_view)
    r.add_get("/api/characters", characters_list)
    r.add_post("/api/characters", character_create)
    r.add_get("/api/characters/review", review_queue)
    r.add_get("/api/characters/words", trigger_words)
    r.add_get("/api/characters/loras", character_loras)
    r.add_get("/api/characters/{cid}", character_get)
    r.add_post("/api/characters/{cid}", character_update)
    r.add_delete("/api/characters/{cid}", character_delete)
    r.add_post("/api/characters/{cid}/review", character_review)
    r.add_post("/api/characters/{cid}/review/back", review_take_back)
    r.add_post("/api/characters/{cid}/presets", character_presets)
    r.add_get("/api/characters/{cid}/picture", character_picture)
    r.add_get("/api/characters/{cid}/learn", character_learn)
    r.add_post("/api/file/{id}/characters", file_character)
    r.add_get("/api/tags/all", tags_all)
    r.add_post("/api/tags/change", tags_change)
    r.add_get("/api/artists", artists_list)
    r.add_post("/api/artists", artist_create)
    r.add_get("/api/artists/{aid}", artist_get)
    r.add_post("/api/artists/{aid}", artist_update)
    r.add_delete("/api/artists/{aid}", artist_delete)
    r.add_post("/api/file/{id}/credit", file_credit)
    r.add_get("/api/inbox", inbox_list)
    r.add_get("/api/inbox/folders", inbox_folders)
    r.add_post("/api/inbox/folders", inbox_folders_set)
    r.add_post("/api/inbox/file", inbox_file)
    r.add_post("/api/inbox/dismiss", inbox_dismiss)
    r.add_post("/api/inbox/character", inbox_character)
    r.add_post("/api/inbox/undismiss", inbox_undismiss)
    r.add_post("/api/inbox/recycle", inbox_recycle)
    r.add_get("/api/inbox/thumb/{key}", inbox_thumb)
    r.add_get("/api/inbox/file/{key}", inbox_original)
    r.add_post("/api/open-url", open_url)
    r.add_post("/api/select", select)
    r.add_post("/api/ops/move/plan", move_plan)
    r.add_post("/api/ops/move", move)
    r.add_post("/api/ops/trash", trash)
    r.add_post("/api/ops/restore", restore)
    r.add_post("/api/ops/empty", empty)
    r.add_post("/api/ops/bulk", bulk_op)
    r.add_get("/api/ops", history)
    r.add_post("/api/ops/undo", ops_undo)
    r.add_post("/api/ops/{oid}/undo", undo)
    r.add_get("/api/albums", albums)
    r.add_post("/api/albums", album_create)
    r.add_post("/api/albums/move", album_move)
    r.add_get("/api/albums/mirrors", album_mirrors)
    r.add_post("/api/albums/delete", albums_delete)
    r.add_post("/api/albums/{aid}", album_update)
    r.add_get("/api/smart/fields", smart_fields)
    r.add_post("/api/smart/count", smart_count)
    r.add_delete("/api/albums/{aid}", album_delete)
    r.add_get("/api/duplicates", duplicates)
    r.add_post("/api/duplicates/keep", duplicates_keep)
    r.add_post("/api/duplicates/unkeep", duplicates_unkeep)
    r.add_post("/api/file/{id}/open-in-comfy", open_in_comfy)
    r.add_post("/api/file/{id}/recipe", save_recipe)
    r.add_post("/api/file/{id}/get-models", get_models)
    r.add_post("/api/file/{id}/variations", queue_variations)
    r.add_post("/api/xmp/bring-in", xmp_bring_in)
    r.add_get("/api/file/{id}/strip", video_strip)
    r.add_post("/api/file/{id}/frame", save_frame)
    r.add_get("/api/import/cards", import_cards)
    r.add_post("/api/import/plan", import_plan)
    r.add_post("/api/import", import_start)
    r.add_get("/api/import", import_status)
    r.add_post("/api/import/stop", import_stop)
    r.add_post("/api/export", export_start)
    r.add_get("/api/export", export_status)
    r.add_post("/api/export/stop", export_stop)
    r.add_get("/api/recipes", recipes_list)
    r.add_post("/api/recipes/import", recipes_import)
    r.add_post("/api/recipes/from-files", recipes_from_files)
    r.add_get("/api/recipes/{rid}", recipe_get)
    r.add_post("/api/recipes/{rid}", recipe_update)
    r.add_delete("/api/recipes/{rid}", recipe_delete)
    r.add_get("/api/recipes/{rid}/thumb", recipe_thumb)
    r.add_post("/api/recipes/{rid}/comfy", recipe_to_comfy)
    r.add_post("/api/backup", backup_now)
    r.add_get("/api/space", space_view)
    r.add_get("/api/space/gone", space_gone)
    r.add_post("/api/space/clear", space_clear)
    r.add_get("/api/nuke", nuke_view)
    r.add_post("/api/nuke", nuke_go)
    r.add_post("/api/nuke/copy", nuke_copy)
    r.add_post("/api/open-data", open_data)
    r.add_get("/api/details", details)
    r.add_post("/api/trouble", trouble)
    r.add_post("/api/shortcut", make_shortcut)
    r.add_post("/api/file/{id}/note", file_note)
    r.add_post("/api/eagle/read", eagle_read)
    r.add_get("/api/eagle/read", eagle_read_status)
    r.add_post("/api/eagle/stop", eagle_stop)
    r.add_post("/api/eagle/seen", eagle_seen)
    r.add_get("/api/sort", sort_queue)
    r.add_post("/api/sort", sort_decide)
    r.add_post("/api/sort/undo", sort_undo)
    r.add_post("/api/sort/reset", sort_reset)
    r.add_post("/api/ops/rename/plan", rename_plan)
    r.add_post("/api/ops/rename", rename_apply)
    r.add_post("/api/eagle/apply", eagle_apply)
    r.add_get("/api/eagle/folders", eagle_folders)
    r.add_post("/api/eagle/send", eagle_send)
    r.add_get("/api/settings", settings_get)
    r.add_post("/api/update/check", update_check)
    r.add_post("/api/update/install", update_install)
    r.add_post("/api/update/restart", update_restart)
    r.add_get("/api/libraries", libraries_get)
    r.add_post("/api/libraries/new", library_new)
    r.add_post("/api/libraries/open", library_open)
    r.add_post("/api/libraries/forget", library_forget)
    r.add_post("/api/settings", settings_set)
    r.add_post("/api/watching", watching)
    r.add_post("/api/drag", drag_out)
    r.add_post("/api/copy", copy_out)
    r.add_get("/api/runs", runs_list)
    r.add_post("/api/runs", runs_queue)
    r.add_get("/api/thumb/{id}", thumb)
    r.add_get("/api/file/{id}", original)
    r.add_get("/sw.js", service_worker)
    return app


def _peer(request) -> str:
    return request.remote or ""


def _is_local(request) -> bool:
    return _peer(request) in ("127.0.0.1", "::1")


def _same(a, b) -> bool:
    """Two secrets compared in the same time whatever they are (letters outside ASCII too, which compare_digest refuses in text)."""
    return secrets.compare_digest(str(a).encode("utf-8", "replace"), str(b).encode("utf-8", "replace"))


@web.middleware
async def _guard(request: web.Request, handler):
    if not _is_local(request):  # another device: a paired phone or tablet on a private network, or nothing
        return await _guard_device(request, handler)
    host = (request.host or "").rsplit(":", 1)[0].strip("[]").lower()
    if host not in ("127.0.0.1", "localhost"):
        return _err("Only this PC can use the Gallery.", 403)
    if request.path.startswith("/api/"):
        given = request.headers.get("X-MLG-Token") or request.query.get("t") or ""
        if not _same(given, request.app[TOKEN]):
            return _err("Open the Gallery from its own window.", 403)
    return await _run(request, handler)


async def _guard_device(request: web.Request, handler):
    """A phone or tablet: only while Phone and tablet is on, only on a private network, only a paired device (but for
    pairing itself), and only what a device may do (remote.ALLOWED). Its API requests carry a header a web page
    elsewhere can't send without asking first, and the cookie is never sent from another site: no other page can act for it."""
    lib, R = _lib(request), request.app[REMOTE]
    lib.settings.fresh()  # (turned off in another Gallery on this PC: off here too)
    peer = _peer(request)
    if not remote.private(peer):
        return web.Response(status=403, text="Not here.")
    if not lib.settings.get("remote"):
        return _page(403, "Phone and tablet is off", "To use it, turn it on on the PC: <b>Settings</b>, <b>Phone and tablet</b>.", form=False)
    host = (request.host or "").rsplit(":", 1)[0].strip("[]").lower() if not (request.host or "").endswith("]") else (request.host or "").strip("[]").lower()
    if R["hosts"] and host not in R["hosts"]:  # (only its own address or name: a page that points another name at it gets nothing)
        return web.Response(status=421, text="Not here.")
    if _mode(lib, R) == "tailscale":  # only devices signed in to this PC's own account
        who = await asyncio.to_thread(tailnet.whois, peer) if tailnet.in_tailnet(peer) else None
        if not tailnet.same_owner(R["ts"], who):
            return _page(403, "Not this Tailscale account", "This Gallery only lets in devices signed in to Tailscale with the same account as its PC. "
                         "Sign in to Tailscale with that account on this device, then open this page again.", form=False)
        request[WHO] = who
    elif tailnet.in_tailnet(peer):  # (Home Wi-Fi chosen: Tailscale isn't the way in)
        return web.Response(status=403, text="Not here.")
    if request.path == "/pair" or request.path in _PUBLIC:  # (pairing itself; the icons, which a phone asks for without its cookie)
        return await _run(request, handler)
    seen = request.app[DEVICES].visit(request.cookies.get(remote.cookie_name(https=bool(R["https"]))),
                                      rotate=request.method == "GET" and request.path in ("/", "/m"))  # (a new key as the library's opened)
    if seen.get("stolen"):
        await asyncio.to_thread(_stolen, request.app, seen["stolen"])
        return _page(403, "This device was unpaired", f"An old copy of its key was used, so it may have been copied. If this is your device, pair it again: {_STEPS}", form=False)
    device = seen["device"]
    if not device:
        return _page(403, "This device isn't paired", "On the PC, open <b>Settings</b>, <b>Phone and tablet</b>, then <b>Pair a device</b>. "
                     "Scan the QR code with this device, or type the code below.")
    path = getattr(request.rel_url, "path_safe", None) or request.path  # (as the router reads it: an encoded / stays encoded)
    if path.startswith("/api/"):
        picture = request.method == "GET" and remote.MEDIA.fullmatch(path)
        if not (request.headers.get("X-MLG-Token") or picture) or not remote.allowed(request.method, path):
            return _err("Not from a phone or tablet: do that on the PC.", 403)
    elif not (path in ("/", "/m", "/sw.js") or path.startswith("/ui/")):
        return web.Response(status=404)
    resp = await _run(request, handler)
    if seen.get("key"):  # its new key (the one it came with is worth nothing in a moment)
        _device_cookie(request, resp, seen["key"])
    return resp


# what a device that isn't paired may still have: the app's icons and its manifest (a phone fetches the home-screen icon
# without its cookie). Nothing of the library.
_PUBLIC = {"/ui/icon.png", "/ui/icon-192.png", "/ui/icon-512.png", "/ui/icon-maskable-512.png", "/ui/apple-touch-icon.png", "/ui/manifest.json"}


def _remote_port(lib) -> int:
    return int(lib.settings.get("remote_port") or remote.PORT)


def _mode(lib, R) -> str:
    """The way devices come: the one running, else the one chosen, else Tailscale when it's installed here (not saved:
    asked again until it runs, so a Tailscale slow to start at sign-in never sends you to the Wi-Fi)."""
    return R["mode"] or lib.settings.get("remote_mode") or ("tailscale" if tailnet.cli() else "wifi")


def _device_cookie(request, resp, key: str) -> None:
    """A device's key in its cookie: only for this port's name, never readable by a page's script, never sent from
    another site, and over HTTPS a __Host- cookie only HTTPS can set."""
    https = bool(request.app[REMOTE]["https"])
    resp.set_cookie(remote.cookie_name(https=https), key, max_age=10 * 365 * 86400, httponly=True, samesite="Strict", path="/", secure=https)


def _stolen(app, device: dict) -> None:
    """A device's old key came back after it had moved on (a copy someone kept): it's unpaired (visit), and you're
    told, in Settings and by a Windows notification."""
    name = device.get("name") or "A device"
    text = (f"{name} was unpaired: an old copy of its key was used, so someone may have copied it. (Opening the Gallery on one device from two "
            f"places, a browser and its home-screen icon say, can look the same.) If {name} is yours, pair it again.")
    app[LIB].settings.change("remote_alerts", lambda alerts: ([a for a in alerts or [] if isinstance(a, dict)] + [{"at": time.time(), "text": text}])[-10:])
    if os.name == "nt":
        try:
            from .winshell import notify
            notify("Phone and tablet: a device was unpaired", text)
        except Exception:
            pass


# what a device that isn't let in sees: what's wrong, what to do, and (when pairing helps) a box for the code (sent to
# /pair, as the QR code's link does). The Gallery's own look, sized for a phone; our own text only (no request's)
_PAIR_PAGE = (
    "<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'>"
    "<meta name='theme-color' content='#1d1b18'><meta name='color-scheme' content='dark'><title>{title} - {app}</title><style>"
    "body{{margin:0;min-height:100dvh;background:#1d1b18;color:#edecea;-webkit-text-size-adjust:100%;"
    "font:16px/1.55 'Segoe UI Variable Text','Segoe UI',system-ui,-apple-system,sans-serif}}"
    "main{{max-width:480px;margin:0 auto;padding:max(40px,env(safe-area-inset-top)) max(20px,env(safe-area-inset-right)) 32px max(20px,env(safe-area-inset-left))}}"
    "h1{{margin:0 0 8px;font-size:22px;line-height:1.25;font-weight:600;text-wrap:balance}}"
    "p{{margin:0 0 20px;color:#c9c8c6}}b{{color:#edecea;font-weight:600}}form{{display:flex;gap:8px}}"
    "input{{flex:1;min-width:0;height:48px;padding:0 14px;font:inherit;font-family:'Cascadia Mono',ui-monospace,Menlo,monospace;letter-spacing:.1em;"
    "text-transform:uppercase;border:1px solid #403e3a;border-radius:10px;background:#302e2b;color:#edecea}}"
    "input::placeholder{{color:#9f9e9c}}input:focus{{outline:2px solid #8b93ff;outline-offset:1px}}"
    "button{{height:48px;padding:0 20px;font:inherit;font-weight:600;border:0;border-radius:10px;background:#8b93ff;color:#171512;cursor:pointer}}"
    "button:focus-visible{{outline:2px solid #c9ceff;outline-offset:2px}}.app{{margin:32px 0 0;color:#9f9e9c;font-size:13px}}"
    "</style><main><h1>{title}</h1><p>{text}</p>{form}<p class='app'>{app}</p></main>")
_PAIR_FORM = ("<form action='/pair' method='get'><input name='c' placeholder='ABCD-2345' aria-label='Pairing code' autocapitalize='characters' "
              "autocomplete='off' autocorrect='off' spellcheck='false' enterkeyhint='go' required><button>Pair</button></form>")
_STEPS = "on the PC, open <b>Settings</b>, <b>Phone and tablet</b>, then <b>Pair a device</b>."


def _page(status: int, title: str, text: str, form: bool = True) -> web.Response:
    return web.Response(status=status, content_type="text/html", headers={"Cache-Control": "no-store"},
                        text=_PAIR_PAGE.format(app=APP_NAME, title=title, text=text, form=_PAIR_FORM if form else ""))


def _asked(request) -> str:
    """What was asked for, for the log: the method and the route, never an id, a search or a key in it."""
    route = request.match_info.route.resource
    return f"{request.method} {route.canonical if route else 'somewhere'}"


def _away(request) -> bool:
    """Is what's Private out of sight here? On a phone or tablet always; on this PC until you ask for it."""
    lib = _lib(request)
    return lib.db.private and not (_is_local(request) and lib.private_shown)


# a request that names one thing by its id: what the id in its address, or in what it sends, is of
_PRIVATE_IN_PATH = (("id", ("/api/file/", "/api/thumb/"), "files"), ("fid", ("/api/folders/",), "folders"), ("aid", ("/api/albums/",), "albums"),
                    ("aid", ("/api/artists/",), "artists"), ("cid", ("/api/characters/",), "characters"), ("oid", ("/api/ops/",), "ops"))
_PRIVATE_IN_BODY = {"/api/sort": ("file", "files"), "/api/sort/undo": ("file", "files"), "/api/characters/{cid}/review": ("files", "files"),
                    "/api/file/{id}/characters": ("character", "characters"),
                    "/api/ops/undo": ("ids", "ops"), "/api/runs": ("workflow", "files"), "/api/albums/delete": ("ids", "albums"), "/api/duplicates/keep": ("ids", "files")}
_PRIVATE_BY_NAME = {"/api/tags/change", "/api/albums/move", "/api/folders/{fid}/dirs/rename", "/api/folders/{fid}/dirs/move", "/api/folders/{fid}/dirs/delete"}
_FIRST = "There's something Private in it. Show what's Private first (Settings, Private), then try again."


def _int(i) -> int | None:
    """An id as the handlers read it: int() takes 007 and " 7" for 7 too."""
    try:
        i = int(i) if isinstance(i, (int, str)) else None
    except ValueError:
        return None
    return i if i is not None and abs(i) < 2 ** 63 else None


async def _not_that(request) -> web.Response | None:
    """The answer to a request for something out of sight: not found, as for what isn't there. (Lists need nothing here:
    what they're read from has nothing Private in it. See private.py.)"""
    route = request.match_info.route.resource
    path = route.canonical if route else ""
    if not path.startswith("/api/"):
        return None
    ids = [(kind, request.match_info[p]) for p, starts, kind in _PRIVATE_IN_PATH if p in request.match_info and path.startswith(starts)]
    b = await _body(request) if request.method == "POST" and (path in _PRIVATE_IN_BODY or path in _PRIVATE_BY_NAME) else {}
    if path in _PRIVATE_IN_BODY:
        key, kind = _PRIVATE_IN_BODY[path]
        v = b.get(key)
        ids += [(kind, i) for i in (v if isinstance(v, list) else [v])]
    ids = [(kind, i) for kind, i in ((kind, _int(i)) for kind, i in ids) if i is not None]
    if not ids and not b:
        return None
    db = _lib(request).db

    def ask() -> web.Response | None:
        with db.read() as c:
            if not db.hiding:  # (taken out of Private this very moment)
                return None
            for kind, i in ids:
                if kind == "ops":
                    op = c.execute("SELECT at, kind, summary, data, hidden FROM ops WHERE id=?", (i,)).fetchone()
                    gone = op and private.keeps(c, op)
                else:
                    gone = private.hides_file(c, i) if kind == "files" else private.hides(c, kind, i)
                if gone:
                    return _err("not found", 404)
            if path == "/api/tags/change" and isinstance(b.get("names"), list) and private.hides_names(c, "tag", b["names"]):
                return _err("That tag isn't there any more.", 409)
            if path == "/api/albums/move" and private.hides_names(c, "album", [b.get("path")]):
                return _err("not found", 404)
            if path.startswith("/api/folders/{fid}"):
                fid = next((i for kind, i in ids if kind == "folders"), 0)
                if path in _PRIVATE_BY_NAME and private.hides_dir(c, fid, str(b.get("rel") or "")):
                    return _err("That folder isn't there any more.", 422)
                if (path.endswith("/dirs/delete") and private.holds(c, fid, str(b.get("rel") or ""))
                        or path == "/api/folders/{fid}" and request.method == "DELETE" and private.holds(c, fid)):
                    return _err(_FIRST, 409)
        return None
    return await asyncio.to_thread(ask)


async def _run(request: web.Request, handler):
    """Every request that's let in goes through here: with what's Private left out of all it reads, unless it's shown."""
    away = request[AWAY] = _away(request)
    with _lib(request).db.hide(away):
        return await _answer(request, handler)


async def _answer(request: web.Request, handler):
    try:
        if request.app[CLOSING]["on"] and request.method not in ("GET", "HEAD"):
            return _err("The Gallery is closing, and starts again in a moment.", 503)
        resp = (await _not_that(request) if request[AWAY] else None) or await handler(request)
    except (ValueError, TypeError, OverflowError, sqlite3.IntegrityError) as ex:
        if not request.path.startswith("/api/"):
            raise
        # a request that makes no sense (an id that isn't a number, a file that isn't there): said so, not a crash
        if not isinstance(ex, ValueError):  # (more likely ours than the page's)
            log.oops(_asked(request), ex)
        return _err(f"That request doesn't fit: {ex}"[:300], 400)
    except (web.HTTPException, ConnectionError):
        raise
    except Exception as ex:  # a mistake of ours, or a disk or an index that failed: noted, and said plainly
        log.oops(_asked(request), ex)
        if not request.path.startswith("/api/"):
            raise
        return _err(f"Something went wrong here ({type(ex).__name__}). Copy details, in Settings on the PC, has what a bug report needs.", 500)
    if request.method != "GET" and request.path.startswith("/api/") and not request.path.endswith("/viewed") and resp.status < 400:
        request.app[LIB].db.user_change()  # something you did: Statistics and the like count it in straight away
    if request.path.startswith("/ui/"):
        # asked again each time (an unchanged file is a quick "not modified"): after an update the window never
        # mixes a new app.js with the old modules it imports (only app.js and app.css carry the version)
        resp.headers["Cache-Control"] = "no-cache"
    return resp


async def index(request: web.Request):
    if not _is_local(request):
        return await phone_page(request)  # (a paired device: the phone layout)
    if not _same(request.query.get("t", ""), request.app[TOKEN]):
        return web.Response(text=f"<!doctype html><title>{APP_NAME}</title><p>Open the Gallery from its own window.", content_type="text/html", status=403)
    request.app[LIB].private_shown = False  # (opened anew: out of sight again)
    with open(os.path.join(UI_DIR, "index.html"), encoding="utf-8") as f:
        html = f.read()
    html = html.replace("{{TOKEN}}", request.app[TOKEN]).replace("{{VERSION}}", VERSION).replace("{{APP}}", APP_NAME)
    if request.app[LIB].wiped:
        html = html.replace("<body", '<body data-wiped="1"', 1)
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})


async def phone_page(request: web.Request):
    """The layout made for phones (ui/phone.html): a paired device's, and on the PC at /m?t=<token> to see it."""
    local = _is_local(request)
    if local and not _same(request.query.get("t", ""), request.app[TOKEN]):
        return web.Response(text=f"<!doctype html><title>{APP_NAME}</title><p>Open the Gallery from its own window.", content_type="text/html", status=403)
    with open(os.path.join(UI_DIR, "phone.html"), encoding="utf-8") as f:
        html = f.read()
    html = html.replace("{{TOKEN}}", request.app[TOKEN] if local else "device").replace("{{VERSION}}", VERSION).replace("{{APP}}", APP_NAME)
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})


# the phone app's service worker: keeps the app's own files (the page, its scripts and styles, its icons) so it opens at
# once and can say when the PC can't be reached. Never a picture or anything of the library: /api always goes to the PC.
# A new version (another VERSION) is fetched as the app's used, and taken up the next time it's opened.
_SHELL = ["/", f"/ui/app.css?v={VERSION}", f"/ui/phone.css?v={VERSION}", "/ui/phone.js", "/ui/util.js", "/ui/steps.js", "/ui/pick.js", "/ui/swipe.js", "/ui/organize.js",
          "/ui/characters.js", "/ui/manifest.json", "/ui/icon-192.png", "/ui/apple-touch-icon.png"]
_SW = """// Model Librarian Gallery %(version)s on a phone: the app's own files, kept; the library, always from the PC
const CACHE = "mlg-%(version)s";
const SHELL = %(shell)s;
self.addEventListener("install", (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL))); });
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k.startsWith("mlg-") && k !== CACHE).map((k) => caches.delete(k)))));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (url.origin !== location.origin || e.request.method !== "GET" || url.pathname.startsWith("/api/") || url.pathname === "/pair") return;
  if (e.request.mode === "navigate") {  // the PC's page when it answers (a pairing page, say); the kept one when it doesn't
    e.respondWith(fetch(e.request).catch(() => caches.match("/", { ignoreSearch: true })));
  } else if (url.pathname.startsWith("/ui/")) {
    e.respondWith(caches.open(CACHE).then((c) => c.match(e.request).then((hit) => hit || fetch(e.request))));
  }
});
"""


async def service_worker(request: web.Request):
    return web.Response(text=_SW % {"version": VERSION, "shell": json.dumps(_SHELL)}, content_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


async def pair(request: web.Request):
    """A device opening the pairing address (the QR code): remembered, with a key in a cookie only it sends."""
    if _is_local(request):
        return web.Response(status=404)
    who = request.get(WHO) or {}
    via = "tailscale" if who else "wifi"
    key = request.app[DEVICES].pair(request.query.get("c", ""), request.headers.get("User-Agent", ""), via=via, node=who.get("node"), peer=_peer(request))
    if not key:
        return _page(403, "That code didn't work", f"Check it and try again. A code works for 10 minutes and pairs one device; after {remote.CODE_TRIES} "
                     f"wrong tries this device can't use it. For a new one: {_STEPS}")
    resp = web.Response(status=302, headers={"Location": "/"})
    _device_cookie(request, resp, key)
    return resp


# ---------------------------------------------------------------- Phone and tablet, from the PC's Settings
async def remote_start(app) -> str | None:
    """Listen for paired devices on the one network chosen: Tailscale's addresses (HTTPS when agreed to and the tailnet
    allows it), or the home network's address. Until one's chosen, Tailscale when it's installed here. -> why it
    couldn't, or None (remote.NEED_WIFI_OK: Home Wi-Fi hasn't been agreed to yet). One start or stop at a time."""
    async with app[REMOTE]["lock"]:
        if not app[LIB].settings.get("remote"):  # (turned off while this start waited its turn)
            return None
        if app[REMOTE]["sites"] and not _listening(app):  # (its port was closed under it)
            await _remote_stop(app)
        why = await _remote_start(app)
        app[REMOTE]["why"] = why if why and why != remote.NEED_WIFI_OK else None  # (for Settings to say)
        return why


def _listening(app) -> bool:
    """Is a port really open for phones and tablets?"""
    return any(s.fileno() != -1 for site in app[REMOTE]["sites"] for s in (site._server.sockets if site._server else ()))


def _keep_trying(app) -> None:
    """Turned on away from home: listening by itself once the PC is back there."""
    boot = app[REMOTE]["boot"]
    if app[REMOTE]["away"] and (not boot or boot.done()):
        app[REMOTE]["boot"] = asyncio.get_running_loop().create_task(_remote_boot(app, wait=True))


async def _remote_start(app) -> str | None:
    R = app[REMOTE]
    if R["sites"] or not R["runner"]:
        return None
    lib = app[LIB]
    port = _remote_port(lib)
    st = await asyncio.to_thread(tailnet.status, True)
    mode = lib.settings.get("remote_mode")
    if mode not in ("tailscale", "wifi"):
        mode = "tailscale" if st or tailnet.cli() else "wifi"
        if mode == "tailscale":
            await asyncio.to_thread(_tell_upgraders, lib)
    tls, R["https_error"] = None, None
    if mode == "tailscale":
        if not st:
            return "Tailscale isn't running on this PC: start it, or choose Home Wi-Fi in Settings."
        if not st.get("login") or st.get("tagged"):
            return ("This PC is a tagged device on the tailnet, so there's no person's account to check devices against: sign it in to "
                    "Tailscale as yourself, or choose Home Wi-Fi." if st.get("tagged") else
                    "Tailscale didn't say which account this PC is signed in to, so no device could be checked.")
        hosts = st["ips"]
        if st.get("https") and lib.settings.get("remote_https") == "yes":
            tls = await asyncio.to_thread(_tls, lib, st["https"])
            if not tls:  # (still encrypted by Tailscale itself: plain HTTP inside it, and said so)
                R["https_error"] = "Tailscale couldn't get the certificate just now, so it's HTTP inside Tailscale's own encryption for the moment."
    else:
        if not lib.settings.get("remote_wifi_ok"):
            return remote.NEED_WIFI_OK
        agreed = lib.settings.get("remote_wifi_net")
        R["away"] = await asyncio.to_thread(remote.elsewhere, agreed)
        if R["away"]:  # (a café's Wi-Fi isn't the home's: agreed to by itself, or back home it goes on by itself)
            return remote.NEED_WIFI_OK
        if not agreed:  # (agreed to before the network was remembered: this one)
            await asyncio.to_thread(lambda: lib.settings.update({"remote_wifi_net": remote.network() or ""}))
        hosts = [a["ip"] for a in await asyncio.to_thread(remote.addresses) if a["kind"] == "home"]
        if not hosts:
            return "This PC isn't on a home network right now."
    if os.environ.get("MLG_REMOTE_HOST"):  # (the tests keep it on 127.0.0.1)
        hosts = [os.environ["MLG_REMOTE_HOST"]]
    sites, why = [], None
    for host in hosts:
        site = web.TCPSite(R["runner"], host, port, ssl_context=tls)
        try:
            await site.start()
            sites.append(site)
        except OSError as ex:
            why = f"Port {port} is taken ({ex.strerror or ex}): pick another in Settings."
    if not sites:
        return why
    names = {h.strip("[]").lower() for h in hosts}
    if mode == "tailscale":  # (its full tailnet name, and the short one MagicDNS answers too)
        names |= {n for x in (st.get("name"), st.get("https")) if x for n in (x, x.split(".")[0])}
    R.update(sites=sites, mode=mode, ts=st if mode == "tailscale" else None, https=bool(tls), hosts={n.lower() for n in names})
    if mode == "wifi" and not os.environ.get("MLG_REMOTE_HOST"):
        R["watch"] = asyncio.get_running_loop().create_task(_follow_lan(app, set(hosts)))
    if tls:
        R["renew"] = asyncio.get_running_loop().create_task(_renew(app, st["https"], tls))
    return None


def _tls(lib, domain: str):
    """HTTPS for this PC's tailnet name, with the certificate Tailscale gets for it, or None."""
    import ssl
    files = tailnet.cert(domain, os.path.join(lib.home, "tailscale-cert"))
    if not files:
        return None
    try:
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.load_cert_chain(*files)
        return ctx
    except (ssl.SSLError, OSError):
        return None


async def _renew(app, domain: str, ctx) -> None:
    """The certificate asked for again as it ages (good for 90 days; asked for after 30), for the connections to come."""
    while True:
        await asyncio.sleep(12 * 3600)
        files = await asyncio.to_thread(tailnet.cert, domain, os.path.join(app[LIB].home, "tailscale-cert"))
        if files:
            try:
                ctx.load_cert_chain(*files)
            except Exception:
                log.oops("The certificate for phones")


async def remote_stop(app) -> None:
    async with app[REMOTE]["lock"]:
        await _remote_stop(app)


async def _remote_stop(app) -> None:
    R = app[REMOTE]
    sites, R["sites"] = R["sites"], []
    for k in ("renew", "watch"):
        if R[k] and R[k] is not asyncio.current_task():
            R[k].cancel()
        R[k] = None
    for site in sites:
        try:
            await site.stop()
        except (RuntimeError, ValueError):  # (the Gallery closing has stopped it already, or its port was closed under it)
            pass
    R.update(mode=None, ts=None, https=False, https_error=None, hosts=set())


def _tell_upgraders(lib) -> None:
    """Tailscale chosen by itself, and devices paired on the Wi-Fi before there was a choice: told, once."""
    if any(isinstance(d, dict) and d.get("via") in (None, "wifi") for d in lib.settings.get("remote_devices") or []):
        text = ("Phone and tablet now goes over Tailscale (encrypted, only your own devices), so devices paired on the home Wi-Fi can't "
                "connect that way any more: pair them over Tailscale, or choose Home Wi-Fi under How they reach it.")
        if not any(isinstance(a, dict) and a.get("text") == text for a in lib.settings.get("remote_alerts") or []):
            lib.settings.change("remote_alerts", lambda alerts: ([a for a in alerts or [] if isinstance(a, dict)] + [{"at": time.time(), "text": text}])[-10:])
        lib.settings.update({"remote_mode": "tailscale"})  # (said once: from now on it's the way chosen)


FOLLOW = 60.0  # seconds between looks at the network


async def _follow_lan(app, hosts: set) -> None:
    """On the home Wi-Fi: the PC's address on it changes (a new lease, waking up): listened on anew. On another network:
    not at all, until it's back (or that one is agreed to)."""
    while True:
        await asyncio.sleep(FOLLOW)
        now = {a["ip"] for a in await asyncio.to_thread(remote.addresses) if a["kind"] == "home"}
        away = await asyncio.to_thread(remote.elsewhere, app[LIB].settings.get("remote_wifi_net"))
        if (away or (now and now != hosts) or not _listening(app)) and app[LIB].settings.get("remote"):
            await remote_stop(app)
            app[REMOTE]["boot"] = asyncio.get_running_loop().create_task(_remote_boot(app))  # (which asks until it can)
            return


async def _remote_boot(app, wait: bool = False) -> None:
    """Phone and tablet was on when the Gallery started (or the network changed): listening again, asked again while
    Tailscale or the network is still coming up (at sign-in, say), or the PC is away from home: often at first, then now and then."""
    n = 0
    if wait:  # (tried just now)
        await asyncio.sleep(FOLLOW / 4)
    while app[LIB].settings.get("remote"):
        why = await remote_start(app)
        if not why or not ("Tailscale isn't running" in why or "isn't on a home network" in why or (why == remote.NEED_WIFI_OK and app[REMOTE]["away"])):
            return
        n += 1
        await asyncio.sleep(FOLLOW / 4 if n < 40 else FOLLOW * 2)


async def _remote_cleanup(app) -> None:
    if app[REMOTE]["boot"]:
        app[REMOTE]["boot"].cancel()
    await remote_stop(app)


def _remote_view(request) -> dict:
    """Phone and tablet as Settings shows it: on, the way (and whether Tailscale is here), HTTPS, the addresses to open."""
    app, lib, R = request.app, _lib(request), request.app[REMOTE]
    port = _remote_port(lib)
    st = R["ts"] or tailnet.status()
    mode = _mode(lib, R)
    if mode == "tailscale":
        https = bool(R["https"])
        host = st["https"] if https and st else (st["ips"][0] if st else None)
        addrs = [{"ip": host, "kind": "tailscale", "url": f"{'https' if https else 'http'}://{host}:{port}/"}] if host else []
    else:
        addrs = [dict(a, url=f"http://{a['ip']}:{port}/") for a in remote.addresses() if a["kind"] == "home"]
    return {"on": bool(lib.settings.get("remote")), "running": _listening(app), "port": port, "devices": app[DEVICES].list(),
            "mode": mode, "chosen": lib.settings.get("remote_mode") in ("tailscale", "wifi"), "wifi_ok": bool(lib.settings.get("remote_wifi_ok")) and not R["away"], "away": bool(R["away"]),
            "tailscale": {"found": bool(st), "installed": bool(tailnet.cli()), "name": st and st.get("name"), "login": st and st.get("login"),
                          "tagged": bool(st and st.get("tagged")), "https_possible": bool(st and st.get("https"))},
            "https": lib.settings.get("remote_https"), "https_on": bool(R["https"]), "https_error": R["https_error"],
            "waiting": bool(lib.settings.get("remote")) and not R["sites"] and mode == "wifi" and (R["away"] or not lib.settings.get("remote_wifi_ok")),
            "why": R["why"],
            "alerts": [a for a in lib.settings.get("remote_alerts") or [] if isinstance(a, dict)],
            "code_stopped": app[DEVICES].stopped, "addresses": addrs}


async def remote_get(request):
    return web.json_response(await asyncio.to_thread(_remote_view, request))


async def remote_switch(app, on: bool) -> str | None:
    """Phone and tablet on or off (Settings, the tray's menu) -> why it couldn't go on, or None. Home Wi-Fi not yet
    agreed to leaves it on and waiting (remote.NEED_WIFI_OK): Settings asks."""
    lib = app[LIB]
    await asyncio.to_thread(lib.settings.update, {"remote": bool(on)})
    if not on:
        await remote_stop(app)
        return None
    why = await remote_start(app)
    if why == remote.NEED_WIFI_OK:
        _keep_trying(app)
    elif why:
        await asyncio.to_thread(lib.settings.update, {"remote": False})
    return why


async def remote_set(request):
    """{on: true|false, port, mode: tailscale|wifi, wifi_ok: true, https: true|false, dismiss: true}: listen for paired
    devices (the way chosen), or stop."""
    b = await _body(request)
    lib, app = _lib(request), request.app
    patch = {}
    if b.get("mode") in ("tailscale", "wifi"):
        patch["remote_mode"] = b["mode"]
    if b.get("wifi_ok") is True:
        patch["remote_wifi_ok"] = True
        patch["remote_wifi_net"] = await asyncio.to_thread(remote.network) or ""  # (for the network the PC is on now)
        app[REMOTE]["away"] = False
    if isinstance(b.get("https"), bool):
        patch["remote_https"] = "yes" if b["https"] else "no"
    if b.get("dismiss") is True:
        patch["remote_alerts"] = []
    if "port" in b:
        try:
            port = int(b["port"])
        except (TypeError, ValueError):
            return _err("A port is a number, like 8766.", 422)
        if not 1024 <= port <= 65535:
            return _err("A port is between 1024 and 65535.", 422)
        patch["remote_port"] = port
    if isinstance(b.get("on"), bool):
        patch["remote"] = b["on"]
    if patch.get("remote_mode") == "wifi" and not (patch.get("remote_wifi_ok") or lib.settings.get("remote_wifi_ok")):
        return _err("Home Wi-Fi is unencrypted: agree to it first.", 409)
    await asyncio.to_thread(lib.settings.update, patch)
    again = {"remote_port", "remote_mode", "remote_https", "remote_wifi_ok"} & set(patch)
    if again or patch.get("remote") is False:  # (one still starting too: this waits for it)
        await remote_stop(app)
    if lib.settings.get("remote") and (again or patch.get("remote") is True):  # (Dismiss, say, starts and stops nothing)
        why = await remote_start(app)
        if why == remote.NEED_WIFI_OK:
            _keep_trying(app)
        elif why:
            await asyncio.to_thread(lib.settings.update, {"remote": False})
            return _err(why, 409)
    return web.json_response(await asyncio.to_thread(_remote_view, request))


async def remote_code(request):
    """A pairing code (10 minutes, one device), and the addresses to open with it (for the QR code)."""
    if not _lib(request).settings.get("remote") or not request.app[REMOTE]["sites"]:
        return _err("Turn Phone and tablet on first.", 409)
    code = request.app[DEVICES].new_code()
    view = await asyncio.to_thread(_remote_view, request)
    return web.json_response({**view, "code": code, "minutes": remote.CODE_FOR // 60,
                              "pair": [f"{a['url']}pair?c={code}" for a in view["addresses"]]})


async def remote_code_cancel(request):
    request.app[DEVICES].cancel()
    return web.json_response({"ok": True})


async def remote_forget(request):
    b = await _body(request)
    ok = await asyncio.to_thread(request.app[DEVICES].forget, str(b.get("id") or ""))
    return web.json_response(await asyncio.to_thread(_remote_view, request)) if ok else _err("not found", 404)


async def remote_rename(request):
    b = await _body(request)
    try:
        ok = await asyncio.to_thread(request.app[DEVICES].rename, str(b.get("id") or ""), b.get("name"))
    except ValueError as ex:
        return _err(str(ex), 422)
    return web.json_response(await asyncio.to_thread(_remote_view, request)) if ok else _err("not found", 404)


async def _body(request: web.Request) -> dict:
    try:
        b = await request.json()
    except (ValueError, RecursionError):  # (not JSON; or brackets inside brackets without end)
        return {}
    return b if isinstance(b, dict) else {}


def _is_file(path) -> "asyncio.Future":
    """os.path.isfile off the loop: a drive that doesn't answer holds up this one request, not the whole Gallery."""
    return asyncio.to_thread(os.path.isfile, path)


def _lib(request) -> Library:
    return request.app[LIB]


async def status(request):
    st = await asyncio.to_thread(_lib(request).status)
    st["update"] = request.app[UPDATER].available()  # a newer Gallery on GitHub (only known once it's been asked)
    st["job"] = eagle_job()  # a long job of yours under way (an Eagle library brought in), for the status bar
    st["paused"] = _lib(request).watcher.paused  # (from the tray)
    from . import cardimport
    st["cards"] = [c["drive"] for c in await asyncio.to_thread(cardimport.cards)]  # (a camera card put in: offered for importing)
    st["clipboard"] = bool(request.app[CLIP])
    if _is_local(request):
        st["private"] = {"on": _lib(request).db.private, "shown": _lib(request).private_shown}
    st["native_drag"] = bool(request.app[DRAG])  # (the window can drag files out: in a browser, it can't)
    return web.json_response(st)


async def private_get(request):
    """What's Private (private.py): {on, shown, items}, the items only while it's shown."""
    lib = _lib(request)
    shown = lib.private_shown
    return web.json_response({"on": lib.db.private, "shown": shown, "items": await asyncio.to_thread(private.listing, lib) if shown else []})


async def private_show(request):
    """{show}: what's Private is shown in this window, or out of sight again. (Never on a phone or tablet.)"""
    lib = _lib(request)
    lib.private_shown = (await _body(request)).get("show") is True
    return web.json_response({"on": lib.db.private, "shown": lib.private_shown})


async def private_change(request):
    """{kind: folder | album | tag, on, name, or for a folder folder: its library folder and rel, check}: Private, or not any
    more. check: only how many files that is. -> {kind, name, n}"""
    b = await _body(request)
    try:
        return web.json_response(await asyncio.to_thread(private.change, _lib(request), b.get("kind"), b.get("on") is not False, b.get("name"), b.get("folder"),
                                                         b.get("rel"), b.get("check") is True))
    except (ValueError, TypeError) as ex:
        return _err(str(ex), 422)


async def watching(request):
    """{paused: true|false}: the folder watcher paused (as from the tray), or started again."""
    b = await _body(request)
    await asyncio.to_thread(_lib(request).pause_watching, b.get("paused") is True)
    return web.json_response({"paused": _lib(request).watcher.paused})


async def library_kind(request):
    """What this library is for (AI generations, photos, illustrations): asked once, changeable in Settings."""
    b = await _body(request)
    try:
        kinds = b.get("kinds") if isinstance(b.get("kinds"), list) else [str(b.get("kind") or "")]
        kinds = await asyncio.to_thread(_lib(request).set_kinds, [str(k) for k in kinds])
    except ValueError as ex:
        return _err(str(ex), 422)
    return web.json_response({"kinds": kinds})


async def folders(request):
    return web.json_response({"folders": await asyncio.to_thread(_lib(request).folders)})


async def add_folder(request):
    b = await _body(request)
    try:
        f = await asyncio.to_thread(_lib(request).add_folder, b.get("path"))
    except ValueError as ex:
        return _err(str(ex), 422)
    return web.json_response({"folder": f})


async def drag_out(request):
    """{selection}: those files dragged out of the window, as files (Explorer copies them, ComfyUI opens them). It
    answers once they're dropped (or the drag is called off): {effect, n}."""
    fn = request.app[DRAG]
    if not fn:
        return _err("Dragging files out works in the Gallery's own window.", 501)
    lib = _lib(request)
    ids = (await _ids(request, await _body(request)))[:500]

    def where():
        with lib.db.read() as c:
            off = {r[0] for r in c.execute("SELECT f.id FROM files f JOIN folders d ON d.id=f.folder_id WHERE d.online=0")}
        return [p for p in (lib.file_path(i) for i in ids if i not in off) if p and os.path.isfile(p)]  # (a drive that's gone: never waited on)
    paths = await asyncio.to_thread(where)
    if not paths:
        return _err("Those files aren't reachable right now.", 404)
    try:
        effect = await asyncio.to_thread(fn, paths)
    except Exception as ex:  # (the window closing as it starts, say)
        log.oops("Dragging out of the window", ex)
        return _err(f"The window couldn't start the drag: {ex}", 409)
    return web.json_response({"effect": effect, "n": len(paths)})


COPY_MOST = 5000


async def copy_out(request):
    """{selection, as: "files" | "image"}: those files on the Windows clipboard, or the one picture as an image. -> {n}"""
    from . import clip, scan
    fn = request.app[CLIP]
    if not fn:
        return _err("Copying pictures works in the Gallery on your own PC.", 501)
    lib, b = _lib(request), await _body(request)
    ids = await _ids(request, b)
    if len(ids) > COPY_MOST:
        return _err(f"That's {len(ids):,} files: up to {COPY_MOST:,} can be copied at once. Export… takes as many as you like.", 422)

    def go():
        with lib.db.read() as c:
            off = {r[0] for r in c.execute("SELECT f.id FROM files f JOIN folders d ON d.id=f.folder_id WHERE d.online=0")}
        paths = [p for p in (lib.file_path(i) for i in ids if i not in off) if p and os.path.isfile(p)]
        if not paths:
            raise FileNotFoundError
        if b.get("as") == "image":
            if scan.kind_of(paths[0]) != "image":
                raise ValueError("Only a picture can be copied as an image: copy the file instead.")
            paths = paths[:1]
            fn(clip.as_image(paths[0]))
        else:
            fn(clip.as_files(paths))
        return len(paths)
    try:
        n = await asyncio.to_thread(go)
    except FileNotFoundError:
        return _err("Those files aren't reachable right now.", 404)
    except ValueError as ex:
        return _err(str(ex), 422)
    except (OSError, MemoryError) as ex:
        return _err(f"It couldn't be copied: {ex or 'not enough memory'}.", 409)
    return web.json_response({"n": n})


async def pick(request):
    """The window's own folder dialog (in the browser there's none: the path is typed instead)."""
    fn = request.app[PICK]
    if not fn:
        return _err("No folder dialog here: type the folder's path.", 501)
    path = await asyncio.to_thread(fn)
    return web.json_response({"path": path or ""})


async def remove_folder(request):
    ok = await asyncio.to_thread(_lib(request).remove_folder, int(request.match_info["fid"]))
    return web.json_response({"ok": ok}) if ok else _err("not found", 404)


async def scan_folder(request):
    _lib(request).scan(int(request.match_info["fid"]))
    return web.json_response({"ok": True})


async def scan_all(request):
    _lib(request).scan_all()
    return web.json_response({"ok": True})


def _view(q) -> dict:
    """The view's filters from the query: the same for the files and their day headings."""
    return {"sort": q.get("sort", "newest"), "folder": int(q["folder"]) if q.get("folder", "").isdigit() else None,
            "kind": q.get("kind") or None, "q": search.fits(q.get("q", "")), "group": q.get("group") or None, "stacked": q.get("stack") == "1"}


async def files(request):
    q = request.query
    v = _view(q)
    try:
        res = await asyncio.to_thread(_lib(request).files, int(q.get("offset", 0)), int(q.get("limit", 200)),
                                      seed=int(q.get("seed", 0)), **v)
    except ValueError:
        return _err("bad paging")
    return web.json_response(res)


async def shapes(request):
    q = request.query
    return web.json_response({"shapes": await asyncio.to_thread(_lib(request).shapes, seed=int(q.get("seed", 0) or 0), **_view(q))})


def _look(kind, key):
    async def handler(request):
        b = await _body(request)
        try:
            await asyncio.to_thread(_lib(request).set_look, kind, int(request.match_info[key]),
                                    b["icon"] if "icon" in b else ..., b["color"] if "color" in b else ...)
        except KeyError:
            return _err("not found", 404)
        except ValueError as ex:
            return _err(str(ex), 422)
        return web.json_response({"ok": True})
    return handler


folder_look = _look("folder", "fid")
album_look = _look("album", "aid")


async def days(request):
    return web.json_response({"days": await asyncio.to_thread(_lib(request).days, **_view(request.query))})


async def groups(request):
    """?group=model|lora|character|folder and the view's filters: the grid's headings when it's grouped so."""
    q = request.query
    v = _view(q)
    return web.json_response({"groups": await asyncio.to_thread(_lib(request).groups, v.pop("group") or "", seed=int(q.get("seed", 0) or 0), **v)})


def _fid(request) -> int | None:
    try:
        return int(request.match_info["id"])
    except ValueError:
        return None


async def file_info(request):
    fid = _fid(request)
    info = await asyncio.to_thread(_lib(request).info, fid) if fid is not None else None
    return web.json_response(info) if info else _err("not found", 404)


async def compare_files(request):
    """?ids=1,2,3: those files side by side, and what differs between what made them (compare.py)."""
    from . import compare
    try:
        ids = [int(x) for x in request.query.get("ids", "").split(",") if x.strip()]
    except ValueError:
        return _err("ids: numbers, with commas between")
    if len(ids) < 2:
        return _err("Pick two or more to compare.")
    return web.json_response(await asyncio.to_thread(compare.compare, _lib(request), ids))


async def file_workflow(request):
    """The workflow saved in the file (?part=workflow, the default, or prompt: the API graph), to copy or save."""
    fid = _fid(request)
    wf = await asyncio.to_thread(_lib(request).workflow, fid) if fid is not None else None
    part = request.query.get("part", "workflow")
    data = (wf or {}).get(part) if part in ("workflow", "prompt") else None
    if not data:
        return _err("This file has no saved workflow.", 404)
    headers = {}
    if request.query.get("download"):
        info = await asyncio.to_thread(_lib(request).info, fid)
        stem = os.path.splitext(info["name"])[0] if info else "workflow"
        headers["Content-Disposition"] = f'attachment; filename="{stem}{"" if part == "workflow" else "_api"}.json"'
    return web.json_response(data, headers=headers)


async def file_mark(request):
    fid, b = _fid(request), await _body(request)
    kw = {k: b[k] for k in ("rating", "favorite") if k in b}
    try:
        if "rating" in kw:
            kw["rating"] = int(kw["rating"] or 0)
        return web.json_response(await asyncio.to_thread(_lib(request).mark, fid, **kw))
    except (KeyError, TypeError):
        return _err("not found", 404)
    except ValueError:
        return _err("bad rating")


async def file_tags(request):
    fid, b = _fid(request), await _body(request)
    add, remove = b.get("add") or [], b.get("remove") or []
    if not isinstance(add, list) or not isinstance(remove, list):
        return _err("add and remove are lists of tag names")
    try:
        return web.json_response({"tags": await asyncio.to_thread(_lib(request).set_tags, fid, add, remove)})
    except (KeyError, TypeError):
        return _err("not found", 404)


async def file_viewed(request):
    fid = _fid(request)
    if fid is not None:
        await asyncio.to_thread(_lib(request).viewed, fid)
    return web.json_response({"ok": True})


async def suggest(request):
    q = request.query
    n = q.get("limit", "")  # (a list to pick from, on a phone, has more of them: up to 100)
    return web.json_response({"items": await asyncio.to_thread(_lib(request).suggest, q.get("field", ""), q.get("q", "")[:200],
                                                               int(n) if n.isascii() and n.isdigit() else 12)})


def _cid(request) -> int | None:
    try:
        return int(request.match_info["cid"])
    except ValueError:
        return None


async def characters_list(request):
    return web.json_response(await asyncio.to_thread(_lib(request).characters))


def _rules(b):
    rules = b.get("rules")
    if rules is not None and (not isinstance(rules, list) or not all(isinstance(r, dict) for r in rules)):
        raise ValueError("rules is a list of {kind, value, strength}")
    aliases = b.get("aliases") or []
    if not isinstance(aliases, list):
        raise ValueError("aliases is a list of names")
    return rules, aliases


async def character_create(request):
    b = await _body(request)
    try:
        rules, aliases = _rules(b)
        cid = await asyncio.to_thread(_lib(request).character_save, None, b.get("name"), aliases, rules or [], who=b.get("who"), ops=[])
    except ValueError as ex:
        return _err(str(ex), 422)
    return web.json_response(await asyncio.to_thread(_lib(request).character, cid))


async def character_get(request):
    cid = _cid(request)
    ch = await asyncio.to_thread(_lib(request).character, cid) if cid else None
    return web.json_response(ch) if ch else _err("not found", 404)


async def character_update(request):
    cid, b = _cid(request), await _body(request)
    lib = _lib(request)
    cur = await asyncio.to_thread(lib.character, cid) if cid else None
    if not cur:
        return _err("not found", 404)
    try:
        rules, aliases = _rules(b)
        kw = {"cover": b["cover"]} if "cover" in b else {}
        if "who" in b:
            kw["who"] = b["who"]
        await asyncio.to_thread(lib.character_save, cid, b.get("name", cur["name"]), aliases if "aliases" in b else cur["aliases"], rules, ops=[], **kw)
    except ValueError as ex:
        return _err(str(ex), 422)
    return web.json_response(await asyncio.to_thread(lib.character, cid))


async def character_delete(request):
    cid = _cid(request)
    op = await asyncio.to_thread(_lib(request).character_delete, cid) if cid else None
    return web.json_response({"ok": True, "op": op}) if op else _err("not found", 404)


async def character_presets(request):
    """{series?, tag?, appearance?, outfits?}: what Character Select writes for it (shared with Model Librarian)."""
    cid, b = _cid(request), await _body(request)
    try:
        return web.json_response(await asyncio.to_thread(_lib(request).character_presets, cid, b))
    except (KeyError, TypeError):
        return _err("not found", 404)
    except ValueError as ex:
        return _err(str(ex), 422)


async def character_loras(request):
    """The LoRAs Model Librarian has, to link one to a character."""
    return web.json_response({"loras": await asyncio.to_thread(_lib(request).character_loras)})


async def character_learn(request):
    """Appearance and outfit tags common in its images' prompts, for its Prompt card."""
    try:
        return web.json_response(await asyncio.to_thread(_lib(request).character_learn, _cid(request)))
    except (KeyError, TypeError):
        return _err("not found", 404)


async def character_picture(request):
    """Its picture in Model Librarian's list (shown while the Gallery has no file of it)."""
    cid = _cid(request)
    p = await asyncio.to_thread(_lib(request).character_picture, cid) if cid else None
    return web.FileResponse(p, headers={"Cache-Control": "no-cache"}) if p else _err("No picture", 404)


async def character_review(request):
    cid, b = _cid(request), await _body(request)
    ids = b.get("files") or []
    if not isinstance(ids, list):
        return _err("files is a list of file ids")
    try:
        r = await asyncio.to_thread(_lib(request).character_review, cid, ids, b.get("verdict"))
    except KeyError:
        return _err("not found", 404)
    except (ValueError, TypeError) as ex:
        return _err(str(ex))
    return web.json_response({"ok": True, **r})


async def review_take_back(request):
    """Z in To review: the last answer for this character taken back."""
    r = await asyncio.to_thread(_lib(request).review_take_back, _cid(request))
    return web.json_response(r) if r else _err("Nothing to take back.", 404)


async def review_queue(request):
    q = request.query
    cid = int(q["character"]) if q.get("character", "").isdigit() else None
    lib = _lib(request)
    items, counts = await asyncio.gather(asyncio.to_thread(lib.review_queue, cid), asyncio.to_thread(lib.review_counts))
    return web.json_response({"items": items, "counts": {str(k): v for k, v in counts.items()}})


async def trigger_words(request):
    return web.json_response({"words": await asyncio.to_thread(_lib(request).trigger_words, request.query.get("lora", "")[:200])})


async def file_character(request):
    fid, b = _fid(request), await _body(request)
    verdict = b.get("verdict")
    if verdict not in ("confirm", "reject", None) or not str(b.get("character", "")).isdigit():
        return _err("character (an id) and verdict (confirm, reject or null)")
    try:
        return web.json_response({"characters": await asyncio.to_thread(_lib(request).set_file_character, fid, int(b["character"]), verdict)})
    except (KeyError, TypeError):
        return _err("not found", 404)


async def _ids(request, b):
    from .fileops import OpError
    try:
        return await asyncio.to_thread(_lib(request).resolve, b.get("selection"))
    except (OpError, ValueError, TypeError):
        raise web.HTTPBadRequest(text='{"error": "selection: a list of ids, or {view: ...}"}', content_type="application/json")


# ---------------------------------------------------------------- the Tags page (tags.py)
async def tags_all(request):
    from . import tags
    return web.json_response(await asyncio.to_thread(tags.listing, _lib(request).db))


async def tags_change(request):
    """{names, to}: those tags renamed or merged into `to`, or deleted (no `to`), in every picture."""
    from . import fileops, tags
    b = await _body(request)
    to = b.get("to")
    if to is not None and not isinstance(to, str):
        return _err("to: a name")
    try:
        return web.json_response(await asyncio.to_thread(tags.change, _lib(request).db, b.get("names"), to))
    except fileops.OpError as ex:
        return _err(str(ex), 409)


# ---------------------------------------------------------------- artists, and each file's artist and source
def _aid(request) -> int | None:
    try:
        return int(request.match_info["aid"])
    except ValueError:
        return None


def _names(b, key: str) -> list:
    v = b.get(key) or []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ValueError(f"{key} is a list of text")
    return v


async def artists_list(request):
    return web.json_response(await asyncio.to_thread(_lib(request).artists))


async def artist_create(request):
    b = await _body(request)
    lib = _lib(request)
    try:
        aid = await asyncio.to_thread(lib.artist_save, None, b.get("name"), _names(b, "aliases"), _names(b, "links"))
    except ValueError as ex:
        return _err(str(ex), 422)
    return web.json_response(await asyncio.to_thread(lib.artist, aid))


async def artist_get(request):
    aid = _aid(request)
    a = await asyncio.to_thread(_lib(request).artist, aid) if aid else None
    return web.json_response(a) if a else _err("not found", 404)


async def artist_update(request):
    aid, b = _aid(request), await _body(request)
    lib = _lib(request)
    cur = await asyncio.to_thread(lib.artist, aid) if aid else None
    if not cur:
        return _err("not found", 404)
    ops: list = []
    try:
        kw = {"cover": b["cover"]} if "cover" in b else {}
        await asyncio.to_thread(lib.artist_save, aid, b.get("name", cur["name"]), _names(b, "aliases") if "aliases" in b else cur["aliases"],
                                _names(b, "links") if "links" in b else cur["links"], ops=ops, **kw)
    except ValueError as ex:
        return _err(str(ex), 422)
    return web.json_response({**(await asyncio.to_thread(lib.artist, aid) or {}), "op": ops[0] if ops else None})


async def artist_delete(request):
    aid = _aid(request)
    r = await asyncio.to_thread(_lib(request).artist_delete, aid) if aid else None
    return web.json_response({"ok": True, **r}) if r else _err("not found", 404)


async def file_credit(request):
    """{artist: a name, '' for none, null for what was found; url: the same for the source}: only the ones given change."""
    fid, b = _fid(request), await _body(request)
    kw = {k: b[k] for k in ("artist", "url") if k in b}
    if any(v is not None and not isinstance(v, str) for v in kw.values()):
        return _err("artist and url are text (or null)")
    try:
        return web.json_response(await asyncio.to_thread(_lib(request).set_credit, fid, **kw))
    except KeyError:
        return _err("not found", 404)
    except ValueError as ex:
        return _err(str(ex), 422)


# ---------------------------------------------------------------- new downloads (downloads.py)
async def inbox_list(request):
    q = request.query
    try:
        offset, limit = int(q.get("offset", 0)), int(q.get("limit", 60))
    except ValueError:
        return _err("bad offset or limit")
    return web.json_response(await asyncio.to_thread(_lib(request).inbox.items, offset, limit))


async def inbox_folders(request):
    return web.json_response({"folders": await asyncio.to_thread(_lib(request).inbox.folders)})


async def inbox_folders_set(request):
    """{add: path} / {remove: path} / {downloads: true|false} / {notify: true|false}"""
    b = await _body(request)
    inbox = _lib(request).inbox
    try:
        if isinstance(b.get("notify"), bool):  # a Windows notification when new ones arrive
            await asyncio.to_thread(_lib(request).settings.update, {"inbox_notify": b["notify"]})
        if isinstance(b.get("downloads"), bool):
            await asyncio.to_thread(_lib(request).settings.update, {"inbox_downloads": b["downloads"]})
            inbox._listing = None
        if b.get("add"):
            await asyncio.to_thread(inbox.add_folder, str(b["add"]))
        if b.get("remove"):
            await asyncio.to_thread(inbox.remove_folder, str(b["remove"]))
    except ValueError as ex:
        return _err(str(ex), 422)
    return web.json_response({"folders": await asyncio.to_thread(inbox.folders)})


def _keys(b) -> list[str]:
    v = b.get("items") or []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ValueError("items is a list of download keys")
    return v[:2000]


async def inbox_file(request):
    from .fileops import OpError
    b = await _body(request)
    try:
        artist = b.get("artist")
        if artist is not None and not isinstance(artist, str):
            raise ValueError("artist is text")
        return web.json_response(await asyncio.to_thread(_lib(request).inbox.file, _keys(b), int(b.get("folder") or 0), str(b.get("sub") or ""), artist,
                                                                  b.get("each") is True))
    except (OpError, ValueError) as ex:
        return _err(str(ex), 422)


async def inbox_dismiss(request):
    b = await _body(request)
    try:
        return web.json_response({"dismissed": await asyncio.to_thread(_lib(request).inbox.dismiss, _keys(b))})
    except ValueError as ex:
        return _err(str(ex))


async def inbox_character(request):
    """{key, tag, character: id | null}: one of a download's characters made a character, or added to yours."""
    b = await _body(request)
    try:
        cid = b.get("character")
        if cid is not None and (not isinstance(cid, int) or isinstance(cid, bool)):
            raise ValueError("character is one of yours (its id), or null for a new one")
        if not isinstance(b.get("key"), str) or not isinstance(b.get("tag"), str):
            raise ValueError("key and tag are text")
        return web.json_response(await asyncio.to_thread(_lib(request).inbox.character, b["key"], b["tag"], cid))
    except KeyError:
        return _err("That character isn't there any more.", 404)
    except ValueError as ex:
        return _err(str(ex))


async def inbox_undismiss(request):
    """{items: keys}: those dismissed downloads offered again; with none said, all of them."""
    b = await _body(request)
    try:
        return web.json_response({"back": await asyncio.to_thread(_lib(request).inbox.undismiss, _keys(b) if "items" in b else None)})
    except ValueError as ex:
        return _err(str(ex))


async def inbox_recycle(request):
    b = await _body(request)
    try:
        return web.json_response(await asyncio.to_thread(_lib(request).inbox.recycle, _keys(b)))
    except ValueError as ex:
        return _err(str(ex))


async def inbox_thumb(request):
    path = await asyncio.to_thread(_lib(request).inbox.thumb, request.match_info["key"])
    if not path:
        return web.Response(status=404)
    return web.FileResponse(path, headers={"Cache-Control": "max-age=86400", "Content-Type": "image/webp"})


async def inbox_original(request):
    e = await asyncio.to_thread(_lib(request).inbox.path_of, request.match_info["key"])
    if not e or not await _is_file(e["path"]):
        return _err("That download isn't there any more.", 404)
    return inuse.Sent(e["path"], headers={"Cache-Control": "no-cache"})


async def open_url(request):
    """A source or an artist's page, in your web browser (only http and https addresses)."""
    import webbrowser
    from .credits import clean_url
    url = clean_url((await _body(request)).get("url"))
    if not url:
        return _err("That isn't a web address.")
    await asyncio.to_thread(webbrowser.open, url)
    return web.json_response({"ok": True})


# ---------------------------------------------------------------- swipe review, and renaming by a pattern
async def sort_queue(request):
    q = request.query
    try:
        return web.json_response(await asyncio.to_thread(_lib(request).sort_queue, seed=int(q.get("seed", 0)), limit=int(q.get("limit", 40)),
                                                             **{k: v for k, v in _view(q).items() if k not in ("group", "stacked")}))  # (Swipe: every file, in the view's own order)
    except ValueError:
        return _err("bad seed or limit")


async def sort_decide(request):
    b = await _body(request)
    try:
        return web.json_response(await asyncio.to_thread(_lib(request).sort_decide, int(b.get("file") or 0), str(b.get("verdict")), b.get("value")))
    except KeyError:
        return _err("not found", 404)
    except (TypeError, ValueError) as ex:
        return _err(str(ex))


async def sort_undo(request):
    b = await _body(request)
    try:
        await asyncio.to_thread(_lib(request).sort_undo, int(b.get("file") or 0), b.get("was"))
    except (TypeError, ValueError):
        return _err("file: an id")
    return web.json_response({"ok": True})


async def sort_reset(request):
    b = await _body(request)
    v = b.get("view") if isinstance(b.get("view"), dict) else {}
    n = await asyncio.to_thread(_lib(request).sort_reset, str(v.get("sort") or "newest"), int(v["folder"]) if str(v.get("folder", "")).isdigit() else None,
                                v.get("kind") or None, search.fits(v.get("q")))
    return web.json_response({"reset": n})


def _op(fn):
    """Run a file operation; its refusals come back as a message."""
    async def handler(request):
        from .fileops import OpError
        try:
            return web.json_response(await fn(request, await _body(request)))
        except OpError as ex:
            return _err(str(ex), 422)
        except KeyError:
            return _err("not found", 404)
    return handler


@_op
async def rename_plan(request, b):
    from . import rename
    p = await asyncio.to_thread(rename.plan, _lib(request).db, await _ids(request, b), str(b.get("pattern") or ""), int(b.get("start", 1) or 0))
    p.pop("items")
    return p


@_op
async def rename_apply(request, b):
    from . import rename
    return await asyncio.to_thread(rename.apply, _lib(request).db, await _ids(request, b), str(b.get("pattern") or ""), int(b.get("start", 1) or 0))


async def select(request):
    b = await _body(request)
    return web.json_response({"ids": await _ids(request, b)})


@_op
async def move_plan(request, b):
    from . import fileops
    plan = await asyncio.to_thread(fileops.plan_move, _lib(request).db, await _ids(request, b), int(b.get("folder") or 0), b.get("sub") or "")
    plan.pop("items")
    return plan


@_op
async def move(request, b):
    from . import fileops
    return await asyncio.to_thread(fileops.move, _lib(request).db, await _ids(request, b), int(b.get("folder") or 0), b.get("sub") or "")


@_op
async def trash(request, b):
    from . import fileops
    return await asyncio.to_thread(fileops.trash, _lib(request).db, await _ids(request, b))


@_op
async def restore(request, b):
    from . import fileops
    return await asyncio.to_thread(fileops.restore, _lib(request).db, await _ids(request, b))


@_op
async def empty(request, b):
    ids = await _ids(request, b) if b.get("selection") is not None else None
    return await asyncio.to_thread(_lib(request).empty_trash, ids)


@_op
async def ops_undo(request, b):
    """{ids}: a run of History steps, undone together."""
    from . import fileops
    return await asyncio.to_thread(fileops.undo_run, _lib(request).db, b.get("ids"))


async def space_view(request):
    from . import space
    return web.json_response(await asyncio.to_thread(space.overview, _lib(request)))


async def space_gone(request):
    from . import space
    return web.json_response(await asyncio.to_thread(space.gone, _lib(request)))


@_op
async def space_clear(request, b):
    """{what: thumbs, backups, damaged, index or gone, and for that one ids: which; mine: also what you rated, tagged...}"""
    from . import space
    try:
        return await asyncio.to_thread(space.clear, _lib(request), str(b.get("what") or ""), b.get("mine") is True, b.get("ids"))
    except (OSError, RuntimeError, sqlite3.Error) as ex:  # (no backup could be made first, or the disk is full)
        from .fileops import OpError
        raise OpError(f"That couldn't be done: {getattr(ex, 'strerror', None) or ex}")


async def nuke_view(request):
    from . import nuke
    return web.json_response({**await asyncio.to_thread(nuke.overview, _lib(request)), "can": _can_relaunch(request.app)})


@_op
async def nuke_copy(request, b):
    """{folder}: a copy of the index there, before it's wiped."""
    from . import nuke
    return {"path": await asyncio.to_thread(nuke.copy, _lib(request), b.get("folder"))}


@_op
async def nuke_go(request, b):
    """{word, key}: noted, then the Gallery closes and starts again, which does it (nuke.py)."""
    from . import nuke
    from .fileops import OpError
    lib = _lib(request)
    if not _can_relaunch(request.app):
        raise OpError("This Gallery can't restart itself (it runs as a server only), and wiping needs that.")
    if at_work(request.app):
        raise OpError(f"{at_work(request.app)} Try again when it's done, or stop it first.")
    if not lib.space_lock.acquire(blocking=False):
        raise OpError("The Gallery is still busy clearing. Try again in a moment.")
    try:
        request.app[CLOSING]["on"] = True  # (a file put in the Trash now would be lost sight of: from the PC or a phone)
        try:
            await asyncio.to_thread(nuke.ask, lib, b.get("word"), b.get("key"))
            try:
                request.app[RELAUNCH](lib.reopen)
            except BaseException:
                nuke.forget(lib.data_dir)
                raise
        except BaseException:
            request.app[CLOSING]["on"] = False
            raise
    finally:
        lib.space_lock.release()
    asyncio.get_running_loop().call_later(0.3, request.app[QUIT])  # after this answer has gone
    return {"ok": True}


@_op
async def bulk_op(request, b):
    from . import bulk
    from . import characters as chars
    lib = _lib(request)
    if b.get("action") == "character" and isinstance(b.get("value"), str) and b["value"].strip():  # a new name: made first
        def known():
            with lib.db.hide(False), lib.db.read() as c:
                return chars.find(c, b["value"])
        if not await asyncio.to_thread(known):
            try:
                await asyncio.to_thread(lib.character_save, None, b["value"])
            except ValueError as ex:
                from .fileops import OpError
                raise OpError(str(ex))
    return await asyncio.to_thread(bulk.apply, lib.db, await _ids(request, b), str(b.get("action")), b.get("value"))


@_op
async def file_edit(request, b):
    from . import edit
    lib = _lib(request)
    r = await asyncio.to_thread(edit.apply, lib.db, int(request.match_info["id"]), b.get("rotate") or 0, bool(b.get("flip")),
                                b.get("crop"), bool(b.get("copy")), b.get("of"))
    lib.thumbs.nudge()
    lib.meta.nudge()
    return r


async def history(request):
    from . import fileops
    return web.json_response({"ops": await asyncio.to_thread(fileops.history, _lib(request).db, runs=request.query.get("runs") == "1")})


async def undo(request):
    from . import fileops
    try:
        oid = int(request.match_info["oid"])
        if not _is_local(request):  # a phone or tablet undoes only what a device can do
            def kind():
                with _lib(request).db.read() as c:
                    r = c.execute("SELECT kind FROM ops WHERE id=?", (oid,)).fetchone()
                return r[0] if r else None
            if await asyncio.to_thread(kind) not in remote.UNDO:
                return _err("Undo that on the PC.", 403)
        db = _lib(request).db
        r = await asyncio.to_thread(lambda: private.undone(db, oid, fileops.undo(db, oid)))
        if r.pop("list", None):  # (a character's: Model Librarian's list hears of it now)
            _lib(request).char_wake.set()
        return web.json_response(r)
    except fileops.OpError as ex:
        return _err(str(ex), 422)
    except ValueError:
        return _err("bad id")


async def albums(request):
    lib = _lib(request)
    def both():
        out = lib.albums()
        return {"albums": out, "groups": lib.album_groups(out)}  # (groups: the names with albums inside, counted whole)
    return web.json_response(await asyncio.to_thread(both))


async def album_move(request):
    """{path, to}: an album, with the albums inside it, to another name (into another album, or to the top)."""
    b = await _body(request)
    try:
        return web.json_response(await asyncio.to_thread(_lib(request).album_move, str(b.get("path") or ""), str(b.get("to") or "")))
    except KeyError:
        return _err("not found", 404)
    except ValueError as ex:
        return _err(str(ex), 422)


async def folder_dirs(request):
    try:
        fid = int(request.match_info["fid"])
    except ValueError:
        return _err("bad id")
    return web.json_response({"dirs": await asyncio.to_thread(_lib(request).dirs, fid)})


# the folders inside library folders, from the sidebar (folders.py): each a History step
def _library_folder(request) -> int:
    try:
        return int(request.match_info["fid"])
    except ValueError:
        from .fileops import OpError
        raise OpError("bad id")


@_op
async def dir_new(request, b):
    from . import folders
    return await asyncio.to_thread(folders.make, _lib(request).db, _library_folder(request), str(b.get("parent") or ""), b.get("name"))


@_op
async def dir_rename(request, b):
    from . import folders
    return await asyncio.to_thread(folders.rename, _lib(request).db, _library_folder(request), str(b.get("rel") or ""), b.get("name"))


@_op
async def dir_move(request, b):
    from . import folders
    return await asyncio.to_thread(folders.move, _lib(request).db, _library_folder(request), str(b.get("rel") or ""),
                                   int(b.get("to_folder") or 0), str(b.get("to_parent") or ""))


@_op
async def dir_delete(request, b):
    from . import folders
    return await asyncio.to_thread(folders.delete, _lib(request).db, _library_folder(request), str(b.get("rel") or ""))


@_op
async def copy_dir(request, b):
    from . import folders
    return await asyncio.to_thread(folders.copy_dir, _lib(request).db, _library_folder(request), str(b.get("parent") or ""), b.get("name"), bool(b.get("fresh")))


@_op
async def copy_done(request, b):
    from . import folders
    return await asyncio.to_thread(folders.copy_done, _lib(request).db, _library_folder(request), b.get("ids") or [], b.get("dirs") or [], str(b.get("into") or ""))


async def copy_in(request):
    """A file dropped from Explorer, copied into a library folder: ?sub=&name=&mtime= (seconds), and the file as the body."""
    from . import folders
    from .fileops import OpError
    lib, q = _lib(request), request.query
    try:
        target = await asyncio.to_thread(folders.copy_target, lib.db, _library_folder(request), q.get("sub") or "", q.get("name") or "")
    except OpError as ex:
        return _err(str(ex), 422)
    ok = False
    try:
        f = await asyncio.to_thread(open, target["tmp"], "wb")
        try:
            async for chunk in request.content.iter_chunked(1 << 20):
                await asyncio.to_thread(f.write, chunk)
        finally:
            await asyncio.to_thread(f.close)
        r = await asyncio.to_thread(folders.copy_finish, lib.db, target, q.get("mtime"), bool(lib.settings.get("skip_eagle")))
        ok = True
    except OpError as ex:
        return _err(str(ex), 422)
    except OSError as ex:
        return _err(f"{target['name']} couldn't be written ({ex.strerror or ex}): is the drive full?", 507)
    finally:
        if not ok:  # (stopped part way, or refused: the part written goes)
            try:
                os.remove(target["tmp"])
            except OSError:
                pass
    lib.thumbs.nudge()
    lib.meta.nudge()
    return web.json_response(r)


async def album_create(request):
    b = await _body(request)
    try:  # {name, query}: with a query, a smart album (the search, kept); {name, rules}: a smart folder (rules.py)
        if b.get("query") is not None and not isinstance(b.get("query"), str):
            raise ValueError("query: a search")
        kw = {"rules": b["rules"]} if b.get("rules") is not None else {"query": b.get("query")}
        return web.json_response(await asyncio.to_thread(_lib(request).album_save, None, b.get("name"), **kw))
    except ValueError as ex:
        return _err(str(ex), 422)


async def album_update(request):
    b = await _body(request)
    lib = _lib(request)
    try:
        aid = int(request.match_info["aid"])
        cur = next((a for a in await asyncio.to_thread(lib.albums) if a["id"] == aid), None)
        if not cur:
            return _err("not found", 404)
        kw = {k: b[k] for k in ("cover", "query", "rules") if k in b}
        if kw.get("query") is not None and not isinstance(kw.get("query"), str):
            raise ValueError("query: a search")
        return web.json_response(await asyncio.to_thread(lib.album_save, aid, b.get("name", cur["name"]), **kw))
    except KeyError:
        return _err("not found", 404)
    except ValueError as ex:
        return _err(str(ex), 422)


async def smart_fields(request):
    """What Edit Rules offers: each field, its comparisons and values (rules.py)."""
    from . import rules
    return web.json_response({"fields": rules.fields()})


async def smart_count(request):
    """{rules}: how many pictures they find, and the search they come to (422: rules that can't be one yet)."""
    b = await _body(request)
    try:
        return web.json_response(await asyncio.to_thread(_lib(request).smart_preview, b.get("rules")))
    except ValueError as ex:
        return _err(str(ex), 422)


async def album_delete(request):
    try:
        r = await asyncio.to_thread(_lib(request).album_delete, int(request.match_info["aid"]))
    except ValueError:
        return _err("bad id")
    return web.json_response({"ok": True, **r}) if r else _err("not found", 404)


async def album_mirrors(request):
    """The albums holding exactly one folder's pictures (to tidy away: the folder has them anyway)."""
    return web.json_response({"mirrors": await asyncio.to_thread(_lib(request).album_mirrors)})


async def albums_delete(request):
    """{ids: [...], what: a summary for History}: those albums gone, as one step Undo brings back."""
    b = await _body(request)
    ids = b.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
        return _err("ids: a list of album ids")
    what = b.get("what") if isinstance(b.get("what"), str) else None
    return web.json_response(await asyncio.to_thread(_lib(request).albums_delete, ids[:5000], what[:200] if what else None))


async def duplicates(request):
    return web.json_response(await asyncio.to_thread(_lib(request).duplicates))


async def duplicates_keep(request):
    """{ids}: keep all of a duplicate group (it isn't offered again while it's those files)."""
    ids = (await _body(request)).get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        return _err("ids: the group's file ids")
    try:
        return web.json_response(await asyncio.to_thread(_lib(request).duplicates_keep, ids[:1000]))
    except ValueError as ex:
        return _err(str(ex), 422)


async def duplicates_unkeep(request):
    return web.json_response(await asyncio.to_thread(_lib(request).duplicates_unkeep))


async def open_in_comfy(request):
    from . import comfy
    fid = _fid(request)
    lib = _lib(request)
    info = await asyncio.to_thread(lib.info, fid) if fid is not None else None
    if not info:
        return _err("not found", 404)
    wf = await asyncio.to_thread(lib.workflow, fid) or {}
    try:
        r = await comfy.open_in_comfy(lib.settings.get("comfy_url"), wf.get("workflow"), wf.get("prompt"), os.path.splitext(info["name"])[0])
    except comfy.ComfyError as ex:
        return _err(str(ex), 502)
    return web.json_response(r)


async def save_recipe(request):
    from . import comfy
    fid, b = _fid(request), await _body(request)
    lib = _lib(request)
    info = await asyncio.to_thread(lib.info, fid) if fid is not None else None
    path = await asyncio.to_thread(lib.file_path, fid) if info else None
    if not path or not await _is_file(path):
        return _err("not found", 404)
    try:
        from .thumbs import find_ffmpeg
        r = await asyncio.to_thread(comfy.save_recipe, lib.models.data_dir(), path, info["kind"], info["name"], b.get("title"),
                                    find_ffmpeg(lib.settings.get("ffmpeg")))
    except comfy.ComfyError as ex:
        return _err(str(ex), 422)
    return web.json_response(r)


async def queue_variations(request):
    """{count: 1-16, seeds: "random"|"next"}: the file's graph put back in ComfyUI's queue with new seeds."""
    from . import comfy, metadata
    fid, b = _fid(request), await _body(request)
    lib = _lib(request)
    got = await asyncio.to_thread(metadata.workflow, lib.db, fid) if fid is not None else None
    prompt = got.get("prompt") if isinstance(got, dict) else None
    if not isinstance(prompt, dict) or not prompt:
        return _err("This file has no ComfyUI graph to queue again (only pictures saved by ComfyUI have one).", 422)
    try:
        count = int(b.get("count") or 4)
        prompts = comfy.variations(prompt, count, "next" if b.get("seeds") == "next" else "random")
        seen = got.get("workflow")
        ids = await comfy.queue(lib.settings.get("comfy_url"), prompts, [comfy.with_seeds(seen, prompt, p) for p in prompts] if isinstance(seen, dict) else None)
    except (TypeError, ValueError):
        return _err("How many is a number.", 422)
    except comfy.ComfyError as ex:
        return _err(str(ex), 502 if "ComfyUI" in str(ex) and "seed" not in str(ex) else 422)
    return web.json_response({"queued": len(ids), "ids": ids})


async def runs_list(request):
    """The workflows you've used that start from a picture (runs.py), where ComfyUI is, and how many go at a time."""
    from . import runs
    lib = _lib(request)
    got = await asyncio.to_thread(runs.workflows, lib.db)
    return web.json_response({**got, "most": runs.MOST, "comfy": lib.settings.get("comfy_url") or ""})


async def runs_queue(request):
    """{selection, workflow: the file it's from, node, seeds: "new"|"same", check}: each picture through that workflow. With
    check, nothing is sent: {n: pictures that would be, left: videos and files not here}."""
    from . import comfy, metadata, runs
    lib, b = _lib(request), await _body(request)
    ids = await _ids(request, b)

    def where():
        with lib.db.read() as c:
            ok = {r[0] for r in c.execute("SELECT f.id FROM files f JOIN folders d ON d.id=f.folder_id WHERE d.online=1 AND f.missing=0 AND f.kind='image'")} & set(ids)
        if b.get("check"):
            return len(ok)
        return [p for p in (lib.file_path(i) for i in ids if i in ok) if p and os.path.isfile(p)]
    paths = await asyncio.to_thread(where)
    if b.get("check"):
        return web.json_response({"n": paths, "left": len(ids) - paths})
    if not paths:
        return _err("None of those is a picture that's reachable right now.", 422)
    if len(paths) > runs.MOST:
        return _err(f"That's {len(paths):,} pictures: up to {runs.MOST} go at a time.", 422)
    try:
        got = await asyncio.to_thread(metadata.workflow, lib.db, int(b.get("workflow")))
    except (TypeError, ValueError):
        return _err("workflow: a file's id", 400)
    if not isinstance(got, dict) or not runs.loaders(got.get("prompt")):
        return _err("That workflow doesn't start from a picture.", 422)
    try:
        done = await runs.run(lib.settings.get("comfy_url"), got, str(b.get("node")), paths, "same" if b.get("seeds") == "same" else "new")
    except comfy.ComfyError as ex:
        return _err(str(ex), 502)
    return web.json_response({"queued": len(done), "ids": done})


async def video_strip(request):
    """A video's frames side by side, for scrubbing on its tile (frames.py); 404 without ffmpeg or a length."""
    from . import frames
    fid = _fid(request)
    if fid is None:
        return _err("bad id")
    path = await asyncio.to_thread(frames.strip, _lib(request), fid)
    if not path:
        return web.Response(status=404)
    return web.FileResponse(path, headers={"Cache-Control": "max-age=86400", "Content-Type": "image/webp", "X-Frames": str(frames.STRIP)})


async def save_frame(request):
    """{at: seconds}: that frame of the video, as a PNG beside it."""
    from . import fileops, frames
    fid, b = _fid(request), await _body(request)
    if fid is None:
        return _err("bad id")
    try:
        return web.json_response(await asyncio.to_thread(frames.save_frame, _lib(request), fid, b.get("at")))
    except fileops.OpError as ex:
        return _err(str(ex), 422)


async def xmp_bring_in(request):
    """The ratings, tags and notes in the files' XMP sidecars, for files with none of their own (xmp.py)."""
    from . import xmp
    return web.json_response(await asyncio.to_thread(xmp.bring_in, _lib(request)))


async def import_cards(request):
    from . import cardimport
    return web.json_response({"cards": await asyncio.to_thread(cardimport.cards, True)})


async def import_plan(request):
    """{src, layout}: how many there are to copy, how many the library has already, and where the first goes."""
    from . import cardimport
    b = await _body(request)
    lib = _lib(request)
    try:
        p = await asyncio.to_thread(cardimport.plan, lib.db, lib.settings, str(b.get("src") or "").strip().strip('"'), str(b.get("layout") or "day"))
    except cardimport.ImportError_ as ex:
        return _err(str(ex), 422)
    return web.json_response({k: v for k, v in p.items() if k != "items"})


async def import_start(request):
    """{src, folder, layout}: copies what the library hasn't got into that folder, in the background (GET follows it)."""
    from . import cardimport
    b = await _body(request)
    try:
        st = request.app[IMPORT].start(_lib(request), str(b.get("src") or "").strip().strip('"'), int(b.get("folder") or 0), str(b.get("layout") or "day"))
    except cardimport.ImportError_ as ex:
        return _err(str(ex), 422)
    except (TypeError, ValueError):
        return _err("Which folder?", 422)
    return web.json_response(st)


async def import_status(request):
    return web.json_response(request.app[IMPORT].status())


async def import_stop(request):
    request.app[IMPORT].stop()
    return web.json_response(request.app[IMPORT].status())


async def export_start(request):
    """{selection, dest, format: original|jpeg|png|webp, size: the longest side or null, keep: true|false, quality}: copies
    in a folder, in the background (GET /api/export says how it's going)."""
    from . import export, fileops
    b = await _body(request)
    lib = _lib(request)
    try:
        ids = await asyncio.to_thread(lib.resolve, b.get("selection"))
        files = await asyncio.to_thread(lib.export_files, ids)
        size = b.get("size")
        st = request.app[EXPORT].start(files, str(b.get("dest") or "").strip().strip('"'), str(b.get("format") or "original"),
                                       int(size) if size not in (None, "", 0, "0") else None, bool(b.get("keep", True)), int(b.get("quality") or 92))
    except (export.ExportError, fileops.OpError) as ex:
        return _err(str(ex), 422)
    except (TypeError, ValueError):
        return _err("The size and quality are numbers.", 422)
    request.app[EXPORT].showing = not lib.db.hiding
    return web.json_response(st)


async def export_status(request):
    st, lib = request.app[EXPORT].status(), _lib(request)
    if lib.db.hiding and request.app[EXPORT].showing:  # (begun while what's Private was showing: the names may be of that)
        st = {**st, "failed": [{**f, "name": "A file"} for f in st.get("failed", [])]}
    return web.json_response(st)


async def export_stop(request):
    request.app[EXPORT].stop()
    return await export_status(request)


async def get_models(request):
    """The models a file was made with that aren't in your models folder: it's saved as a recipe in Model Librarian's
    recipes, then opened in its Recipes tab in ComfyUI, which offers to download what's missing."""
    from . import comfy, recipes
    fid = _fid(request)
    lib = _lib(request)
    info = await asyncio.to_thread(lib.info, fid) if fid is not None else None
    path = await asyncio.to_thread(lib.file_path, fid) if info else None
    if not path or not await _is_file(path):
        return _err("not found", 404)
    d = lib.models.data_dir()
    try:
        from .thumbs import find_ffmpeg
        saved = await asyncio.to_thread(comfy.save_recipe, d, path, info["kind"], info["name"], None, find_ffmpeg(lib.settings.get("ffmpeg")))
        r = await asyncio.to_thread(recipes.get, d, saved["id"])
        tp = recipes.thumb_path(d, saved["id"])
        thumb = await asyncio.to_thread(_read_bytes, tp) if tp else None
        out = await comfy.open_recipe(lib.settings.get("comfy_url"), r, thumb)
    except comfy.ComfyError as ex:
        return _err(str(ex), 502 if "ComfyUI" in str(ex) else 422)
    except recipes.RecipeError as ex:
        return _err(str(ex), 422)
    return web.json_response({**out, "recipe": saved})


# ---------------------------------------------------------------- Recipes: Model Librarian's (recipes.py), while they're on
def _recipes_dir(request) -> str:
    lib = _lib(request)
    if not lib.settings.get("recipes"):
        raise web.HTTPConflict(text=json.dumps({"error": "Recipes are off: turn them on in Settings."}), content_type="application/json")
    d = lib.models.data_dir()
    if not d:
        raise web.HTTPConflict(text=json.dumps({"error": "Model Librarian's data folder wasn't found: set it in Settings, Model Librarian and ComfyUI."}),
                               content_type="application/json")
    return d


_NO_RECIPE = "There's no such recipe (deleted in Model Librarian?)."


async def recipes_list(request):
    from . import recipes
    d = _recipes_dir(request)
    items = await asyncio.to_thread(recipes.list_all, d)
    tags = sorted({t for r in items for t in r["tags"]}, key=str.lower)
    return web.json_response({"recipes": items, "tags": tags})


async def recipe_get(request):
    from . import recipes
    d = _recipes_dir(request)
    try:
        r = await asyncio.to_thread(recipes.get, d, request.match_info["rid"])
    except recipes.RecipeError:
        r = None
    if not r:
        return _err(_NO_RECIPE, 404)
    return web.json_response({"recipe": r, "summary": recipes.summary(d, r)})


async def recipe_update(request):
    from . import recipes
    d = _recipes_dir(request)
    try:
        r = await asyncio.to_thread(recipes.update, d, request.match_info["rid"], await _body(request))
    except recipes.RecipeError as ex:
        return _err(str(ex), 422)
    return web.json_response({"recipe": recipes.summary(d, r)}) if r else _err(_NO_RECIPE, 404)


async def recipe_delete(request):
    from . import recipes
    d = _recipes_dir(request)
    try:
        ok = await asyncio.to_thread(recipes.delete, d, request.match_info["rid"])
    except recipes.RecipeError:
        ok = False
    return web.json_response({"ok": True}) if ok else _err(_NO_RECIPE, 404)


async def recipe_thumb(request):
    from . import recipes
    d = _recipes_dir(request)
    try:
        p = recipes.thumb_path(d, request.match_info["rid"])
    except recipes.RecipeError:
        p = None
    if not p:
        return web.Response(status=404)
    return web.FileResponse(p, headers={"Content-Type": "image/webp", "Cache-Control": "max-age=3600"})


def _save_all(d: str, got: list) -> list[dict]:
    from . import recipes
    return [recipes.summary(d, recipes.save(d, rec, thumb)) for rec, thumb in got]


async def recipes_import(request):
    """Files (multipart, any number: pictures, videos, recipe files), or JSON {url} (a link) or {recipe, thumb}
    -> {saved: [summary], skipped: [{name, error}]}, or {choices} for a CivitAI post (pick a picture, then its link)."""
    from . import recipes
    from .meta import recipe_parse
    from .thumbs import find_ffmpeg
    d = _recipes_dir(request)
    ffmpeg = find_ffmpeg(_lib(request).settings.get("ffmpeg"))
    saved, skipped = [], []
    if (request.content_type or "").startswith("multipart/"):
        reader = await request.multipart()
        while (part := await reader.next()) is not None:
            name = os.path.basename(part.filename or "") or "file"
            data, big = bytearray(), False
            while chunk := await part.read_chunk(1 << 20):
                if big:
                    continue  # (the rest of it read and dropped, so the next file is reached)
                data += chunk
                big = len(data) > recipes.MAX_IMAGE * 4
            try:
                if big:
                    raise recipe_parse.NoMetadata("That file is too big to read a recipe from.")
                if name.lower().endswith(".json"):
                    got = await asyncio.to_thread(recipes.from_json, bytes(data), name)
                else:
                    got = [await asyncio.to_thread(recipes.from_media, bytes(data), name, ffmpeg)]
                saved += await asyncio.to_thread(_save_all, d, got)
            except recipe_parse.NoMetadata as ex:
                skipped.append({"name": name, "error": str(ex)})
        return web.json_response({"saved": saved, "skipped": skipped})
    b = await _body(request)
    try:
        if isinstance(b.get("recipe"), dict):
            rec = recipe_parse.normalize(b["recipe"])
            if not recipes._useful(rec):
                raise recipe_parse.NoMetadata("That recipe has no prompt or models in it.")
            got = [(rec, recipes.thumb_from_data_url(b.get("thumb")))]
        elif b.get("url"):
            r = await recipes.from_url(str(b["url"]), ffmpeg)
            if "choices" in r:
                return web.json_response(r)
            got = [(r["recipe"], r["thumb"])]
        else:
            return _err("Send files, a link or a recipe.")
    except recipe_parse.NoMetadata as ex:
        return _err(str(ex), 422)
    except recipes.RecipeError as ex:
        return _err(str(ex), 502)
    return web.json_response({"saved": await asyncio.to_thread(_save_all, d, got), "skipped": []})


async def recipes_from_files(request):
    """A selection of the library's pictures -> a recipe from each one that has generation data."""
    from . import comfy, recipes
    from .thumbs import find_ffmpeg
    d = _recipes_dir(request)
    lib = _lib(request)
    ids = await _ids(request, await _body(request))
    if len(ids) > 200:
        return _err("Up to 200 at a time: select fewer.", 422)
    ffmpeg = find_ffmpeg(lib.settings.get("ffmpeg"))

    def run():
        saved, skipped = [], []
        for fid in ids:
            info = lib.info(fid)
            path = lib.file_path(fid) if info else None
            if not path or not os.path.isfile(path):
                continue
            try:
                r = comfy.save_recipe(d, path, info["kind"], info["name"], ffmpeg=ffmpeg)
                saved.append(recipes.summary(d, recipes.get(d, r["id"])))
            except comfy.ComfyError as ex:
                skipped.append({"name": info["name"], "error": str(ex)})
        return {"saved": saved, "skipped": skipped}
    return web.json_response(await asyncio.to_thread(run))


async def recipe_to_comfy(request):
    """{mode: "recipe"}: into Model Librarian's Recipes tab in ComfyUI; {mode: "workflow"}: its workflow, in a new tab."""
    from . import comfy, recipes
    d = _recipes_dir(request)
    lib = _lib(request)
    b = await _body(request)
    try:
        r = await asyncio.to_thread(recipes.get, d, request.match_info["rid"])
    except recipes.RecipeError:
        r = None
    if not r:
        return _err(_NO_RECIPE, 404)
    try:
        if b.get("mode") == "workflow":
            c = r.get("comfy") if isinstance(r.get("comfy"), dict) else {}
            if not (c.get("workflow") or c.get("prompt")):
                return _err("This recipe has no ComfyUI workflow: open it in Model Librarian's Recipes tab instead.", 422)
            out = await comfy.open_in_comfy(lib.settings.get("comfy_url"), c.get("workflow"), c.get("prompt"), r.get("title") or "Recipe")
        else:
            tp = recipes.thumb_path(d, r["id"])
            thumb = await asyncio.to_thread(_read_bytes, tp) if tp else None
            out = await comfy.open_recipe(lib.settings.get("comfy_url"), r, thumb)
    except comfy.ComfyError as ex:
        return _err(str(ex), 502)
    return web.json_response(out)


def _read_bytes(p: str) -> bytes | None:
    try:
        with open(p, "rb") as f:
            return f.read()
    except OSError:
        return None


async def backup_now(request):
    path = await asyncio.to_thread(_lib(request).backup, True)
    return web.json_response({"path": path})


async def details(request):
    """Settings, Copy details: what a bug report needs (log.py), with nothing about what's in the library."""
    text = await asyncio.to_thread(log.details, _lib(request), bool(request.app[UPDATER].root))
    return web.json_response({"text": text, "log": log.path()})


async def trouble(request):
    """An error in the window's own page: into the log with the rest."""
    log.page(str((await _body(request)).get("text") or "")[:2000])
    return web.json_response({"ok": True})


async def open_data(request):
    if os.name != "nt":
        return _err("Only on Windows.", 501)
    import subprocess
    subprocess.Popen(["explorer", os.path.normpath(_lib(request).data_dir)])
    return web.json_response({"ok": True})


async def make_shortcut(request):
    import subprocess
    from . import shortcut
    try:
        return web.json_response({"path": await asyncio.to_thread(shortcut.make)})
    except (OSError, subprocess.SubprocessError) as ex:
        return _err(f"The shortcut wasn't made: {ex}", 500)


async def file_note(request):
    fid, b = _fid(request), await _body(request)
    if not isinstance(b.get("note") or "", str):
        return _err("note: text")
    lib = _lib(request)
    if not fid or not await asyncio.to_thread(lib.info, fid):
        return _err("not found", 404)
    try:
        return web.json_response({"note": await asyncio.to_thread(lib.set_note, fid, b.get("note"))})
    except KeyError:
        return _err("not found", 404)
    except ValueError as ex:
        return _err(str(ex), 422)


# ---------------------------------------------------------------- the Eagle bridge
_EAGLE: dict = {}  # the library being read, and what reading it found (one at a time)


async def eagle_read(request):
    """Start reading an Eagle library (only reading: nothing in it is changed)."""
    from . import eagle
    b = await _body(request)
    try:
        lib_path = eagle.library_root(b.get("path"))
    except eagle.EagleError as ex:
        return _err(str(ex), 422)
    if _EAGLE.get("state") in ("reading", "applying"):
        return _err("An Eagle library is being read or brought in: wait for it to finish.", 409)
    lib = _lib(request)
    _EAGLE.clear()
    _EAGLE.update(state="reading", path=lib_path, done=0, total=0, title=f"Reading {os.path.basename(lib_path)[: -len('.library')] or lib_path}")

    def run():
        try:
            _EAGLE["total"] = eagle.count_items(lib_path)
            plan = eagle.plan_import(lib.db, lib_path, progress=lambda n: _EAGLE.update(done=n), stop=lambda: _EAGLE.get("stop"))
            _EAGLE.update(state="ready", plan=plan, summary=eagle.summary(plan))
        except eagle.Stopped:
            _EAGLE.clear()
            _EAGLE.update(state="stopped")
        except Exception as ex:
            log.oops("Reading an Eagle library", ex)
            _EAGLE.update(state="failed", error=str(ex))
    import threading
    threading.Thread(target=run, name="eagle", daemon=True).start()
    return web.json_response({"state": "reading", "path": lib_path})


async def eagle_read_status(request):
    return web.json_response({k: v for k, v in _EAGLE.items() if k != "plan"} or {"state": "idle"})


async def eagle_stop(request):
    """Stop reading, or copying: what's copied so far stays, with its marks (one History step, as ever)."""
    if _EAGLE.get("state") not in ("reading", "applying"):
        return _err("Nothing is being read or brought in.", 409)
    _EAGLE["stop"] = True
    return web.json_response({"ok": True})


async def eagle_seen(request):
    """The end of a job told (its dialog showed it, or the status bar did): not told again."""
    _EAGLE["seen"] = True
    return web.json_response({"ok": True})


def eagle_job() -> dict | None:
    """The Eagle library being read or brought in, for the status bar (while its dialog is hidden); once it's over,
    how it ended, until that's been told (the window may have been reloaded meanwhile: the result isn't lost)."""
    if _EAGLE.get("state") in ("done", "failed") and _EAGLE.get("ended") and not _EAGLE.get("seen"):
        return {"state": _EAGLE["state"], "title": _EAGLE.get("ended"), "result": _EAGLE.get("result"), "error": _EAGLE.get("error")}
    if _EAGLE.get("state") not in ("reading", "applying"):
        return None
    return {k: _EAGLE.get(k) for k in ("state", "title", "done", "total", "bytes", "bytes_total", "stop")}


async def eagle_apply(request):
    """Bring the read Eagle library in, in the background (GET /api/eagle/read follows it):
    {target: "here", copy_to: folder id, sub}: its marks onto the files this library has, the rest copied into that folder;
    {target: "new", path, name}: a new library of its own in that folder, every item copied in, laid out by Eagle folder."""
    import threading
    import time
    from . import eagle, libraries
    b = await _body(request)
    plan = _EAGLE.get("plan")
    if _EAGLE.get("state") != "ready" or not plan:
        return _err("Read an Eagle library first.", 409)
    lib = _lib(request)
    new = b.get("target") == "new"
    made = None
    _EAGLE.update(state="applying", done=0, total=0, bytes=0, bytes_total=0, error=None, stop=False,
                  title=f"Bringing in {plan['name']}")  # at once: a second click meanwhile is refused, not done twice
    if new:
        path = str(b.get("path") or "")
        bad = None
        if await asyncio.to_thread(libraries.find, path):
            bad = "That folder is a library already: open it, then bring the Eagle library into it."
        else:
            try:
                made = await asyncio.to_thread(libraries.create, path, b.get("name") or plan["name"])
            except (ValueError, OSError) as ex:
                bad = str(ex)
        if bad:
            _EAGLE["state"] = "ready"
            return _err(bad, 422)
        work = eagle.for_new_library(plan)
    else:
        work = plan
    try:
        copy_to = int(b["copy_to"]) if not new and b.get("copy_to") and plan["missing"] else None
    except (TypeError, ValueError):
        _EAGLE["state"] = "ready"
        return _err("copy_to: a folder's id", 400)
    sub = b.get("sub")  # None: "From Eagle - <name>"; "": the library folder itself
    total = len(work["missing"]) if new or copy_to else 0
    _EAGLE.update(total=total, bytes_total=sum(it.get("size") or 0 for it in work["missing"]) if total else 0)
    progress = lambda n, b: _EAGLE.update(done=n, bytes=b)  # noqa: E731
    stop = lambda: _EAGLE.get("stop")  # noqa: E731

    def run():
        try:
            if new:
                from .db import Database
                root = made["root"]
                db = Database(os.path.join(libraries.data_dir(root), "library.db"))
                try:
                    with db.write() as c:
                        fid = c.execute("INSERT INTO folders (path, added) VALUES (?, ?)", (os.path.normpath(root), time.time())).lastrowid
                    libraries.update_info(root, opened=time.time())
                    copied = eagle.copy_in(db, work, fid, "", progress=progress, stop=stop)
                    r = eagle.apply_import(db, work)
                finally:
                    db.close()
                result = {**r, "copied": copied, "failed": work.get("failed") or [], "stopped": work.get("stopped") or 0,
                          "library": {"root": root, "name": made["name"]}}
            else:
                copied = eagle.copy_in(lib.db, work, copy_to, None if sub is None else str(sub), progress=progress, stop=stop) if copy_to else 0
                r = eagle.apply_import(lib.db, work)
                result = {**r, "copied": copied, "failed": work.get("failed") or [], "stopped": work.get("stopped") or 0}
                lib.thumbs.nudge()
                lib.meta.nudge()
                lib.db.user_change()
            _EAGLE.clear()
            _EAGLE.update(state="done", result=result, ended=f"Brought in {plan['name']}")
        except Exception as ex:
            log.oops("Bringing in an Eagle library", ex)
            _EAGLE.clear()
            _EAGLE.update(state="failed", error=str(ex)[:300], ended=f"Bringing in {plan['name']}")
    threading.Thread(target=run, name="eagle-import", daemon=True).start()
    return web.json_response({"state": "applying", "total": total})


async def eagle_folders(request):
    from . import eagle
    lib = _lib(request)
    try:
        return web.json_response({"folders": await eagle.eagle_folders(lib.settings.get("eagle_url"), lib.settings.get("eagle_token"))})
    except eagle.EagleError as ex:
        return _err(str(ex), 502)


async def eagle_send(request):
    """Add files to Eagle (through its own API: Eagle copies them into its library), with tags and the prompt as the note."""
    from . import eagle
    b = await _body(request)
    lib = _lib(request)
    ids = (await _ids(request, b))[:5000]

    def gather():
        out = []
        for fid in ids:
            info = lib.info(fid)
            path = lib.file_path(fid)
            if info and path and os.path.isfile(path):
                tags = [t["name"] for t in info["tags"]] + [ch["name"] for ch in info.get("characters") or [] if ch["state"] in ("auto", "confirmed")]
                out.append({"path": path, "name": info["name"], "tags": tags, "note": eagle.note_for(info)})
        return out
    files = await asyncio.to_thread(gather)
    if not files:
        return _err("None of those files are reachable.", 422)
    try:
        r = await eagle.send(lib.settings.get("eagle_url"), lib.settings.get("eagle_token"), files, b.get("folder") or None)
    except eagle.EagleError as ex:
        return _err(str(ex), 502)
    return web.json_response(r)


async def stats_view(request):
    from . import stats
    d = request.query.get("days", "30")
    days = int(d) if d.isdigit() and int(d) > 0 else None
    parts = [p for p in request.query.get("parts", "").split(",") if p]  # (some kinds of file only: ai, photo, illustration)
    lib = _lib(request)

    def count() -> dict:
        try:
            stats.looked_at(lib, days, parts)
        except OSError:  # (the settings can't be written: shown all the same)
            log.oops("Keeping which Statistics you look at")
        return stats.overview(lib, days, lib.models, parts=parts)
    return web.json_response(await asyncio.to_thread(count))


def _settings_out(lib, updater: Updater, can_restart: bool) -> dict:
    from .thumbs import find_ffmpeg
    backups = os.path.join(lib.data_dir, "backups")
    last = sorted(f for f in os.listdir(backups) if f.endswith(".db")) if os.path.isdir(backups) else []
    from . import mllink, shortcut
    shown = {k: v for k, v in lib.settings.all().items() if k != "remote_devices"}  # (the devices' keys' hashes stay in the file)
    return {"settings": shown, "ml_data_found": lib.models.data_dir(), "ml_search": mllink.SEARCH, "data_dir": lib.data_dir,
            "ffmpeg_found": find_ffmpeg(lib.settings.get("ffmpeg")), "last_backup": last[-1] if last else None, "version": VERSION,
            "shortcut": shortcut.exists() if os.name == "nt" else None, "update": dict(updater.info(), can_restart=can_restart)}


def _tray_out(app) -> dict:
    return {"tray_ok": bool(app[TRAY])}


def _can_relaunch(app) -> bool:
    return bool(app[QUIT] and app[RELAUNCH])


def _settings_view(request) -> dict:
    return _settings_out(_lib(request), request.app[UPDATER], _can_relaunch(request.app) and bool(request.app[UPDATER].root))


async def settings_get(request):
    return web.json_response({**await asyncio.to_thread(_settings_view, request), **_tray_out(request.app)})


def _check_settings(b: dict) -> dict:
    """Settings as they'll be saved, or ValueError saying why one can't work."""
    import re
    out = dict(b)
    ff = str(out.get("ffmpeg") or "").strip().strip('"') if "ffmpeg" in out else None
    if ff:
        if os.path.isdir(ff) and os.path.isfile(os.path.join(ff, "ffmpeg.exe")):
            ff = os.path.join(ff, "ffmpeg.exe")
        if not os.path.isfile(ff):
            raise ValueError("There's no ffmpeg there: pick ffmpeg.exe, or leave it empty to use the one the Gallery finds.")
        if not os.path.basename(ff).lower().startswith("ffmpeg"):
            raise ValueError(f"{os.path.basename(ff)} isn't ffmpeg: pick ffmpeg.exe.")
        out["ffmpeg"] = ff
    ml = str(out.get("ml_data") or "").strip().strip('"') if "ml_data" in out else None
    if ml:
        if not os.path.isdir(ml):
            raise ValueError("That folder doesn't exist: Model Librarian's data folder is .sm_model_fetcher, next to your models folder.")
        out["ml_data"] = ml
    for key, what in (("comfy_url", "ComfyUI"), ("eagle_url", "Eagle")):
        if key in out:
            v = str(out[key] or "").strip().rstrip("/")
            if v and not re.match(r"https?://", v, re.I) and re.fullmatch(r"[\w.-]+(:\d+)?", v):
                v = "http://" + v  # 127.0.0.1:8188 means http://127.0.0.1:8188
            if v and not re.fullmatch(r"https?://[\w.-]+(:\d{1,5})?(/\S*)?", v, re.I):
                raise ValueError(f"{what}'s address looks like http://127.0.0.1:{8188 if key == 'comfy_url' else 41595}.")
            out[key] = v
    return out


async def settings_set(request):
    b = await _body(request)
    lib = _lib(request)
    try:
        b = _check_settings({k: v for k, v in b.items() if k in lib.settings.all() and not k.startswith("remote")})  # (those: /api/remote)
    except ValueError as ex:
        return _err(str(ex), 422)
    if b.get("tray") is False:
        b["tray_login"] = False  # (nothing to start in at sign-in)
    if b.get("tray_login") is True:
        b["tray"] = True
    if "tray_login" in b and bool(b["tray_login"]) != bool(lib.settings.get("tray_login")):
        if not request.app[TRAY]:
            return _err("The Gallery can only start in the tray when it runs in its own window, on Windows.", 409)
        from . import tray
        try:
            await asyncio.to_thread(tray.set_login, bool(b["tray_login"]))
        except OSError as ex:
            return _err(f"Windows didn't let the Gallery start at sign-in: {ex.strerror or ex}.", 409)
    await asyncio.to_thread(lib.settings.update, b)
    if "xmp_sidecars" in b:
        lib.xmp.wake()
    if "model_use" in b:
        lib.use.now()
    if "tray" in b and request.app[TRAY]:
        request.app[TRAY].show(bool(lib.settings.get("tray")))
    return web.json_response({**await asyncio.to_thread(_settings_view, request), **_tray_out(request.app)})


# ---------------------------------------------------------------- updates (see update.py)
async def _start_daily(app):
    app[DAILY] = asyncio.get_running_loop().create_task(app[UPDATER].daily())


async def _stop_daily(app):
    app[DAILY].cancel()


async def update_check(request):
    from .update import UpdateError, UpdatesOff
    try:
        await request.app[UPDATER].check()
    except UpdatesOff as ex:
        return _err(str(ex), 409)
    except UpdateError as ex:
        return _err(str(ex), 502)
    return web.json_response(await asyncio.to_thread(_settings_view, request))


async def update_install(request):
    from .update import UpdateError, UpdatesOff
    try:
        await request.app[UPDATER].install()
    except UpdatesOff as ex:
        return _err(str(ex), 409)
    except UpdateError as ex:
        return _err(str(ex), 502)
    except OSError as ex:
        return _err(f"The update couldn't be unpacked: {ex}", 500)
    return web.json_response(await asyncio.to_thread(_settings_view, request))


def at_work(app) -> str | None:
    """What ending the Gallery now would cut short, in words (None: nothing)."""
    if _EAGLE.get("state") == "applying":
        return "An Eagle library is being brought in."
    return app[IMPORT].busy() or app[EXPORT].busy()


async def update_restart(request):
    """Close the window and have the launcher start the Gallery again, swapping in the waiting update first."""
    up = request.app[UPDATER]
    if not (up.root and up.staged() and _can_relaunch(request.app)):
        return _err("There's no update waiting, or this Gallery can't restart itself: close it and start it again.", 409)
    if at_work(request.app):
        return _err(f"{at_work(request.app)} Restart when it's done, or stop it first.", 409)
    request.app[RELAUNCH](_lib(request).reopen)  # the launcher waits for this one to close, then swaps the update in
    asyncio.get_running_loop().call_later(0.3, request.app[QUIT])  # after this answer has gone
    return web.json_response({"ok": True})


# ---------------------------------------------------------------- libraries (see libraries.py)
def _libraries_out(app) -> dict:
    from . import libraries
    lib = app[LIB]
    cur = {"root": lib.root, "name": lib.name, "data_dir": lib.data_dir, "bringing": lib.bringing}
    if lib.root:
        cur["brought"] = libraries.info(lib.root).get("brought")
    return {"current": cur, "recent": [dict(r, open=bool(lib.root) and libraries.same(r["root"], lib.root)) for r in libraries.recent()],
            "note": lib.note, "can_switch": _can_relaunch(app)}


async def libraries_get(request):
    return web.json_response(await asyncio.to_thread(_libraries_out, request.app))


def _switch(request, target: list[str], data: str):
    """Start a Gallery on another library and close this one -> an error response, or None."""
    from . import libraries
    if not _can_relaunch(request.app):
        return _err("This Gallery can't switch libraries (it runs as a server only): start it again with --library.", 409)
    if libraries.same(data, _lib(request).data_dir):
        return _err("That library is open already.", 409)
    if libraries.in_use(data):
        return _err("That library is open in another Gallery window already.", 409)
    if at_work(request.app):
        return _err(f"{at_work(request.app)} Open the other library when it's done, or stop it first.", 409)
    request.app[RELAUNCH](target)
    asyncio.get_running_loop().call_later(0.3, request.app[QUIT])  # after this answer has gone
    return None


async def library_open(request):
    from . import libraries
    from .config import default_data_dir
    b = await _body(request)
    if b.get("local"):
        target, data = ["--local"], default_data_dir()
    else:
        root = await asyncio.to_thread(libraries.find, str(b.get("path") or ""))
        if not root:
            return _err("That folder isn't a library yet (it has no .mlgallery folder): use New library to make it one.", 422)
        target, data = ["--library", root], libraries.data_dir(root)
    bad = _switch(request, target, data)
    return bad or web.json_response({"ok": True})


async def library_new(request):
    """Make a folder a library (bringing this library's marks for the same files, if asked), then open it."""
    from . import libraries
    b = await _body(request)
    lib = _lib(request)
    bring = {"data": lib.data_dir, "name": lib.name or "this PC's library"} if b.get("bring") else None
    try:
        made = await asyncio.to_thread(libraries.create, str(b.get("path") or ""), b.get("name"), bring)
        if made["existing"] and bring:  # a library already: the marks come when it next opens
            await asyncio.to_thread(libraries.update_info, made["root"], bring_from=bring)
    except (ValueError, OSError) as ex:
        return _err(str(ex), 422)
    if not _can_relaunch(request.app):
        return web.json_response(dict(made, switched=False))
    bad = _switch(request, ["--library", made["root"]], libraries.data_dir(made["root"]))
    return bad or web.json_response(dict(made, switched=True))


async def library_forget(request):
    from . import libraries
    b = await _body(request)
    await asyncio.to_thread(libraries.forget, str(b.get("path") or ""))
    return web.json_response(await asyncio.to_thread(_libraries_out, request.app))


async def reveal_folder(request):
    """Open a library folder in Explorer (only one that's in the library), or {rel} a folder inside it."""
    f = next((f for f in await asyncio.to_thread(_lib(request).folders) if f["id"] == int(request.match_info["fid"])), None)
    rel = str((await _body(request)).get("rel") or "") if request.can_read_body else ""
    path = os.path.normpath(os.path.join(f["path"], rel)) if f else ""
    try:
        inside = bool(f) and os.path.commonpath([path, os.path.normpath(f["path"])]) == os.path.normpath(f["path"])
    except ValueError:  # (another drive)
        inside = False
    if not inside or not await asyncio.to_thread(os.path.isdir, path):
        return _err("That folder isn't reachable right now.", 404)
    if os.name != "nt":
        return _err("Only on Windows.", 501)
    import subprocess
    subprocess.Popen(["explorer", path])
    return web.json_response({"ok": True})


async def reveal(request):
    """Show the file in Explorer, selected (only on this PC, and only a file that's in the index)."""
    try:
        fid = int(request.match_info["id"])
    except ValueError:
        return _err("bad id")
    path = await asyncio.to_thread(_lib(request).file_path, fid)
    if not path or not await _is_file(path):
        return _err("That file isn't there any more.", 404)
    if os.name != "nt":
        return _err("Only on Windows.", 501)
    import subprocess
    subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    return web.json_response({"ok": True})


async def thumb(request):
    from .thumbs import SHARPER
    try:
        fid = int(request.match_info["id"])
    except ValueError:
        return _err("bad id")
    size = int(request.query.get("s", 0) or 0)
    path = await asyncio.to_thread(_lib(request).thumbs.get, fid, size if size in SHARPER else None)
    if not path:
        return web.Response(status=404)
    return web.FileResponse(path, headers={"Cache-Control": "max-age=86400", "Content-Type": "image/webp"})


async def original(request):
    try:
        fid = int(request.match_info["id"])
    except ValueError:
        return _err("bad id")
    if await asyncio.to_thread(_lib(request).away, fid):  # (its drive is off: said at once, without asking a drive that doesn't answer)
        return _err("That file's drive isn't connected.", 404)
    path = await asyncio.to_thread(_lib(request).file_path, fid)
    moving = False
    for _ in range(100):  # (being moved, renamed or put in the Trash right now: from its new place, once it's there)
        if not path or not (inuse.leaving(path) or (moving and not await _is_file(path))):
            break
        moving = True
        await asyncio.sleep(0.05)
        path = await asyncio.to_thread(_lib(request).file_path, fid)
    if not path or not await _is_file(path):
        return _err("That file isn't there any more.", 404)
    from .thumbs import NOT_IN_BROWSER, jpeg_copy
    if os.path.splitext(path)[1].lower() in NOT_IN_BROWSER and request.query.get("save") == "1":  # saved to a phone's photos: a JPEG of it
        try:
            data = await asyncio.to_thread(jpeg_copy, path)
        except Exception:
            log.oops("A JPEG for a phone")
            return _err("That picture couldn't be made into a JPEG.", 500)
        return web.Response(body=data, content_type="image/jpeg", headers={"Cache-Control": "no-cache"})
    if os.path.splitext(path)[1].lower() in NOT_IN_BROWSER and request.query.get("raw") != "1":
        shown = await asyncio.to_thread(_lib(request).thumbs.display, fid)  # HEIC, TIFF: a large JPEG of it
        if shown:
            return web.FileResponse(shown, headers={"Cache-Control": "no-cache", "Content-Type": "image/jpeg" if shown.endswith(".jpg") else "image/webp"})
    return inuse.Sent(path, headers={"Cache-Control": "no-cache"})  # ranges supported: videos seek


async def serve(lib: Library, port: int = 0, token: str | None = None, pick_folder=None, quit=None, relaunch=None, tray=None, drag_files=None, clipboard=None):
    """Start serving on 127.0.0.1 -> (runner, port, token)."""
    app = make_app(lib, token, pick_folder=pick_folder, quit=quit, relaunch=relaunch, tray=tray, drag_files=drag_files, clipboard=clipboard)
    runner = web.AppRunner(app, access_log=None, max_line_size=65536)  # (a long search, in an alphabet that takes nine letters for one)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    real = site._server.sockets[0].getsockname()[1]
    app[REMOTE]["runner"] = runner
    if lib.settings.get("remote"):  # Phone and tablet was on: paired devices can come back (Tailscale asked meanwhile)
        app[REMOTE]["boot"] = asyncio.get_running_loop().create_task(_remote_boot(app))
    return runner, real, app[TOKEN]
