// Model Librarian Gallery on a phone or tablet (a paired device, remote.py; on the PC at /m?t=<token>): the library in big
// tiles with a bar at the bottom, a viewer to swipe through and pinch to zoom, and Browse for folders, albums, artists and
// characters. It does what a paired device may: look, rate, favourite, tag, albums, characters, the artist and a note,
// the Trash (and putting back), and Swipe. Settings, folders, moving and renaming stay on the PC.

import { SEL_MAX, TOKEN, albumName, albumTree, allOf, api, askText, dayLabel, dirTree, dropToast, finder, fmtDate, fmtSize, h, holdFocus, icon, leafName, lib, media, midName, parentName, plural, showToast, store, toast, who } from "./util.js";
import { swipeReview } from "./swipe.js";
import * as org from "./organize.js";
import * as steps from "./steps.js";
import { local, pickOne } from "./pick.js";

const PAGE = 60, MOST = 1000;  // (MOST: files the server sends at once)
const ALL = { kind: "all", title: "All" };
const S = {
  view: ALL,  // all, recent, fav, trash, folder {folder, sub}, album {name}, artist {name}, character {name}
  q: "", searching: false, page: "grid",
  items: [], total: 0, end: false, loading: null, run: 0, again: 0,  // (again: the run of a refresh that's on its way)
  sel: new Set(), selAll: false, selecting: false,
  newest: 0, upto: 0, allN: 0,  // (the newest file's id, as of the last answer; what All took: files up to that one, and how many)
  albums: [], groups: [], folders: [], dirs: {}, artists: [], characters: [], trash: 0,
  drawn: "", fresh: null,  // (what the grid was last drawn from; told when it's been fetched again: the viewer)
};
const opened = new Set(store.get("phone-open", []));  // the folders and albums open in Browse

const app = document.getElementById("p-app");
const top = h("header.p-top");
const grid = h("div.p-grid");
const empty = h("div.p-empty", { hidden: true });
const more = h("div.p-more");
const findBox = h("input.p-find", { type: "search", placeholder: "Find a folder, an album, a name", "aria-label": "Find in Browse", enterKeyHint: "done", autocomplete: "off", autocapitalize: "off", spellcheck: false });
const lists = h("div.p-lists");
const browse = h("div.p-browse", { hidden: true }, findBox, lists);
const bar = h("nav.p-bar", { "aria-label": "Gallery" });
app.append(top, h("main.p-main", {}, grid, empty, more, browse), bar);

const quote = (v) => (/[\s"]/.test(v) ? `"${v.replaceAll('"', "")}"` : v);
const iconBtn = (ico, label, onclick, cls = "") => h(`button.p-icon${cls}`, { type: "button", "aria-label": label, title: label, onclick }, icon(ico));

// ---------------------------------------------------------------- what's shown
function viewQuery() {
  const v = S.view;
  const by = { fav: "is:fav", album: `album:${quote(v.name || "")}`, artist: `artist:${quote(v.name || "")}`, character: `character:${quote(v.name || "")}` }[v.kind];
  return allOf(by, v.sub ? `path:${quote(v.sub)}` : "", S.q);
}
const sortFor = () => (S.view.kind === "recent" ? "viewed" : S.view.kind === "trash" ? "trashed" : "newest");

function params(offset, limit = PAGE) {
  const p = new URLSearchParams({ sort: sortFor(), offset, limit });
  if (S.view.folder) p.set("folder", S.view.folder);
  const q = viewQuery();
  if (q) p.set("q", q);
  return p;
}

// ---------------------------------------------------------------- places: a view, a search, Browse, one opened from another
// Back (steps.js) returns to the one before, as it was: what it showed is drawn at once, where you were in it, and fetched
// again behind that
function here() {
  const late = unsearched();  // (typed and not searched for yet: it is when you're back)
  return { page: S.page, view: S.view, q: late ? searchBox.value.trim() : S.q, searching: S.searching, text: searchBox.value, find: findBox.value, y: window.scrollY,
    items: late ? [] : S.items, total: S.total, end: S.end, newest: S.newest, unclear: S.unclear };
}
function goTo(place) {
  const was = here();
  enter(place);
  steps.open({ to: place, close: (last) => { if (last) enter(was); } });  // (several at once: only the one that's left is drawn)
}
function enter({ page = "grid", view = ALL, q = "", searching = false, text = q, find = "", y = 0, items = [], total = 0, end = false, newest = 0, unclear = null }) {
  clearTimeout(typing);
  Object.assign(S, { page, view, q, searching });
  if (searching && searchBox.value !== text) searchBox.value = text;
  if (page === "browse") findBox.value = find;
  reload(!items.length || page === "browse");
  if (page === "browse") {
    renderBrowse();  // (as far as it's known; then as it is now)
    loadLists().then(() => { if (S.page === "browse") renderBrowse(); });
  } else if (items.length) {
    Object.assign(S, { items, total, end, newest, unclear });
    draw();
    render();
    refresh();
  }
  window.scrollTo(0, y);
}
const show = (view) => goTo({ view });
const back = () => (steps.count() ? steps.closeTo(steps.count() - 1) : enter({}));
function home() {  // everything, as it was left; there already: its top
  const all = S.page === "grid" && !S.searching && S.view.kind === "all";
  if (all || (S.page === "grid" && !S.searching && S.view.kind !== "trash" && window.scrollY > 400)) return window.scrollTo({ top: 0, behavior: "smooth" });
  steps.closeTo(0);
  if (S.view.kind !== "all") enter({});  // (opened from a home-screen shortcut: it began somewhere else)
}

function reload(load = true) {
  S.run++;
  S.items = [];
  S.total = 0;
  S.end = false;
  S.loading = null;
  clearSel(false);
  grid.replaceChildren();
  S.drawn = "";
  grid.hidden = more.hidden = S.page !== "grid";
  browse.hidden = S.page !== "browse";
  empty.hidden = true;
  window.scrollTo(0, 0);
  render();
  if (load && S.page === "grid") loadMore();
}

// the grid as S.items has it. What it was drawn from is kept: fetched again and the same, the tiles stay (nothing flickers)
const looks = (items) => `${new Date().toDateString()}|${items.map((i) => [i.id, i.v, i.thumb < 0 ? i.thumb : 0, i.favorite, i.name].join(":")).join("|")}`;
function draw() {
  grid.replaceChildren(...withDays(S.items));
  S.drawn = looks(S.items);
}

function loadMore() {
  if (S.end || S.page !== "grid" || S.again === S.run) return Promise.resolve();  // (a refresh on its way asks for more itself once it's in)
  const run = S.run, from = S.items.length;
  let failed = false;
  S.loading ||= api(`/files?${params(from)}`).then((d) => {
    if (run !== S.run) return;
    S.total = d.total;
    S.newest = d.max_id || 0;
    const before = S.items[S.items.length - 1], have = new Set(S.items.map((i) => i.id)), next = d.items.filter((i) => !have.has(i.id));
    S.items.push(...next);
    S.unclear = d.unclear;
    S.end = from + d.items.length >= d.total || !d.items.length;
    grid.append(...withDays(next, before));
    S.drawn = looks(S.items);
    showEmpty();
    renderTop();
  }).catch((e) => {
    if (e.status === 403) return location.reload();  // (unpaired, or Phone and tablet turned off: the PC's page says which)
    if (run !== S.run) return;
    failed = true;
    if (S.items.length) toast(e.message, true); else cantLoad(e);  // (what's here stays)
  }).finally(() => {
    if (run !== S.run) return;
    S.loading = null;
    if (failed) { if (S.items.length) setTimeout(() => { if (run === S.run) fill(); }, 5000); return; }  // (asked again in a moment, not at once over and over)
    fill();
  });
  return S.loading;
}
const fill = () => { if (!S.end && more.getBoundingClientRect().top < innerHeight + 800) loadMore(); };  // (the screen isn't full yet)
new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) loadMore(); }, { rootMargin: "800px" }).observe(more);

