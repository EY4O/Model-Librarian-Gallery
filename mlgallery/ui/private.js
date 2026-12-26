// Model Librarian Gallery: Private - a folder, an album or a tag out of sight until you ask for it: in its own menu, shown
// and put away again with Ctrl+Shift+P, in Settings, or at the foot of the sidebar. The server leaves it out (private.py);
// while it's shown, what's Private has a lock beside it. On a phone or tablet it never shows.

import { $, albumName, api, ask, h, icon, inside, modal, plural, sameName, toast } from "./util.js";
import { refresh, said } from "./organize.js";

let now = { on: false, shown: false }, items = [], turn = 0, busy = 0, wire = {};
export const setUpPrivate = (hooks) => { wire = hooks; };  // {away: what's on show goes, before it's hidden}
export const privateNow = () => ({ ...now, items });
export const privateTurn = () => (busy ? -1 : turn);  // (asked before a status is: one from before a change, or during it, says nothing)
const start = () => { turn++; busy++; }, end = () => { busy--; };

const path = (p) => String(p).replaceAll("\\", "/").replace(/\/+$/, "").toLowerCase();

// is it Private: "own" (it's in the list itself), "in" (something it's in is), or null
export function isPrivate(kind, name) {
  if (!now.shown) return null;
  for (const it of items) {
    if (it.kind !== kind) continue;
    if (kind === "tag" ? it.name.toLowerCase() === name.toLowerCase() : kind === "album" ? sameName(it.name, name) : path(it.path) === path(name)) return "own";
    if (kind === "album" ? inside(albumName(name), it.name) : kind === "folder" && path(name).startsWith(path(it.path) + "/")) return "in";
  }
  return null;
}
export const lockIcon = (kind, name) => (isPrivate(kind, name) ? h("span.priv", { title: "Private: out of sight when you hide it", role: "img", "aria-label": "Private" }, icon("lock")) : null);

// its line in a menu. what: {name}, or for a folder {folder: its library folder, rel}; name: what's in the list (a folder's path)
export function privateItem(kind, what, name, label) {
  const is = isPrivate(kind, name);
  return is === "in" ? false : { label: is ? "Take out of Private" : "Make Private…", icon: "lock", onclick: () => setPrivate(kind, what, label, !is) };
}

async function load() {
  const r = await api("/private");
  items = r.items;
  now = { on: r.on, shown: r.shown };
  paint();
}
const paint = () => { $("private-bar").hidden = !now.shown; };

// what the status says. Put away behind this page's back (the window was in the tray): the page starts anew, with none of it left
export async function applyPrivate(p, asked) {
  if (!p || asked !== turn) return;
  if (now.shown && !p.shown) return location.reload();
  const more = p.shown && !now.shown;
  now = { on: p.on, shown: p.shown };
  if (more) await load().catch(() => {});
  paint();
}

export async function showPrivate(show) {
  start();
  try {
    if (!show) {
      await api("/private", { method: "POST", body: { show: false } });
      return location.reload();  // (nothing of it stays: not in a list, the way back, or a picture held ready)
    }
    const r = await api("/private", { method: "POST", body: { show: true } });
    if (!r.on) {
      await api("/private", { method: "POST", body: { show: false } });
      return toast("Nothing is Private. Right-click a folder, an album or a tag to make it Private.");
    }
    await load();
    toast("What's Private is showing. Ctrl+Shift+P hides it again.");
    await refresh(true);
  } catch (e) { toast(e.message, true); } finally { end(); }
}

async function setPrivate(kind, what, label, on) {
  let began = false;
  const post = (body) => api("/private/change", { method: "POST", body: { kind, ...body } });
  try {
    if (on) {
      const { n } = await post({ ...what, on: true, check: true });
      const it = `${kind === "tag" ? "Every picture with the tag" : kind === "album" ? "What's in the album, and in albums inside it" : "What's in the folder, and in folders inside it"}`;
      if (!await modal(`Make ${label} Private?`, h("div", {},
        h("p.dialog-text", {}, `${it} (${n ? plural(n, "file") : "nothing yet"}), now and later, is left out of every screen, search, Statistics and your phone until you show it: Ctrl+Shift+P, or Settings, Private.`),
        h("p.note", {}, "It's out of sight, not locked. The files stay where they are, not encrypted, and Explorer and other programs show them as before.")), { ok: "Make Private" })) return;
    }
    start();
    began = true;
    const r = await post({ ...what, on });
    const wasShown = now.shown;
    await load();
    if (on && !wasShown) wire.away?.();
    said({ undo: () => setPrivateQuietly(kind, r.name, label, !on) }, on ? `${label} is Private${wasShown ? "" : ": out of sight"}.` : `${label} isn't Private any more.`);
    await refresh(true);
  } catch (e) { toast(e.message, true); } finally { if (began) end(); }
}

async function setPrivateQuietly(kind, name, label, on) {
  start();
  try {
    await api("/private/change", { method: "POST", body: { kind, name, on } });
    await load();
    toast(on ? `${label} is Private again.` : `${label} isn't Private any more.`);
    if (on && !now.shown) wire.away?.();
    await refresh(true);
  } catch (e) { toast(e.message, true); } finally { end(); }
}

// its card in Settings
export function privateCard(again) {
  const rows = items.map((it) => h("li", {}, h("span.sf-name", {}, it.name), it.path ? h("code", {}, it.path) : null,
    h("span.st-none", {}, `${it.kind} · ${it.there ? plural(it.n, "file") : "not in the library now"}`),
    h("div.row", {}, h("button.btn.small", { type: "button", "aria-label": `Take ${it.name} out of Private`, onclick: async () => {
      if (await ask(`Take ${it.name} out of Private?`, "It's on every screen again, and on your phone.", { ok: "Take out" })) { await setPrivate(it.kind, { name: it.path || it.name }, it.name, false); again(); }
    } }, "Take out"))));
  return h("section.st-card.set", { "aria-label": "Private" },
    h("div.st-card-head", {}, h("h2", {}, "Private"), now.on || now.shown ? h("button.btn.small", { type: "button", title: "Ctrl+Shift+P", onclick: () => showPrivate(!now.shown) }, now.shown ? "Hide" : "Show") : null),
    now.shown && rows.length ? h("ol.set-folders", {}, rows) : null,
    h("p.note.set-lede", {}, now.shown ? "All of this is showing now. It goes out of sight when you press Hide or Ctrl+Shift+P, close the window, or start the Gallery again."
      : now.on ? "Something in this library is Private. Show brings it into sight here on this PC, until you hide it or close the window. It never shows on a phone or tablet."
        : "Right-click a folder, an album or a tag and choose Make Private to keep it out of sight: off every screen and your phone, until you ask for it here or with Ctrl+Shift+P."),
    h("p.note.set-lede", {}, "Out of sight isn't locked: the files stay where they are, not encrypted, and Explorer and other programs show them. The recipes and characters you share with Model Librarian aren't covered."));
}