// as many as are loaded, fetched again (a thousand at a time), and those that came since
async function fetchLoaded(run) {
  const had = S.items.length, d = await api(`/files?${params(0, Math.min(Math.max(had, PAGE), MOST))}`);
  const step = d.items.length;
  if (run !== S.run || !had || !step) return d;
  const want = Math.min(d.total, had + Math.max(0, Math.min(MOST, d.total - S.total)));
  const rest = [];
  for (let at = step; at < want; at += step) rest.push(api(`/files?${params(at, Math.min(want - at, step))}`));
  const items = new Map(d.items.map((i) => [i.id, i]));  // (one that moved between two answers: once)
  for (const r of await Promise.all(rest)) for (const i of r.items) if (!items.has(i.id)) items.set(i.id, i);
  return { ...d, items: [...items.values()] };
}

// what's loaded, fetched again in place (after a change, or an undo): where you are in the grid stays, and what's selected.
// at: the picture to have on the screen (the one the viewer closed on), unless you've scrolled on meanwhile
async function refresh({ at = null } = {}) {
  if (S.page === "browse") return loadLists().then(() => { if (S.page === "browse") renderBrowse(); });
  const run = S.again = ++S.run, from = window.scrollY;
  S.loading = null;  // (a fetch for more that this refresh outdates never clears it itself: scrolling for more would stop for good)
  try {
    const d = await fetchLoaded(run);
    if (run !== S.run) return;
    const keep = new Set(d.items.map((i) => i.id)), out = S.selAll ? [] : [...S.sel].filter((id) => !keep.has(id));
    if (out.length) {  // (selected, and not among those: further down now, or not in this view any more)
      const { ids } = await api("/select", { method: "POST", body: { selection: { view: viewSel(), ids: out } } });
      for (const id of ids) keep.add(id);
    }
    if (S.selAll) {  // (All, and the files changed: what's still in it, counted as an action would take them)
      const n = (await api("/select", { method: "POST", body: { selection: selection() } })).ids.length;
      if (run !== S.run) return;
      S.allN = n < SEL_MAX ? n : Math.max(n, d.total);
      if (!n) clearSel(false);
    }
    if (run !== S.run) return;
    S.items = d.items;
    S.unclear = d.unclear;
    S.total = d.total;
    S.newest = d.max_id || 0;
    S.end = S.items.length >= d.total;
    S.loading = null;
    for (const id of [...S.sel]) if (!keep.has(id)) S.sel.delete(id);
    if (S.selecting && !S.selAll && !S.sel.size) clearSel(false);
    S.again = 0;
    const still = window.scrollY === from;
    if (S.drawn !== looks(S.items) || broken.size) {
      const y = window.scrollY, first = y > 200 ? [...grid.querySelectorAll(".p-tile")].find((t) => t.getBoundingClientRect().bottom > top.offsetHeight) : null;
      const was = first?.getBoundingClientRect().top;
      draw();
      window.scrollTo(0, y);
      const now = first && tileOf(first.dataset.id);  // (files that came meanwhile, above: the ones you're looking at stay put)
      if (now) window.scrollBy(0, now.getBoundingClientRect().top - was);
    }
    if (at && still) bring(at);
    showEmpty();
    render();
    S.fresh?.();
    fill();
  } catch (e) {
    if (run !== S.run) return;
    S.again = 0;
    if (!S.items.length) return cantLoad(e);
    toast(e.message, true);
    setTimeout(() => { if (run === S.run) fill(); }, 5000);
  }
}
org.onChange(() => { refresh(); loadLists(); });

const tileOf = (id) => grid.querySelector(`.p-tile[data-id="${id}"]`);
function bring(id) {  // this picture's tile on the screen, if it isn't
  const r = tileOf(id)?.getBoundingClientRect();
  if (r && (r.top < top.offsetHeight || r.bottom > innerHeight - bar.offsetHeight)) window.scrollBy(0, r.top - (innerHeight - r.height) / 2);
}

// nothing to show, as the PC doesn't answer (or answers that something's wrong): said plainly, with what to check and a way
// to try again (the app itself was kept on the phone)
function cantLoad(e) {
  grid.replaceChildren();
  empty.hidden = false;
  empty.replaceChildren(h("h2", {}, e.offline ? "Can't reach the PC" : "Couldn't load this."),
    h("p", {}, e.offline ? "Check that the PC is on with the Gallery running, and that this device is on the same network, or on Tailscale." : e.message),
    h("button.p-text", { type: "button", onclick: () => { loadLists().then(() => render()); reload(); } }, "Try again"));
}
const inView = () => (S.view.kind === "all" ? "" : S.view.kind === "trash" ? "the Trash" : S.view.title);

function showEmpty() {
  empty.hidden = !!S.items.length;
  if (S.items.length) return;
  const [title, text] = S.q ? [inView() ? `Nothing found in ${inView()}` : "Nothing found", S.unclear?.join(" ") || "Try other words, or fewer of them."]
    : { trash: ["The Trash is empty", "What you delete waits here until it's emptied on the PC."],
      recent: ["Nothing viewed yet", "What you open shows up here, the latest first."],
      fav: ["No favourites yet", "Tap the heart on a picture to keep it here."] }[S.view.kind] || ["Nothing here", "No pictures in this view."];
  empty.replaceChildren(h("h2", {}, title), h("p", {}, text),
    S.q && inView() ? h("button.p-text", { type: "button", onclick: () => { S.view = ALL; reload(); } }, "Search everything") : null);
}

// newest first: a heading where the day changes (Today, Yesterday, a weekday, a date), across the whole row
const dayOf = (it) => { const d = new Date((it.shot || it.mtime) * 1000); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
function withDays(items, before = null) {
  if (sortFor() !== "newest" || S.q) return items.map(tile);
  let last = before ? dayOf(before) : null;
  return items.flatMap((it) => {
    const day = dayOf(it), head = day !== last ? h("h2.p-day", {}, dayLabel(day)) : null;
    last = day;
    return head ? [head, tile(it)] : [tile(it)];
  });
}

// ---------------------------------------------------------------- tiles: a tap opens, a long press selects
function tile(it) {
  const el = h("button.p-tile" + (isSel(it) ? ".sel" : ""), { type: "button", "aria-label": it.name, "data-id": it.id }, thumbOf(it),
    it.kind === "video" ? h("span.p-badge", {}, icon("play")) : null,
    it.favorite ? h("span.p-fav", {}, icon("heart")) : null,
    h("span.p-check", {}, icon("check")));
  pressable(el, () => (S.selecting ? toggle(it, el) : viewer(it.id)), () => { selecting(true); toggle(it, el, true); });
  return el;
}

// a thumbnail; one that doesn't come leaves the file's name, and is asked for again once the PC answers (three times at most:
// a file that has no picture keeps its name)
const broken = new Map(), tries = new Map();
let mending = null;
function thumbOf(it) {
  const img = h("img", { src: media("thumb", it.id) + (it.v ? `&v=${it.v}` : ""), alt: "", loading: "lazy", draggable: false });
  img.onload = () => tries.delete(it.id);
  img.onerror = () => {
    const name = h("span.p-ph", {}, it.name);
    img.replaceWith(name);
    if (it.thumb < 0 || (tries.get(it.id) || 0) >= 3) return;
    broken.set(name, it);
    mending ||= setTimeout(mend, 4000);
  };
  return img;
}
async function mend() {
  const there = !document.hidden && await api("/status").then(() => true, () => false);
  mending = null;
  for (const [name, it] of [...broken]) {
    if (name.isConnected && !there) continue;
    broken.delete(name);
    if (!name.isConnected) continue;
    tries.set(it.id, (tries.get(it.id) || 0) + 1);
    name.replaceWith(thumbOf(it));
  }
  if (broken.size) mending ||= setTimeout(mend, 4000);
}

function pressable(el, tap, long) {
  let timer = null, x0 = 0, y0 = 0, fired = false;
  const cancel = () => clearTimeout(timer);
  el.addEventListener("pointerdown", (e) => {
    fired = false;
    x0 = e.clientX;
    y0 = e.clientY;
    timer = setTimeout(() => { fired = true; navigator.vibrate?.(12); long(); }, 450);
  });
  el.addEventListener("pointermove", (e) => { if (Math.hypot(e.clientX - x0, e.clientY - y0) > 10) cancel(); });
  for (const t of ["pointerup", "pointercancel", "pointerleave"]) el.addEventListener(t, cancel);
  el.addEventListener("contextmenu", (e) => e.preventDefault());
  el.addEventListener("click", () => { if (!fired) tap(); });
}

const isSel = (it) => (S.selAll ? it.id <= S.upto : S.sel.has(it.id));  // (All: not one that came after)
function toggle(it, el, on = !isSel(it)) {
  if (S.selAll) {  // all of them, then one let go: the loaded ones, less that one
    S.sel = new Set(S.items.filter(isSel).map((i) => i.id));
    S.selAll = false;
  }
  if (on) S.sel.add(it.id); else S.sel.delete(it.id);
  el.classList.toggle("sel", on);
  if (!S.sel.size) selecting(false);
  render();
}

let selStep = null;
function selecting(on) {  // (Back lets the selection go)
  if (on === S.selecting) return;
  S.selecting = on;
  if (on) clearTimeout(typing);
  if (on) selStep = steps.open({ close: () => clearSel() });
  else steps.closed(selStep);
}

function clearSel(again = true) {
  if (again && unsearched()) return searchFor();  // (typed just before the first one was selected)
  S.sel.clear();
  S.selAll = false;
  selecting(false);
  for (const t of grid.querySelectorAll(".p-tile.sel")) t.classList.remove("sel");
  if (again) render();
}

function selectAll() {
  S.selAll = true;
  S.upto = S.newest;  // files that arrive later aren't in it
  S.allN = S.total;
  for (const t of grid.querySelectorAll(".p-tile")) t.classList.add("sel");
  render();
}

const viewSel = () => ({ sort: sortFor(), folder: S.view.folder, q: viewQuery() });
const selection = () => (S.selAll ? { view: { ...viewSel(), upto: S.upto || undefined } } : [...S.sel]);
const selCount = () => (S.selAll ? Math.min(S.allN, SEL_MAX) : S.sel.size);
const selText = () => {  // (as the PC's page says it)
  const n = selCount();
  return !S.selAll ? `${n.toLocaleString()} selected` : n < S.allN ? `The first ${n.toLocaleString()} of ${S.allN.toLocaleString()} selected` : `All ${n.toLocaleString()} selected`;
};

async function bulk(action, value, text) {
  try {
    const r = await api("/ops/bulk", { method: "POST", body: { selection: selection(), action, value } });
    org.done(r, text(r.count));
    clearSel();
  } catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- the bars
function render() {
  app.classList.toggle("selecting", S.selecting);
  renderTop();
  renderBar();
}

function renderTop() {
  if (S.selecting) {
    top.replaceChildren(iconBtn("remove", "Clear the selection", () => clearSel()),
      h("span.p-title", {}, selText()), h("span.spacer"),
      S.selAll ? null : h("button.p-text", { type: "button", onclick: selectAll }, "All"));
    return;
  }
  if (S.searching && S.page === "grid") {
    searchBox.placeholder = inView() ? `Search in ${inView()}` : "Search";
    searchBox.setAttribute("aria-label", searchBox.placeholder);
    // (the same box for as long as you search: an answer that arrives never touches what's being typed)
    if (!searchBox.isConnected) top.replaceChildren(searchBox, h("button.p-text", { type: "button", onclick: () => endSearch() }, "Cancel"));
    return;
  }
  top.replaceChildren(S.page === "grid" && S.view.kind !== "all" ? iconBtn("back", "Back", back) : null,
    h("span.p-title", {}, S.page === "browse" ? "Browse" : S.view.title, S.page === "grid" && S.total ? h("span.p-n", {}, S.total.toLocaleString()) : null),
    h("span.spacer"),
    S.page === "grid" ? iconBtn("search", "Search", startSearch) : null);
}

// the search box: one element, with its own text, which only opening a search sets
const searchBox = h("input.p-search", { type: "search", placeholder: "Search", enterKeyHint: "search", "aria-label": "Search", autocomplete: "off" });
let typing = null;
const unsearched = () => S.searching && S.page === "grid" && searchBox.value.trim() !== S.q;
function searchFor() {
  clearTimeout(typing);
  S.q = searchBox.value.trim();
  reload();
}
searchBox.addEventListener("input", () => {
  clearTimeout(typing);
  typing = setTimeout(() => { if (unsearched()) searchFor(); }, 450);  // (a space at the end changes nothing yet)
});
searchBox.addEventListener("keydown", (e) => { if (e.key === "Enter") { searchBox.blur(); searchFor(); } });
const lastSearch = () => steps.last((s) => s.to?.searching);
function startSearch() {  // in the view that's open; from Browse, in everything (or on with the search Browse was opened from)
  if (S.page === "browse" && lastSearch()) steps.closeOver(lastSearch());
  else if (S.page === "browse") goTo({ searching: true });
  else if (!S.searching) {  // (what's shown stays until something's typed)
    const was = here(), to = { searching: true };
    clearTimeout(typing);
    searchBox.value = "";
    S.searching = true;
    render();
    steps.open({ to, close: (last) => { if (last) enter(was); } });
  }
  searchBox.focus();
}
const endSearch = () => steps.close(lastSearch());

function renderBar() {
  if (S.selecting) {
    const sel = selection(), n = selCount(), act = (ico, label, fn, cls = "") => h(`button.p-tab${cls}`, { type: "button", onclick: fn }, icon(ico), h("span", {}, label));
    bar.replaceChildren(...(S.view.kind === "trash"
      ? [act("restore", "Put back", async () => { await org.restoreFiles(sel); clearSel(); })]
      : [act("star", "Rate", (e) => rateMenu(e.currentTarget)),
        act("heart", "Favourite", () => bulk("favorite", true, (c) => `${plural(c, "file")} made favourites.`)),
        act("tag", "Tag", () => pickTags(sel, n)),
        act("album", "Album", () => pickAlbum(sel, n)),
        act("person", who(false), () => pickCharacter(sel, n)),
        canSave ? act("save", "Save", () => saveToPhone(S.items.filter(isSel), n)) : null,
        act("trash", "Delete", async () => { if (await org.trashFiles(sel)) clearSel(); }, ".danger")]));
    return;
  }
  const on = S.page === "browse" || S.view.kind === "trash" ? "browse" : S.searching ? "search" : "grid";
  const tab = (id, ico, label, fn) => h("button.p-tab" + (on === id ? ".on" : ""), { type: "button", onclick: fn, "aria-current": on === id ? "page" : null }, icon(ico), h("span", {}, label));
  bar.replaceChildren(
    tab("grid", "grid", "Library", home),
    tab("browse", "folder", "Browse", openBrowse),
    h("button.p-tab", { type: "button", disabled: S.view.kind === "trash", onclick: startSwipe }, icon("swipe"), h("span", {}, "Swipe")),
    tab("search", "search", "Search", startSearch));  // (the Trash is in Browse)
}

// albums, tags and characters: from a list (pick.js). have: the ones it's in already (one picture's details: chips there take
// it out, so the list only adds)
const files = (n) => (n === 1 ? "this file" : plural(n, "file"));
function pickTags(sel, n, have = null) {
  pickOne({ title: `Tags for ${files(n)}`, find: "Find a tag, or type a new one", have: have || [], take: have ? null : ["Add", "Take off"],
    list: async (q) => (await api(`/suggest?field=tag&limit=100&q=${encodeURIComponent(q)}`)).items,
    made: (t) => `New: ${t}`,
    many: (names, add) => `${add ? "Add" : "Take off"} ${names.length === 1 ? names[0] : names.length ? `${names.length} tags` : "tags"}`,
    submit: (names, add) => org.giveTags(sel, n, names, add) });
}
function pickAlbum(sel, n, have = null) {
  pickOne({ title: `An album for ${files(n)}`, find: "Find an album, or name a new one", have: have || [], take: have ? null : ["Add to", "Take out of"],
    list: local(async () => (await api("/albums")).albums.filter((a) => a.query == null)  // (a smart folder's rules decide what's in it)
      .map((a) => ({ name: a.name, label: leafName(a.name), sub: parentName(a.name), n: a.n }))),
    made: (t) => `New album: ${albumName(t) || t}`,
    submit: ([name], add) => org.giveAlbum(sel, n, name, add) });
}
function pickCharacter(sel, n, have = null) {
  pickOne({ title: `${who(false)} in ${files(n)}`, find: "Find a name, or type a new one", have: have || [],
    list: local(async () => (await api("/characters")).characters.map((c) => ({ name: c.name, also: c.aliases, n: c.n, cover: c.cover || null }))),
    made: (t) => `New ${who(false, false)}: ${t}`,
    submit: async ([name]) => { await org.giveCharacter(sel, n, name); loadLists(); } });
}

function rateMenu(anchor) {
  const sheet = h("div.menu.p-rate", { role: "menu" }, [5, 4, 3, 2, 1, 0].map((r) => h("button.menu-item", { type: "button", role: "menuitem", onclick: () => {
    sheet.remove();
    bulk("rate", r, (c) => (r ? `${plural(c, "file")} rated ${r}.` : `Took the rating off ${plural(c, "file")}.`));
  } }, r ? "★".repeat(r) : "No rating")));
  const close = (e) => { if (!sheet.contains(e?.target)) { sheet.remove(); document.removeEventListener("pointerdown", close, true); } };
  sheet._close = () => close();
  document.addEventListener("pointerdown", close, true);
  const r = anchor.getBoundingClientRect();
  Object.assign(sheet.style, { position: "fixed", left: `${Math.max(8, r.left - 20)}px`, bottom: `${innerHeight - r.top + 8}px` });
  document.body.append(sheet);
}

function startSwipe() {
  const step = steps.open({ close: () => {
    const box = document.querySelector(".swipe");
    if (!box) return;
    box.style.visibility = "hidden";  // (it may have a star to save first: the next Back is for what's under it, so that shows)
    box.querySelector("[aria-label='Close the review']").click();
  } });
  swipeReview({ sort: "newest", folder: S.view.folder, q: viewQuery() }, S.view.title, { onClose: (t) => {
    steps.closed(step);
    if (t.kept || t.deleted) refresh();
  } });
}

// ---------------------------------------------------------------- Browse: the views, folders, albums, artists, characters
async function loadLists() {
  const [a, f, c, ar, st] = await Promise.all([api("/albums"), api("/folders"), api("/characters"), api("/artists"), api("/status")].map((p) => p.catch(() => null)));
  if (a) { S.albums = a.albums; S.groups = a.groups || []; }
  if (f) S.folders = f.folders;
  if (c) S.characters = c.characters;
  if (ar) S.artists = ar.artists;
  if (st) { S.trash = st.trash || 0; lib.kinds = st.kinds; }
  await Promise.all(S.folders.filter((x) => x.online).map(async (x) => { try { S.dirs[x.id] = (await api(`/folders/${x.id}/dirs`)).dirs; } catch {} }));
}

function openBrowse() {
  if (S.page === "browse") return window.scrollTo({ top: 0, behavior: "smooth" });
  const open = steps.last((s) => s.to?.page === "browse");
  if (open) steps.closeOver(open); else goTo({ page: "browse" });
}
findBox.addEventListener("input", () => renderBrowse());
findBox.addEventListener("keydown", (e) => { if (e.key === "Enter") findBox.blur(); });

function renderBrowse() {
  if (findBox.value.trim()) return renderFound();
  const setOpen = (key) => { if (opened.has(key)) opened.delete(key); else opened.add(key); store.set("phone-open", [...opened].slice(-300)); renderBrowse(); };
  const row = (ico, label, n, view, { depth = 0, key = null, kids = false } = {}) => h("div.p-line", { style: depth ? { paddingLeft: `${depth * 18}px` } : null },
    key ? h("button.twist" + (opened.has(key) ? ".open" : ""), { type: "button", "aria-label": `${opened.has(key) ? "Close" : "Open"} ${label}`, "aria-expanded": String(opened.has(key)),
      style: kids ? null : { visibility: "hidden" }, tabIndex: kids ? 0 : -1, onclick: () => setOpen(key) }, icon("twist")) : null,
    h("button.p-row", { type: "button", onclick: () => show(view) }, icon(ico), h("span.label", {}, label), n != null ? h("span.n", {}, n.toLocaleString()) : null));
  const section = (title, rows) => (rows.length ? h("section.p-sec", {}, h("h2", {}, title), rows) : null);

  const dirRows = (f, node, depth) => [...node.kids.values()].flatMap((d) => {
    const key = `f:${f.id}/${d.rel}`;
    return [row("folder", d.name, d.n, { kind: "folder", folder: f.id, sub: d.rel, title: d.name }, { depth, key, kids: d.kids.size > 0 }),
      ...(opened.has(key) ? dirRows(f, d, depth + 1) : [])];
  });
  const folders = S.folders.flatMap((f) => {
    const tree = dirTree(S.dirs[f.id] || []), key = `f:${f.id}`, name = f.path.split(/[\\/]/).filter(Boolean).pop() || f.path;
    return [row("folder", name, f.online ? f.file_count : null, { kind: "folder", folder: f.id, title: name }, { key, kids: tree.kids.size > 0 }),
      ...(opened.has(key) ? dirRows(f, tree, 1) : [])];
  });
  const groups = new Map(S.groups.map((g) => [g.name.toLowerCase(), g.n]));
  const albumRows = (node, depth, pre = "a") => [...node.kids.values()].flatMap((n) => {
    const key = `${pre}:${n.path.toLowerCase()}`;
    return [row(n.album?.query != null ? "filter" : "album", n.name, groups.get(n.path.toLowerCase()) ?? n.album?.n ?? 0, { kind: "album", name: n.path, title: n.name },
      { depth, key, kids: n.kids.size > 0 }), ...(opened.has(key) ? albumRows(n, depth + 1, pre) : [])];
  });
  lists.replaceChildren(...[
    !offerApp() ? null : section("App", [h("div.p-line", {}, h("button.p-row", { type: "button", onclick: install }, icon("save"), h("span.label", {}, "Install app")))]),
    section("Library", [row("grid", "All", null, { kind: "all", title: "All" }), row("clock", "Recently viewed", null, { kind: "recent", title: "Recently viewed" }),
      row("heart", "Favourites", null, { kind: "fav", title: "Favourites" }), row("trash", "Trash", S.trash || null, { kind: "trash", title: "Trash" })]),
    section("Folders", folders),
    section("Smart Folders", albumRows(albumTree(S.albums.filter((a) => a.query != null)), 0, "s")),  // (their rules are made on the PC)
    section("Albums", albumRows(albumTree(S.albums.filter((a) => a.query == null)), 0)),
    section(who(), S.characters.map((c) => row("person", c.name, c.n, { kind: "character", name: c.name, title: c.name }))),
    section("Artists", S.artists.map((a) => row("brush", a.name, a.n, { kind: "artist", name: a.name, title: a.name }))),
  ].filter(Boolean));
}

// what's typed in the find box: every folder, album, artist and character by that name, wherever it is in the trees
function renderFound() {
  const ok = finder(findBox.value), MANY = 60;
  const row = (ico, label, sub, n, view) => h("div.p-line", {}, h("button.p-row", { type: "button", onclick: () => show(view) }, icon(ico),
    h("span.label", {}, label, sub ? h("small", {}, sub) : null), n != null ? h("span.n", {}, n.toLocaleString()) : null));
  const section = (title, all) => (all.length ? h("section.p-sec", {}, h("h2", {}, title), all.slice(0, MANY).map((fn) => fn()),
    all.length > MANY ? h("p.p-note.pk-none", {}, `and ${(all.length - MANY).toLocaleString()} more: type more of the name.`) : null) : null);
  const folders = S.folders.flatMap((f) => {
    const root = f.path.split(/[\\/]/).filter(Boolean).pop() || f.path;
    return [...(ok(root) ? [() => row("folder", root, "", f.online ? f.file_count : null, { kind: "folder", folder: f.id, title: root })] : []),
      ...(S.dirs[f.id] || []).map((d) => [d, d.rel.split("/").pop()]).filter(([, name]) => ok(name))
        .map(([d, name]) => () => row("folder", name, [root, ...d.rel.split("/").slice(0, -1)].join(" / "), d.n, { kind: "folder", folder: f.id, sub: d.rel, title: name }))];
  });
  const albums = (smart) => S.albums.filter((a) => (a.query != null) === smart && ok(leafName(a.name)))
    .map((a) => () => row(smart ? "filter" : "album", leafName(a.name), parentName(a.name), a.n, { kind: "album", name: albumName(a.name), title: leafName(a.name) }));
  const found = [section("Folders", folders), section("Smart Folders", albums(true)), section("Albums", albums(false)),
    section(who(), S.characters.filter((c) => ok([c.name, ...c.aliases].join(" "))).map((c) => () => row("person", c.name, "", c.n, { kind: "character", name: c.name, title: c.name }))),
    section("Artists", S.artists.filter((a) => ok([a.name, ...(a.aliases || [])].join(" "))).map((a) => () => row("brush", a.name, "", a.n, { kind: "artist", name: a.name, title: a.name })))].filter(Boolean);
  lists.replaceChildren(...(found.length ? found : [h("p.p-note.pk-none", { role: "status" }, "No folder, album, character or artist by that name. Search looks for pictures.")]));
}

// ---------------------------------------------------------------- the viewer: swipe to the next, pinch or double-tap to zoom
function viewer(start) {
  let i = Math.max(0, S.items.findIndex((x) => x.id === start)), scale = 1, tx = 0, ty = 0, el = null;
  let cur = S.items[i], at = cur?.id;  // the picture shown, by its id: a refresh (after a change, an undo) brings new objects
  if (!cur) return;
  clearTimeout(typing);  // (typed just before: searched for once this is closed, not under it)
  const stage = h("div.pv-stage"), head = h("header.pv-top"), foot = h("footer.pv-bar");
  const box = h("div.p-viewer", { role: "dialog", "aria-modal": "true", tabIndex: -1, "aria-label": "Picture" }, stage, head, foot);
  document.body.append(box);
  const letGo = holdFocus(box);  // (a tablet's keyboard: Tab stays in the viewer)
  document.body.classList.add("p-viewing");
  const step = steps.open({ close: () => {
    S.fresh = null;
    el = null;
    letGo();
    box.remove();
    document.body.classList.remove("p-viewing");
    if (unsearched()) return searchFor();
    bring(at);  // (the grid is where the picture is that was swiped to)
    refresh({ at });
  } });
  const close = () => steps.close(step);

  const place_ = () => {  // where it is in the view now, or -1: gone from it (the next one is at i then)
    const k = S.items.findIndex((x) => x.id === at);
    if (k >= 0) { i = k; cur = S.items[k]; }
    return k;
  };
  const place = (glide = false) => {
    if (!el) return;
    el.classList.toggle("glide", glide);
    el.style.transform = `translate(${tx}px, ${ty}px) scale(${scale})`;
  };
  function load(it) {
    scale = 1; tx = 0; ty = 0;
    const mine = el = it.kind === "video" ? h("video", { src: media("file", it.id), controls: true, playsInline: true, autoplay: true, preload: "metadata" })
      : h("img", { src: media("file", it.id), alt: it.name, draggable: false });
    mine.onerror = () => { if (el === mine) missing(it, mine); };
    stage.replaceChildren(el);
    place();
  }
  // it didn't come: said why, with Try again; when the PC can't be reached, it comes by itself once it can
  const why = async (it) => {
    const stop = new AbortController();
    try {
      const res = await fetch(media("file", it.id), { signal: stop.signal });
      const said = res.ok ? "" : (await res.json().catch(() => null))?.error || `HTTP ${res.status}`;
      stop.abort();
      return { said };
    } catch { return { offline: true }; }
  };
  async function missing(it, mine) {
    const { offline, said } = await why(it);
    if (el !== mine) return;  // (swiped on meanwhile)
    const sorry = el = h("div.pv-lost", { role: "alert" }, h("h2", {}, offline ? "Can't reach the PC" : it.kind === "video" ? "This video doesn't play here" : "This picture doesn't show here"),
      h("p", {}, offline ? "It comes by itself once the PC answers." : said || (it.kind === "video" ? "It may be of a kind this phone can't play." : "It may be damaged, or too large for this phone.")),
      h("button.p-text", { type: "button", onclick: () => load(it) }, "Try again"));
    scale = 1; tx = 0; ty = 0;
    stage.replaceChildren(sorry);
    place();
    while (offline && el === sorry) {
      await new Promise((r) => setTimeout(r, 3000));
      if (el === sorry && !document.hidden && !(await why(it)).offline && el === sorry) load(it);
    }
  }
  function paint() {
    const it = S.items[i];
    if (!it) return close();
    cur = it;
    at = it.id;
    load(it);
    bars();
    api(`/file/${it.id}/viewed`, { method: "POST" }).catch(() => {});
    const next = S.items[i + 1];
    if (next && next.kind !== "video") new Image().src = media("file", next.id);
  }
  // the bars alone (a star, a heart, a refresh): the picture keeps its zoom, and a video plays on
  function bars() {
    const k = place_(), it = cur;
    if (i >= S.items.length - 5) loadMore();
    const trash = S.view.kind === "trash";
    head.replaceChildren(iconBtn("back", "Close", () => close()), h("span.pv-name", {}, it.name),
      h("span.pv-pos", {}, k >= 0 ? `${(k + 1).toLocaleString()} of ${S.total.toLocaleString()}` : ""),
      canSave ? iconBtn("save", "Save to this phone", () => saveToPhone([it])) : null, iconBtn("info", "Details", () => details(it)));
    foot.replaceChildren(...(trash ? [h("button.p-tab", { type: "button", onclick: () => putBack(it) }, icon("restore"), h("span", {}, "Put back"))] : [
      h("div.pv-stars", { role: "group", "aria-label": "Rating" }, [1, 2, 3, 4, 5].map((n) => h("button.pv-star" + (it.rating >= n ? ".on" : ""),
        { type: "button", "aria-label": `Rate ${n}`, onclick: () => mark(it, { rating: it.rating === n ? 0 : n }) }, icon("star")))),
      iconBtn("heart", it.favorite ? "Not a favourite" : "Favourite", () => mark(it, { favorite: !it.favorite }), `.fav${it.favorite ? ".on" : ""}`),
      iconBtn("trash", "Delete", () => remove(it))]));
  }
  S.fresh = bars;
  const go = (d) => {
    const to = place_() >= 0 ? i + d : d > 0 ? i : i - 1, next = S.items[to];
    if (!next) { tx = 0; place(true); return; }
    const w = stage.clientWidth;
    tx = -d * w;
    place(true);
    setTimeout(() => {
      if (!box.isConnected) return;
      const k = S.items.findIndex((x) => x.id === next.id);
      i = k >= 0 ? k : Math.min(to, S.items.length - 1);
      paint();
    }, 180);
  };
  async function mark(it, body) {
    try {
      await api(`/file/${it.id}/mark`, { method: "POST", body });
      for (const now of new Set([S.items.find((x) => x.id === it.id), it, cur.id === it.id ? cur : null])) {
        if (now && body.rating != null) now.rating = body.rating;
        if (now && body.favorite != null) now.favorite = body.favorite ? 1 : 0;
      }
      if (S.again === S.run) refresh();  // (one on its way may be from before this: asked again)
      if (box.isConnected) bars();
    } catch (e) { toast(e.message, true); }
  }
  const drop = (it) => {  // gone from this view: the next one in its place (if you haven't gone on to another already)
    const k = S.items.findIndex((x) => x.id === it.id);
    if (k >= 0) { S.items.splice(k, 1); S.total = Math.max(0, S.total - 1); }
    if (at !== it.id) return box.isConnected ? bars() : null;
    if (k >= 0) i = k;
    if (i >= S.items.length) i = S.items.length - 1;
    if (box.isConnected) paint();  // (none left: it closes)
  };
  async function remove(it) { if ((await org.trashFiles([it.id]))?.trashed) drop(it); }
  async function putBack(it) { if ((await org.restoreFiles([it.id]))?.restored) drop(it); }

  // gestures: one finger swipes (or pans a zoomed picture), two pinch, a double tap zooms; a tap shows or hides the bars
  const pts = new Map();
  let pinch = null, swipe = null, lastTap = 0, moved = false;
  stage.addEventListener("pointerdown", (e) => {
    if (e.target.tagName === "VIDEO" && e.clientY > stage.clientHeight - 70) return;  // (the video's own controls)
    if (e.target.closest("button")) return;  // (Try again)
    try { stage.setPointerCapture(e.pointerId); } catch {}
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    moved = false;
    stage.classList.add("moving");
    if (pts.size === 2 && el?.tagName === "IMG") {
      const [a, b] = [...pts.values()];
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), scale, tx, ty, cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2 };
      swipe = null;
    } else if (pts.size === 1) swipe = { x: e.clientX, y: e.clientY, tx, ty };
  });
  stage.addEventListener("pointermove", (e) => {
    if (!pts.has(e.pointerId)) return;
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch && pts.size === 2) {
      const [a, b] = [...pts.values()], r = stage.getBoundingClientRect();
      const s = Math.min(6, Math.max(1, pinch.scale * Math.hypot(a.x - b.x, a.y - b.y) / pinch.d));
      const cx = pinch.cx - r.left, cy = pinch.cy - r.top;  // (the point between the fingers stays put)
      tx = cx - (cx - pinch.tx) * (s / pinch.scale);
      ty = cy - (cy - pinch.ty) * (s / pinch.scale);
      scale = s;
      moved = true;
      place();
    } else if (swipe) {
      const dx = e.clientX - swipe.x, dy = e.clientY - swipe.y;
      if (Math.hypot(dx, dy) > 8) moved = true;
      if (scale > 1) { tx = swipe.tx + dx; ty = swipe.ty + dy; }
      else { tx = dx; ty = Math.abs(dy) > Math.abs(dx) && dy > 0 ? dy : 0; }
      place();
    }
  });
  const up = (e) => {
    if (!pts.has(e.pointerId)) return;
    pts.delete(e.pointerId);
    stage.classList.remove("moving");
    if (pinch) {
      if (pts.size < 2) pinch = null;
      if (scale <= 1.02) { scale = 1; tx = 0; ty = 0; place(true); }
      return;
    }
    if (!swipe) return;
    const dx = e.clientX - swipe.x, dy = e.clientY - swipe.y;
    swipe = null;
    if (!moved) {  // a tap: two quick ones zoom in or out, one shows or hides the bars
      const now = Date.now();
      if (now - lastTap < 300 && el?.tagName === "IMG") {
        lastTap = 0;
        const r = stage.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
        if (scale > 1) { scale = 1; tx = 0; ty = 0; } else { scale = 2.5; tx = x - x * 2.5; ty = y - y * 2.5; }
        place(true);
      } else {
        lastTap = now;
        setTimeout(() => { if (lastTap === now) box.classList.toggle("bare"); }, 300);
      }
      return;
    }
    if (scale > 1) return;
    if (dy > 120 && Math.abs(dy) > Math.abs(dx)) return close();  // pulled down: back to the grid
    if (Math.abs(dx) > 70 && Math.abs(dx) > Math.abs(dy)) return go(dx < 0 ? 1 : -1);
    tx = 0; ty = 0;
    place(true);
  };
  stage.addEventListener("pointerup", up);
  stage.addEventListener("pointercancel", up);
  paint();
}

// ---------------------------------------------------------------- a picture's details: tags, albums, characters, the artist, a note
async function details(it) {
  const viewerBox = document.querySelector(".p-viewer");
  const sheet = h("div.pv-sheet", { role: "dialog", "aria-label": "Details" });
  const step = steps.open({ close: () => { sheet.remove(); shade.remove(); } });
  const shade = h("div", { style: { position: "absolute", inset: "0", zIndex: "1" }, onclick: () => steps.close(step) });
  viewerBox.append(shade, sheet);
  let known = false;
  const again = async () => {
    let info;
    try { info = await api(`/file/${it.id}/info`); } catch (e) {
      if (known) toast(e.message, true);  // (what it says stays)
      else sheet.replaceChildren(h("div.pv-grab"), h("p.pv-text", { role: "alert" }, e.message), h("button.pv-add", { type: "button", onclick: (b) => { b.currentTarget.disabled = true; again(); } }, "Try again"));
      return;
    }
    known = true;
    if (!sheet.isConnected) return;
    const chip = (label, onRemove) => h("span.pv-chip", {}, label, onRemove ? h("button", { type: "button", "aria-label": `Take off ${label}`, onclick: onRemove }, icon("remove")) : null);
    const add = (label, fn) => h("button.pv-add", { type: "button", onclick: fn }, `+ ${label}`);
    const one = (action, value, text) => api("/ops/bulk", { method: "POST", body: { selection: [it.id], action, value } }).then((r) => { org.done(r, text); again(); }).catch((e) => toast(e.message, true));
    const people = (info.characters || []).filter((c) => c.state !== "rejected");
    const gen = info.generation || {};
    sheet.replaceChildren(...[h("div.pv-grab"),  // (a list of parts, some of them only sometimes: flattened, the absent ones left out)
      h("p.pv-title", {}, info.name),
      h("p.pv-meta", {}, [info.width && `${info.width} × ${info.height}`, fmtSize(info.size), info.shot && fmtDate(info.shot), info.rel.includes("/") ? info.rel.replace(/\/[^/]*$/, "") : null].filter(Boolean).join(" · ")),
      h("h3", {}, "Tags"),
      h("div.pv-chips", {}, (info.tags || []).map((t) => chip(t.name, async () => {
        try { await api(`/file/${it.id}/tags`, { method: "POST", body: { remove: [t.name] } }); again(); } catch (e) { toast(e.message, true); }
      })), add("Tag", () => pickTags([it.id], 1, (info.tags || []).map((t) => t.name)))),
      h("h3", {}, "Albums"),
      h("div.pv-chips", {}, (info.albums || []).map((a) => chip(a.name, () => one("unalbum", a.name, `Took it out of ${a.name}.`))),
        add("Album", () => pickAlbum([it.id], 1, (info.albums || []).map((a) => a.name)))),
      h("h3", {}, who()),
      h("div.pv-chips", {}, people.map((c) => chip(c.name, null)),
        add(who(false), () => pickCharacter([it.id], 1, people.map((c) => c.name)))),
      h("h3", {}, "Artist"),
      h("div.pv-line", {}, h("p.pv-text" + (info.credit?.artist?.name ? "" : ".dim"), {}, info.credit?.artist?.name || "No one yet"),
        h("button.pv-add", { type: "button", onclick: async () => {
          const name = await askText("Who made it", "Artist", info.credit?.artist?.name || "", { ok: "Save", empty: true, placeholder: "No one" });
          if (name == null || name === (info.credit?.artist?.name || "")) return;
          try { await api(`/file/${it.id}/credit`, { method: "POST", body: { artist: name } }); again(); } catch (e) { toast(e.message, true); }
        } }, "Change")),
      /^https?:\/\//i.test(info.credit?.url || "") ? h("p.pv-meta", {}, h("a", { href: info.credit.url, target: "_blank", rel: "noopener noreferrer" }, info.credit.site_name || info.credit.url)) : null,
      h("h3", {}, "Note"),
      h("div.pv-line", {}, h("p.pv-text" + (info.note?.note ? "" : ".dim"), {}, info.note?.note || "None"),
        h("button.pv-add", { type: "button", onclick: async () => {
          const note = await askText("Note", "Note", info.note?.note || "", { ok: "Save", empty: true, lines: 5 });
          if (note == null || note === (info.note?.note || "")) return;
          try { await api(`/file/${it.id}/note`, { method: "POST", body: { note } }); again(); } catch (e) { toast(e.message, true); }
        } }, "Change")),
      gen.positive ? [h("h3", {}, "Prompt"), h("p.pv-text", {}, gen.positive)] : null].flat().filter(Boolean));
  };
  sheet.append(h("div.pv-grab"), h("p.pv-meta", {}, "Loading…"));
  org.onChange(() => { refresh(); loadLists(); if (sheet.isConnected) again(); });
  await again();
}

// ---------------------------------------------------------------- saved to this phone's own photos
// The phone's share sheet takes the files: an iPhone's Save Image or Save Video, Android's gallery. Only where the browser
// lets a page hand it files, which is over HTTPS (Tailscale with its certificate): on plain Home Wi-Fi there's no Save.
const SAVE_MAX = 20, SAVE_BYTES = 1e9;  // (each one is fetched into the phone's memory first)
const canSave = window.isSecureContext && !!navigator.canShare?.({ files: [new File([""], "a.jpg", { type: "image/jpeg" })] });
const TO_JPEG = /\.(heic|heif|tiff?)$/i;  // (thumbs.NOT_IN_BROWSER: phones may not take them, so the PC sends a JPEG of each)

async function saveToPhone(items, n = items.length) {
  if (items.length < n && n <= SAVE_MAX) return toast("Some of them are further down now: scroll to them first, then Save.", true);
  if (n > SAVE_MAX) return toast(`Up to ${SAVE_MAX} at a time: select fewer.`, true);
  if (items.reduce((t, it) => t + (it.size || 0), 0) > SAVE_BYTES) return toast("That's over 1 GB, more than the phone takes in one go: select fewer.", true);
  const wait = showToast(h("div.toast", { role: "status" }, n > 1 ? `Getting ${n} files ready…` : "Getting it ready…"), 120000);  // (until they are)
  let files;
  try {
    files = await Promise.all(items.map(async (it) => {
      const jpeg = TO_JPEG.test(it.name);
      const res = await fetch(media("file", it.id) + (jpeg ? "&save=1" : ""));
      if (!res.ok) throw new Error((await res.json().catch(() => null))?.error || `${it.name} couldn't be fetched.`);
      const blob = await res.blob();
      return new File([blob], jpeg ? it.name.replace(/\.[^.]+$/, ".jpg") : it.name, { type: blob.type });
    }));
  } catch (e) { return toast(e instanceof TypeError ? "Can't reach the PC." : e.message, true); }
  dropToast(wait);
  const ok = files.filter((f) => navigator.canShare({ files: [f] }));  // (an MKV, say, on a phone that won't take one)
  if (!ok.length) return toast(`This phone won't take ${n > 1 ? "these files" : "that kind of file"}.`, true);
  const share = () => navigator.share({ files: ok }).then(() => {
    if (ok.length < files.length) toast(`${plural(files.length - ok.length, "file")} left out: this phone won't take that kind.`, true);
  }, (e) => { if (e.name !== "AbortError") throw e; });  // (AbortError: closed without saving)
  try { await share(); } catch (e) {
    if (e.name !== "NotAllowedError") return toast(e.message, true);
    // the tap was too long ago by the time it was here (a big video, say): one more, now it's ready
    org.dialog("Ready to save", h("p", {}, ...(ok.length > 1 ? [`${ok.length} files are ready for this phone.`] : [midName(ok[0].name), " is ready for this phone."])),
      { submitLabel: "Save", submit: () => { share().catch((ex) => toast(ex.message, true)); } });
  }
}

// ---------------------------------------------------------------- the Gallery as an app on the home screen
// Installable where the browser allows (HTTPS, as over Tailscale with its certificate); on an iPhone or iPad, Share then
// Add to Home Screen; else the browser's own Add to Home screen. Offered in Browse, and once as a hint above the grid.
let installEvent = null;
addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installEvent = e; });
addEventListener("appinstalled", () => { installEvent = null; store.set("phone-install-hint", true); hint?.remove(); if (S.page === "browse") renderBrowse(); });
const standalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const offerApp = () => TOKEN === "device" && !standalone();  // (a paired device's browser: never the PC's own preview, never the app itself)
const apple = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
async function install() {
  if (installEvent) {
    try {
      await installEvent.prompt();
      const { outcome } = await installEvent.userChoice.catch(() => ({}));
      if (outcome === "accepted") installEvent = null;
      return;
    } catch {}  // (the browser wouldn't show it just now: the steps instead)
  }
  const steps = apple() ? [h("p", {}, "Tap ", h("b", {}, "Share"), " (the square with an arrow), then ", h("b", {}, "Add to Home Screen"), ".")]
    : [h("p", {}, "In the browser's menu, choose ", h("b", {}, "Add to Home screen"), " or ", h("b", {}, "Install app"), "."),
      window.isSecureContext ? null : h("p.p-note", {}, "For the full app (its own window, and opening when the PC is away), the PC needs HTTPS: on the PC, Settings, Phone and tablet, over Tailscale with HTTPS.")];
  org.dialog("Install the Gallery", h("div.p-steps", {}, ...steps,
    h("p.p-note", {}, "The app keeps its own sign-in: the first time it opens, pair it with a new code from the PC.")), { submitLabel: "Done", submit: () => true });
}
let hint = null;
function installHint() {  // once, above the grid; gone for good when installed or dismissed
  if (!offerApp() || store.get("phone-install-hint", false)) return;
  const done = () => { store.set("phone-install-hint", true); hint.remove(); hint = null; };
  hint = h("div.p-hint", { role: "note" }, icon("save"), h("span", {}, "Add the Gallery to your home screen, to open it like an app."),
    h("button.p-text", { type: "button", onclick: () => { done(); install(); } }, "How"),
    h("button.p-icon", { type: "button", "aria-label": "Not now", title: "Not now", onclick: done }, icon("remove")));
  grid.before(hint);
}
if (TOKEN === "device" && "serviceWorker" in navigator && window.isSecureContext) {  // (a paired device's; never the PC's own preview)
  navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
}

// ---------------------------------------------------------------- start
addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && !document.querySelector(".p-viewer")) { loadLists(); refresh(); } });
loadLists().then(() => render());
{  // a home-screen shortcut: Swipe, Favourites, Recently viewed
  const go = new URLSearchParams(location.search).get("go");
  if (go) history.replaceState(history.state, "", "/");
  if (go === "fav") S.view = { kind: "fav", title: "Favourites" };
  else if (go === "recent") S.view = { kind: "recent", title: "Recently viewed" };
  reload();
  if (go === "swipe") setTimeout(startSwipe, 0);
}
installHint();
