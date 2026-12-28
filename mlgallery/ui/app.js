// Model Librarian Gallery: the library grid, folders, search and the viewer.
// The grid is virtual: only the tiles on screen exist, and items are fetched a page at a time, so it
// scrolls the same at 200 files or 250,000. Day headings come from a per-day count (one small request),
// so every tile's place is known without fetching the pages above it.

import { $, KINDS, allOf, emptyArt, letter, midName, LOOK_COLORS, LOOK_ICONS, Pace, SEL_MAX, TOKEN, aiOnly, albumName, albumTree, api, dirTree, fmtLeft, has, holdFocus, inside, job, leafName, parentName, progressBar, ask, askText, baseName, cantLoad, closeMenu, copyText, dayLabel, failed, fmtDate, fmtDur, fmtNum, fmtSize, h, icon, lib, lookIcon, media, menu, onLeft, plural, reach, sameName, showToast, stars, store, toast, typeTo, who } from "./util.js";
import { renderStats } from "./stats.js";
import { editCharacter, renderCharacter, renderCharacters, renderReview } from "./characters.js";
import { creditEditor, renderArtist, renderArtists } from "./artists.js";
import { renderTags } from "./tags.js";
import { swipeReview } from "./swipe.js";
import { openCompare } from "./compare.js";
import { renderDownloads } from "./downloads.js";
import * as org from "./organize.js";
import { freshAir } from "./nuke.js";
import { applyPrivate, isPrivate, lockIcon, privateItem, privateNow, privateTurn, setUpPrivate, showPrivate } from "./private.js";
import { renderSettings } from "./settings.js";
import { renderRecipe, renderRecipes, saveAsRecipes } from "./recipes.js";
import { editRules } from "./smart.js";

const PAGE = 300;
const HEAD = 40;      // a day heading's height
const GROUP_GAP = 14; // space under a day's last row

const SORT_NAMES = { newest: "Newest first", oldest: "Oldest first", name: "Name A–Z", name_desc: "Name Z–A", largest: "Largest first", smallest: "Smallest first" };
// the View panel's sort: what it's by, then which way round
const SORT_BY = { date: ["newest", "oldest"], name: ["name", "name_desc"], size: ["largest", "smallest"] };
const SORT_BY_NAMES = { date: "Date made", name: "Name", size: "File size" };
const INFO_NAMES = { dims: "Dimensions", size: "File size", date: "Date made", model: "Checkpoint", type: "File type" };
const SHOW = { name: false, info: false, infoKind: "dims", ext: false, badges: true, made: true, cullNext: true };
const TILE_MIN = 100, TILE_MAX = 480;
const KIND_NAMES = { "": "Images and videos", image: "Images only", video: "Videos only" };

// ---------------------------------------------------------------- state
const state = {
  sel: new Set(), selAll: false, anchor: -1,  // the selection: ids, or the whole view
  albums: [], album: null, albumGroups: [], sub: null, dirs: {},
  folders: [], view: "all", folder: null, seed: 1 + Math.floor(Math.random() * 1e9),
  sort: store.get("sort", "newest"), kind: store.get("kind", ""), tile: store.get("tile", 176),
  layout: store.get("layout", "waterfall"), quality: store.get("quality", "speed"), show: { ...SHOW, ...store.get("show", {}) }, shapes: null,
  group: store.get("group", "day"),        // the grid's headings: each day, or each checkpoint, LoRA, character or folder
  stack: store.get("stack", false),        // Stack batches: a batch as one tile (stacks.py), while there's no search
  chips: [], text: "",                     // the search: filter chips, and the words typed
  total: 0, groups: [], pages: new Map(), loading: new Map(), gen: 0, focus: -1, maxId: 0, selUpto: 0, stale: false,
};

// ---------------------------------------------------------------- the search
const FIELDS = ["model", "lora", "tag", "sampler", "scheduler", "seed", "steps", "rating", "is", "has", "no", "neg", "vae", "ext",
  "cfg", "size", "after", "before", "on", "date", "strength", "character", "review", "album", "color", "artist", "site",
  "name", "note", "url", "prompt", "negative", "dir", "width", "height", "filesize", "duration", "shape", "created", "modified", "imported", "similar"];
const SUGGESTED = new Set(["model", "lora", "tag", "sampler", "scheduler", "vae", "color", "artist", "site"]);
// the colour families' own swatches (as in colors.py), for color: chips
const COLOR_FAMILIES = { red: "#e53935", orange: "#fb8c00", yellow: "#fdd835", green: "#43a047", cyan: "#00acc1", blue: "#1e88e5",
  purple: "#8e24aa", pink: "#ec407a", brown: "#795548", black: "#212121", gray: "#9e9e9e", grey: "#9e9e9e", white: "#f5f5f5" };
const colorOf = (v) => COLOR_FAMILIES[v.toLowerCase()] || (/^#?([0-9a-f]{3}|[0-9a-f]{6})$/i.test(v) ? (v.startsWith("#") ? v : `#${v}`) : null);
const quote = (v) => (/[\s"]/.test(v) ? `"${v.replaceAll('"', "")}"` : v);
const chipText = (c) => `${c.key}:${quote(c.value)}`;
const queryString = () => [...state.chips.map(chipText), state.text.trim()].filter(Boolean).join(" ");
const ART_HINTS = [["artist:", "who made it (by any of their names)"], ["site:", "where it's from: pixiv, x, deviantart…"]];
const HINTS = [
  ["model:", "a checkpoint or diffusion model"], ["lora:", "a LoRA"], ["tag:", "one of your tags"],
  ["lora:name@0.6-0.8", "a LoRA used at that strength"], ["date:7d", "made in the last 7 days (or today, yesterday, 2026-10)"],
  ["sampler:", "a sampler"], ["seed:", "an exact seed"], ["rating:4", "rated 4 or more"], ["character:", "a character"],
  ["is:fav", "your favourites"], ["has:workflow", "a ComfyUI workflow is saved"], ["no:prompt", "no generation data"],
  ["neg:", "words in the negative prompt"], ["color:", "a colour: red, blue… or #3a7bd5"],
];

function renderChips() {
  $("chips").replaceChildren(...state.chips.map((c, i) => h("span.chip", { title: chipText(c) },
    h("span.k", {}, c.key), c.key === "color" && colorOf(c.value) ? h("i.chip-sw", { style: { background: colorOf(c.value) } }) : null, h("span.v", {}, c.label || c.value),
    h("button.x", { type: "button", "aria-label": `Remove ${chipText(c)}`, onclick: () => { state.chips.splice(i, 1); searchChanged(); $("q").focus(); } }, icon("remove")))));
  sideSoon();  // a shortcut to one part of a mixed library lights up while it's the search
  $("q-clear").hidden = !state.chips.length && !state.text;
  $("q").placeholder = state.chips.length ? "" : "Search prompts, models, tags…";
  $("f-fav").setAttribute("aria-pressed", String(state.chips.some((c) => c.key === "is" && c.value === "fav")));
  const r = state.chips.find((c) => c.key === "rating");
  $("f-rating").value = r ? (r.value === "5" ? "5" : r.value.replace(">=", "")) : "";
}

function addChip(key, value, { replace = false } = {}) {
  value = String(value).trim();
  if (!value) return;
  if (replace) state.chips = state.chips.filter((c) => c.key !== key);
  if (!state.chips.some((c) => c.key === key && c.value.toLowerCase() === value.toLowerCase())) state.chips.push({ key, value });
  searchChanged();
}

// Find similar: the pictures in the whole library that look most like this one, most alike first (similar:<id>, its chip showing the name)
function findSimilar(item) {
  if (!item) return;
  const narrow = !["all", "random", "recent"].includes(state.view);
  everywhere({ key: "similar", value: String(item.id), label: item.name });
  if (!["newest", "oldest"].includes(sortFor())) toast("Sorted by date, the most alike come first.");
  else if (narrow) toast("From the whole library. Choose a folder or an album in the sidebar to keep to it.");
}

// the whole library, searched for just this
function everywhere(chip) {
  jump(() => {
    clearTimeout(searchTimer);
    Object.assign(state, { chips: [chip], text: "" });
    $("q").value = "";
    renderChips();
    selectView("all");
  });
}

// a stack's badge, or Show the batch: every file of the batch this one was made in
function showBatch(id, n) {
  everywhere({ key: "stack", value: String(id), label: n ? `a batch of ${n}` : "its batch" });
}

function removeChips(test) {
  state.chips = state.chips.filter((c) => !test(c));
  searchChanged();
}

let searchTimer = null;
function searchChanged({ now = true } = {}) {
  $("save-search").hidden = !queryString();
  renderChips();
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => reload(true), now ? 0 : 260);
}

// "model:krea" or 'lora:"paper cut"' typed and confirmed becomes a chip
function takeChips(text, final) {
  if (/(^|\s)-?\(|\sOR(\s|$)/.test(text)) return { rest: text, took: false };
  const re = /(?:^|\s)(\w+):("[^"]*"|\S+)(?=\s|$)/g;
  let rest = text, m, took = false;
  while ((m = re.exec(text))) {
    const key = m[1].toLowerCase(), value = m[2].replace(/^"|"$/g, "");
    const end = m.index + m[0].length;
    if (!FIELDS.includes(key) || !value || (!final && end === text.length)) continue; // still typing it
    state.chips.push({ key, value });
    rest = rest.replace(m[0].trim(), "");
    took = true;
  }
  return { rest: rest.replace(/\s{2,}/g, " ").trimStart(), took };
}

let suggestFor = null, suggestIndex = -1;
async function showSuggest() {
  const box = $("suggest"), input = $("q");
  const before = input.value.slice(0, input.selectionStart ?? input.value.length);
  const m = before.match(/(?:^|\s)(\w+):("?[^"\s]*)$/);
  if (m && SUGGESTED.has(m[1].toLowerCase())) {
    const field = m[1].toLowerCase(), q = m[2].replace(/^"/, "");
    const key = `${field}:${q}`;
    suggestFor = key;
    const { items } = await api(`/suggest?field=${field}&q=${encodeURIComponent(q)}`).catch(() => ({ items: [] }));
    if (suggestFor !== key) return; // typed on meanwhile
    renderSuggest(items.map((it) => ({ label: it.name, hint: it.n != null ? it.n.toLocaleString() : "", swatch: it.swatch, pick: () => pickSuggestion(field, it.name, m[0]) })),
      items.length ? null : `No ${field === "model" ? "models" : field + "s"} matching "${q}" yet`);
  } else if (!input.value && document.activeElement === input) {
    suggestFor = null;
    renderSuggest([...(has("illustrations") ? ART_HINTS : []), ...HINTS].map(([k, hint]) => ({ label: k, hint, pick: () => { input.value = k; input.focus(); onInput(); } })), null, "Search by");
  } else {
    suggestFor = null;
    box.hidden = true;
  }
}

function renderSuggest(items, empty, title) {
  const box = $("suggest");
  suggestIndex = -1;
  box.replaceChildren(...[
    title ? h("div.s-title", {}, title) : null,
    ...items.map((it, i) => h("button.s-item", { type: "button", role: "option", id: `sug-${i}`, onmousedown: (e) => { e.preventDefault(); it.pick(); } },
      h("span", {}, it.swatch ? h("i.chip-sw.s-sw", { style: { background: it.swatch } }) : null, it.label), h("span.s-hint", {}, it.hint))),
    empty ? h("div.s-empty", {}, empty) : null].filter(Boolean));
  box.hidden = !items.length && !empty;
  box._items = items;
}

function moveSuggest(d) {
  const box = $("suggest"), items = box._items || [];
  if (box.hidden || !items.length) return false;
  suggestIndex = (suggestIndex + d + items.length) % items.length;
  box.querySelectorAll(".s-item").forEach((b, i) => b.classList.toggle("on", i === suggestIndex));
  $("q").setAttribute("aria-activedescendant", `sug-${suggestIndex}`);
  return true;
}

function pickSuggestion(field, name, typed) {
  const input = $("q");
  input.value = input.value.replace(typed.trim(), "").replace(/\s{2,}/g, " ").trim();
  state.text = input.value;
  $("suggest").hidden = true;
  addChip(field, name);
  input.focus();
}

function onInput() {
  const input = $("q");
  const { rest, took } = takeChips(input.value, false);
  if (took) input.value = rest;
  state.text = input.value;
  renderChips();
  searchChanged({ now: took });
  showSuggest();
}

// ---------------------------------------------------------------- sidebar
async function loadFolders() {
  const { folders } = await api("/folders");
  state.folders = folders;
  if (state.folder && !folders.some((f) => f.id === state.folder)) { state.folder = null; state.sub = null; state.view = "all"; }
  await Promise.all(folders.filter((f) => f.online).map(async (f) => {  // (their subfolders, for the tree)
    try { state.dirs[f.id] = (await api(`/folders/${f.id}/dirs`)).dirs; } catch {}
  }));
  renderSide();
}

let sideFrame = 0;
const sideSoon = () => { cancelAnimationFrame(sideFrame); sideFrame = requestAnimationFrame(() => renderSide()); };
function renderSide() {
  cancelAnimationFrame(sideFrame);
  const total = state.folders.reduce((s, f) => s + (f.online ? f.file_count : 0), 0);
  $("all-count").textContent = total ? total.toLocaleString() : "";
  // a shortcut to one part of a mixed library is what's selected while it's the whole search (is:photo...), not All
  const part = state.view === "all" && !state.text && state.chips.length === 1 && state.chips[0].key === "is" ? state.chips[0].value : null;
  for (const b of $("kind-nav").querySelectorAll("[data-is]")) b.classList.toggle("sel", b.dataset.is === part);
  for (const v of ["all", "recent", "random", "stats", "review", "trash", "duplicates", "history", "settings"]) $(`view-${v}`).classList.toggle("sel", state.view === v && !(v === "all" && part && !$("kind-nav").hidden));
  $("view-characters").classList.toggle("sel", state.view === "characters" || state.view === "character");
  $("view-tags").classList.toggle("sel", state.view === "tags");
  $("view-artists").classList.toggle("sel", state.view === "artists" || state.view === "artist");
  $("view-downloads").classList.toggle("sel", state.view === "downloads");
  $("view-recipes").classList.toggle("sel", state.view === "recipes" || state.view === "recipe");
  const trees = new Map(state.folders.map((f) => [f.id, dirTree(state.dirs[f.id] || [])]));
  const anyDirs = [...trees.values()].some((t) => t.kids.size);
  const hadRow = document.activeElement?.closest?.("#folders [role=treeitem], #smart [role=treeitem], #albums [role=treeitem]");  // (drawn again: focus stays on it)
  const had = hadRow?.dataset.key, hadIn = hadRow?.closest("#folders, #smart, #albums")?.id;
  const items = state.folders.flatMap((f) => {
    const sel = state.view === "folder" && state.folder === f.id && !state.sub, tree = trees.get(f.id), key = `f:${f.id}`;
    return [h("div.nav-item" + (sel ? ".sel" : ""), { ...treeRow(key, null, 1, tree.kids.size > 0, sel), title: f.path, onclick: () => selectView("folder", f.id),
      oncontextmenu: (e) => { e.preventDefault(); lookMenu(e.currentTarget, "folder", f); }, ...folderDrop(f, "") },
      anyDirs ? twist(key, tree.kids.size > 0) : null,
      lookIcon(f, "folder"),
      h("span.label", {}, baseName(f.path)), lockIcon("folder", f.path),
      f.online ? h("span.n", {}, f.file_count.toLocaleString())
        : h("span.off", { title: "Not reachable right now (a drive that isn't plugged in?): its files are kept" }, "offline"),
      h("span.acts", {},
        h("span.act", { "aria-hidden": "true", title: "Look again: for new and changed files", onclick: (e) => { e.stopPropagation(); rescan(f); } }, icon("rescan")),
        h("span.act", { "aria-hidden": "true", title: "Remove from the library (the folder and its files stay where they are)",
          onclick: (e) => { e.stopPropagation(); removeFolder(f); } }, icon("remove")))),
    ...(opened.has(key) ? dirRows(f, tree, 1) : [])];
  });
  $("folders").replaceChildren(...(items.length ? items
    : [h("p.nav-empty", {}, "No folders yet. ", h("button", { type: "button", onclick: addFolder }, "Add one"))]));
  const plain = state.albums.filter((a) => a.query == null), smart = state.albums.filter((a) => a.query != null);
  const tree = albumTree(plain), smartTree = albumTree(smart);
  $("albums").replaceChildren(...(plain.length ? albumRows(tree, 0, [...tree.kids.values()].some((n) => n.kids.size))
    : [h("p.nav-empty", {}, "Albums gather files from any folder.")]));
  $("smart").replaceChildren(...(smart.length ? albumRows(smartTree, 0, [...smartTree.kids.values()].some((n) => n.kids.size), "s")
    : [h("p.nav-empty", {}, "Smart folders gather what meets their rules. ", h("button", { type: "button", onclick: () => editSmart() }, "Make one"))]));
  for (const box of [$("folders"), $("smart"), $("albums")]) roving(box, box.id === hadIn ? had : null);
  renderToolbar();
}

// ---------------------------------------------------------------- the folder and album trees, by keyboard as File Explorer's:
// Up and Down between rows, Right opens one (or goes into it), Left closes it (or goes to the one it's in), Enter shows
// it, the menu key (or Shift+F10) its right-click menu. One row is in the Tab order: the one shown, else the first.
const treeRow = (key, parent, level, kids, sel) => ({ role: "treeitem", tabIndex: -1, "data-key": key, "data-parent": parent || null, "aria-level": level,
  "aria-expanded": kids ? String(opened.has(key)) : null, "aria-selected": String(!!sel), "aria-current": sel ? "true" : null });

let treeNext = null;  // a row to have the focus once drawn (an album just renamed or moved, under its new name)
function roving(box, had) {
  const rows = [...box.querySelectorAll("[role=treeitem]")];
  const want = treeNext && rows.some((r) => r.dataset.key === treeNext) ? treeNext : had;
  const at = rows.find((r) => r.dataset.key === want) || rows.find((r) => r.getAttribute("aria-selected") === "true") || rows[0];
  if (at) at.tabIndex = 0;
  if (want && at && rows.some((r) => r.dataset.key === want)) { at.focus({ preventScroll: true }); if (want === treeNext) treeNext = null; }
  else if (had && at) at.focus({ preventScroll: true });  // (the row it was on is gone: the one shown)
}

const toName = typeTo();
for (const box of [$("folders"), $("smart"), $("albums")]) {
  box.setAttribute("role", "tree");
  box.setAttribute("aria-label", { folders: "Folders", smart: "Smart Folders", albums: "Albums" }[box.id]);
  box.addEventListener("keydown", (e) => {
    const row = e.target.closest?.("[role=treeitem]");
    if (!row || e.ctrlKey || e.altKey || e.metaKey) return;
    const rows = [...box.querySelectorAll("[role=treeitem]")], i = rows.indexOf(row);
    const go = (r) => { if (!r) return; for (const x of rows) x.tabIndex = -1; r.tabIndex = 0; r.focus(); };
    const key = row.dataset.key, kids = row.hasAttribute("aria-expanded"), open = row.getAttribute("aria-expanded") === "true";
    const toggle = (on) => { setOpen(key, on); renderSide(); box.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus(); };
    if (e.key === "ContextMenu") return;  // (its own contextmenu event comes to the row)
    if (e.shiftKey && e.key === "F10") row.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
    else if (letter(e)) go(rows[toName(e.key, rows.map((r) => r.querySelector(".label").textContent.trim()), i)]);
    else if (e.shiftKey) return;
    else if (e.key === "F2") row.dispatchEvent(new Event("rename"));  // (each row says what these do to it; a library folder: nothing)
    else if (e.key === "Delete") row.dispatchEvent(new Event("remove"));
    else if (e.key === "ArrowDown") go(rows[i + 1]);
    else if (e.key === "ArrowUp") go(rows[i - 1]);
    else if (e.key === "Home") go(rows[0]);
    else if (e.key === "End") go(rows[rows.length - 1]);
    else if (e.key === "ArrowRight") { if (kids && !open) toggle(true); else if (kids) go(rows[i + 1]); }
    else if (e.key === "ArrowLeft") { if (kids && open) toggle(false); else if (row.dataset.parent) go(box.querySelector(`[data-key="${CSS.escape(row.dataset.parent)}"]`)); }
    else if (e.key === "Enter" || e.key === " ") row.click();
    else return;
    e.preventDefault();
    e.stopPropagation();  // (the grid's arrow keys aren't the tree's)
  });
}

// which folders and albums are open in the sidebar ("f:<id>/<subfolder>", "a:<album name>"), kept between sessions
const opened = new Set(store.get("open", []));
function setOpen(key, on) {
  if (on) opened.add(key); else opened.delete(key);
  store.set("open", [...opened].slice(-500));
}
const twist = (key, has) => (has
  ? h("span.twist" + (opened.has(key) ? ".open" : ""), { "aria-hidden": "true", title: opened.has(key) ? "Close" : "Open",
    onclick: (e) => { e.stopPropagation(); setOpen(key, !opened.has(key)); renderSide(); } }, icon("twist"))
  : h("span.twist.none", { "aria-hidden": "true" }));
const indent = (depth) => (depth ? { paddingLeft: `${10 + Math.min(depth, 3) * 16 + Math.max(0, depth - 3) * 8}px` } : null);  // (deep ones keep room for their name)

function dirRows(f, node, depth) {
  return [...node.kids.values()].flatMap((d) => {
    const key = `f:${f.id}/${d.rel}`, sel = state.view === "folder" && state.folder === f.id && state.sub === d.rel;
    const up =d.rel.includes("/") ? `f:${f.id}/${d.rel.slice(0, d.rel.lastIndexOf("/"))}` : `f:${f.id}`;
    return [h("div.nav-item" + (sel ? ".sel" : ""), { ...treeRow(key, up, depth + 1, d.kids.size > 0, sel), title: `${f.path}\\${d.rel.replaceAll("/", "\\")}`, style: indent(depth),
      onclick: () => selectView("folder", f.id, d.rel),
      oncontextmenu: (e) => { e.preventDefault(); dirMenu(e.currentTarget, f, d); },
      draggable: "true",
      onrename: () => renameDir(f, d), onremove: () => deleteDir(f, d),
      ondragstart: (e) => { draggingDir = { fid: f.id, rel: d.rel }; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", d.rel); },
      ondragend: () => { draggingDir = null; },
      ...folderDrop(f, d.rel) },
      twist(key, d.kids.size > 0), icon("folder"), h("span.label", {}, d.name), lockIcon("folder", `${f.path}/${d.rel}`), h("span.n", {}, d.n.toLocaleString())),
      ...(d.kids.size && opened.has(key) ? dirRows(f, d, depth + 1) : [])];
  });
}

// ---------------------------------------------------------------- the folders inside library folders (folders.py): made,
// renamed, moved and deleted from their right-click menu; pictures dragged onto one move there; a folder dragged onto
// another moves into it; files dropped on one from Explorer are copied in. Each with Undo. A library folder itself is
// only made into: it's renamed, moved and removed in Explorer.
let draggingDir = null;  // {fid, rel}: the folder being dragged in the sidebar
const lastPart = (rel) => rel.split("/").pop();
const upRel = (rel) => (rel.includes("/") ? rel.slice(0, rel.lastIndexOf("/")) : "");
const dirName = (f, rel) => (rel ? lastPart(rel) : baseName(f.path));
const under = (rel, top) => rel === top || rel.startsWith(top + "/");

function dirMenu(anchor, f, d) {
  const reveal = () => api(`/folders/${f.id}/reveal`, { method: "POST", body: { rel: d.rel } }).catch((e) => toast(e.message, true));
  menu(anchor, [
    { label: "New folder…", icon: "plus", onclick: () => newDir(f, d.rel) },
    { label: "Rename…", icon: "pen", onclick: () => renameDir(f, d) },
    { label: "Move to…", icon: "move", onclick: () => moveDirDialog(f, d) },
    { label: "Show in Explorer", icon: "explorer", onclick: reveal },
    privateItem("folder", { folder: f.id, rel: d.rel }, `${f.path}/${d.rel}`, d.name),
    null,
    { label: "Delete…", icon: "trash", danger: true, onclick: () => deleteDir(f, d) },
  ].filter((x) => x !== false));
}

// the sidebar (and the view) follows a folder that moved or was renamed: what was open stays open, under its new name
function followDir(fid, rel, toFid, to) {
  const was = `f:${fid}/${rel}`, now = `f:${toFid}/${to}`;
  for (const k of [...opened]) if (k === was || k.startsWith(was + "/")) { opened.delete(k); opened.add(now + k.slice(was.length)); }
  store.set("open", [...opened].slice(-500));
  if (state.view === "folder" && state.folder === fid && state.sub && under(state.sub, rel)) { state.folder = toFid; state.sub = to + state.sub.slice(rel.length); }
  treeNext = now;
}

// a folder's name asked for: a name Windows won't take is said in the dialog, which stays open with what was typed
function nameDialog(title, value, submitLabel, use) {
  const input = h("input", { type: "text", value, "aria-label": "Name", spellcheck: false });
  const { dlg } = org.dialog(title, h("label.field-row", {}, h("span", {}, "Name"), input), {
    submitLabel,
    submit: async () => {
      const name = input.value.trim();
      if (!name) throw new Error("Give the folder a name.");
      return use(name);
    },
  });
  input.select();
  return dlg;
}

function newDir(f, parent) {
  nameDialog(`New folder in ${dirName(f, parent)}`, "", "Create", async (name) => {
    const r = await api(`/folders/${f.id}/dirs/new`, { method: "POST", body: { parent, name } });
    setOpen(parent ? `f:${f.id}/${parent}` : `f:${f.id}`, true);
    treeNext = `f:${f.id}/${r.rel}`;
    org.done(r, `Made the folder ${lastPart(r.rel)}.`);
  });
}

function renameDir(f, d) {
  nameDialog(`Rename “${d.name}”`, d.name, "Rename", async (name) => {
    if (name === d.name) return;
    const r = await api(`/folders/${f.id}/dirs/rename`, { method: "POST", body: { rel: d.rel, name } });
    followDir(f.id, d.rel, f.id, r.rel);
    org.done(r, `Renamed ${d.name} to ${lastPart(r.rel)}.`);
  });
}

async function moveDir(src, f, parent) {
  try {
    const r = await api(`/folders/${src.fid}/dirs/move`, { method: "POST", body: { rel: src.rel, to_folder: f.id, to_parent: parent } });
    setOpen(parent ? `f:${f.id}/${parent}` : `f:${f.id}`, true);
    followDir(src.fid, src.rel, f.id, r.rel);
    org.done(r, `Moved ${lastPart(src.rel)} into ${dirName(f, parent)}.`);
  } catch (e) { toast(e.message, true); }
}

function moveDirDialog(f, d) {
  const places = state.folders.filter((x) => x.online).flatMap((x) => [{ f: x, rel: "" }, ...(state.dirs[x.id] || []).map((dd) => ({ f: x, rel: dd.rel }))])
    .filter((p) => !(p.f.id === f.id && (under(p.rel, d.rel) || p.rel === upRel(d.rel))));
  if (!places.length) return toast("There's no other folder to put it in.");
  const pick = h("select", { "aria-label": "Into" }, places.map((p, i) => h("option", { value: i },
    p.rel ? `${baseName(p.f.path)} / ${p.rel.replaceAll("/", " / ")}` : `${baseName(p.f.path)} (the top)`)));
  org.dialog(`Move ${d.name}`, h("div", {}, h("label.field-row", {}, h("span", {}, "Into"), pick),
    h("p.note", {}, "Everything in it goes with it, and its pictures keep their ratings, tags, albums and characters. You can undo it.")), {
    submitLabel: "Move",
    submit: async () => {
      const p = places[Number(pick.value)];
      const r = await api(`/folders/${f.id}/dirs/move`, { method: "POST", body: { rel: d.rel, to_folder: p.f.id, to_parent: p.rel } });
      setOpen(p.rel ? `f:${p.f.id}/${p.rel}` : `f:${p.f.id}`, true);
      followDir(f.id, d.rel, p.f.id, r.rel);
      org.done(r, `Moved ${d.name} into ${dirName(p.f, p.rel)}.`);
    },
  });
}

async function deleteDir(f, d) {
  const what = d.n ? `Its ${plural(d.n, "picture")} go${d.n === 1 ? "es" : ""} to the Trash, where you can put ${d.n === 1 ? "it" : "them"} back. Files the Gallery doesn't show (text files, zips…) stay where they are.`
    : "It has no pictures in it.";
  if (!await ask(`Delete ${d.name}?`, what, { ok: "Delete", danger: true })) return;
  try {
    const r = await api(`/folders/${f.id}/dirs/delete`, { method: "POST", body: { rel: d.rel } });
    if (state.view === "folder" && state.folder === f.id && state.sub && under(state.sub, d.rel) && r.gone) state.sub = upRel(d.rel) || null;
    const left = r.kept ? ` ${plural(r.kept, "other file")} stayed, so ${r.gone ? "it" : "the folder"} did too.` : "";
    org.done(r, `Deleted ${d.name}${r.trashed ? `: ${plural(r.trashed, "picture")} to the Trash` : ""}.${left}${r.failed.length ? ` ${r.failed.length} couldn't go: ${r.failed[0].error}` : ""}`);
  } catch (e) { toast(e.message, true); }
}

// a folder row as a place to drop: pictures from the grid (moved there), a folder from the sidebar (moved into it),
// files and folders from Explorer (copied in)
function folderDrop(f, rel) {
  const dirOk = () => draggingDir && !(draggingDir.fid === f.id && (under(rel, draggingDir.rel) || rel === upRel(draggingDir.rel)));
  const external = (e) => !dragOut && !draggingDir && e.dataTransfer?.types?.includes("Files");
  return {
    ondragover: (e) => {
      if (!f.online) return;
      if (dragOut && !dragOut.trash) e.dataTransfer.dropEffect = dragOut.page ? "move" : "copy";  // (Windows' own file drag offers only a copy)
      else if (dirOk()) e.dataTransfer.dropEffect = "move";
      else if (external(e)) e.dataTransfer.dropEffect = "copy";
      else return;
      e.preventDefault();
      e.currentTarget.classList.add("drop");
    },
    ondragleave: (e) => e.currentTarget.classList.remove("drop"),
    ondrop: (e) => {
      e.currentTarget.classList.remove("drop");
      if (!f.online) return;
      if (dragOut && !dragOut.trash) { e.preventDefault(); movePicturesTo(f, rel); }
      else if (dirOk()) { e.preventDefault(); moveDir(draggingDir, f, rel); }
      else if (external(e)) { e.preventDefault(); copyIn(e.dataTransfer, f, rel); }
    },
  };
}

async function movePicturesTo(f, rel) {
  const { selection } = dragOut;
  try {
    const r = await api("/ops/move", { method: "POST", body: { selection, folder: f.id, sub: rel } });
    clearSel();
    org.done(r, `Moved ${plural(r.moved, "file")} to ${dirName(f, rel)}${r.failed.length ? `; ${r.failed.length} couldn't be: ${r.failed[0].error}` : ""}.`);
  } catch (e) { toast(e.message, true); }
}

// files and folders dropped from Explorer: copied into f/rel (a folder as a new folder there, with what's inside it), a few
// at a time, then one History step whose Undo sends the copies to the Trash
const COPY_EXT = /\.(png|jpe?g|webp|gif|heic|heif|tiff?|bmp|avif|mp4|webm|mov|mkv|m4v|avi|3gp|3g2)$/i;
function copyIn(dt, f, rel) {
  const entries = [...dt.items].filter((i) => i.kind === "file").map((i) => i.webkitGetAsEntry?.()).filter(Boolean);  // (only while the drop lasts)
  copyInRun(entries, entries.length ? [] : [...dt.files], f, rel);
}

async function copyInRun(entries, loose, f, rel) {
  const into = dirName(f, rel), jobs = [], dirs = [];
  let skipped = 0;
  const fileOf = (entry) => new Promise((ok, no) => entry.file(ok, no));
  const listOf = async (dir) => {
    const reader = dir.createReader(), out = [];
    for (;;) {  // (it hands them over a hundred or so at a time)
      const got = await new Promise((ok, no) => reader.readEntries(ok, no));
      if (!got.length) return out;
      out.push(...got);
    }
  };
  // all of it looked through first, then the folders made: one copied into itself doesn't find its own copy in there
  const look = async (entry) => {
    if (entry.isFile) {
      if (COPY_EXT.test(entry.name)) return { file: await fileOf(entry) };
      skipped++;
    } else if (!/^[.$]/.test(entry.name)) {  // (hidden folders stay behind, as a scan leaves them out)
      const kids = [];
      for (const e of await listOf(entry)) kids.push(await look(e));
      return { name: entry.name, kids };
    }
    return null;
  };
  const make = async (node, sub) => {
    if (node?.file) jobs.push({ file: node.file, sub });
    if (!node?.kids) return;
    const d = await api(`/folders/${f.id}/copy/dir`, { method: "POST", body: { parent: sub, name: node.name, fresh: sub === rel } });
    if (d.made) dirs.push(d.rel);
    for (const k of node.kids) await make(k, d.rel);
  };
  const line = h("span", {}, `Getting ready to copy into ${into}…`);
  showToast(h("div.toast", { role: "status" }, line), 600000);
  try {
    const found = [];
    for (const e of entries) found.push(await look(e));
    for (const node of found) await make(node, rel);
  } catch (e) { return toast(e.message, true); }
  for (const file of loose) { if (COPY_EXT.test(file.name)) jobs.push({ file, sub: rel }); else skipped++; }
  // the hidden ._name.png a Mac leaves beside a picture on a USB stick (scan.py: mac_extra) stays behind too
  for (let i = jobs.length - 1; i >= 0; i--) {
    if (!jobs[i].file.name.startsWith("._")) continue;
    const at = new Uint8Array(await jobs[i].file.slice(0, 4).arrayBuffer().catch(() => new ArrayBuffer(0)));
    if (String(at) === "0,5,22,7") jobs.splice(i, 1);
  }
  const ids = [], failed = [];
  let next = 0, n = 0;
  const one = async () => {
    while (next < jobs.length) {
      const { file, sub } = jobs[next++];
      try {
        const q = new URLSearchParams({ sub, name: file.name, mtime: String(file.lastModified / 1000) });
        const res = await reach(`/api/folders/${f.id}/copy?${q}`, { method: "POST", headers: { "X-MLG-Token": TOKEN }, body: file });
        const data = await res.json().catch(() => null);
        if (!res.ok) throw new Error((data && data.error) || `HTTP ${res.status}`);
        ids.push(data.id);
      } catch (e) { failed.push(e.message); }
      line.textContent = `Copying into ${into}: ${(++n).toLocaleString()} of ${jobs.length.toLocaleString()}…`;
      if (n % 40 === 0) reload(false);  // (they appear as they come)
    }
  };
  await Promise.all([one(), one(), one()]);
  const r = (ids.length || dirs.length) ? await api(`/folders/${f.id}/copy/done`, { method: "POST", body: { ids, dirs, into } }).catch(() => ({ op: null })) : { op: null };
  const notes = [skipped ? `${plural(skipped, "file")} left out (only pictures and videos are copied in)` : "",
    failed.length ? `${failed.length} couldn't be: ${failed[0]}` : ""].filter(Boolean).join("; ");
  if (!jobs.length && !dirs.length) return toast(skipped ? `Nothing copied: only pictures and videos are copied in.` : "Nothing to copy.", !!skipped);
  org.done(r, `Copied ${plural(ids.length, "file")} into ${into}${notes ? `; ${notes}` : ""}.`);
}

// Ctrl+V: files copied in Explorer, or a picture copied anywhere (a browser, a chat, a screenshot), into the folder that's open
document.addEventListener("paste", (e) => {
  const files = [...(e.clipboardData?.files || [])];
  if (!files.length || e.defaultPrevented || !$("viewer").hidden || isPage() || e.target.closest?.("input, textarea, [contenteditable]") || document.querySelector("dialog[open], .preview, .menu, .swipe, .cmp")) return;
  e.preventDefault();
  const f = shownFolder();
  if (!f) return toast("To paste pictures, open the folder in the sidebar that they should go into.");
  // (a picture that isn't a file yet: they're all called image.png, and made just now)
  if (files.length === 1 && files[0].name === "image.png" && Date.now() - files[0].lastModified < 5000) {
    const d = new Date(), two = (n) => String(n).padStart(2, "0");
    const name = `Pasted ${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}.${two(d.getMinutes())}.${two(d.getSeconds())}.png`;
    copyInRun([], [new File(files, name, { type: files[0].type, lastModified: files[0].lastModified })], f, state.sub || "");
  } else copyIn(e.clipboardData, f, state.sub || "");
});

// Ctrl+C: the files, for Explorer, a chat or ComfyUI; or one picture as an image, for a picture editor
async function copyOut(sel, as = "files") {
  try {
    const r = await api("/copy", { method: "POST", body: { selection: sel, as } });
    toast(as === "image" ? "Copied as an image, without how it was made." : `Copied ${plural(r.n, "file")}: paste ${r.n === 1 ? "it" : "them"} where you like.`);
  } catch (e) { toast(e.message, true); }
}

let dragging = null;  // the album being dragged in the sidebar (its name), to drop into another or on Albums for the top
const canDrop = (target) => dragging && !sameName(target, dragging) && !inside(target, dragging) && !sameName(parentName(dragging), target);

function albumRows(node, depth, nested, pre = "a") {  // (pre: the tree's own keys, "s" for Smart Folders)
  const groups = new Map(state.albumGroups.map((g) => [g.name.toLowerCase(), g]));
  return [...node.kids.values()].flatMap((n) => {
    const a = n.album, g = groups.get(n.path.toLowerCase()), key = `${pre}:${n.path.toLowerCase()}`;
    const sel = state.view === "album" && sameName(state.album, n.path);
    const count = g ? g.n : a ? a.n : 0;
    const row = h("div.nav-item" + (sel ? ".sel" : ""), { ...treeRow(key, parentName(n.path) ? `${pre}:${parentName(n.path).toLowerCase()}` : null, depth + 1, n.kids.size > 0, sel),
      draggable: "true", style: indent(depth), title: n.path, onclick: () => selectView("album", n.path),
      oncontextmenu: (e) => { e.preventDefault(); a ? lookMenu(e.currentTarget, "album", a) : parentMenu(e.currentTarget, n.path); },
      onrename: () => (a ? renameAlbum(a) : renameParent(n.path)),
      onremove: (e) => {  // (then the keyboard's on the row beside it, not back at the first)
        const rows = [...e.currentTarget.parentElement.querySelectorAll("[role=treeitem]")], i = rows.indexOf(e.currentTarget);
        if (a) treeNext = (rows[i + 1] || rows[i - 1])?.dataset.key ?? null;
        a ? deleteAlbum(a) : deleteBranch(n.path);
      },
      ondragstart: (e) => { dragging = n.path; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", n.path); },
      ondragend: () => { dragging = null; },
      ondragover: (e) => {
        if (canDrop(n.path) || (dragOut && !dragOut.trash && a && a.query == null)) { e.preventDefault(); e.dataTransfer.dropEffect = dragOut ? "copy" : "move"; e.currentTarget.classList.add("drop"); }
      },
      ondragleave: (e) => e.currentTarget.classList.remove("drop"),
      ondrop: (e) => {
        e.preventDefault();
        e.currentTarget.classList.remove("drop");
        if (dragOut && !dragOut.trash && a && a.query == null) addDraggedTo(n.path);
        else if (canDrop(n.path)) moveAlbum(dragging, `${n.path} / ${leafName(dragging)}`);
      } },
      nested ? twist(key, n.kids.size > 0) : null,
      a ? lookIcon(a, a.query != null ? "filter" : "album") : icon("album"),
      h("span.label", { title: a?.query != null ? `Smart folder: ${a.query}` : n.path }, n.name), a?.query != null ? null : lockIcon("album", n.path), h("span.n", {}, count.toLocaleString()),
      h("span.acts", {},
        a?.query != null ? h("span.act", { "aria-hidden": "true", title: "Edit rules", onclick: (e) => { e.stopPropagation(); editSmart(a); } }, icon("filter")) : null,
        h("span.act", { "aria-hidden": "true", title: "Rename", onclick: async (e) => { e.stopPropagation(); a ? renameAlbum(a) : renameParent(n.path); } }, icon("tag")),
        a ? h("span.act", { "aria-hidden": "true", title: "Delete the album (its files stay where they are)",
          onclick: async (e) => { e.stopPropagation(); deleteAlbum(a); } }, icon("remove")) : null));
    return [row, ...(n.kids.size && opened.has(key) ? albumRows(n, depth + 1, nested, pre) : [])];
  });
}

async function addDraggedTo(album) {
  const { selection: sel, n } = dragOut;
  try {
    const r = await api("/ops/bulk", { method: "POST", body: { selection: sel, action: "album", value: album } });
    org.done(r, r.count ? `${plural(r.count, "file")} added to ${leafName(album)}.` : `${n === 1 ? "It's" : "They're all"} in ${leafName(album)} already.`);
  } catch (e) { toast(e.message, true); }
}

// the albums heading takes a dragged album back to the top
for (const t of ["dragend", "drop"]) document.addEventListener(t, () => setTimeout(() => { dragging = null; draggingDir = null; }), true);  // (even if its row was drawn again meanwhile)
{
  const head = $("album-new").parentElement;
  head.addEventListener("dragover", (e) => { if (dragging && parentName(dragging)) { e.preventDefault(); head.classList.add("drop"); } });
  head.addEventListener("dragleave", () => head.classList.remove("drop"));
  head.addEventListener("drop", (e) => { e.preventDefault(); head.classList.remove("drop"); if (dragging && parentName(dragging)) moveAlbum(dragging, leafName(dragging)); });
}

// an album's parents open, so it shows in the sidebar
function openTo(name) {
  const parts = albumName(name).split(" / ");
  for (let i = 1; i < parts.length; i++) setOpen(`a:${parts.slice(0, i).join(" / ").toLowerCase()}`, true);
}

// an album (with the albums inside it) moved or renamed: what's shown, and what's open, go with it
function followMove(from, to) {
  const f = albumName(from), moved = (p) => (sameName(p, f) ? to : inside(p, f) ? to + albumName(p).slice(f.length) : null);
  if (state.view === "album" && state.album && moved(state.album)) state.album = moved(state.album);
  for (const k of [...opened]) {
    if (k.startsWith("a:") && moved(k.slice(2))) { opened.delete(k); opened.add(`a:${moved(k.slice(2)).toLowerCase()}`); }
  }
  openTo(to);
  store.set("open", [...opened].slice(-500));
  const smart = state.albums.some((a) => a.query != null && sameName(a.name, from));
  treeNext = `${smart ? "s" : "a"}:${albumName(to).toLowerCase()}`;
}

async function moveAlbum(path, to) {
  try {
    const r = await api("/albums/move", { method: "POST", body: { path, to } });
    followMove(path, r.name);
    org.done(r, movedText(path, r));  // (with Undo; the albums and the view drawn again)
  } catch (e) { toast(e.message, true); }
}
const movedText = (path, r) => (parentName(path) === parentName(r.name) ? `Renamed ${leafName(path)} to ${leafName(r.name)}` : `Moved ${leafName(path)} ${parentName(r.name) ? `into ${parentName(r.name)}` : "to the top"}`)
  + (r.moved > 1 ? `, with the ${plural(r.moved - 1, "album")} inside it.` : ".");

async function renameParent(path) {
  const name = await askText(`Rename “${leafName(path)}”`, "Name", path, { ok: "Rename" });
  if (name && !sameName(name, path)) moveAlbum(path, name);
}

async function newAlbumIn(path) {
  const name = await askText(`New album in ${leafName(path)}`, "Name", "", { ok: "Create" });
  if (!name) return;
  try {
    const a = await api("/albums", { method: "POST", body: { name: `${path} / ${name}` } });
    openTo(a.name);
    await loadAlbums();
  } catch (e) { toast(e.message, true); }
}

function moveToDialog(path) {
  const names = [...new Set([...state.albums.map((a) => albumName(a.name)), ...state.albumGroups.map((g) => g.name)])]
    .filter((p) => !sameName(p, path) && !inside(p, path) && !sameName(p, parentName(path))).sort((x, y) => x.localeCompare(y, undefined, { sensitivity: "base" }));
  const pick = h("select", { "aria-label": "Into" }, parentName(path) ? h("option", { value: "" }, "The top (in no other album)") : null,
    names.map((p) => h("option", { value: p }, p)));
  if (!pick.options.length) return toast("There's no other album to put it in.");
  org.dialog(`Move ${leafName(path)}`, h("label.field-row", {}, h("span", {}, "Into"), pick), {
    submitLabel: "Move",
    submit: async () => {
      const to = pick.value ? `${pick.value} / ${leafName(path)}` : leafName(path);
      const r = await api("/albums/move", { method: "POST", body: { path, to } });
      followMove(path, r.name);
      org.done(r, movedText(path, r));
    },
  });
}

const albumPrivate = (path) => [privateItem("album", { name: path }, path, leafName(path))].filter(Boolean);

// right-click on a name that's only the parent of albums (an Eagle folder that held only folders, say)
function parentMenu(anchor, path) {
  menu(anchor, [
    { label: "Rename…", icon: "pen", onclick: () => renameParent(path) },
    { label: "New album inside…", icon: "plus", onclick: () => newAlbumIn(path) },
    { label: "Move to…", icon: "move", onclick: () => moveToDialog(path) },
    ...albumPrivate(path),
    null,
    { label: `Delete the ${plural(insideCount(path), "album")} inside`, icon: "remove", danger: true, onclick: () => deleteBranch(path) },
  ]);
}

let albumsAgain = null;
async function loadAlbums() {
  try {
    const d = await api("/albums");
    state.albums = d.albums;
    state.albumGroups = d.groups || [];
    if (state.view === "album" && ![...state.albums, ...state.albumGroups].some((a) => sameName(a.name, state.album))) {
      const same = state.albumId && state.albums.find((a) => a.id === state.albumId);  // (renamed under it: an Undo, say)
      if (same) { state.album = albumName(same.name); reload(false); } else pageCtx.gone("all");
    }
    renderSide();
    clearTimeout(albumsAgain);  // a smart album (or a parent's whole count) being counted again: its new count in a moment
    if ([...state.albums, ...state.albumGroups].some((a) => a.stale)) albumsAgain = setTimeout(loadAlbums, 1500);
  } catch {}
}

// right-click on a folder or album: its icon and colour (Eagle's), and what else can be done with it
function lookMenu(anchor, kind, it) {
  const set = async (body) => {
    try {
      await api(`/${kind === "folder" ? "folders" : "albums"}/${it.id}/look`, { method: "POST", body });
      await (kind === "folder" ? loadFolders() : loadAlbums());
    } catch (e) { toast(e.message, true); }
  };
  const colours = h("div.look-colors", { role: "group", "aria-label": "Colour" },
    h("button.look-color.none" + (it.color ? "" : ".on"), { type: "button", title: "No colour", "aria-label": "No colour", onclick: () => { closeMenu(); set({ color: null }); } }),
    LOOK_COLORS.map((c) => h("button.look-color" + (it.color === c ? ".on" : ""), { type: "button", style: { background: c }, "aria-label": `Colour ${c}`,
      onclick: () => { closeMenu(); set({ color: c }); } })));
  const name = kind === "folder" ? baseName(it.path) : it.name;
  menu(anchor, [
    { label: "Change icon…", icon: "smile", onclick: () => iconPicker(anchor, it, (icon) => set({ icon })) },
    { node: colours },
    null,
    ...(kind === "folder"
      ? [...(it.online ? [{ label: "New folder…", icon: "plus", onclick: () => newDir(it, "") }] : []),
        { label: "Look again", icon: "rescan", onclick: () => rescan(it) }, { label: "Show in Explorer", icon: "explorer", onclick: () => api(`/folders/${it.id}/reveal`, { method: "POST" }).catch((e) => toast(e.message, true)) },
        ...[privateItem("folder", { folder: it.id, rel: "" }, it.path, name)].filter(Boolean)]
      : [{ label: "Rename…", icon: "pen", onclick: () => renameAlbum(it) },
        it.query != null ? { label: "Edit rules…", icon: "filter", onclick: () => editSmart(it) } : null,
        it.query == null ? { label: "New album inside…", icon: "plus", onclick: () => newAlbumIn(albumName(it.name)) } : null,
        { label: "Move to…", icon: "move", onclick: () => moveToDialog(albumName(it.name)) }, ...(it.query == null ? albumPrivate(albumName(it.name)) : [])].filter(Boolean)),
    null,
    kind === "folder" ? { label: `Remove ${name} from the library`, icon: "remove", danger: true, onclick: () => removeFolder(it) }
      : { label: it.query != null ? "Delete the smart folder" : insideCount(it.name) ? "Delete just this album" : "Delete the album", icon: "remove", danger: true, onclick: () => deleteAlbum(it) },
    ...(kind === "album" && insideCount(it.name)
      ? [{ label: `Delete it and the ${plural(insideCount(it.name), "album")} inside`, icon: "remove", danger: true, onclick: () => deleteBranch(albumName(it.name)) }] : []),
  ]);
}

function iconPicker(anchor, it, pick) {
  const choose = (v) => { closeMenu(); pick(v); };
  const grid = h("div.look-grid", { role: "group", "aria-label": "Icons" }, LOOK_ICONS.map((n) => h("button.look-pick" + (it.icon === `svg:${n}` ? ".on" : ""),
    { type: "button", title: n, "aria-label": n, onclick: () => choose(`svg:${n}`) }, icon(n))));
  const nums = h("div.look-grid", { role: "group", "aria-label": "Numbers" }, Array.from({ length: 21 }, (_, n) => h("button.look-pick" + (it.icon === `n:${n}` ? ".on" : ""),
    { type: "button", "aria-label": `Number ${n}`, onclick: () => choose(`n:${n}`) }, h("span.look-num", {}, String(n)))));
  const emoji = h("input.look-emoji-in", { type: "text", maxLength: 8, placeholder: "🦊", "aria-label": "An emoji", value: (it.icon || "").startsWith("e:") ? it.icon.slice(2) : "",
    onkeydown: (e) => { e.stopPropagation(); if (e.key === "Enter" && emoji.value.trim()) choose(`e:${emoji.value.trim()}`); if (e.key === "Escape") closeMenu(); } });
  menu(anchor, [{ node: h("div.look-picker", {},
    h("div.menu-label", {}, "Icon"), grid,
    h("div.menu-label", {}, "Number"), nums,
    h("div.menu-label", {}, "Emoji"),
    h("div.row.tight", {}, emoji, h("button.btn.small", { type: "button", onclick: () => emoji.value.trim() && choose(`e:${emoji.value.trim()}`) }, "Use it"),
      h("span.spacer"), h("button.btn.small", { type: "button", onclick: () => choose(null) }, "Default"))) }], { cls: "look-menu" });
}

// smart folders (Edit Rules, smart.js): a new one, one changed, or a search kept as one (its one rule, to add to)
async function editSmart(a = null, rules = null) {
  const was = a && albumName(a.name);
  try {
    await editRules({ album: a, rules, albums: state.albums, done: async (saved) => {
      if (rules) clearSearch();
      if (was && !sameName(was, saved.name)) followMove(was, saved.name);
      await loadAlbums();
      if (!a) selectView("album", saved.name);
      else if (state.view === "album" && sameName(state.album, saved.name)) reload(true);
      toast(a ? `${leafName(saved.name)}: its rules are saved.` : `${leafName(saved.name)} keeps collecting what meets its rules.`);
    } });
  } catch (e) { toast(e.message, true); }
}

function saveSearch() {
  // (the chips and what's typed as two rules when there's an OR in it: in one, the OR would let its other side past the chips)
  const chips = state.chips.map(chipText).join(" "), typed = state.text.trim();
  const parts = /(^|[\s(])OR(?=[\s)]|$)/.test(typed) ? [chips, typed].filter(Boolean) : [queryString()].filter(Boolean);
  if (parts.length) editSmart(null, { match: "all", is: true, rules: parts.map((value) => ({ field: "search", op: "matches", value })) });
}

async function newAlbum() {
  for (let name = ""; ;) {  // (refused - too long, taken - it's asked again with the name as typed)
    name = await askText("New album", "Name", name, { ok: "Create" });
    if (!name) return;
    try {
      await api("/albums", { method: "POST", body: { name } });
      await loadAlbums();
      if (selCount()) org.albumDialog(selection(), selCount());
      return;
    } catch (e) { toast(e.message, true); }
  }
}

async function renameAlbum(a) {
  const name = await askText(`Rename “${a.name}”`, "Name", a.name, { ok: "Rename" });
  if (!name || name === a.name) return;
  try {
    const r = await api(`/albums/${a.id}`, { method: "POST", body: { name } });  // (the albums inside it go with it)
    followMove(a.name, r.name);
    org.done(r, movedText(a.name, { ...r, moved: 1 }));
  } catch (e) { toast(e.message, true); }
}

// (the smart folders whose rules look for one just deleted: they find something else from now on)
const stillBy = (r) => (r.smart?.length ? `. Still looked for by ${r.smart.slice(0, 4).join(", ")}${r.smart.length > 4 ? ` and ${r.smart.length - 4} more` : ""}` : "");

// an album goes (its files stay where they are): one History step, so the toast's Undo (or Ctrl+Z) brings it back
async function deleteAlbum(a) {
  const open = a.query == null && !!isPrivate("album", albumName(a.name));
  try {
    const r = await api(`/albums/${a.id}`, { method: "DELETE" });
    org.done(r, `Deleted the ${a.query != null ? "smart folder" : "album"} ${a.name}: its files stay where they are${stillBy(r)}${open ? ", and it doesn't keep them Private any more" : ""}.`);
  } catch (e) { toast(e.message, true); }
  loadAlbums();
}

// an album and the albums inside it, or (a name that's only their parent) those: one History step too
async function deleteBranch(path) {
  const ids = state.albums.filter((a) => sameName(a.name, path) || inside(a.name, path)).map((a) => a.id);
  if (!ids.length) return;
  try {
    const own = state.albums.some((a) => sameName(a.name, path));
    const r = await api("/albums/delete", { method: "POST", body: { ids, what: own ? `Deleted ${path} and the ${plural(ids.length - 1, "album")} inside it` : `Deleted the ${plural(ids.length, "album")} in ${path}` } });
    org.done(r, `Deleted ${plural(r.deleted, "album")} (${leafName(path)} and what's inside): their files stay where they are${stillBy(r)}.`);
  } catch (e) { toast(e.message, true); }
  loadAlbums();
}
const insideCount = (path) => state.albums.filter((a) => inside(a.name, path)).length;

// Tidy up: the albums holding exactly what one folder does (Eagle's folders, brought in as both), to delete in one go
async function tidyAlbums() {
  let mirrors;
  try { mirrors = (await api("/albums/mirrors")).mirrors; } catch (e) { toast(e.message, true); return; }
  if (!mirrors.length) return toast("No album only repeats a folder: each one holds something its folder doesn't.");
  const boxes = mirrors.map((m) => h("input", { type: "checkbox", checked: true, value: m.id }));
  const count = () => boxes.filter((b) => b.checked).length;
  const { go } = org.dialog("Tidy up albums", h("div", {},
    h("p.dialog-text", {}, `${plural(mirrors.length, "album")} hold exactly the pictures of a folder (with the folders inside it), so the folder has them anyway. Delete the ticked ones? The pictures stay where they are, and Undo brings the albums back.`),
    h("ul.tidy-list", {}, mirrors.map((m, i) => h("li", {}, h("label", {}, boxes[i],
      h("span.tl-name", { title: m.name }, m.name, h("span.tl-where", {}, `the same as ${m.folder}`
        + ({ 0: "", 1: " · the album inside it stays" }[insideCount(m.name)] ?? ` · the ${insideCount(m.name)} albums inside it stay`))), h("span.n", {}, m.n.toLocaleString())))))), {
    wide: true, danger: true, submitLabel: `Delete ${plural(mirrors.length, "album")}`,
    submit: async () => {
      const ids = boxes.filter((b) => b.checked).map((b) => Number(b.value));
      if (!ids.length) throw new Error("Tick the albums to delete.");
      const r = await api("/albums/delete", { method: "POST", body: { ids, what: `Tidied up ${plural(ids.length, "album")} that repeated a folder` } });
      org.done(r, `Deleted ${plural(r.deleted, "album")} that only repeated a folder.`);
      loadAlbums();
    },
  });
  for (const b of boxes) b.addEventListener("change", () => { go.textContent = `Delete ${plural(count(), "album")}`; go.disabled = !count(); });
}

const PAGES = new Set(["stats", "characters", "character", "review", "tags", "artists", "artist", "downloads", "recipes", "recipe", "duplicates", "history", "settings"]); // screens of their own, instead of the grid
const isPage = () => PAGES.has(state.view);
const PAGE_LABELS = { stats: "Statistics", characters: "Characters", character: "Character", review: "To review", tags: "Tags", artists: "Artists", artist: "Artist",
  downloads: "New downloads", recipes: "Recipes", recipe: "Recipe", duplicates: "Duplicates", history: "History", settings: "Settings" };
let pageRoot = null;  // (the container the page on show draws into: see selectView)
const pageCtx = { open: (chips) => jump(() => openFromStats(chips)), show: (view, id) => (id == null && ownList(view) ? goBack() : jump(() => selectView(view, id))),
  gone: (view) => { hopping = true; try { selectView(view); } finally { hopping = false; } showBack(); },  // (what the page was about is gone: its list, and no way back to it)
  refresh: () => loadCharacters(),
  counts: () => pollSoon(), folders: () => state.folders };

// ---------------------------------------------------------------- the way back
// Where you were, each time you go somewhere else: Alt+Left (or the mouse's back button) goes back there, to the picture you
// were on, the viewer open if it was. After a jump out of what you were looking at (a link in the details, Find similar, a bar
// in Statistics) there's a button for it too; choosing a place in the sidebar shows none.
const TRAIL_MAX = 50;
const trail = [];      // {view, folder, sub, album, albumId, arg, chips, text, seed, name, jump, at, focus, scroll}
let hopping = false;   // (a jump or a way back is under way: its own steps aren't noted)
const placeKey = () => JSON.stringify([state.view, state.folder, state.sub, state.album, state.arg, state.chips.map(chipText), state.text.trim()]);

function placeNow() {
  const open = viewing >= 0 && shown, tile = document.activeElement?.classList.contains("tile") ? Number(document.activeElement.dataset.i) : -1;
  return { view: state.view, folder: state.folder, sub: state.sub, album: state.album, albumId: state.albumId, arg: state.arg, chips: [...state.chips], text: state.text,
    seed: state.seed, name: open ? shown.name : isPage() ? PAGE_LABELS[state.view] : queryString() ? `${$("view-title").textContent}: ${[...state.chips.map((c) => c.label || c.value), state.text.trim()].filter(Boolean).join(" ")}` : $("view-title").textContent,
    at: open ? { id: shown.id, i: viewing, open: true } : isPage() ? null : topTile(), focus: open || tile < 0 ? null : itemAt(tile)?.id ?? null,
    scroll: isPage() ? $("stats").scrollTop : 0, card: isPage() ? document.activeElement?.closest?.(".c-card")?.dataset.id ?? null : null };
}
function leave(place, jump) {
  trail.push({ ...place, jump });
  if (trail.length > TRAIL_MAX) trail.shift();
  showBack();
}
// (Characters / Anya: the page says the way to its own list already, and that link goes back to where you were in it)
const ownList = (view) => LISTS[state.view] === view && trail[trail.length - 1]?.view === view;
const LISTS = { character: "characters", artist: "artists", recipe: "recipes" };
function showBack() {
  const to = trail[trail.length - 1], on = !!to?.jump, title = on ? `Back to ${to.name} (Alt+←)` : "";
  $("back").hidden = !on;
  $("back").title = title;
  $("stats").querySelector(":scope > .page-back")?.remove();
  if (on && isPage() && !ownList(to.view)) $("stats").prepend(h("button.link.page-back", { type: "button", title, onclick: goBack }, icon("back"), `Back to ${to.name}`));
}

// go somewhere from what's on show: `fn` changes the view, the search or both
function jump(fn) {
  const place = placeNow(), was = placeKey(), outer = hopping;
  hopping = true;
  try { closeViewer(); fn(); } finally { hopping = outer; }
  if (!hopping && placeKey() !== was) leave(place, true);
}

// a place that's gone since (its folder taken out, its album deleted) is passed over
function stillThere(p) {
  if (p.view === "folder") return state.folders.some((f) => f.id === p.folder);
  if (p.view !== "album") return true;
  if ([...state.albums, ...state.albumGroups].some((a) => sameName(a.name, p.album))) return true;
  const same = p.albumId && state.albums.find((a) => a.id === p.albumId);  // (renamed since)
  if (same) p.album = same.name;
  return !!same;
}

async function goBack() {
  if (!$("viewer").hidden) return closeViewer();  // (the viewer is in front of where you are: the grid first)
  let p = trail.pop();
  while (p && !stillThere(p)) p = trail.pop();
  if (!p) { showBack(); return; }
  clearTimeout(searchTimer);
  Object.assign(state, { chips: p.chips, text: p.text });
  $("q").value = p.text;
  renderChips();
  hopping = true;
  try { state.seed = p.seed; selectView(p.view, p.view === "folder" ? p.folder : p.view === "album" ? p.album : p.arg, p.sub); } finally { hopping = false; }
  showBack();
  if (isPage()) return scrollBack(pageRoot, p.scroll, p.card);
  // (new files can come in meanwhile, and the list is read again: still back to where you were)
  for (let gen = null, n = 0, key = placeKey(); gen !== state.gen; n++) {
    gen = state.gen;
    await state.ready;
    if (isPage() || placeKey() !== key || n > 9) return;
    if (gen === state.gen && p.at) await loadNear(p.at.i);
    if (isPage() || placeKey() !== key) return;
  }
  if (!$("viewer").hidden || !state.total) return;
  const at = p.at ? indexOfId(p.at.id) : -1;
  if (p.at?.open && at >= 0) return openViewer(at);
  if (p.at) {
    scroller.scrollTop = place(at >= 0 ? at : Math.min(p.at.i, state.total - 1), layout()).top + sizer.offsetTop - (at >= 0 ? p.at.off || 0 : 0);
    draw();
  }
  const i = p.focus !== null ? indexOfId(p.focus) : -1;
  if (i >= 0) focusTile(i);
}
// a page fills in as its answer comes: down to where it was once it's long enough
function scrollBack(root, top, card, tries = 30) {
  const box = $("stats"), on = card && root.querySelector(`.c-card[data-id="${CSS.escape(card)}"]`);
  if (pageRoot !== root || !tries || !(top || card)) return;
  if (box.scrollHeight - box.clientHeight < top || (card && !on)) { setTimeout(() => scrollBack(root, top, card, tries - 1), 100); return; }
  box.scrollTop = top;
  on?.focus({ preventScroll: true });
}
$("back").onclick = goBack;
addEventListener("mouseup", (e) => {  // the mouse's own back button
  if (e.button !== 3) return;
  e.preventDefault();
  if (!document.querySelector("dialog[open], .preview, .swipe, .cmp")) goBack();
});

function selectView(view, arg = null, sub = null) {
  const from = hopping ? null : placeNow(), was = placeKey();
  closeMenu();
  closeViewer();
  if (view === "random" && state.view === "random" && !hopping) state.seed = 1 + Math.floor(Math.random() * 1e9); // Random again: a new shuffle
  state.view = view;
  state.arg = PAGES.has(view) ? arg : null;
  state.folder = view === "folder" ? arg : null;
  state.character = view === "character" ? arg : null;
  state.album = view === "album" ? arg : null;
  state.albumId = view === "album" ? state.albums.find((a) => sameName(a.name, arg))?.id ?? null : null;
  state.sub = view === "folder" ? sub : null;  // (a subfolder of that folder: "Characters/Aurelia")
  if (view === "album" && arg) openTo(arg);
  clearSel();
  if (from && placeKey() !== was) leave(from, false);
  const page = isPage();
  document.querySelector(".toolbar").hidden = page;
  document.querySelector("main.main").classList.toggle("paged", page);
  $("side-show-page").hidden = !page || !$("app").classList.contains("side-hidden");
  scroller.hidden = page;
  $("stats").hidden = !page;
  renderSide();
  if (!page) return reload(true);
  $("empty").hidden = true;
  $("stats").scrollTop = 0;
  // each page draws into a container of its own: one still loading when you've gone on to another page draws
  // into a container no longer shown, never over the page you're on
  pageRoot = h("div.page-root");
  $("stats").replaceChildren(pageRoot);
  $("stats").setAttribute("aria-label", PAGE_LABELS[view] || "Page");
  showBack();
  if (view === "stats") renderStats(pageRoot, pageCtx);
  else if (view === "characters") renderCharacters(pageRoot, pageCtx);
  else if (view === "character") renderCharacter(pageRoot, arg, pageCtx);
  else if (view === "review") renderReview(pageRoot, pageCtx);
  else if (view === "tags") renderTags(pageRoot, pageCtx);
  else if (view === "artists") renderArtists(pageRoot, pageCtx);
  else if (view === "artist") renderArtist(pageRoot, arg, pageCtx);
  else if (view === "downloads") renderDownloads(pageRoot, pageCtx);
  else if (view === "recipes") renderRecipes(pageRoot, pageCtx);
  else if (view === "recipe") renderRecipe(pageRoot, arg, pageCtx);
  else if (view === "duplicates") org.renderDuplicates(pageRoot);
  else if (view === "history") org.renderHistory(pageRoot);
  else if (view === "settings") renderSettings(pageRoot, settingsCtx);
}

const settingsCtx = {
  setKinds: (kinds) => applyKinds(kinds),
  addFolder: async () => { await addFolder(); if (state.view === "settings") renderSettings(pageRoot, settingsCtx); },
  rescan: (f) => rescan(f),
  removeFolder: async (f) => { await removeFolder(f); renderSettings(pageRoot, settingsCtx); },
  show: (view) => jump(() => selectView(view)),
};

async function loadCharacters() {
  try {
    const d = await api("/characters");
    state.characters = d.characters;
    $("char-count").textContent = d.characters.length ? d.characters.length.toLocaleString() : "";
    $("review-count").textContent = d.review ? d.review.toLocaleString() : "";
    $("review-count").hidden = !d.review;
  } catch {}
}

// a bar on the Statistics screen: the library, searched for the files behind it
function openFromStats(chips) {
  const folder = chips.find((c) => c.key === "folder");
  const text = chips.filter((c) => c.key === "text").map((c) => c.value).join(" ");
  state.chips = chips.filter((c) => c.key !== "folder" && c.key !== "text");
  state.text = text;
  $("q").value = text;
  renderChips();
  selectView(folder ? "folder" : "all", folder ? Number(folder.value) : null);
}

const sortFor = () => (state.view === "random" ? "random" : state.view === "recent" ? "viewed" : state.view === "trash" ? "trashed" : state.sort);

function renderToolbar() {
  const f = state.folders.find((x) => x.id === state.folder);
  // a nested album or folder: what's around it first, dim and the first to give way, its own name always whole
  const path = state.view === "album" ? state.album.split(" / ") : f && state.sub ? [baseName(f.path), ...state.sub.split("/")] : null;
  if (path && path.length > 1 && !{ random: 1, recent: 1, trash: 1 }[state.view]) {
    $("view-title").replaceChildren(h("span.crumb", {}, `${path.slice(0, -1).join(" / ")} / `), h("span.leaf", {}, path[path.length - 1]));
  } else {
    $("view-title").textContent = { random: "Random", recent: "Recently viewed", trash: "Trash" }[state.view]
      || (state.view === "album" ? state.album : f ? baseName(f.path) : "All");
  }
  $("view-title").title = f ? (state.sub ? `${f.path}\\${state.sub.replaceAll("/", "\\")}` : f.path) : state.view === "album" ? state.album : "";
  $("empty-trash").hidden = state.view !== "trash" || !state.total;
  $("shuffle").hidden = state.view !== "random";
  $("save-search").hidden = !queryString();
  // the View button says what's not the default, so a filter is never hidden in a menu
  const sorted = ["random", "recent", "trash"].includes(state.view) || state.sort === "newest" ? "" : SORT_NAMES[state.sort];
  const kind = state.kind ? KIND_NAMES[state.kind] : "";
  $("view-label").textContent = [kind, sorted].filter(Boolean).join(" · ") || "View";
  $("view-btn").classList.toggle("set", !!(kind || sorted));
}

function setSide(hidden) {
  const at = document.activeElement;
  const lost = !!at?.closest?.(hidden ? "#side" : "#side-show, #side-show-page");
  $("app").classList.toggle("side-hidden", hidden);
  $("side-show").hidden = !hidden;
  $("side-show-page").hidden = !hidden || !isPage();  // (the toolbar's hidden on a screen of its own)
  store.set("sideHidden", hidden);
  requestAnimationFrame(() => { draw(); if (!$("viewer").hidden) vApply(); });
  // B4: the focus doesn't go with the half that went away: onto the button that brings it back, or the one that hides it
  if (lost) (!$("viewer").hidden ? $("v-media") : !hidden ? $("side-hide") : isPage() ? $("side-show-page") : $("side-show")).focus({ preventScroll: true });
}

async function addFolder() {
  let path = "";
  try {
    path = (await api("/folders/pick", { method: "POST" })).path;
  } catch (e) {
    if (e.status !== 501) return toast(e.message, true);
    path = (await askText("Add a folder", "Its full path", "", { ok: "Add", placeholder: "D:\\ComfyUI\\output" })) || "";
  }
  if (!path) return;
  try {
    const { folder } = await api("/folders", { method: "POST", body: { path } });
    toast(`Added ${baseName(folder.path)}: indexing it now.`);
    await loadFolders();
    reload(false);
    pollSoon();
  } catch (e) {
    toast(e.message, true);
  }
}

async function rescan(f) {
  await api(`/folders/${f.id}/scan`, { method: "POST" }).catch((e) => toast(e.message, true));
  pollSoon();
}

async function removeFolder(f) {
  if (!await ask(`Remove ${baseName(f.path)} from the library?`, `Only the Gallery's index of it goes (and its ratings, tags and albums): the folder and its files stay exactly where they are.`, { ok: "Remove", danger: true })) return;
  await api(`/folders/${f.id}`, { method: "DELETE" }).catch((e) => toast(e.message, true));
  await loadFolders();
  reload(true);
}

// ---------------------------------------------------------------- the grid
const scroller = $("scroll"), sizer = $("sizer");
const tiles = new Map(); // index -> element
const heads = new Map(); // group index -> element

let lastLayout = null;
// a caption under each tile when the name or the info line is shown
const captionHeight = () => (state.show.name || state.show.info ? 8 + (state.show.name ? 18 : 0) + (state.show.info ? 16 : 0) : 0);

function layout() {
  const gap = 8;
  const width = sizer.clientWidth;
  const cols = Math.max(1, Math.floor((width + gap) / (state.tile + gap)));
  const size = Math.floor((width - gap * (cols - 1)) / cols);
  const cap = captionHeight();
  const tileH = size + cap, row = tileH + gap;
  // day headings only while they add up to what's listed (mid-index they can lag behind: plain until the next refresh)
  const counted = state.groups.reduce((s, g) => s + g.n, 0);
  const daily = state.groups.length && counted === state.total ? state.groups : null;
  const water = state.layout === "waterfall" && !!state.shapes && state.shapes.length === state.total;
  const L0 = lastLayout;
  if (L0 && L0.width === width && L0.tile === state.tile && L0.cap === cap && L0.water === water && L0.daily === daily
      && L0.total === state.total && L0.shapes === state.shapes) return L0;
  const groups = daily || [{ label: null, n: state.total, start: 0 }];
  let y = 0;
  for (const g of groups) {
    g.top = y;
    g.head = g.label ? HEAD : 4;
    if (water) {
      // each file goes under the shortest column: tops only ever grow, so the visible ones are found by bisection
      const colH = new Float64Array(cols);
      g.wt = new Float32Array(g.n); g.wc = new Uint16Array(g.n); g.wh = new Float32Array(g.n);
      for (let j = 0; j < g.n; j++) {
        let c = 0;
        for (let k = 1; k < cols; k++) if (colH[k] < colH[c]) c = k;
        const hh = Math.round((size * state.shapes[g.start + j]) / 100) + cap;
        g.wt[j] = colH[c]; g.wc[j] = c; g.wh[j] = hh;
        colH[c] += hh + gap;
      }
      g.body = Math.max(0, Math.max(...colH) - gap);
    } else {
      g.rows = Math.ceil(g.n / cols);
      g.body = Math.max(0, g.rows * row - gap);
    }
    y += g.head + g.body + (g.label ? GROUP_GAP : 0);
  }
  lastLayout = { gap, cols, size, cap, tileH, row, groups, height: y, water, maxH: size * 3 + cap, width, tile: state.tile, daily, total: state.total, shapes: state.shapes };
  return lastLayout;
}

// where tile i sits: its group, row and column
function place(i, L = layout()) {
  let lo = 0, hi = L.groups.length - 1;
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (L.groups[mid].start <= i) lo = mid; else hi = mid - 1; }
  const g = L.groups[lo], j = i - g.start;
  if (L.water) return { g, gi: lo, j, c: g.wc[j], top: g.top + g.head + g.wt[j], left: g.wc[j] * (L.size + L.gap), h: g.wh[j] };
  const r = Math.floor(j / L.cols), c = j % L.cols;
  return { g, gi: lo, j, r, c, top: g.top + g.head + r * L.row, left: c * (L.size + L.gap), h: L.tileH };
}

// what the grid is grouped by besides the day (None: by day, or no headings for a sort that isn't by date)
const GROUP_NAMES = { day: "Day", model: "Checkpoint", lora: "LoRA", character: "Character", folder: "Folder" };
const NO_GROUP = { model: "No checkpoint", lora: "No LoRA", character: "No one", folder: "" };
const GROUP_CHIP = { model: "model", lora: "lora", character: "character" };  // a heading's click: only that group
const grouping = () => (state.group !== "day" && GROUP_NAMES[state.group] && !["trash", "recent"].includes(state.view) ? state.group : null);

// Stack batches is on, and this view is one it works in: a folder or everything, with no search (in a search every
// file of a batch that matches is shown; an album may hold only some of one)
const stacking = () => state.stack && has("ai") && ["all", "folder"].includes(state.view) && !queryString();

function query(path, offset) {
  const q = new URLSearchParams(offset == null ? {} : { offset, limit: PAGE });
  q.set("sort", sortFor());
  if (grouping()) q.set("group", grouping());
  if (stacking()) q.set("stack", "1");
  if (state.view === "random") q.set("seed", state.seed);
  if (state.folder) q.set("folder", state.folder);
  if (state.kind) q.set("kind", state.kind);
  const text = viewQuery();
  if (text) q.set("q", text);
  return `${path}?${q}`;
}

// the search, plus what the view itself filters by (an album)
const viewFilter = () => [state.view === "album" ? `album:${quote(state.album)}` : "", state.sub ? `path:${quote(state.sub)}` : ""];
const viewQuery = () => allOf(...viewFilter(), ...state.chips.map(chipText), state.text);

function loadPage(p) {
  if (state.pages.has(p)) return Promise.resolve();
  if (state.loading.has(p)) return state.loading.get(p);
  const run = fetchPage(p);
  state.loading.set(p, run);
  return run;
}

async function fetchPage(p) {
  const gen = state.gen;
  try {
    const res = await api(query("/files", p * PAGE));
    if (gen !== state.gen) return; // the view changed while this was on its way
    state.pages.set(p, res.items);
    state.maxId = Math.max(state.maxId, res.max_id || 0);
    state.unclear = res.unclear || [];
    if (res.total !== state.total) { state.total = res.total; showCount(); if (state.groups.length) loadDays(); }
    draw();
  } catch (e) {
    if (p === 0 && gen === state.gen && !state.pages.size && !state.shownPages) return cantShow(e);
    toast(e.message, true);
  } finally {
    if (gen === state.gen) state.loading.delete(p);
  }
}

// a view with nothing in it yet that couldn't be fetched: said in its place, with Try again
function cantShow(e) {
  const box = h("div");
  Object.assign(state, { total: 0, groups: [], lost: true });
  $("count").textContent = "";
  delete $("empty").dataset.shows;
  $("empty").replaceChildren(box);
  $("empty").hidden = false;
  cantLoad(box, e, () => reload(true));
}

async function loadShapes() {
  if (state.layout !== "waterfall") { state.shapes = null; return; }
  const gen = state.gen;
  try {
    const { shapes } = await api(query("/shapes"));
    if (gen !== state.gen) return;
    state.shapes = shapes;
    draw();
  } catch {
    state.shapes = null;
  }
}

async function loadDays() {
  const gen = state.gen;
  const by = grouping();
  if (by) {  // (grouped by what made each file, or its folder: the headings come from the groups)
    try {
      const { groups } = await api(query("/groups"));
      if (gen !== state.gen) return;
      let start = 0;
      state.groups = groups.map((g) => {
        const out = { label: g.label ?? (NO_GROUP[by] || "—"), key: g.key, chip: g.key != null && GROUP_CHIP[by] ? [GROUP_CHIP[by], g.key] : null, n: g.n, start };
        start += g.n;
        return out;
      });
      for (const el of heads.values()) el.remove();
      heads.clear();
      draw();
    } catch { state.groups = []; }
    return;
  }
  if (!["newest", "oldest"].includes(sortFor())) { state.groups = []; return; }
  try {
    const { days } = await api(query("/days"));
    if (gen !== state.gen) return;
    let start = 0;
    state.groups = days.map((d) => { const g = { label: dayLabel(d.day), day: d.day, n: d.n, start }; start += d.n; return g; });
    for (const el of heads.values()) el.remove(); // headings are new; tiles just move (draw places them)
    heads.clear();
    draw();
  } catch {
    state.groups = [];
  }
}

// during a refresh the pages on screen still answer (a click on a tile opens that tile), until the new ones are in
const itemAt = (i) => (state.pages.get(Math.floor(i / PAGE)) ?? state.shownPages?.get(Math.floor(i / PAGE)))?.[i % PAGE];

// (a refresh that starts while another is on its way: the pages that one hasn't got yet still answer too, or a key pressed
// on a tile just then would find nothing there)
const onScreen = () => new Map([...(state.shownPages || []), ...state.pages]);

// had: the thumbnail the tile showed before, when this is that tile drawn again
function tileFor(item, had = null) {
  const el = h("button.tile" + (isSelected(item) ? ".picked" : ""), { type: "button", onclick: (e) => tileClick(e, item.__i), onfocus: () => { state.focus = item.__i; },
    oncontextmenu: (e) => tileMenu(e, item),
    draggable: "true", ondragstart: (e) => dragOutFiles(e, isSelected(item) && selCount() ? selection() : [item.id], isSelected(item) ? selCount() : 1, item),
    "aria-label": item.name, "aria-description": tileFacts(item) || null, role: "option", "aria-selected": String(isSelected(item)), "aria-setsize": state.total, "aria-posinset": item.__i + 1 });
  el.append(h("span.t-pick", { "aria-hidden": "true", title: "Select (Ctrl+click)",
    onclick: (e) => { e.stopPropagation(); toggleSel(item.__i); } }, icon("check")));
  if (item.thumb < 0) {
    el.append(h("div.ph", {}, item.thumb === -2 ? `${item.name}\n\nVideo posters need ffmpeg` : item.thumb === -3 ? `${item.name}\n\nOver 400 megapixels: too big to show here` : item.name));
  } else {
    // the same thumbnail as the tile drawn before this one (its marks or the selection changed): it moves over, already
    // shown, so nothing flashes; else a new one fades in over the picture's main colour (app.css)
    const src = media("thumb", item.id) + thumbSize() + (item.v ? `&v=${item.v}` : "");  // (v: an edited picture's new thumbnail, not the cached one)
    const again = had?.getAttribute("src") === src;
    const img = again ? had : h("img", { alt: "", decoding: "async", draggable: false });
    if (item.tone && !again) el.style.setProperty("--tone", item.tone);
    img.onload = () => { img.classList.add("on"); el.classList.add("lit"); };
    img.onerror = () => { img.remove(); el.style.removeProperty("--tone"); el.prepend(h("div.ph", {}, item.name)); };
    if (again) el.classList.add("lit");
    else img.src = src;
    el.append(img);
  }
  if (item.stack) {
    el.append(h("span.t-stack", { role: "button", title: `A batch of ${item.stack}: show them all`, "aria-label": `A batch of ${item.stack}: show them all`,
      onclick: (e) => { e.stopPropagation(); showBatch(item.id, item.stack); } }, icon("copy"), String(item.stack)));
    el.classList.add("stacked");
  }
  if (item.kind === "video") el.append(h("span.badge", {}, icon("play"), fmtDur(item.duration)));
  else if (item.motion) el.append(h("span.badge.live", { title: "A Live Photo" }, "LIVE"));
  if (item.kind === "video" && item.duration) scrub(el, item);
  else if (item.kind === "video" ? playable(item) : item.motion) hoverPlay(el, item);
  if (item.model) peek(el, item);
  const sh = state.show;
  const ext = (item.name.split(".").pop() || "").toUpperCase();
  el.append(h("span.t-tr", {}, sh.ext && ext ? h("span.t-ext", {}, ext) : null,
    sh.badges && item.flag === 1 ? h("span.t-flag", { title: "Picked" }, icon("flag")) : null,
    sh.badges && item.favorite ? h("span.t-fav", { title: "Favourite" }, icon("heart")) : null));
  if (item.flag === -1) el.classList.add("rejected");
  if (sh.badges && item.rating) el.append(h("span.t-rating", { title: `Rated ${item.rating}` }, stars(item.rating, { size: 10 })));
  if (sh.made && item.color) el.append(h("span.t-fam", { style: { background: item.color }, title: item.family || "" }));
  if (sh.name || sh.info) {
    el.classList.add("capped");
    el.append(h("span.t-cap", {}, sh.name ? h("span.c1", {}, midName(item.name)) : null, sh.info ? h("span.c2", {}, infoLine(item, ext)) : null));
  }
  const made = [item.model, item.lora ? `${item.lora}${item.lora_strength != null ? ` ${fmtNum(item.lora_strength)}` : ""}${item.loras > 1 ? ` +${item.loras - 1}` : ""}` : null].filter(Boolean);
  el.append(h("span.name", {}, h("span.n1", {}, midName(item.name)), sh.made && made.length ? h("span.n2", {}, made.join(" · ")) : null));
  el.title = `${item.name}\n${item.width && item.height ? `${item.width} × ${item.height} · ` : ""}${fmtSize(item.size)} · ${fmtDate(item.shot || item.mtime)}`;
  return el;
}

// what a tile says to a screen reader after its name: what its badges show
function tileFacts(item) {
  return [item.kind === "video" ? `video, ${fmtDur(item.duration)}` : item.motion ? "Live Photo" : "",
    item.rating ? plural(item.rating, "star") : "", item.favorite ? "favourite" : "", item.model || ""].filter(Boolean).join(", ");
}

const tileKey = (item) => `${item.id}:${item.v}:${item.thumb}:${item.rating}:${item.favorite}:${item.flag || 0}:${isSelected(item) ? 1 : 0}:${thumbSize()}:${item.stack || 0}`;

// Quality: thumbnails as sharp as the tile (made as they're asked for); Speed: the ones made ahead
function thumbSize() {
  if (state.quality !== "quality") return "";
  const need = (lastLayout?.size || state.tile) * (window.devicePixelRatio || 1);
  return need > 300 ? `&s=${need > 560 ? 768 : 512}` : "";
}

function infoLine(item, ext) {
  const k = state.show.infoKind;
  if (k === "size") return fmtSize(item.size);
  if (k === "date") return fmtDate(item.shot || item.mtime);
  if (k === "model") return item.model || "No checkpoint recorded";
  if (k === "type") return item.kind === "video" ? `${ext} video` : `${ext} image`;
  return item.width && item.height ? `${item.width} × ${item.height}` : "";
}

// ---------------------------------------------------------------- the selection
const isSelected = (item) => state.selAll || state.sel.has(item.id);
const selCount = () => (state.selAll ? Math.min(state.total, SEL_MAX) : state.sel.size);
const viewSel = () => ({ sort: sortFor(), folder: state.folder, kind: state.kind, q: viewQuery(), seed: state.seed, stacked: stacking() || undefined });
const selection = () => (state.selAll ? { view: { ...viewSel(), upto: state.selUpto || undefined } } : [...state.sel]);

// files that left the view (rejected while it shows the unflagged, say) leave the selection too: what's done next is
// only ever done to files the grid still has
async function pruneSel(gen) {
  const ids = [...state.sel];
  if (state.selAll || ids.every((id) => indexOfId(id) >= 0)) return;
  const still = await api("/select", { method: "POST", body: { selection: { view: viewSel(), ids } } }).catch(() => null);
  if (!still || gen !== state.gen || state.selAll) return;
  const keep = new Set(still.ids), gone = ids.filter((id) => !keep.has(id));
  if (!gone.length) return;
  for (const id of gone) state.sel.delete(id);
  selChanged();
}

function tileClick(e, i) {
  if (e.shiftKey && state.anchor >= 0) return rangeSel(state.anchor, i);
  if (e.ctrlKey || e.metaKey || selCount()) return toggleSel(i); // while some are selected, a click picks
  openViewer(i);
}

async function toggleSel(i) {
  const item = itemAt(i);
  if (!item) return;
  if (state.selAll) { // from "everything" to everything but this one: the whole list, from the Gallery
    try {
      const { ids } = await api("/select", { method: "POST", body: { selection: selection() } });
      state.selAll = false;
      for (const id of ids) state.sel.add(id);
    } catch (e) { return toast(e.message, true); }
  }
  if (state.sel.has(item.id)) state.sel.delete(item.id);
  else state.sel.add(item.id);
  state.anchor = i;
  selChanged();
}

async function rangeSel(a, b) {
  const [lo, hi] = a < b ? [a, b] : [b, a];
  for (let p = Math.floor(lo / PAGE); p <= Math.floor(hi / PAGE); p++) await loadPage(p);
  for (let i = lo; i <= hi; i++) { const it = itemAt(i); if (it) state.sel.add(it.id); }
  selChanged();
}

function selectAll() {
  state.selUpto = state.maxId; // files that arrive later aren't in it
  state.selAll = true;
  state.sel.clear();
  selChanged();
}

function clearSel() {
  if (!state.sel.size && !state.selAll) return;
  state.sel.clear();
  state.selAll = false;
  state.anchor = -1;
  selChanged();
}

function selChanged() {
  draw();
  const n = selCount();
  const bar = $("selbar");
  const had = !n && !bar.hidden && bar.contains(document.activeElement);
  bar.hidden = !n;
  if (had) { const i = Math.min(state.focus, state.total - 1); if (i >= 0) focusTile(i); else $("scroll").focus({ preventScroll: true }); }
  document.querySelector(".statusbar").hidden = !!n;
  $("app").classList.toggle("picking", !!n);
  if (!n) return;
  const sel = selection();
  const trash = state.view === "trash";
  const rateBtn = h("button.btn", { type: "button", "aria-haspopup": "menu", onclick: (e) => menu(e.currentTarget, [
    ...[5, 4, 3, 2, 1].map((r) => ({ node: h("button.menu-item", { type: "button", role: "menuitem", "aria-label": `Rate ${r}`,
      onclick: () => bulk("rate", r) }, stars(r, { size: 12 }), h("kbd", {}, String(r))) })),
    null, { label: "Clear the rating", icon: "remove", hint: "0", onclick: () => bulk("rate", 0) }]) }, icon("star"), "Rate");
  const moreBtn = h("button.icon-btn", { type: "button", "aria-haspopup": "menu", "aria-label": "More", title: "More", onclick: (e) => menu(e.currentTarget, [
    { label: "Move…", icon: "move", onclick: () => org.moveDialog(sel, n, state.folders, { at: state.folder, after: clearSel }) },
    { label: "Export…", icon: "save", onclick: () => org.exportDialog(sel, n) },
    has("ai") ? { label: "Run through a workflow…", icon: "play", onclick: () => org.runDialog(sel) } : null,
    { label: "Send to Eagle…", icon: "send", onclick: () => org.sendToEagle(sel, n) },
    lib.recipes != null ? { label: n > 1 ? "Save as recipes" : "Save as recipe", icon: "save", onclick: () => saveAsRecipes(sel, n, pageCtx) } : null,
    has("illustrations") ? { label: "Set the artist…", icon: "person", onclick: () => org.artistDialog(sel, n) } : null,
    null,
    { label: "Take out of favourites", icon: "heart", onclick: () => bulk("favorite", false) },
    state.view === "album" ? null : { label: "Take out of an album…", icon: "album", onclick: () => org.albumDialog(sel, n, { remove: "" }) },
    { label: "Rename…", icon: "pen", onclick: () => org.renameDialog(sel, n, { pattern: has("illustrations") ? "{artist}_{date}_{n}" : aiOnly() ? "{model}_{seed}" : "{date}_{n}" }) },
  ].filter((x, i, a) => x !== null || (i > 0 && a[i - 1] !== null))) }, icon("more"));
  bar.replaceChildren(
    h("span.sel-n", {}, state.selAll ? (n < state.total ? `The first ${n.toLocaleString()} of ${state.total.toLocaleString()} selected` : `All ${n.toLocaleString()} selected`) : `${n.toLocaleString()} selected`),
    !state.selAll && n < state.total ? h("button.link", { type: "button", onclick: selectAll }, `Select all ${state.total.toLocaleString()}`) : null,
    h("span.spacer"),
    ...(trash ? [
      h("button.btn", { type: "button", onclick: async () => { await org.restoreFiles(sel); clearSel(); } }, icon("restore"), "Put back"),
      h("button.btn.danger", { type: "button", onclick: async () => { await org.emptyTrash(sel, n); clearSel(); } }, icon("trash"), "Empty these"),
    ] : [
      canCompare() ? h("button.btn", { type: "button", title: "Side by side, zoomed together, with what made each different (C)", onclick: compareSelected }, icon("grid"), "Compare") : null,
      rateBtn,
      h("button.btn", { type: "button", onclick: () => bulk("favorite", true), title: "Favourite (F)" }, icon("heart"), "Favourite"),
      h("button.btn", { type: "button", onclick: () => org.tagDialog(sel, n) }, icon("tag"), "Tag…"),
      plainAlbum() ? h("button.btn", { type: "button", onclick: () => bulkAlbumOut() }, icon("album"), "Take out")
        : h("button.btn", { type: "button", onclick: () => org.albumDialog(sel, n) }, icon("album"), "Album…"),
      h("button.btn", { type: "button", title: `Add these to a ${who(false, false)}`, onclick: () => org.characterDialog(sel, n,
        { characters: state.characters || [], label: who(false), onDone: loadCharacters }) }, icon("person"), `${who(false)}…`),
      moreBtn,
      h("span.bar-sep", { "aria-hidden": "true" }),
      h("button.btn.danger", { type: "button", title: "Move to the Trash (Delete); Ctrl+Z undoes it", onclick: async () => { if (await org.trashFiles(sel)) clearSel(); } }, icon("trash"), "Delete"),
    ]),
    h("button.icon-btn", { type: "button", "aria-label": "Clear the selection", title: "Clear the selection (Esc)", onclick: clearSel }, icon("remove")));
}

// Compare (compare.js): two to eight picked ones (not a whole view selected as one)
const canCompare = () => !state.selAll && state.sel.size >= 2 && state.sel.size <= 8 && state.view !== "trash";
function compareSelected() {
  if (!canCompare()) return toast("Pick two to eight pictures to compare.", true);
  openCompare([...state.sel], {
    trash: (ids) => org.trashFiles(ids),
    select: (ids) => { state.sel = new Set(ids); state.selAll = false; selChanged(); },
    changed: () => reload(false),
  });
}

// right-click on a tile (or the menu key, Shift+F10): what can be done with it, or with the selection it's in. One that
// isn't selected is picked first, on its own, as Explorer does
function tileMenu(e, item) {
  e.preventDefault();
  const just = !isSelected(item);
  if (just) {
    state.sel.clear();
    state.selAll = false;
    state.sel.add(item.id);
    state.anchor = item.__i;
    selChanged();
  }
  const n = selCount(), sel = selection(), one = n === 1;
  const anchor = tiles.get(item.__i) || e.currentTarget;
  const at = e.clientX || e.clientY ? { x: e.clientX, y: e.clientY } : null;  // (from the keyboard: under the tile)
  const look = (chips) => { clearSearch(); for (const [k, v] of chips) addChip(k, v); $("q").focus(); };  // (the search it became, in front)
  const items = state.view === "trash" ? [
    { label: "Put back", icon: "restore", onclick: async () => { await org.restoreFiles(sel); clearSel(); } },
    { label: n === 1 ? "Empty this one" : "Empty these", icon: "trash", danger: true, onclick: async () => { await org.emptyTrash(sel, n); clearSel(); } },
  ] : [
    one ? { label: "Open", icon: "image", hint: "Enter", onclick: () => openViewer(item.__i) } : null,
    canCompare() ? { label: "Compare", icon: "grid", hint: "C", onclick: compareSelected } : null,
    one && item.meta === 1 ? { label: "Open in ComfyUI", icon: "play", onclick: () => openInComfy(item) } : null,
    one ? { label: "Show in Explorer", icon: "explorer", onclick: () => reveal(item) } : null,
    lastStatus?.clipboard ? { label: "Copy", icon: "copy", hint: "Ctrl+C", onclick: () => copyOut(sel) } : null,
    one && lastStatus?.clipboard && item.kind !== "video" ? { label: "Copy as an image", icon: "copy", onclick: () => copyOut(sel, "image") } : null,
    one && state.view !== "trash" ? { label: "Find similar", icon: "search", hint: "S", onclick: () => findSimilar(item) } : null,
    one && item.model ? { label: "More like this", icon: "filter", onclick: () => look([["model", item.model], ...(item.lora ? [["lora", item.lora]] : [])]) } : null,
    one && item.meta === 1 ? { label: "Same seed", icon: "filter", onclick: async () => {
      const seed = (await api(`/file/${item.id}/info`).catch(() => null))?.generation?.seed;
      if (seed == null) toast("No seed is recorded in this file.", true); else look([["seed", String(seed)]]);
    } } : null,
    null,
    one && item.favorite ? { label: "Take out of favourites", icon: "heart", hint: "F", onclick: () => bulk("favorite", false) }
      : { label: "Favourite", icon: "heart", hint: "F", onclick: () => bulk("favorite", true) },
    one && item.flag === 1 ? { label: "Unpick", icon: "flag", onclick: () => bulk("flag", 0) } : { label: "Pick", icon: "flag", onclick: () => bulk("flag", 1) },
    one && item.flag === -1 ? { label: "Unreject", icon: "reject", onclick: () => bulk("flag", 0) } : { label: "Reject", icon: "reject", onclick: () => bulk("flag", -1) },
    { label: "Tag…", icon: "tag", onclick: () => org.tagDialog(sel, n) },
    { label: "Add to an album…", icon: "album", onclick: () => org.albumDialog(sel, n) },
    { label: "Move…", icon: "move", onclick: () => org.moveDialog(sel, n, state.folders, { at: state.folder, after: clearSel }) },
    { label: "Export…", icon: "save", onclick: () => org.exportDialog(sel, n) },
    has("ai") && !(one && item.kind === "video") ? { label: "Run through a workflow…", icon: "play", onclick: () => org.runDialog(sel) } : null,
    null,
    { label: "Delete", icon: "trash", hint: "Del", danger: true, onclick: async () => { if (await org.trashFiles(sel)) clearSel(); } },
  ];
  menu(anchor, items.filter((x, i, a) => x !== null || (i > 0 && a[i - 1] !== null)), { at,
    onclose: () => { if (just) setTimeout(() => { if (selCount() === 1 && state.sel.has(item.id)) clearSel(); }, 0); } });  // (after the item chosen ran)
}
// Shift+F10 on a tile: its menu, as the menu key opens it
$("sizer").addEventListener("keydown", (e) => {
  if (e.shiftKey && e.key === "F10" && e.target.closest(".tile")) { e.preventDefault(); e.target.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true })); }
});

// the album shown is one you put files in, with no albums inside it (so Take out takes them out of what's shown)
const plainAlbum = () => state.view === "album" && state.albums.some((a) => sameName(a.name, state.album) && a.query == null)
  && !state.albumGroups.some((g) => sameName(g.name, state.album));

async function bulk(action, value) {
  try {
    const r = await api("/ops/bulk", { method: "POST", body: { selection: selection(), action, value } });
    org.done(r, action === "flag" ? (value === 1 ? `Picked ${plural(r.count, "file")}.` : value === -1 ? `Rejected ${plural(r.count, "file")}.` : `Cleared the flag of ${plural(r.count, "file")}.`)
      : action === "rate" ? (value ? `Rated ${plural(r.count, "file")} ${value}.` : `Cleared ${plural(r.count, "rating")}.`) : value ? `${plural(r.count, "file")} marked as favourite${r.count === 1 ? "" : "s"}.` : `${plural(r.count, "file")} taken out of the favourites.`);
  } catch (e) { toast(e.message, true); }
}

async function bulkAlbumOut() {
  try {
    const r = await api("/ops/bulk", { method: "POST", body: { selection: selection(), action: "unalbum", value: state.album } });
    org.done(r, `Took ${plural(r.count, "file")} out of ${state.album}.`);
    clearSel();
  } catch (e) { toast(e.message, true); }
}

// after anything that changed files: the counts, the lists and the grid. A page you act on draws itself again; after an Undo
// (undone), which may be of something done elsewhere, it's drawn again here
org.onChange(async (undone = false) => {
  await Promise.all([loadFolders(), loadAlbums(), loadCharacters()]);
  if (!isPage()) await reload(false);
  else if (state.view === "history") org.renderHistory(pageRoot);
  else if (state.view === "downloads") renderDownloads(pageRoot, pageCtx);  // (filed, or a filing undone)
  else if (state.view === "tags") renderTags(pageRoot, pageCtx);
  else if (state.view === "artists") renderArtists(pageRoot, pageCtx);  // (one deleted, or brought back)
  else if (state.view === "settings" && $("viewer").hidden && privateNow().shown !== hadPrivate) renderSettings(pageRoot, settingsCtx);  // (what's Private shown: its list)
  else if (undone) {
    if (state.view === "duplicates") org.renderDuplicates(pageRoot);
    else if (state.view === "review") renderReview(pageRoot, pageCtx);
    else if (state.view === "characters") renderCharacters(pageRoot, pageCtx);
    else if (state.view === "character") renderCharacter(pageRoot, state.arg, pageCtx);
    else if (state.view === "artist") renderArtist(pageRoot, state.arg, pageCtx);
    else if (state.view === "stats") renderStats(pageRoot, pageCtx);
  }
  hadPrivate = privateNow().shown;
  pollSoon();
  if (!$("viewer").hidden) refreshViewer();
});
let hadPrivate = false;
// something made Private, out of sight at once: off what's on show, and out of the way back
setUpPrivate({ away: () => {
  if (state.view === "settings" || state.view === "tags") { trail.length = 0; showBack(); return; }
  clearSearch();
  pageCtx.gone("all");
  trail.length = 0;
  showBack();
} });

function draw() {
  const L = layout();
  const { gap, cols, size, row, groups, height } = L;
  sizer.style.height = `${height}px`;
  sizer.style.setProperty("--cap", `${L.cap}px`);
  const top = scroller.scrollTop - sizer.offsetTop, view = scroller.clientHeight;
  const lo = top - row * 2, hi = top + view + row * 2;
  const want = new Set(), wantHeads = new Set();
  const put = (i, left, y, w, hh) => {
    want.add(i);
    const item = itemAt(i);
    if (!item) { loadPage(Math.floor(i / PAGE)); return; }
    let el = tiles.get(i);
    if (!el || el.dataset.key !== tileKey(item)) {
      const hadFocus = el && document.activeElement === el;
      const seen = el?.dataset.key.split(":")[0] === String(item.id) ? el.querySelector("img.on") : null;  // (the same file, its marks changed)
      el?.remove();
      item.__i = i;
      el = tileFor(item, seen);
      el.dataset.key = tileKey(item);
      sizer.append(el);
      tiles.set(i, el);
      if (hadFocus) el.focus({ preventScroll: true });
    }
    el.dataset.i = i;
    el.tabIndex = i === Math.max(0, state.focus) ? 0 : -1; // one tab stop for the grid; arrows move within it
    const pos = `${w},${hh},${left},${y}`;
    if (el.dataset.pos === pos) return;
    el.dataset.pos = pos;
    Object.assign(el.style, { width: `${w}px`, height: `${hh}px`, left: `${left}px`, top: `${y}px` });
  };
  groups.forEach((g, gi) => {
    if (g.top + g.head + g.body < lo || g.top > hi) return;
    if (g.label) {
      wantHeads.add(gi);
      if (!heads.has(gi)) {
        const el = h("div.day", { role: "heading", "aria-level": 2 }, headLink(g), h("span.n", {}, g.n.toLocaleString()));
        sizer.append(el);
        heads.set(gi, el);
      }
      heads.get(gi).style.top = `${g.top}px`;
    }
    const base = g.top + g.head;
    if (L.water) {
      let a = 0, b = g.n;
      const from = lo - base - L.maxH;
      while (a < b) { const m = (a + b) >> 1; if (g.wt[m] < from) a = m + 1; else b = m; }
      for (let j = a; j < g.n && g.wt[j] <= hi - base; j++) {
        if (g.wt[j] + g.wh[j] >= lo - base) put(g.start + j, g.wc[j] * (size + gap), base + g.wt[j], size, g.wh[j]);
      }
      return;
    }
    const r0 = Math.max(0, Math.floor((lo - base) / row)), r1 = Math.min(g.rows - 1, Math.floor((hi - base) / row));
    for (let r = r0; r <= r1; r++) {
      for (let c = 0; c < cols; c++) {
        const j = r * cols + c;
        if (j >= g.n) break;
        put(g.start + j, c * (size + gap), base + r * row, size, L.tileH);
      }
    }
  });
  for (const [i, el] of tiles) if (!want.has(i)) { el.remove(); tiles.delete(i); }
  for (const [gi, el] of heads) if (!wantHeads.has(gi)) { el.remove(); heads.delete(gi); }
  pinDay(L, top);
  drawScrub(L, view);
  showEmpty();
}

// the day you're scrolled into stays at the top (its own heading has gone up out of sight); the next one pushes it away
// a heading's name: a day (click: only that day), a checkpoint, LoRA or character (click: only those), else plain
function headLink(g, pinned = false) {
  if (!g.day && !g.chip) return h("span.day-link.plain", {}, g.label);
  const only = g.day ? (g.label.toLowerCase() === "today" || g.label.toLowerCase() === "yesterday" ? g.label.toLowerCase() : g.label) : g.label;
  return h("button.day-link", { type: "button", tabIndex: pinned ? -1 : 0, title: `Only ${only}`,
    onclick: () => (g.day ? addChip("on", g.day, { replace: true }) : addChip(g.chip[0], g.chip[1], { replace: true })) }, g.label);
}

function pinDay(L, top) {
  const pin = $("day-pin"), gs = L.groups;
  let lo = 0, hi = gs.length - 1, at = -1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (gs[m].top <= top) { at = m; lo = m + 1; } else hi = m - 1; }
  const g = gs[at];
  if (!g?.label || top <= g.top + 2 || isPage()) { pin.replaceChildren(); delete pin.dataset.day; return; }
  const key = g.day ?? `${at}:${g.label}`;
  if (pin.dataset.day !== key) {
    pin.dataset.day = key;
    pin.replaceChildren(h("div.day", {}, headLink(g, true), h("span.n", {}, g.n.toLocaleString())));
  }
  const next = gs[at + 1];
  pin.firstChild.style.transform = next?.label ? `translateY(${Math.min(0, next.top - top - HEAD)}px)` : "";
}

// a strip of months down the right edge of a long library: hover for the day, click or drag to go there
let scrubFor = null;
function drawScrub(L, view) {
  const bar = $("scrub");
  const show = L.daily && L.groups.length > 8 && L.height > view * 3 && !isPage() && state.total > 0;
  bar.hidden = !show;
  if (!show) return;
  Object.assign(bar.style, { top: `${scroller.offsetTop}px`, height: `${view}px`, right: `${scroller.offsetWidth - scroller.clientWidth + 2}px` });
  if (scrubFor === L) return;  // (the marks: once for each layout)
  scrubFor = L;
  const marks = [];
  let month = "", lastY = -99;
  for (const g of L.groups) {
    if (!g.day || g.day.slice(0, 7) === month) continue;
    month = g.day.slice(0, 7);
    const y = (g.top / L.height) * 100;
    const [yy, mm] = month.split("-").map(Number);
    const label = new Date(yy, mm - 1, 1).toLocaleDateString(undefined, mm === 1 ? { month: "short", year: "numeric" } : { month: "short" });
    const room = (y - lastY) * view / 100 >= 18;  // (a label only where there's room for it; a tick always)
    if (room) lastY = y;
    marks.push(h("span.scrub-m" + (room ? ".named" : ""), { style: { top: `${y}%` } }, room ? h("span", {}, label) : null));
  }
  bar.replaceChildren(...marks, $("scrub-tip"));
}
{
  const bar = $("scrub"), tip = $("scrub-tip");
  const at = (e) => {
    const L = lastLayout, r = bar.getBoundingClientRect();
    const y = Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)) * L.height;
    let g = null;
    for (const x of L.groups) { if (x.top <= y) g = x; else break; }
    return { y, g, py: e.clientY - r.top };
  };
  const go = (e) => { const { y } = at(e); scroller.scrollTop = y + sizer.offsetTop - 8; };
  bar.addEventListener("pointermove", (e) => {
    const { g, py } = at(e);
    tip.hidden = !g?.label;
    if (g?.label) { tip.textContent = g.day ? new Date(g.day + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" }) : g.label; tip.style.top = `${py}px`; }
    if (e.buttons & 1) go(e);
  });
  bar.addEventListener("pointerleave", () => { tip.hidden = true; });
  bar.addEventListener("pointerdown", (e) => { bar.setPointerCapture(e.pointerId); go(e); });
}

function clearGrid() {
  for (const el of tiles.values()) el.remove();
  tiles.clear();
  for (const el of heads.values()) el.remove();
  heads.clear();
}

// where a file is in the list now (in the pages fetched): -1 if it isn't in them
function indexOfId(id) {
  for (const [p, items] of state.pages) {
    const k = items.findIndex((it) => it.id === id);
    if (k >= 0) return p * PAGE + k;
  }
  return -1;
}

// the pages around the i-th file, fetched (again, if the list was refreshed meanwhile), so indexOfId finds what moved a little
async function loadNear(i) {
  for (let gen = null, n = 0; gen !== state.gen && n < 4; n++) {
    gen = state.gen;
    const p = Math.floor(Math.max(0, i) / PAGE);
    await Promise.all([p - 1, p, p + 1].filter((k) => k >= 0 && (k === 0 || k * PAGE < state.total)).map(loadPage));
  }
}
// the files that come after the i-th, as the list is now
function idsAfter(i) {
  const ids = [];
  for (let k = i + 1, it; k <= i + PAGE && (it = itemAt(k)); k++) ids.push(it.id);
  return ids;
}
// where the first of these still in the list is: -1 if none is
const firstOf = (ids) => ids.reduce((at, id) => (at >= 0 ? at : indexOfId(id)), -1);

// the first tile at the top of the grid, and how far up it's cut off: kept where it is when files arrive above it
function topTile() {
  if (scroller.scrollTop <= 0) return null;  // (at the top, the new ones are what you want to see)
  const L = layout(), top = scroller.scrollTop - sizer.offsetTop;
  let keep = null;
  for (const [i, el] of tiles) if (el.offsetTop + el.offsetHeight > top && (keep === null || i < keep)) keep = i;
  const it = keep !== null ? itemAt(keep) : null;
  return it ? { id: it.id, i: keep, off: place(keep, L).top - top } : null;
}

function reload(toTop = false) {
  if (toTop) clearSel(); // a new view, search, sort or kind: the bar never acts on files the grid no longer shows
  const hadFocus = !toTop && document.activeElement?.classList.contains("tile");
  state.lost = false;
  // (a refresh as ComfyUI saves new files: the picture at the top stays at the top, and Shift+click's anchor stays on its file)
  const keepAt = toTop ? null : topTile();
  const anchorId = !toTop && state.anchor >= 0 ? itemAt(state.anchor)?.id ?? null : null;
  const focusId = !toTop && state.focus >= 0 ? itemAt(state.focus)?.id ?? null : null;
  if (!toTop && viewing >= 0) { const ids = idsAfter(gone ? viewing - 1 : viewing); if (ids.length) nextUp = ids; }
  state.gen++;
  state.shownPages = toTop ? null : onScreen();
  state.pages = new Map();
  state.loading.clear();
  if (toTop) { clearGrid(); scroller.scrollTop = 0; state.focus = -1; }
  renderToolbar();
  state.stale = false;
  const gen = state.gen;
  const near = keepAt ? [loadPage(Math.floor(keepAt.i / PAGE)), loadPage(Math.floor(keepAt.i / PAGE) + 1)] : [];
  return state.ready = Promise.all([loadPage(0), loadDays(), loadShapes(), ...near]).then(() => {
    if (gen !== state.gen) return;  // (a newer refresh is on its way)
    state.shownPages = null;
    // a refresh keeps the tiles on screen until the new list is in (no blank flash); draw swaps the ones that changed
    for (const el of heads.values()) el.remove();
    heads.clear();
    showCount();
    if (keepAt) {
      const ni = indexOfId(keepAt.id);
      if (ni >= 0 && ni !== keepAt.i) scroller.scrollTop = place(ni, layout()).top + sizer.offsetTop - keepAt.off;
    }
    if (anchorId !== null) state.anchor = indexOfId(anchorId);
    draw();
    return settle(gen, focusId, hadFocus, toTop);
  });
}

// after a refresh: the keyboard stays on its file (not on whichever is in its place now), and so does the viewer
async function settle(gen, focusId, hadFocus, toTop) {
  if (toTop) return;
  pruneSel(gen);
  if (viewing >= 0) await followShown(gen);
  if (gen !== state.gen || state.focus < 0) return;
  if (hadFocus && focusId !== null && indexOfId(focusId) < 0) await loadNear(state.focus);
  if (gen !== state.gen) return;
  const i = focusId !== null ? indexOfId(focusId) : -1;
  if (i >= 0) state.focus = i;
  if (hadFocus && $("viewer").hidden) focusTile(Math.min(state.focus, state.total - 1));
}

// keyboard: arrows move between tiles (Up/Down by a row, within and across days), Enter opens
function focusTile(i) {
  if (i < 0 || i >= state.total) return;
  state.focus = i;
  const L = layout(), p = place(i, L);
  const top = p.top + sizer.offsetTop, view = scroller.clientHeight;
  if (top < scroller.scrollTop) scroller.scrollTop = top - (p.r === 0 && p.g.label ? HEAD : 8);
  else if (top + p.h > scroller.scrollTop + view) scroller.scrollTop = top + p.h - view + 8;
  draw();
  const go = () => { const el = tiles.get(i); if (el) { el.focus({ preventScroll: true }); return true; } return false; };
  if (!go()) loadPage(Math.floor(i / PAGE)).then(() => { draw(); go(); });
}

// the keys that mark: for what's selected, as the bar's own buttons are (one file picked and the keyboard on it: that one)
const forSel = (i) => selCount() > 0 && !(selCount() === 1 && itemAt(i) && isSelected(itemAt(i)));

function gridKey(e) {
  if (!e.target.classList?.contains("tile")) return false;
  const i = Number(e.target.dataset.i);
  if (!(i >= 0)) return false;
  state.focus = i;
  const L = layout(), p = place(i, L);
  const g = p.g;
  let to = null;
  const inColumn = (d) => { // the next file up or down in the same column, in a Waterfall
    for (let k = p.j + d, n = 0; k >= 0 && k < g.n && n < L.cols * 8; k += d, n++) if (g.wc[k] === p.c) return g.start + k;
    const other = L.groups[p.gi + d];
    return other ? (d > 0 ? other.start : other.start + other.n - 1) : null;
  };
  if (e.key === "ArrowRight") to = i + 1;
  else if (e.key === "ArrowLeft") to = i - 1;
  else if (L.water && (e.key === "ArrowDown" || e.key === "ArrowUp")) to = inColumn(e.key === "ArrowDown" ? 1 : -1);
  else if (e.key === "ArrowDown") {
    // the same column on the next row, or the next day's first row
    if ((p.r + 1) * L.cols < g.n) to = Math.min(g.start + g.n - 1, i + L.cols);
    else { const next = L.groups[p.gi + 1]; if (next) to = next.start + Math.min(p.c, next.n - 1); }
  } else if (e.key === "ArrowUp") {
    if (p.r > 0) to = i - L.cols;
    else { const prev = L.groups[p.gi - 1]; if (prev) { const lastRow = Math.floor((prev.n - 1) / L.cols); to = prev.start + Math.min(prev.n - 1, lastRow * L.cols + p.c); } }
  } else if (e.key === "Home") to = 0;
  else if (e.key === "End") to = state.total - 1;
  else if (e.key === "PageDown" || e.key === "PageUp") {
    const rows = Math.max(1, Math.floor(scroller.clientHeight / L.row) - 1);
    to = Math.max(0, Math.min(state.total - 1, i + (e.key === "PageDown" ? 1 : -1) * rows * L.cols));
  } else if (e.key === " ") { openViewer(i); return true; }
  else if (/^[0-5]$/.test(e.key)) { if (forSel(i)) bulk("rate", Number(e.key)); else rate(itemAt(i), Number(e.key)); return true; }
  else if (e.key.toLowerCase() === "f") {
    const it = itemAt(i);
    if (forSel(i)) bulk("favorite", !(it?.favorite && isSelected(it))); else favourite(it);
    return true;
  }
  else return false;
  if (to == null) return true;
  focusTile(Math.max(0, Math.min(state.total - 1, to)));
  return true;
}

function showCount() {
  const searching = !!queryString();
  $("count").textContent = !state.total ? (searching ? "no matches" : "") : searching ? plural(state.total, "match", "matches") : plural(state.total, "item");
  $("empty-trash").hidden = state.view !== "trash" || !state.total; // the count of this view, not the one before it
}

function showEmpty() {
  const empty = $("empty");
  if (state.lost && !isPage()) return;  // (it couldn't be fetched: cantShow says so)
  if (state.total || isPage()) { empty.hidden = true; delete empty.dataset.shows; return; }
  empty.hidden = false;
  if (state.folders.length) delete empty.dataset.shows;
  if (!state.folders.length) {
    if (empty.dataset.shows === "start") return;  // (drawn already: it stays as it is, the focus with it)
    empty.dataset.shows = "start";
    empty.replaceChildren(...(document.body.dataset.wiped ? freshAir() : [emptyArt("folder"), h("h2", {}, "Add a folder to start")]),
      h("p", {}, "Pick a folder with your images and videos, such as ComfyUI's output folder. The Gallery reads it and moves or deletes files only when you ask."),
      h("button.btn.primary", { type: "button", onclick: addFolder }, "Add a folder"),
      h("ul.setup", { id: "setup" }));
    welcome();
  } else if (queryString()) {
    // more than one part to the search: each with what taking it away would find, the way out in one click
    const parts = [...state.chips.map((c, i) => ({ label: `${c.key}: ${c.value}`, drop: () => { state.chips.splice(i, 1); searchChanged(); }, skip: i })),
      ...(state.text.trim() ? [{ label: `“${state.text.trim()}”`, drop: () => { state.text = ""; $("q").value = ""; searchChanged(); }, skip: "text" }] : [])];
    const list = parts.length > 1 ? h("ul.nm-list", { "aria-label": "Take one away" }, parts.map((p) => {
      const n = h("span.nm-n", {}, "…");
      countWithout(p.skip).then((t) => { n.textContent = t ? `${plural(t, "match", "matches")} without it` : "still none without it"; n.classList.toggle("some", !!t); });
      return h("li", {}, h("span.nm-k", {}, p.label), n, h("button.btn.small", { type: "button", "aria-label": `Take away ${p.label}`, onclick: () => { p.drop(); $("q").focus(); } }, icon("remove"), "Take away"));
    })) : null;
    empty.replaceChildren(emptyArt("search"), h("h2", {}, "No matches"),
      ...(state.unclear?.length ? state.unclear : [list ? "Nothing here matches all of these at once." : "Nothing here matches this search."]).map((t) => h("p.nm-why", {}, t)), list,
      h("button.btn", { type: "button", onclick: clearSearch }, "Clear the search"));
  } else if (state.view === "trash") {
    empty.replaceChildren(emptyArt("trash"), h("h2", {}, "The Trash is empty"), h("p", {}, "Files you delete in the Gallery wait here, so you can put them back. Emptying it sends them to the Windows Recycle Bin."));
  } else if (state.view === "album") {
    empty.replaceChildren(emptyArt("album"), h("h2", {}, "Nothing in this album yet"), h("p", {}, "Select files (Ctrl+click) and choose Album…, or name the album in a workflow's Gallery Info node."));
  } else if (state.view === "recent") {
    empty.replaceChildren(emptyArt("clock"), h("h2", {}, "Nothing viewed yet"), h("p", {}, "Files you open appear here, the last one first."));
  } else if (lastStatus && (lastStatus.scanning || lastStatus.queued)) {
    empty.replaceChildren(emptyArt("rescan"), h("h2", {}, "Indexing…"), h("p", {}, "Your files appear here as they're found."));
  } else {
    empty.replaceChildren(emptyArt("image"), h("h2", {}, "Nothing here"), h("p", {}, state.kind ? "No files of that kind in this view."
      : state.view === "folder" ? "No images or videos were found in this folder." : "No images or videos here."));
  }
}

// how many the view would show with one part of the search taken away (a chip's place, or "text" for the words)
async function countWithout(skip) {
  const q = new URLSearchParams({ offset: 0, limit: 1, sort: sortFor() });
  if (state.view === "random") q.set("seed", state.seed);
  if (state.folder) q.set("folder", state.folder);
  if (state.kind) q.set("kind", state.kind);
  const text = allOf(...viewFilter(), ...state.chips.filter((_, j) => j !== skip).map(chipText), skip === "text" ? "" : state.text);
  if (text) q.set("q", text);
  return (await api(`/files?${q}`).catch(() => ({ total: 0 }))).total || 0;
}

// the first start: what the Gallery found by itself, and the Start menu
async function welcome() {
  const s = await api("/settings").catch(() => null);
  const box = $("setup");
  if (!s || !box) return;
  const item = (ok, yes, no) => h("li" + (ok ? ".ok" : ""), {}, h("span.mark", { "aria-hidden": "true" }, ok ? "✓" : "·"), ok ? yes : no);
  box.replaceChildren(
    item(!!s.ml_data_found, "Model Librarian found: your models are linked to your files", "Model Librarian not found (optional): set its folder in Settings to link your models"),
    item(!!s.ffmpeg_found, "ffmpeg found: videos get posters and lengths", "ffmpeg not found (optional): videos show without a poster"),
    s.shortcut === null ? null : s.shortcut ? item(true, "In the Start menu", "")
      : h("li", {}, h("span.mark", { "aria-hidden": "true" }, "·"), h("button.link", { type: "button", onclick: async (e) => {
        try { await api("/shortcut", { method: "POST" }); e.currentTarget.closest("li").replaceWith(item(true, "In the Start menu", "")); } catch (ex) { toast(ex.message, true); }
      } }, "Add the Gallery to the Start menu")));
}

function clearSearch() {
  state.chips = [];
  state.text = "";
  $("q").value = "";
  searchChanged();
}

// ---------------------------------------------------------------- marks: rating and favourite
function updateItem(id, patch) {
  for (const pages of [state.pages, state.shownPages]) for (const items of pages?.values() || []) for (const it of items) if (it.id === id) Object.assign(it, patch);
  if (shown?.id === id) Object.assign(shown, patch);
  draw();
  if (viewing >= 0 && shown?.id === id) renderMarks(shown);
}

async function rate(item, n) {
  if (!item) return;
  const rating = item.rating === n ? 0 : n; // the same number again clears it
  try {
    const r = await api(`/file/${item.id}/mark`, { method: "POST", body: { rating } });
    updateItem(item.id, { rating: r.rating });
  } catch (e) { failed(e, () => rate(item, n)); }
}

async function favourite(item) {
  if (!item) return;
  try {
    const r = await api(`/file/${item.id}/mark`, { method: "POST", body: { favorite: !item.favorite } });
    updateItem(item.id, { favorite: r.favorite });
  } catch (e) { failed(e, () => favourite(item)); }
}

// culling: picked (1) or rejected (-1); the same again clears it. A pick or reject moves on to the next picture
// (View, Move on after a pick or reject); each is in History, so Ctrl+Z takes it back
async function flag(item, v) {
  if (!item) return;
  const to = item.flag === v ? 0 : v;
  try {
    const r = await api("/ops/bulk", { method: "POST", body: { selection: [item.id], action: "flag", value: to } });
    if (to === -1) org.said(r, `Rejected ${midName(item.name)}.`);  // (the next picture's up by now: what the button did)
    updateItem(item.id, { flag: to || null });
    if (to && state.show.cullNext !== false && viewing >= 0 && shown?.id === item.id && viewing < state.total - 1) step(1);
  } catch (e) { failed(e, () => flag(item, v)); }
}

function renderMarks(item) {
  $("v-stars").replaceChildren(...[1, 2, 3, 4, 5].map((n) => h("button.star" + (n <= item.rating ? ".on" : ""),
    { type: "button", "aria-label": `${n} star${n > 1 ? "s" : ""}`, "aria-pressed": String(n <= item.rating), title: `${n} (press ${n}; again clears it)`,
      onclick: () => rate(item, n) }, icon("star"))));
  $("v-fav").setAttribute("aria-pressed", String(!!item.favorite));
  $("v-fav").classList.toggle("on", !!item.favorite);
  $("v-pick").setAttribute("aria-pressed", String(item.flag === 1));
  $("v-reject").setAttribute("aria-pressed", String(item.flag === -1));
}
$("v-pick").onclick = () => flag(shown, 1);
$("v-undo").onclick = () => undoHere();
$("v-frame").onclick = () => saveFrame(shown);
$("v-reject").onclick = () => flag(shown, -1);

// ---------------------------------------------------------------- the viewer
let viewing = -1, viewedTimer = null, infoGen = 0, shown = null, deleting = false;
let gone = false, nextUp = [];  // the picture on show left the view (followShown); the ids of those after it

function openViewer(i) {
  const item = itemAt(i);
  if (!item) return;
  closeMenu();
  viewing = i;
  shown = item;
  gone = false;
  state.focus = i;
  const v = $("viewer");
  const wasHidden = v.hidden;
  v.hidden = false;
  if (wasHidden) {  // (the grid behind it out of reach for Tab; the sidebar beside it still there)
    if (!v.hasAttribute("tabindex")) v.tabIndex = -1;
    viewerHold = holdFocus(v, { keep: [$("app")], also: [document.querySelector("main.main")] });
  }
  $("v-name").textContent = item.name;
  showPlace();
  const src = media("file", item.id);
  const el = item.kind === "video" && playable(item) ? h("video", { src, controls: true, autoplay: true, loop: true })
    : item.kind === "video" ? h("img.v-poster", { src: media("thumb", item.id) + "&s=768", alt: item.name })  // AVI, 3GP: the window can't play them
    : h("img", { src, alt: item.name });
  el.addEventListener("error", () => $("v-media").replaceChildren(h("div.v-broken", {}, h("p", {}, `This ${item.kind === "video" ? "video" : "picture"} can't be shown.`),
    h("p.note", {}, item.size ? "It may be damaged, only partly saved, or on a drive that isn't connected." : "The file is empty (0 bytes)."),
    h("button.btn.small", { type: "button", onclick: () => { if (viewing >= 0 && shown?.id === item.id) openViewer(viewing); } }, "Try again"))));
  $("v-media").replaceChildren(el);
  $("v-frame").hidden = !(item.kind === "video" && playable(item) && state.view !== "trash");
  $("v-media").onmouseenter = $("v-media").onmouseleave = null;
  if (item.kind === "video" && !playable(item)) {
    $("v-media").append(h("p.v-unplayable", {}, `${(item.ext || "").replace(".", "").toUpperCase()} videos can't play here: Show in Explorer, then open it in its own app.`));
  } else if (item.motion) {
    livePhoto($("v-media"), el, item);
  }
  viewerReset(item, el);
  renderMarks(item);
  loadDetails(item);
  clearTimeout(viewedTimer);
  viewedTimer = setTimeout(() => api(`/file/${item.id}/viewed`, { method: "POST" }).catch(() => {}), 800);
  if (!itemAt(i + 1) && i + 1 < state.total) loadPage(Math.floor((i + 1) / PAGE));
  getAhead(i, el);
  if (wasHidden) { $("v-media").focus({ preventScroll: true }); $("v-panel").scrollTop = 0; }
}


async function loadDetails(item) {
  const gen = ++infoGen;
  $("v-panel").setAttribute("aria-busy", "true");
  try {
    const info = await api(`/file/${item.id}/info`);
    if (gen !== infoGen) return;
    renderDetails(info);
  } catch (e) {
    if (gen === infoGen) $("v-panel").replaceChildren(h("p.note", {}, e.message), h("button.btn.small", { type: "button", onclick: () => loadDetails(item) }, "Try again"));
  } finally {
    if (gen === infoGen) $("v-panel").removeAttribute("aria-busy");
  }
}

const KIND = { checkpoint: "CKPT", unet: "UNET", lora: "LORA", vae: "VAE" };

function section(title, ...kids) {
  return h("section", {}, h("h3", {}, title), ...kids);
}

function filterLink(key, value, label = value) {
  return h("button.link", { type: "button", title: `Show everything with ${key}:${value}`, onclick: () => jump(() => addChip(key, value)) }, label);
}

function promptBlock(text, cls = "") {
  const long = text.length > 420;
  const body = h("div.prompt" + cls + (long ? ".clamp" : ""), {}, text);
  return h("div.prompt-wrap", {}, body,
    h("button.icon-btn.small.p-copy", { type: "button", "aria-label": "Copy", title: "Copy", onclick: () => copyText(text, cls ? "Negative prompt copied" : "Prompt copied") }, icon("copy")),
    long ? h("div.row.tight", {}, h("button.btn.small", { type: "button", onclick: (e) => { body.classList.toggle("clamp"); e.currentTarget.textContent = body.classList.contains("clamp") ? "Show all" : "Show less"; } }, "Show all")) : null);
}

// the picture's colour set, like Eagle's: a swatch per main colour; hover for its value and share, click to find or copy it
function swatches(info) {
  if (!info.colors || !info.colors.length) return null;
  return h("div.swatches", { role: "list", "aria-label": "Colours" }, info.colors.map((c) => {
    const hex = c.hex.toUpperCase();
    const label = `${hex} (${(c.ratio * 100).toFixed(1)}%)`;
    return h("button.swatch", { type: "button", role: "listitem", title: label, "aria-label": label, style: { background: c.hex },
      onclick: (e) => menu(e.currentTarget, [
        { label: `Files with this colour`, icon: "filter", onclick: () => jump(() => addChip("color", c.hex)) },
        { label: `Files with ${c.family} in them`, icon: "filter", onclick: () => jump(() => addChip("color", c.family)) },
        { label: `Copy ${hex}`, icon: "copy", onclick: () => copyText(hex, `${hex} copied`) },
      ]) });
  }));
}

function renderDetails(info) {
  const g = info.generation;
  const gen = []; // what made it
  if (g && g.source) {
    if (g.positive) gen.push(section("Prompt", promptBlock(g.positive)));
    if (g.negative) gen.push(section("Negative", promptBlock(g.negative, ".neg")));
    const settings = [["Seed", g.seed, "seed"], ["Steps", g.steps, "steps"], ["CFG", g.cfg], ["Sampler", g.sampler, "sampler"],
      ["Scheduler", g.scheduler, "scheduler"], ["Size", g.width && g.height ? `${g.width} × ${g.height}` : null],
      g.denoise != null && g.denoise !== 1 ? ["Denoise", g.denoise] : null, g.clip_skip ? ["Clip skip", g.clip_skip] : null].filter((s) => s && s[1] != null);
    if (settings.length) {
      gen.push(section("Settings", h("div.settings", {}, settings.map(([k, v, key]) => h("div.set", {}, h("span.k", {}, k),
        key ? filterLink(key, String(v), typeof v === "number" ? fmtNum(v) : v) : h("span.v", {}, typeof v === "number" ? fmtNum(v) : v))))));
    }
    if (info.uses.length) {
      const missing = info.uses.filter((u) => u.have === false);
      gen.push(section("Models", h("div.models", {}, info.uses.map((u) => h("div.model" + (u.have === false ? ".missing" : ""), {},
        h("span.kind." + u.kind, {}, KIND[u.kind] || u.kind.toUpperCase()),
        filterLink(u.kind === "lora" ? "lora" : u.kind === "vae" ? "vae" : "model", u.name),
        u.where === "archive" ? h("span.have.away", { title: "In Model Librarian's archive, not in your models folders" }, "Archived")
          : u.where === "away" ? h("span.have.away", { title: "Not in your models folders. It may be in Model Librarian's archive, which isn't connected now." }, "Archive not connected")
          : u.have === true ? h("span.have", { title: "In your models folder", "aria-label": "In your models folder" }, icon("check"))
          : u.have === false ? h("button.have.no", { type: "button", title: `Not in your models folder: look for "${u.name}" on CivitAI`,
            onclick: () => api("/open-url", { method: "POST", body: { url: `https://civitai.com/search/models?query=${encodeURIComponent(u.name)}` } }).catch((e) => toast(e.message, true)) }, "Missing") : null,
        u.kind === "lora" && u.strength != null ? h("span.strength", { title: u.clip != null && u.clip !== u.strength ? `model ${fmtNum(u.strength)} · clip ${fmtNum(u.clip)}` : `strength ${fmtNum(u.strength)}` },
          h("span.bar", {}, h("span", { style: { width: `${Math.max(4, Math.min(100, Math.abs(u.strength) * 100))}%` } })), fmtNum(u.strength)) : null))),
        missing.length && state.view !== "trash" ? h("div.row.get-models", {},
          h("button.btn", { type: "button", title: "Saves it as a recipe and opens it in Model Librarian's Recipes tab in ComfyUI, which offers to download what's missing",
            onclick: (e) => getModels(info, e.currentTarget) }, icon("save"), missing.length === 1 ? "Get it with Model Librarian" : `Get the ${missing.length} missing with Model Librarian`)) : null));
    }
    if (g.has_workflow && state.view === "trash") {
      gen.push(section("Workflow", h("p.note", {}, "Put it back from the Trash to open its workflow in ComfyUI or save it as a recipe.")));
    } else if (g.has_workflow) {
      gen.push(section("Workflow", h("p.note", {}, `${g.source === "comfyui" ? "ComfyUI" : g.source}${g.nodes ? ` · ${plural(g.nodes, "node")}` : ""}`),
        h("div.row", {},
          h("button.btn.primary", { type: "button", title: "Opens it in a new tab in ComfyUI (with Model Librarian)", onclick: (e) => openInComfy(info, e.currentTarget) }, icon("play"), "Open in ComfyUI"),
          g.source === "comfyui" ? h("button.btn", { type: "button", title: "Puts it back in ComfyUI's queue with new seeds: the pictures come in as ComfyUI saves them",
            onclick: () => queueVariations(info) }, icon("rescan"), "Queue variations…") : null,
          h("button.btn", { type: "button", title: "Into Model Librarian's recipes", onclick: (e) => saveRecipe(info, e.currentTarget) }, icon("save"), "Save as recipe"),
          h("button.btn", { type: "button", onclick: () => copyWorkflow(info) }, icon("copy"), "Copy workflow"),
          h("a.btn", { href: `/api/file/${info.id}/workflow?download=1&t=${encodeURIComponent(TOKEN)}`, download: "" }, icon("save"), "Save as .json"))));
    } else if (g.source && g.source !== "comfyui") {
      gen.push(section("Made with", h("p.note", {}, { a1111: "Automatic1111 / Forge", novelai: "NovelAI", invokeai: "InvokeAI" }[g.source] || g.source)));
    }
  } else if (aiOnly()) {  // a photo or an illustration has nothing to say here
    gen.push(section("What made it", h("p.note", {}, "No generation data in this file. It may have been saved without it, or edited since.")));
  }
  const gi = g && g.info;
  if (gi) {
    const bits = [["Albums", gi.albums], ["Characters", gi.characters], ["Project", gi.project ? [gi.project] : []]].filter(([, v]) => v && v.length);
    if (bits.length || gi.note) {
      gen.push(section("From the workflow",
        bits.length ? h("dl", {}, bits.map(([k, v]) => [h("dt", {}, k), h("dd", {}, v.join(", "))])) : null,
        gi.note ? h("p.note", {}, gi.note) : null));
    }
  }
  const ext = info.name.split(".").pop().toUpperCase();
  const parts = [h("header.v-head", {}, h("h2.v-fname", {}, info.name),
    h("p.v-sub", {}, [info.width && info.height ? `${info.width} × ${info.height}` : "", info.kind === "video" ? fmtDur(info.duration) : "", fmtSize(info.size), ext, fmtDate(info.taken || info.mtime)]
      .filter(Boolean).join(" · ")), swatches(info),
    state.view === "trash" ? null : h("button.btn.small.v-similar", { type: "button", title: "The pictures in the whole library that look most like this one (S)", onclick: () => findSimilar(shown) }, icon("search"), "Find similar"))];
  if (info.stack && state.view !== "trash") {
    parts.push(section("Batch", h("p.note", {}, `One of ${info.stack.n} made together (the same prompt and settings).`),
      h("div.row", {}, h("button.btn", { type: "button", onclick: () => showBatch(info.id, info.stack.n) }, icon("copy"), "Show the batch"))));
  }
  parts.push(section("Note", noteEditor(info)));
  parts.push(section("Tags", tagEditor(info)));
  parts.push(section("Albums", albumEditor(info)));
  parts.push(section(who(), characterEditor(info)));
  if (has("illustrations") || info.credit?.artist || info.credit?.url) {
    parts.push(section("Artist", creditEditor(info, { onFilter: (key, value) => jump(() => addChip(key, value)), onChanged: () => { state.stale = true; } })));
  }
  parts.push(...gen);
  const rows = [
    ["Type", `${info.kind === "video" ? "Video" : "Image"} · ${info.name.split(".").pop().toUpperCase()}`],
    ["Dimensions", info.width && info.height ? `${info.width} × ${info.height}` : "—"],
    info.kind === "video" ? ["Length", fmtDur(info.duration) || "—"] : null,
    ["Size", fmtSize(info.size)],
    info.taken ? ["Taken", fmtDate(info.taken)] : null,
    ["Modified", fmtDate(info.mtime)],
  ].filter(Boolean);
  parts.push(section("File", h("dl", {}, rows.map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]))));
  parts.push(section("Location", h("div.path", {}, info.path),
    h("div.row", {},
      h("button.btn", { type: "button", onclick: () => reveal(info) }, icon("explorer"), "Show in Explorer"),
      h("button.btn", { type: "button", onclick: () => copyText(info.path, "Path copied") }, icon("copy"), "Copy path"),
      lastStatus?.clipboard && state.view !== "trash" ? h("button.btn", { type: "button", title: "The file itself, to paste in Explorer, a chat or ComfyUI (Ctrl+C)", onclick: () => copyOut([info.id]) }, icon("copy"), "Copy file") : null,
      lastStatus?.clipboard && state.view !== "trash" && info.kind !== "video" ? h("button.btn", { type: "button", title: "What it shows, without how it was made, to paste in a picture editor", onclick: () => copyOut([info.id], "image") }, icon("copy"), "Copy as an image") : null,
      state.view === "trash" ? h("button.btn", { type: "button", onclick: () => org.restoreFiles([info.id]) }, icon("restore"), "Put back")
        : h("button.btn", { type: "button", onclick: () => org.moveDialog([info.id], 1, state.folders, { at: info.folder_id }) }, icon("move"), "Move…"),
      state.view === "trash" ? null : h("button.btn", { type: "button", title: "Move to the Trash (Delete)", onclick: () => deleteViewing() }, icon("trash"), "Delete"))));
  $("v-panel").replaceChildren(...parts);
}

async function openInComfy(info, btn = null) {
  if (btn) btn.disabled = true;
  try {
    await api(`/file/${info.id}/open-in-comfy`, { method: "POST" });
    toast("Sent to ComfyUI: it opens in a new tab there.");
  } catch (e) { toast(e.message, true); } finally { if (btn) btn.disabled = false; }
}

// the file's graph back in ComfyUI's queue with new seeds (comfy.py): random, or the next ones after its own
function queueVariations(info) {
  const last = store.get("variations", {});
  const count = h("select", { "aria-label": "How many" }, [2, 4, 8, 16].map((n) => h("option", { value: n, selected: n === (last.count || 4) }, String(n))));
  const seeds = h("select", { "aria-label": "Seeds" }, h("option", { value: "random", selected: last.seeds !== "next" }, "New random seeds"),
    h("option", { value: "next", selected: last.seeds === "next" }, "The next seeds (its own + 1, + 2…)"));
  org.dialog("Queue variations", h("div", {},
    h("label.field-row", {}, h("span", {}, "How many"), count),
    h("label.field-row", {}, h("span", {}, "Seeds"), seeds),
    h("p.note", {}, "The same graph, the same models and settings, with only the seeds changed, in ComfyUI's queue at the address in Settings. The pictures come into the library as ComfyUI saves them, when its output folder is one of yours.")), {
    submitLabel: "Queue",
    submit: async () => {
      const body = { count: Number(count.value), seeds: seeds.value };
      const r = await api(`/file/${info.id}/variations`, { method: "POST", body });
      store.set("variations", body);
      toast(`${plural(r.queued, "variation")} queued in ComfyUI.`);
      pollSoon();
    },
  });
}

async function saveRecipe(info, btn) {
  btn.disabled = true;
  try {
    const r = await api(`/file/${info.id}/recipe`, { method: "POST", body: {} });
    toast(`Saved as the recipe "${r.title}": it's in Model Librarian's Recipes tab.`);
  } catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
}

async function getModels(info, btn) {
  btn.disabled = true;
  try {
    const r = await api(`/file/${info.id}/get-models`, { method: "POST", body: {} });
    toast(`Opened in Model Librarian's Recipes tab in ComfyUI (saved as the recipe "${r.recipe.title}"): download what's missing there.`);
  } catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
}

async function copyWorkflow(info) {
  try {
    const wf = await api(`/file/${info.id}/workflow`);
    await copyText(JSON.stringify(wf), "Workflow copied: paste it into ComfyUI (Ctrl+V)");
  } catch (e) { toast(e.message, true); }
}

const STATE_TIP = { auto: "Recognised by its rules", confirmed: "Confirmed", review: "A weak rule matched: is it them?" };

function characterEditor(info) {
  const wrap = h("div.tags");
  const render = (list) => {
    const known = new Set(list.map((c) => c.id));
    const others = (state.characters || []).filter((c) => !known.has(c.id));
    const pick = h("select.pick", { "aria-label": `Add a ${who(false, false)}` }, h("option", { value: "" }, `+ ${who(false)}`),
      others.map((c) => h("option", { value: c.id }, c.name)));
    pick.onchange = () => { if (pick.value) change(Number(pick.value), "confirm"); };
    wrap.replaceChildren(...[...list.map((c) => h("span.chip.tag.char." + c.state, { title: `${STATE_TIP[c.state] || ""}${c.source === "workflow" ? " (by the workflow's Gallery Info node)" : ""}` },
      filterLink("character", c.name),
      c.state === "review" ? h("button.x", { type: "button", "aria-label": `Yes, ${c.name} is in it`, title: "Yes", onclick: () => change(c.id, "confirm") }, icon("check")) : null,
      h("button.x", { type: "button", "aria-label": `${c.name} isn't in it`, title: `Not ${c.name}`, onclick: () => change(c.id, "reject") }, icon("remove")))),
      others.length ? pick : null,
      !list.length && !others.length ? h("button.link.dim", { type: "button", onclick: () => editCharacter(null, pageCtx) }, `New ${who(false, false)}…`) : null].filter(Boolean));
  };
  const change = async (cid, verdict) => {
    try {
      const { characters } = await api(`/file/${info.id}/characters`, { method: "POST", body: { character: cid, verdict } });
      render(characters);
      loadCharacters();
    } catch (e) { toast(e.message, true); }
  };
  render(info.characters || []);
  return wrap;
}

function albumEditor(info) {
  const wrap = h("div.tags");
  const render = (list) => {
    const known = new Set(list.map((a) => a.id));
    const others = state.albums.filter((a) => !known.has(a.id) && a.query == null);
    const pick = h("select.pick", { "aria-label": "Add to an album" }, h("option", { value: "" }, "+ Album"),
      others.map((a) => h("option", { value: a.name }, a.name)), h("option", { value: "\u0000new" }, "New album…"));
    pick.onchange = async () => {
      let name = pick.value;
      if (name === "\u0000new") name = (await askText("New album", "Name", "", { ok: "Create" })) || "";
      if (name) change("album", name);
      else pick.value = "";
    };
    wrap.replaceChildren(...list.map((a) => h("span.chip.tag" + (a.source === "workflow" ? ".wf" : ""), { title: a.source === "workflow" ? "From the workflow's Gallery Info node" : "" },
      h("button.link", { type: "button", onclick: () => jump(() => selectView("album", a.name)) }, a.name),
      h("button.x", { type: "button", "aria-label": `Take it out of ${a.name}`, onclick: () => change("unalbum", a.name) }, icon("remove")))), pick);
  };
  const change = async (action, name) => {
    try {
      await api("/ops/bulk", { method: "POST", body: { selection: [info.id], action, value: name } });
      await loadAlbums();
      render((await api(`/file/${info.id}/info`)).albums);
    } catch (e) { toast(e.message, true); }
  };
  render(info.albums || []);
  return wrap;
}

function noteEditor(info) {
  const box = h("textarea.note-input", { rows: 2, placeholder: "A note of your own", "aria-label": "Note", value: info.note?.note || "", spellcheck: true });
  let saved = box.value;
  const most = 20000;  // (library.set_note refuses a longer one)
  box.addEventListener("input", () => {
    const n = box.value.trim().length;
    hint.textContent = n > most ? `Too long to save: ${n.toLocaleString()} of ${most.toLocaleString()} letters` : "";
  });
  const save = async () => {
    if (box.value.trim() === saved.trim()) return;
    try {
      await api(`/file/${info.id}/note`, { method: "POST", body: { note: box.value } });
      saved = box.value;
      hint.textContent = "Saved";
      setTimeout(() => { hint.textContent = ""; }, 1500);
    } catch (e) { toast(e.message, true); }
  };
  box.addEventListener("blur", save);
  box.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); box.blur(); e.stopPropagation(); return; }  // (blur saves it)
    e.stopPropagation();
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); box.blur(); }
  });
  const hint = h("span.note-hint", { "aria-live": "polite" }, info.note?.source === "eagle" ? "From Eagle" : info.note?.source === "site" ? "From the page it was saved from" : "");
  return h("div.note-wrap", {}, box, hint);
}

// the file in the viewer to the Trash; the next one takes its place
async function deleteViewing() {
  const item = shown;
  if (!item || deleting) return;
  deleting = true; // a second Delete before the next file is up would trash one you haven't seen
  try {
    const at = viewing, after = idsAfter(gone ? at - 1 : at);
    const r = await org.trashFiles([item.id]);
    if (!r || !r.trashed) return;
    await reload(false);
    if (!state.total) return closeViewer();
    await loadNear(at);
    const next = firstOf(after);  // (the picture that came next, wherever it is now: files may have arrived, or left the view)
    const i = next >= 0 ? next : after.length ? Math.min(at, state.total - 1) : state.total - 1;
    await loadPage(Math.floor(i / PAGE));
    openViewer(i);
  } finally {
    deleting = false;
  }
}

// ---------------------------------------------------------------- the picture: fit, zoom, pan; flip, rotate, crop
// fit fills the stage (small pictures grow, big ones shrink); the wheel zooms at the cursor, a drag pans, a double-click
// goes between fit and 100%. Edits are shown at once and written only on Save (over the file; Undo puts it back) or Save as copy.
const vz = { fit: true, scale: 1, x: 0, y: 0, nw: 0, nh: 0, rot: 0, flip: false, crop: null, edited: false, item: null };
const ZMIN = 0.05, ZMAX = 8;
const vImg = () => $("v-media").querySelector("img");
const shownDims = () => (vz.rot % 180 ? [vz.nh, vz.nw] : [vz.nw, vz.nh]);
const editable = (item) => !!item && item.kind === "image" && /\.(png|jpe?g|webp|heic|heif|tiff?)$/i.test(item.name) && state.view !== "trash";
const UNPLAYABLE = /\.(avi|3gp|3g2)$/i;  // video types Edge WebView2 can't play: their poster is shown instead
const playable = (item) => !UNPLAYABLE.test(item.name);

// a Live Photo in the viewer: its few seconds of motion play while the pointer is over the picture (shown whole)
function livePhoto(box, img, item) {
  box.append(h("span.v-live", { title: "A Live Photo: hover to play it" }, "LIVE"));
  let v = null;
  box.onmouseenter = () => {
    if (!vz.fit || vz.edited || v) return;
    v = h("video.v-motion", { src: media("file", item.motion), autoplay: true, loop: true, playsinline: true });
    v.muted = true;
    v.addEventListener("error", () => { v?.remove(); v = null; }, { once: true });
    box.append(v);
  };
  box.onmouseleave = () => { v?.remove(); v = null; };
}

// in the grid: a video, or a Live Photo's motion, plays silently while the pointer rests on its tile
// the mouse resting on a tile a moment: the first words of its prompt, under its name (asked for once, then remembered)
const prompts = new Map();
function peek(el, item) {
  let timer = null;
  el.addEventListener("mouseenter", () => {
    timer = setTimeout(async () => {
      if (!prompts.has(item.id)) {
        const g = (await api(`/file/${item.id}/info`).catch(() => null))?.generation;
        if (prompts.size > 2000) prompts.clear();
        prompts.set(item.id, (g?.positive || "").replace(/\s+/g, " ").trim());
      }
      const text = prompts.get(item.id), box = el.querySelector(".name");
      if (text && box && el.matches(":hover") && !box.querySelector(".n3")) box.append(h("span.n3", {}, text));
    }, 600);
  });
  el.addEventListener("mouseleave", () => { clearTimeout(timer); el.querySelector(".name .n3")?.remove(); });
}

// a video: paused, a frame back or on (, and .), and the frame it's on saved as a PNG beside it (frames.py)
const FRAME = 1 / 30;
function frameStep(d) {
  const v = $("v-media").querySelector("video");
  if (!v) return;
  v.pause();
  v.currentTime = Math.max(0, Math.min((v.duration || Infinity) - 0.001, v.currentTime + d * FRAME));
}

async function saveFrame(item) {
  const v = $("v-media").querySelector("video");
  if (!v || !item) return;
  v.pause();
  const at = v.currentTime;
  $("v-frame").disabled = true;
  try {
    const r = await api(`/file/${item.id}/frame`, { method: "POST", body: { at } });
    org.done(r, `Saved the frame at ${at.toFixed(2)} s as ${r.name}.`);
  } catch (e) { toast(e.message, true); } finally { $("v-frame").disabled = false; }
}

// a video's tile: moving across it shows the frame under the pointer (a strip of STRIP frames, made once by ffmpeg:
// frames.py), with a line for how far in; held still a moment, it plays from there
const STRIP = 12;  // (frames.STRIP)
function scrub(el, item) {
  let strip = null, failed = false, playTimer = null, at = 0;
  const play = () => {
    if (!playable(item) || el.querySelector("video.t-hover")) return;
    const v = h("video.t-hover", { src: media("file", item.id), autoplay: true, loop: true, playsinline: true });
    v.muted = true;
    v.addEventListener("loadedmetadata", () => { if (at && v.duration) v.currentTime = at * v.duration; }, { once: true });
    v.addEventListener("playing", () => { v.classList.add("on"); strip?.classList.remove("on"); }, { once: true });
    v.addEventListener("error", () => v.remove(), { once: true });
    const below = strip || el.querySelector("img");
    if (below) below.after(v); else el.prepend(v);
  };
  el.addEventListener("mouseenter", () => { clearTimeout(playTimer); playTimer = setTimeout(play, 250); });
  el.addEventListener("mousemove", (e) => {
    const r = el.getBoundingClientRect();
    const f = Math.max(0, Math.min(0.999, (e.clientX - r.left) / r.width));
    if (failed || Math.abs(f - at) < 0.002) return;
    at = f;
    el.querySelector("video.t-hover")?.remove();  // (scrubbing, not playing)
    clearTimeout(playTimer);
    playTimer = setTimeout(play, 600);
    if (!strip) {
      strip = h("div.t-strip", {}, h("span.t-scrub"));
      const img = new Image();
      img.onload = () => { if (strip) { strip.style.backgroundImage = `url("${img.src}")`; strip.classList.add("on"); } };
      img.onerror = () => { failed = true; strip?.remove(); strip = null; };  // (no ffmpeg, or no length yet: it just plays)
      img.src = `/api/file/${item.id}/strip?t=${encodeURIComponent(TOKEN)}`;
      const img0 = el.querySelector("img");
      if (img0) img0.after(strip); else el.prepend(strip);
    }
    const k = Math.min(STRIP - 1, Math.floor(f * STRIP));
    strip.style.backgroundPosition = `${(k / (STRIP - 1)) * 100}% 0`;
    strip.firstChild.style.width = `${f * 100}%`;
    strip.classList.toggle("on", !!strip.style.backgroundImage);
  });
  el.addEventListener("mouseleave", () => { clearTimeout(playTimer); at = 0; strip?.remove(); strip = null; el.querySelector("video.t-hover")?.remove(); });
}

function hoverPlay(el, item) {
  let timer = null;
  el.addEventListener("mouseenter", () => {
    timer = setTimeout(() => {
      if (el.querySelector("video.t-hover")) return;
      const v = h("video.t-hover", { src: media("file", item.motion || item.id), autoplay: true, loop: true, playsinline: true });
      v.muted = true;
      v.addEventListener("playing", () => v.classList.add("on"), { once: true });
      v.addEventListener("error", () => v.remove(), { once: true });
      const img = el.querySelector("img");
      if (img) img.after(v); else el.prepend(v);
    }, 250);
  });
  el.addEventListener("mouseleave", () => { clearTimeout(timer); el.querySelector("video.t-hover")?.remove(); });
}

function viewerReset(item, el) {
  Object.assign(vz, { fit: true, scale: 1, x: 0, y: 0, nw: 0, nh: 0, rot: 0, flip: false, crop: null, edited: false, item });
  renderEditBar();
  for (const id of ["v-flip", "v-rotate", "v-crop"]) $(id).disabled = !editable(item);
  for (const id of ["v-actual", "v-fit"]) $(id).disabled = item.kind !== "image";
  $("v-zoom").hidden = item.kind !== "image";
  if (item.kind !== "image") return;
  const ready = () => { vz.nw = el.naturalWidth; vz.nh = el.naturalHeight; vApply(); el.classList.add("on"); };
  if (el.complete && el.naturalWidth) ready();
  else el.addEventListener("load", ready, { once: true });
}

function vApply() {
  const img = vImg();
  if (!img || !vz.nw) return;
  const box = $("v-media"), cw = box.clientWidth, ch = box.clientHeight;
  const [w, h] = shownDims();
  if (vz.fit || vz.crop) {
    const pad = vz.crop ? 24 : 0; // room for the crop handles
    vz.scale = Math.min((cw - pad * 2) / w, (ch - pad * 2) / h);
    vz.x = (cw - w * vz.scale) / 2;
    vz.y = (ch - h * vz.scale) / 2;
  } else {
    const W = w * vz.scale, H = h * vz.scale;
    vz.x = W <= cw ? (cw - W) / 2 : Math.min(0, Math.max(cw - W, vz.x));
    vz.y = H <= ch ? (ch - H) / 2 : Math.min(0, Math.max(ch - H, vz.y));
  }
  const ew = vz.nw * vz.scale, eh = vz.nh * vz.scale;
  Object.assign(img.style, { width: `${ew}px`, height: `${eh}px`, left: `${vz.x + (w * vz.scale) / 2 - ew / 2}px`,
    top: `${vz.y + (h * vz.scale) / 2 - eh / 2}px`, transform: `rotate(${vz.rot}deg) scaleX(${vz.flip ? -1 : 1})` });
  $("v-zoom-pct").textContent = `${Math.round(vz.scale * 100)}%`;
  $("v-zoom-range").value = String(Math.round((1000 * Math.log(vz.scale / ZMIN)) / Math.log(ZMAX / ZMIN)));
  box.classList.toggle("pannable", !vz.crop && (w * vz.scale > cw + 1 || h * vz.scale > ch + 1));
  if (vz.crop) drawCrop();
}

function zoomTo(scale, px, py) {
  if (!vz.nw || vz.crop) return;
  const box = $("v-media");
  if (px == null) { px = box.clientWidth / 2; py = box.clientHeight / 2; }
  const s = Math.max(ZMIN, Math.min(ZMAX, scale));
  vz.x = px - ((px - vz.x) / vz.scale) * s;
  vz.y = py - ((py - vz.y) / vz.scale) * s;
  vz.scale = s;
  vz.fit = false;
  vApply();
}
const fitView = () => { vz.fit = true; vApply(); };

function setEdited() { vz.edited = true; renderEditBar(); }
function flipView() { // a flip of what's shown: turned the other way round, mirrored
  if (!editable(vz.item) || !vz.nw) return;
  vz.flip = !vz.flip;
  vz.rot = (360 - vz.rot) % 360;
  vz.crop = null;
  $("v-media").querySelector(".v-crop")?.remove();
  setEdited();
  vApply();
}
function rotateView() {
  if (!editable(vz.item) || !vz.nw) return;
  vz.rot = (vz.rot + 90) % 360;
  vz.crop = null;
  $("v-media").querySelector(".v-crop")?.remove();
  vz.fit = true;
  setEdited();
  vApply();
}
function cropView() {
  if (!editable(vz.item) || !vz.nw) return;
  const [w, h] = shownDims();
  vz.crop = vz.crop || { x: 0, y: 0, w, h };
  setEdited();
  vApply();
}
function cancelEdit() {
  Object.assign(vz, { rot: 0, flip: false, crop: null, edited: false, fit: true });
  $("v-media").querySelector(".v-crop")?.remove();
  renderEditBar();
  vApply();
}

function renderEditBar() {
  const bar = $("v-edit");
  bar.hidden = !vz.edited;
  $("v-tools").classList.toggle("editing", vz.edited);
  if (!vz.edited) return bar.replaceChildren();
  const num = (key, label) => {
    const inp = h("input.v-num", { type: "number", min: 16, value: String(Math.round(vz.crop[key])), "aria-label": label, title: label,
      onchange: () => {
        const [W, H] = shownDims(), c = vz.crop;
        c[key] = Math.max(16, Math.min(key === "w" ? W - c.x : H - c.y, Math.round(Number(inp.value) || 16)));
        vApply();
      } });
    return inp;
  };
  bar.replaceChildren(
    vz.crop ? h("span.v-crop-size", {}, num("w", "Width"), h("span", { "aria-hidden": "true" }, "×"), num("h", "Height")) : null,
    h("button.btn.primary.small", { type: "button", title: "Keep the original; save the edit beside it as \"name (edited)\" (Enter)", onclick: () => saveEdit(true) }, "Save as copy"),
    h("button.btn.small", { type: "button", title: "Save over the file instead (Undo puts the original back)", onclick: () => saveEdit(false) }, "Replace original"),
    h("button.btn.small", { type: "button", onclick: cancelEdit }, "Cancel"));
}

function drawCrop() {
  const box = $("v-media");
  let ov = box.querySelector(".v-crop");
  if (!ov) {
    ov = h("div.v-crop", { "aria-label": "Crop area: drag to move, the handles to resize" },
      ["nw", "n", "ne", "e", "se", "s", "sw", "w"].map((d) => h("span.v-h." + d, { "data-d": d })));
    ov.addEventListener("pointerdown", cropDrag);
    box.append(ov);
  }
  const c = vz.crop, s = vz.scale;
  Object.assign(ov.style, { left: `${vz.x + c.x * s}px`, top: `${vz.y + c.y * s}px`, width: `${c.w * s}px`, height: `${c.h * s}px` });
  const [wi, hi] = $("v-edit").querySelectorAll(".v-num");
  if (wi && document.activeElement !== wi) wi.value = String(Math.round(c.w));
  if (hi && document.activeElement !== hi) hi.value = String(Math.round(c.h));
}

function cropDrag(e) {
  e.preventDefault();
  e.stopPropagation();
  const d = e.target.dataset.d || "move", ov = e.currentTarget;
  const start = { ...vz.crop }, sx = e.clientX, sy = e.clientY, [W, H] = shownDims(), MIN = 16;
  ov.setPointerCapture(e.pointerId);
  const move = (ev) => {
    const dx = (ev.clientX - sx) / vz.scale, dy = (ev.clientY - sy) / vz.scale;
    let { x, y, w, h: hh } = start;
    if (d === "move") {
      x = Math.max(0, Math.min(W - w, x + dx));
      y = Math.max(0, Math.min(H - hh, y + dy));
    } else {
      if (d.includes("w")) { const nx = Math.max(0, Math.min(x + w - MIN, x + dx)); w += x - nx; x = nx; }
      if (d.includes("e")) w = Math.max(MIN, Math.min(W - x, w + dx));
      if (d.includes("n")) { const ny = Math.max(0, Math.min(y + hh - MIN, y + dy)); hh += y - ny; y = ny; }
      if (d.includes("s")) hh = Math.max(MIN, Math.min(H - y, hh + dy));
    }
    Object.assign(vz.crop, { x, y, w, h: hh });
    drawCrop();
  };
  const up = () => { ov.removeEventListener("pointermove", move); ov.removeEventListener("pointerup", up); };
  ov.addEventListener("pointermove", move);
  ov.addEventListener("pointerup", up);
}

async function saveEdit(copy) {
  const item = vz.item;
  if (!item || !vz.edited) return;
  const c = vz.crop, [W, H] = shownDims();
  const crop = c && (c.x > 0.5 || c.y > 0.5 || c.w < W - 0.5 || c.h < H - 0.5) ? [c.x, c.y, c.w, c.h].map(Math.round) : null;
  if (!crop && !vz.rot && !vz.flip) return cancelEdit();
  try {
    // of: what the crop was measured on (a preview for HEIC and TIFF): the server scales it to the real picture
    const r = await api(`/file/${item.id}/edit`, { method: "POST", body: { rotate: vz.rot, flip: vz.flip, crop, of: [W, H], copy } });
    cancelEdit();
    if (!copy) { // the new picture, not the cached one
      const img = vImg();
      if (img) {
        vz.nw = 0;
        img.classList.remove("on");
        img.addEventListener("load", () => { vz.nw = img.naturalWidth; vz.nh = img.naturalHeight; vApply(); img.classList.add("on"); }, { once: true });
        ahead = [];  // (it may be one of them, as it was)
        img.src = `${media("file", item.id)}&v=${Date.now()}`;
      }
    }
    org.done(r, copy ? `Saved ${r.name} beside it.` : `Saved ${item.name}. Undo puts the original back.`);
  } catch (e) { toast(e.message, true); }
}

function viewerKey(e) {
  const k = e.key;
  if (vz.edited && k === "Escape") { cancelEdit(); return true; }
  if (vz.edited && k === "Enter") { saveEdit(true); return true; }
  if (e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey) {
    if (k === "F") { flipView(); return true; }
    if (k === "R") { rotateView(); return true; }
    if (k === "C") { cropView(); return true; }
  }
  if (e.ctrlKey && k === "0") { zoomTo(1); return true; }
  if (e.ctrlKey && (k === "=" || k === "+")) { zoomTo(vz.scale * 1.25); return true; }
  if (e.ctrlKey && k === "-") { zoomTo(vz.scale / 1.25); return true; }
  if (!e.ctrlKey && k === "`") { fitView(); return true; }
  return false;
}

{
  const box = $("v-media");
  box.addEventListener("wheel", (e) => {
    if (!vz.nw || vz.crop) return;
    e.preventDefault();
    const r = box.getBoundingClientRect();
    zoomTo(vz.scale * (e.deltaY < 0 ? 1.15 : 1 / 1.15), e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
  box.addEventListener("dblclick", (e) => {
    if (!vz.nw || vz.crop) return;
    const r = box.getBoundingClientRect();
    if (vz.fit) zoomTo(Math.abs(vz.scale - 1) < 0.05 ? 2 : 1, e.clientX - r.left, e.clientY - r.top);
    else fitView();
  });
  box.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || vz.crop || !box.classList.contains("pannable") || e.target.tagName !== "IMG") return;
    e.preventDefault();
    box.setPointerCapture(e.pointerId);
    let lx = e.clientX, ly = e.clientY;
    const move = (ev) => { vz.x += ev.clientX - lx; vz.y += ev.clientY - ly; lx = ev.clientX; ly = ev.clientY; vApply(); };
    const up = () => { box.removeEventListener("pointermove", move); box.removeEventListener("pointerup", up); };
    box.addEventListener("pointermove", move);
    box.addEventListener("pointerup", up);
  });
  new ResizeObserver(() => { if (!$("viewer").hidden) vApply(); }).observe($("v-media"));  // (the window, the details, the sidebar)
  $("v-zoom-range").addEventListener("input", (e) => zoomTo(ZMIN * Math.pow(ZMAX / ZMIN, Number(e.target.value) / 1000)));
  $("v-flip").onclick = flipView;
  $("v-rotate").onclick = rotateView;
  $("v-crop").onclick = cropView;
  $("v-actual").onclick = () => zoomTo(1);
  $("v-fit").onclick = fitView;
}

// the picture on show, and its place in the list after a refresh. Moved out of this view, say: it stays the one its
// details and keys are about, and `viewing` is where the one after it is now (gone: true), so → goes there and ← to the one before
async function followShown(gen) {
  await loadNear(viewing);
  if (gen !== state.gen || !shown || viewing < 0) return;
  const i = indexOfId(shown.id);
  gone = i < 0;
  if (gone) {
    const next = firstOf(nextUp);
    viewing = next >= 0 ? next : nextUp.length ? Math.min(viewing, state.total) : state.total;
  } else {
    viewing = i;
    shown = itemAt(i);
  }
  showPlace();
}
function showPlace() {
  $("v-pos").textContent = gone ? `Not in this view now (${state.total.toLocaleString()})` : `${(viewing + 1).toLocaleString()} of ${state.total.toLocaleString()}`;
  $("v-prev").disabled = viewing <= 0;
  $("v-next").disabled = viewing >= state.total - (gone ? 0 : 1);
}

async function refreshViewer() {
  if (!shown) return;
  showPlace();
  renderMarks(shown);  // (its stars and flag too: an Undo changes them)
  loadDetails(shown);
}

function tagEditor(info) {
  const wrap = h("div.tags");
  const input = h("input.tag-input", { type: "text", placeholder: "Add a tag", "aria-label": "Add a tag", autocomplete: "off", spellcheck: false });
  const list = h("datalist", { id: `tags-${info.id}` });
  input.setAttribute("list", list.id);
  const render = (tags) => {
    wrap.replaceChildren(...tags.map((t) => h("span.chip.tag" + (t.source === "workflow" || t.source === "site" ? ".wf" : ""),
      { title: t.source === "workflow" ? "From the workflow's Gallery Info node" : t.source === "site" ? "From the page it was saved from" : "Your tag" },
      filterLink("tag", t.name),
      h("button.x", { type: "button", "aria-label": `Remove the tag ${t.name}`, onclick: () => change({ remove: [t.name] }) }, icon("remove")))), input, list);
  };
  const change = async (body) => {
    try {
      const { tags } = await api(`/file/${info.id}/tags`, { method: "POST", body });
      const here = wrap.contains(document.activeElement);
      render(tags);
      if (here) input.focus();
    } catch (e) { toast(e.message, true); }
  };
  onLeft(input, wrap, () => {  // (left without Enter: meant all the same, as a note is)
    const name = input.value.trim();
    if (!name) return;
    input.value = "";
    change({ add: [name] });
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && input.value.trim()) { e.preventDefault(); change({ add: [input.value.trim()] }); input.value = ""; }
    if (e.key === "Escape") { e.preventDefault(); input.value = ""; $("v-media").focus({ preventScroll: true }); }
    e.stopPropagation(); // typing here isn't a shortcut
  });
  let asked = 0, wait = null;
  input.addEventListener("input", () => {
    clearTimeout(wait);
    wait = setTimeout(async () => {
      const me = ++asked;
      const { items } = await api(`/suggest?field=tag&q=${encodeURIComponent(input.value)}`).catch(() => ({ items: [] }));
      if (me === asked) list.replaceChildren(...items.map((t) => h("option", { value: t.name })));
    }, 150);
  });
  render(info.tags);
  return wrap;
}

async function reveal(info) {
  await api(`/file/${info.id}/reveal`, { method: "POST" }).catch((e) => toast(e.message, true));
}

function setDetails(open) {
  $("viewer").classList.toggle("no-details", !open);
  $("v-details").setAttribute("aria-pressed", String(open));
  $("v-details").title = open ? "Hide details (I)" : "Show details (I)";
  store.set("details", open);
}

// dragging pictures out of the window - to Explorer or the desktop (a copy), to ComfyUI (its workflow, or an input) - as
// the files themselves: the window starts Windows' own file drag. A drop on an album in the sidebar adds them to it.
let dragOut = null;  // {selection, n}: what's being dragged out right now
async function dragOutFiles(e, sel, n, it) {
  const trash = state.view === "trash";
  if (!lastStatus?.native_drag) {  // in a browser: one file, by its address (Chrome saves it where it's dropped)
    e.dataTransfer.clearData();
    if (n === 1 && it) e.dataTransfer.setData("DownloadURL", `application/octet-stream:${it.name}:${new URL(media("file", it.id), location.href)}`);
    dragOut = { selection: sel, n, trash, page: true };  // (an album here takes it: cleared when the drag ends)
    return;
  }
  e.preventDefault();  // (not the page's own drag: Windows' file drag takes over, the mouse button still down)
  dragOut = { selection: sel, n, trash };
  try {
    await api("/drag", { method: "POST", body: { selection: sel } });
  } catch (ex) { toast(ex.message, true); }
  setTimeout(() => { dragOut = null; }, 200);
}
// files dragged over the window (ours, or from Explorer) aren't opened in it: an album takes ours, a folder takes both
// (ours move there, Explorer's are copied in), and so do the pictures while a folder is shown
const fromExplorer = (e) => !dragOut && !draggingDir && e.dataTransfer?.types?.includes("Files");
const shownFolder = () => (state.view === "folder" ? state.folders.find((f) => f.id === state.folder && f.online) : null);
scroller.addEventListener("dragover", (e) => {
  if (!fromExplorer(e) || !shownFolder()) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = "copy";
  scroller.classList.add("drop-in");
});
scroller.addEventListener("dragleave", (e) => { if (!scroller.contains(e.relatedTarget)) scroller.classList.remove("drop-in"); });
scroller.addEventListener("drop", (e) => {
  scroller.classList.remove("drop-in");
  const f = shownFolder();
  if (!fromExplorer(e) || !f) return;
  e.preventDefault();
  copyIn(e.dataTransfer, f, state.sub || "");
});
let hinted = false;  // (once per drag: where Explorer's files can go, when they're over a place that won't take them)
document.addEventListener("dragover", (e) => {
  if (!e.dataTransfer?.types?.includes("Files") || e.defaultPrevented) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = "none";
  if (fromExplorer(e) && !hinted && !e.target.closest?.("#side, .side")) {
    hinted = true;
    toast("To copy files in, drop them on a folder in the sidebar, or on the pictures while a folder is open.");
  }
});
document.addEventListener("dragleave", (e) => { if (!e.relatedTarget) hinted = false; });
document.addEventListener("drop", (e) => { hinted = false; if (e.dataTransfer?.types?.includes("Files")) e.preventDefault(); });
document.addEventListener("dragend", () => { if (dragOut?.page) setTimeout(() => { dragOut = null; }, 0); });

let viewerHold = null;
let ahead = [], cameFrom = -1;
/** The next picture the way you're going, fetched and decoded once this one is there: it's shown at once then. */
function getAhead(i, el) {
  const next = itemAt(i + (cameFrom > i ? -1 : 1));
  cameFrom = i;
  if (!next || next.kind === "video" || next.size > 60e6 || ahead.some((im) => im.dataset.id === String(next.id))) return;
  const get = () => {
    if (viewing !== i) return;
    const im = h("img", { src: media("file", next.id), "data-id": next.id });
    im.decode?.().catch(() => {});
    ahead = [...ahead.slice(-1), im];
  };
  if (el.complete || el.tagName !== "IMG") get();
  else el.addEventListener("load", get, { once: true });
}

function closeViewer() {
  if ($("viewer").hidden) return;
  viewerHold?.();
  viewerHold = null;
  if (slides) slideshow(false);
  if (vz.edited) cancelEdit();
  $("viewer").hidden = true;
  $("v-media").replaceChildren();
  const i = viewing, id = shown?.id;
  viewing = cameFrom = -1;
  ahead = [];
  shown = null;
  if (state.view === "recent" || state.stale) {  // what you just opened moved to the top; or files came meanwhile
    const inSide = !!document.activeElement?.closest?.("#side"), done = reload(false), gen = state.gen;
    if (i >= 0 && !inSide) done.then(async () => {  // (back to the picture that was open, wherever it is now)
      if (gen === state.gen) await loadNear(i);
      if (gen !== state.gen || !$("viewer").hidden || isPage() || !state.total) return;
      const at = indexOfId(id);
      focusTile(at >= 0 ? at : Math.min(i, state.total - 1));
    });
  } else if (i >= 0 && !document.activeElement?.closest?.("#side")) focusTile(i);
}

// the slideshow: the view, one after another at the pace you chose, round again at the end; P (or the button) stops it
let slides = null;
function slideshow(on) {
  clearInterval(slides);
  slides = on ? setInterval(() => {
    if (vz.edited || $("viewer").hidden) return slideshow(false);
    const next = viewing + (gone ? 0 : 1), i = next < state.total ? next : 0;
    if (itemAt(i)) openViewer(i);
    else loadPage(Math.floor(i / PAGE)).then(() => openViewer(i));
  }, store.get("slidePace", 4) * 1000) : null;
  $("v-play").setAttribute("aria-pressed", String(!!slides));
  $("v-play").title = slides ? "Stop the slideshow (P)" : "Slideshow (P); right-click for its pace";
  if (on) toast(`Slideshow: every ${store.get("slidePace", 4)} seconds. P stops it.`);
}
function paceMenu(anchor) {
  menu(anchor, [2, 4, 8, 15].map((s) => ({ label: `Every ${s} seconds`, icon: store.get("slidePace", 4) === s ? "check" : null,
    onclick: () => { store.set("slidePace", s); if (slides) slideshow(true); } })));
}

// Undo, in the viewer too: a flip, turn or crop not saved yet goes first; then the last thing you did, and the viewer
// goes to the picture it was about (a reject moved on to the next one, a delete took it out of the view)
function undoHere() {
  if (!$("viewer").hidden && vz.edited) { cancelEdit(); toast("The edit is gone; nothing was saved."); return; }
  org.undoLast();
}
org.onUndone(async (ids) => {
  if ($("viewer").hidden || vz.edited || ids.includes(shown?.id)) return;
  await loadNear(viewing);
  if ($("viewer").hidden || vz.edited) return;
  const i = firstOf(ids);
  if (i >= 0) openViewer(i);
});

function step(d) {
  if (vz.edited) return toast("Save or cancel the edit first.");
  const i = viewing + (gone && d > 0 ? d - 1 : d);
  if (i < 0 || i >= state.total) return;
  if (itemAt(i)) openViewer(i);
  else loadPage(Math.floor(i / PAGE)).then(() => openViewer(i));
}

// ---------------------------------------------------------------- status
let lastStatus = null, wasReading = false, pollTimer = null, lastFiles = -1, lastMeta = -1, lastOffline = 0, toldUpdate = null, lastDated = 0, askedKind = false, redatedAt = 0;

// what the library is for decides the words (People, Characters or both), the sidebar's shortcuts, and what Statistics and the details show
function applyKinds(kinds) {
  lib.kinds = kinds;
  document.body.dataset.kinds = (kinds || ["ai"]).join(" ");
  $("characters-label").textContent = who();
  const nav = $("kind-nav");  // a library for more than one: a shortcut to each part of it
  nav.hidden = !kinds || kinds.length < 2;
  $("view-artists").hidden = !(kinds || []).includes("illustrations");  // who made them
  const part = { ai: "ai", photo: "photos", illustration: "illustrations" };
  for (const b of nav.querySelectorAll("[data-is]")) b.hidden = !(kinds || []).includes(part[b.dataset.is]);
  if (!$("viewer").hidden && shown) loadDetails(shown);
}

// Recipes (Settings, Model Librarian and ComfyUI): in the sidebar while they're on and Model Librarian's folder is found
function applyRecipes(n) {
  const was = lib.recipes;
  lib.recipes = n ?? null;
  $("view-recipes").hidden = lib.recipes == null;
  $("recipe-count").textContent = n ? n.toLocaleString() : "";
  if (was != null && lib.recipes == null && (state.view === "recipes" || state.view === "recipe")) selectView("all");
}

// asked once per library, the first time it opens in a version that knows about kinds: one or more
function askKind() {
  const boxes = KINDS.map(([k, label, text]) => h("label.kind-choice", {}, h("input", { type: "checkbox", value: k }), h("span.kc", {}, h("b", {}, label), h("span", {}, text))));
  const go = h("button.btn.primary", { type: "submit", disabled: true }, "Done");
  for (const b of boxes) b.querySelector("input").addEventListener("change", () => { go.disabled = !boxes.some((x) => x.querySelector("input").checked); });
  const dlg = h("dialog.dialog.kind-ask", { "aria-label": "What's this library for?" }, h("form", { method: "dialog", onsubmit: async (e) => {
    e.preventDefault();
    const kinds = boxes.map((b) => b.querySelector("input")).filter((i) => i.checked).map((i) => i.value);
    try {
      const r = await api("/library/kind", { method: "POST", body: { kinds } });
      applyKinds(r.kinds);
      dlg.close();
    } catch (ex) { toast(ex.message, true); }
  } },
    h("h2", {}, "What's this library for?"),
    h("p.dialog-text", {}, "Tick one or more. It decides what the Gallery shows: what made each file, the day each photo was taken, Characters or People. You can change it any time in Settings."),
    h("div.kind-choices", {}, boxes),
    h("div.row.end", {}, go)));
  dlg.addEventListener("keydown", (e) => { if (e.key !== "Escape") e.stopPropagation(); });
  dlg.addEventListener("cancel", (e) => e.preventDefault());  // a choice, not something to dismiss
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}

for (const b of $("kind-nav").querySelectorAll("[data-is]")) b.onclick = () => openFromStats([{ key: "is", value: b.dataset.is }]);

// the status bar's progress: what's being done in the background, how far along, and the time left (from the pace so far)
const sbBar = progressBar(".sb"), sbLeft = h("span.sb-left");
sbBar.hidden = true;
$("status").after(sbBar, sbLeft);
$("status").addEventListener("click", () => {
  if (lastStatus?.paused && !lastStatus.job) api("/watching", { method: "POST", body: { paused: false } }).then(() => { toast("Watching the folders again: looking through them for what came meanwhile."); pollSoon(); }).catch((e) => toast(e.message, true));
  else job.reopen?.();
});
window.mlgOpen = (view) => selectView(view);  // (the tray's menu: New downloads)
let bg = null;  // {key, total, pace}: the background task being followed
function bgProgress(key, done, total) {
  if (!bg || bg.key !== key) bg = { key, pace: new Pace() };
  return { f: total ? done / total : null, left: total ? bg.pace.update(done, total) : null };
}
const SHOW_FROM = 40;  // a task this small is over before a bar would mean anything

function statusLine(st) {
  if (st.job) {  // a job of yours (an Eagle library brought in) whose dialog you hid: click to open it again
    const j = st.job, bytes = j.bytes_total > 0;
    const p = j.stop ? { f: null, left: null } : bgProgress(`job:${j.title}`, bytes ? j.bytes || 0 : j.done || 0, bytes ? j.bytes_total : j.total || 0);
    const what = j.stop ? "stopping…" : j.total && j.done < j.total ? `${(j.done || 0).toLocaleString()} of ${j.total.toLocaleString()}` : j.state === "reading" ? "reading…" : "tags, albums, ratings and notes…";
    return { text: `${j.title}: ${what}`, ...p, job: true };
  }
  if (st.scanning) {  // how many it holds, from the last time it was looked through: a guess, until it's done
    const f = state.folders.find((x) => x.id === st.scanning.folder), seen = st.scanning.seen || 0;
    const known = f && f.file_count > seen && f.file_count >= SHOW_FROM ? f.file_count : 0;
    return { text: `Indexing ${baseName(st.scanning.path)}: ${plural(seen, "file")} found`, ...(known ? bgProgress(`scan:${f.id}`, seen, known) : { f: null, left: null }) };
  }
  if (st.queued) return { text: "Indexing…", f: null, left: null };
  const task = [["thumbs", st.thumbs_pending, "Making thumbnails"], ["meta", st.meta_pending, "Reading prompts and settings"],
    ["dates", st.dates_pending, "Reading the dates pictures were taken"], ["credits", st.credits_pending, "Looking for who made them"]].find((t) => t[1]);
  if (task) {
    const [key, n, label] = task;
    if (!bg || bg.key !== key) bg = { key, pace: new Pace(), total: n };
    bg.total = Math.max(bg.total, n);  // more came in meanwhile: they're part of it
    const p = bg.total >= SHOW_FROM ? bgProgress(key, bg.total - n, bg.total) : { f: undefined, left: null };
    return { text: `${label}: ${n.toLocaleString()} to go`, ...p };
  }
  bg = null;
  if (st.paused) return { text: "Not watching the folders (paused from the tray): click to start again", f: undefined, left: null, resume: true };
  return { text: st.files ? `Up to date · ${plural(st.files, "file")}` : "Up to date", f: undefined, left: null };
}

let pollCount = 0;
// a camera card put in (its drive has a DCIM folder): offered for importing, once (not the ones in at the start)
let knownCards = null;
function cardsIn(cards) {
  const added = knownCards ? cards.filter((d) => !knownCards.includes(d)) : [];
  knownCards = cards;
  if (!added.length) return;
  const drive = added[0];
  const t = showToast(h("div.toast", { role: "status" }, h("span", {}, `A camera card is in (${drive.replace(/\\$/, "")}).`),
    h("button.btn.small", { type: "button", onclick: () => { t.remove(); org.importDialog(state.folders, { drive }); } }, "Import…")), 15000);
}

async function poll() {
  clearTimeout(pollTimer);
  const asked = privateTurn();
  try {
    const st = await api("/status");
    applyPrivate(st.private, asked);
    lastStatus = st;
    const reading = !!(st.scanning || st.queued);
    if (reading !== wasReading) {  // (Indexing..., or that nothing was found: a view with nothing in it says which)
      wasReading = reading;
      if (!$("empty").hidden && !queryString()) showEmpty();
    }
    if (JSON.stringify(st.kinds) !== JSON.stringify(lib.kinds)) applyKinds(st.kinds);
    if (st.kinds === null && !askedKind) { askedKind = true; askKind(); }
    applyRecipes(st.recipes);
    $("view-downloads").hidden = !st.inbox_on;
    cardsIn(st.cards || []);
    const busy = st.scanning || st.queued || st.thumbs_pending || st.meta_pending || st.job;
    $("status-dot").classList.toggle("busy", !!(busy || st.dates_pending || st.credits_pending));
    if (st.job && (st.job.state === "done" || st.job.state === "failed")) {  // ended while its dialog wasn't open (hidden, or the window reloaded)
      if (!job.following && !job.told) {
        const r = st.job.result;
        if (st.job.state === "failed") toast(`${st.job.title} didn't finish: ${st.job.error || "something went wrong"}.`, true);
        else org.done(r, `${st.job.title}: ${plural(r.files || 0, "file")} got their tags, albums and ratings${r.copied ? `; ${plural(r.copied, "file")} copied in` : ""}${r.stopped ? `; stopped, ${plural(r.stopped, "item")} not copied` : ""}.`);
        api("/eagle/seen", { method: "POST" }).catch(() => {});
      }
      st.job = null;
    }
    const line = statusLine(st);
    $("status").textContent = line.text;
    $("status").classList.toggle("job", !!((line.job && job.reopen) || line.resume));
    $("status").title = line.job && job.reopen ? "Open it again" : line.resume ? "Watch the folders again" : "";
    sbBar.hidden = line.f === undefined;  // (undefined: no bar; null: one that sweeps, how much is left not known yet)
    if (line.f !== undefined) sbBar.set(line.f);
    sbLeft.textContent = fmtLeft(line.left);
    $("status-right").textContent = st.thumbs_failed ? `${plural(st.thumbs_failed, "file")} without a thumbnail` : "";
    const searching = !!queryString();
    if (st.offline !== lastOffline) { lastOffline = st.offline; loadFolders(); } // a folder went (or came back)
    // dates taken found since: files moved to their day (while a big photo library is read, every 10 s, then once at the end)
    const redated = st.dates_moved !== lastDated && (!st.dates_pending || Date.now() - redatedAt > 10000);
    if (redated) { lastDated = st.dates_moved; redatedAt = Date.now(); }
    if (st.files !== lastFiles || redated || (searching && st.meta_pending !== lastMeta)) {
      lastFiles = st.files;
      await loadFolders();
      if ($("viewer").hidden && !isPage()) reload(false); // never pull the list from under an open file
      else state.stale = true; // ...but bring it up to date once it's closed
    } else if (st.thumbs_pending && $("viewer").hidden && !isPage()) {
      // thumbnails made meanwhile: tiles waiting for one pick it up when their page is fetched again
      state.shownPages = onScreen(); // (still answering for the tiles on screen meanwhile)
      state.pages = new Map();
      draw();
    }
    lastMeta = st.meta_pending;
    $("trash-count").textContent = st.trash ? st.trash.toLocaleString() : "";
    $("inbox-count").textContent = st.inbox ? st.inbox.toLocaleString() : "";
    $("inbox-count").hidden = !st.inbox;
    if (st.update && st.update !== toldUpdate) { toldUpdate = st.update; toast(`Model Librarian Gallery ${st.update} is out: Settings, Updates.`); }
    if (busy || st.meta_pending || ++pollCount % 8 === 0) loadCharacters(); // matches change as files are read
    pollTimer = setTimeout(poll, busy ? 1500 : 4000);
  } catch {
    pollTimer = setTimeout(poll, 4000);
  }
}
const pollSoon = () => { clearTimeout(pollTimer); pollTimer = setTimeout(poll, 300); };

// ---------------------------------------------------------------- wiring
$("private-bar").onclick = () => showPrivate(false);
$("add").onclick = (e) => menu(e.currentTarget, [
  { label: "Add a folder…", icon: "folder", onclick: addFolder },
  { label: "Import from a camera card…", icon: "restore", onclick: () => org.importDialog(state.folders) },
]);
$("view-all").onclick = () => selectView("all");
$("view-recent").onclick = () => selectView("recent");
$("view-random").onclick = () => selectView("random");
$("view-stats").onclick = () => selectView("stats");
$("view-trash").onclick = () => selectView("trash");
$("view-duplicates").onclick = () => selectView("duplicates");
$("view-history").onclick = () => selectView("history");
$("view-settings").onclick = () => selectView("settings");
$("album-new").onclick = newAlbum;
$("smart-new").onclick = () => editSmart();
$("album-tidy").onclick = tidyAlbums;
$("empty-trash").onclick = () => org.emptyTrash(null, state.total);
$("view-characters").onclick = () => selectView("characters");
$("view-review").onclick = () => selectView("review");
$("view-tags").onclick = () => selectView("tags");
$("view-artists").onclick = () => selectView("artists");
$("view-recipes").onclick = () => selectView("recipes");
$("save-search").onclick = saveSearch;
// Swipe (in the sidebar): the pictures you're looking at, one at a time; on another screen (or the Trash), all of them
$("view-swipe").onclick = () => {
  const grid = !isPage() && state.view !== "trash";
  const view = grid ? { sort: sortFor() === "viewed" ? "newest" : sortFor(), folder: state.folder, kind: state.kind, q: viewQuery(), seed: state.seed } : { sort: "newest", q: "" };
  const title = grid ? $("view-title").textContent + (queryString() ? ` · ${queryString()}` : "") : "All";
  swipeReview(view, title,
    { onClose: (t) => { if (t.kept || t.deleted) { org.done(null, `Swipe review: ${plural(t.kept, "kept", "kept")}, ${plural(t.deleted, "deleted", "deleted")}.`); } } });
};
$("v-play").onclick = () => slideshow(!slides);
$("v-panel").addEventListener("focusin", () => { if (slides) slideshow(false); });  // (the next picture would wipe what you're typing)
$("v-play").oncontextmenu = (e) => { e.preventDefault(); paceMenu(e.currentTarget); };
$("v-media").addEventListener("dragstart", (e) => {
  const it = shown;
  if (!it || vz.crop || $("v-media").classList.contains("pannable")) { e.preventDefault(); return; }  // (zoomed in: a drag pans)
  dragOutFiles(e, [it.id], 1, it);
});
$("view-downloads").onclick = () => selectView("downloads");
$("shuffle").onclick = () => selectView("random");
$("side-hide").onclick = () => setSide(true);
$("side-show").onclick = () => setSide(false);
$("side-show-page").onclick = () => setSide(false);
function viewPanel(anchor) {
  const seg = (opts, cur, pick) => {
    const wrap = h("div.seg.small", { role: "group" });
    const paint = (v) => wrap.querySelectorAll("button").forEach((b) => { b.setAttribute("aria-pressed", String(b.dataset.v === v)); b.classList.toggle("on", b.dataset.v === v); });
    for (const [v, label] of opts) wrap.append(h("button", { type: "button", "data-v": v, onclick: () => { paint(v); pick(v); } }, label));
    paint(cur);
    return wrap;
  };
  const sw = (on, set, label) => {
    const b = h("button.switch", { type: "button", role: "switch", "aria-checked": String(on), "aria-label": label,
      onclick: () => { const v = b.getAttribute("aria-checked") !== "true"; b.setAttribute("aria-checked", String(v)); set(v); } });
    return b;
  };
  const row = (label, ...controls) => h("div.vp-row", {}, h("span.vp-label", {}, label), h("div.vp-ctl", {}, ...controls));
  const show = (key) => (v) => { state.show[key] = v; store.set("show", state.show); clearGrid(); draw(); };
  const restyle = () => { clearGrid(); draw(); };
  const fixedSort = ["random", "recent", "trash"].includes(state.view);
  const by = Object.keys(SORT_BY).find((k) => SORT_BY[k].includes(state.sort)) || "date";
  const sortBy = h("select", { "aria-label": "Sort by", onchange: () => setSort(sortBy.value, 0) },
    Object.entries(SORT_BY_NAMES).map(([k, v]) => h("option", { value: k, selected: k === by }, v)));
  const dir = h("button.icon-btn.small.vp-dir", { type: "button", "aria-label": "Which way round", title: SORT_NAMES[state.sort],
    onclick: () => { const [a, b] = SORT_BY[sortBy.value]; setSort(sortBy.value, state.sort === a ? 1 : 0); } },
  icon("sort"));
  const paintDir = () => { dir.classList.toggle("up", SORT_BY[sortBy.value][1] === state.sort); dir.title = SORT_NAMES[state.sort]; };
  function setSort(k, which) { state.sort = SORT_BY[k][which]; store.set("sort", state.sort); paintDir(); renderToolbar(); reload(true); }
  paintDir();
  const groupNames = { ...GROUP_NAMES, character: who(false) };
  const offered = Object.keys(GROUP_NAMES).filter((k) => !["model", "lora"].includes(k) || has("ai"));
  const groupBy = h("select", { "aria-label": "Group by", title: "Headings over the grid: each day (when sorted by date), or each checkpoint, LoRA, character or folder",
    onchange: () => { state.group = groupBy.value; store.set("group", state.group); reload(true); } },
  offered.map((k) => h("option", { value: k, selected: k === state.group }, groupNames[k])));
  const info = h("select", { "aria-label": "Info line", onchange: () => { state.show.infoKind = info.value; store.set("show", state.show); restyle(); } },
    Object.entries(INFO_NAMES).map(([k, v]) => h("option", { value: k, selected: k === state.show.infoKind }, v)));
  const body = h("div.vp", {},
    row("Layout", seg([["grid", "Grid"], ["waterfall", "Waterfall"]], state.layout, (v) => {
      state.layout = v; store.set("layout", v); clearGrid(); if (v === "waterfall") loadShapes(); else { state.shapes = null; draw(); }
    })),
    row("Thumbnails", seg([["speed", "Speed"], ["quality", "Quality"]], state.quality, (v) => { state.quality = v; store.set("quality", v); restyle(); })),
    h("div.menu-sep"),
    fixedSort ? null : row("Sort by", sortBy, dir),
    ["trash", "recent"].includes(state.view) ? null : row("Group by", groupBy),
    has("ai") ? row("Stack batches", sw(state.stack, (v) => { state.stack = v; store.set("stack", v); reload(true); },
      "A batch (the same prompt and settings, made minutes apart) as one tile, in a folder or everything, while there's no search")) : null,
    row("Show", seg(Object.entries({ "": "All", image: "Images", video: "Videos" }), state.kind, (v) => {
      state.kind = v; store.set("kind", v); renderToolbar(); reload(true);
    })),
    h("div.menu-sep"),
    row("Name", sw(state.show.name, show("name"), "Show the name")),
    row("Info", info, sw(state.show.info, show("info"), "Show an info line")),
    row("Extension label", sw(state.show.ext, show("ext"), "Show the extension label")),
    row("Ratings and favourites", sw(state.show.badges, show("badges"), "Show ratings, favourites and picks")),
    row("Next after a pick or reject", sw(state.show.cullNext !== false, (v) => { state.show.cullNext = v; store.set("show", state.show); }, "Move on to the next picture after a pick or reject")),
    row("What made it", sw(state.show.made, show("made"), "Show the model family colour and the checkpoint")),
    h("div.menu-sep"),
    row("Sidebar", sw(!$("app").classList.contains("side-hidden"), (v) => setSide(!v), "Show the sidebar")),
    row("Details beside a file", sw(!$("viewer").classList.contains("no-details"), (v) => setDetails(v), "Show the details panel")),
    h("button.btn.vp-refresh", { type: "button", onclick: () => { closeMenu(); loadFolders(); reload(false); pollSoon(); } }, icon("rescan"), "Refresh"));
  menu(anchor, [{ node: body }], { cls: "view-panel" });
}
$("view-btn").onclick = (e) => viewPanel(e.currentTarget);

// tile size, keeping the file at the top of the screen where it is
function setTile(n) {
  n = Math.max(TILE_MIN, Math.min(TILE_MAX, Math.round(n)));
  $("zoom-range").value = n;
  if (n === state.tile) return;
  const L = layout(), top = scroller.scrollTop - sizer.offsetTop;
  let keep = null;
  for (const [i, el] of tiles) if (el.offsetTop + el.offsetHeight > top && (keep === null || i < keep)) keep = i;
  const off = keep !== null ? place(keep, L).top - top : 0;
  state.tile = n;
  store.set("tile", n);
  showDensity();
  if (keep !== null) scroller.scrollTop = place(keep, layout()).top + sizer.offsetTop - off;
  draw();
}
// three sizes to jump between (Ctrl+1, 2, 3); the one the slider is at, if it's at one, is pressed
const DENSITY = [...$("density").querySelectorAll("button")];
function showDensity() {
  for (const b of DENSITY) b.setAttribute("aria-pressed", String(Number(b.dataset.tile) === state.tile));
}
for (const b of DENSITY) b.onclick = () => setTile(Number(b.dataset.tile));
showDensity();
$("zoom-range").min = TILE_MIN;
$("zoom-range").max = TILE_MAX;
$("zoom-range").value = state.tile;
$("zoom-range").oninput = (e) => setTile(Number(e.target.value));
$("zoom-out").onclick = () => setTile(state.tile / 1.15);
$("zoom-in").onclick = () => setTile(state.tile * 1.15);
scroller.addEventListener("wheel", (e) => {
  if (!e.ctrlKey) return;
  e.preventDefault(); // the grid zooms, not the page
  setTile(state.tile * (e.deltaY < 0 ? 1.1 : 1 / 1.1));
}, { passive: false });
$("help-btn").onclick = () => showHelp();
$("f-fav").onclick = () => {
  if (state.chips.some((c) => c.key === "is" && c.value === "fav")) removeChips((c) => c.key === "is" && c.value === "fav");
  else addChip("is", "fav");
};
$("f-rating").onchange = (e) => {
  const v = e.target.value;
  state.chips = state.chips.filter((c) => c.key !== "rating");
  if (v !== "") state.chips.push({ key: "rating", value: v === "0" ? "0" : v === "5" ? "5" : `>=${v}` });
  searchChanged();
};
$("q").addEventListener("input", onInput);
$("q").addEventListener("focus", showSuggest);
$("q").addEventListener("blur", () => setTimeout(() => { $("suggest").hidden = true; }, 120));
$("q").addEventListener("keydown", (e) => {
  const input = $("q");
  if (e.key === "ArrowDown" && moveSuggest(1)) e.preventDefault();
  else if (e.key === "ArrowUp" && moveSuggest(-1)) e.preventDefault();
  else if (e.key === "Enter") {
    e.preventDefault();
    const items = $("suggest")._items || [];
    if (!$("suggest").hidden && suggestIndex >= 0 && items[suggestIndex]) return items[suggestIndex].pick();
    const { rest } = takeChips(input.value, true);
    input.value = rest;
    state.text = rest;
    $("suggest").hidden = true;
    searchChanged();
  } else if (e.key === "Backspace" && !input.value && state.chips.length) {
    state.chips.pop();
    searchChanged();
  } else if (e.key === "Escape") {
    if (!$("suggest").hidden) $("suggest").hidden = true;
    else if (input.value || state.chips.length) clearSearch();
    else { input.blur(); clearSel(); }
  }
  e.stopPropagation();
});
$("q-clear").onclick = () => { clearSearch(); $("q").focus(); };
$("search").addEventListener("mousedown", (e) => { if (e.target === $("search") || e.target === $("chips")) { e.preventDefault(); $("q").focus(); } });
scroller.addEventListener("scroll", () => requestAnimationFrame(draw), { passive: true });
new ResizeObserver(() => draw()).observe(scroller);
$("v-close").onclick = closeViewer;
$("v-prev").onclick = () => step(-1);
$("v-next").onclick = () => step(1);
$("v-fav").onclick = () => favourite(shown);
$("v-details").onclick = () => setDetails($("viewer").classList.contains("no-details"));
function showHelp() {
  if (document.querySelector("dialog.help")) return;
  const keys = [["Grid", [["← → ↑ ↓", "move between files"], ["Enter or Space", "open"], ["Ctrl+click, Shift+click", "select"], ["Ctrl+A", "select everything in view"],
    ["C", "compare the 2 – 8 selected"], ["S", "find pictures that look like it"], ["Delete", "move to the Trash"], ["Ctrl+C", "copy the files, to paste anywhere"], ["Ctrl+V", "paste pictures into the open folder"], ["Ctrl+Z", "undo the last change"], ["Alt+←", "back to where you were"], ["/ or Ctrl+F", "search"], ["Ctrl+B", "hide or show the sidebar"], ["Ctrl+Shift+P", "show or hide what's Private"],
    ["Ctrl+1, 2, 3", "compact, comfortable, large tiles"], ["Shift+F10", "a file's menu (or right-click)"]]],
    ["Folders, albums, characters", [["Arrows, Home, End", "move between them"], ["A letter, or a few", "to a name that starts so"], ["Enter", "open"], ["F2", "rename a folder or an album"], ["Delete", "delete it (an album's files stay)"], ["Shift+F10", "its menu"]]],
    ["Viewer", [["← →", "previous, next"], ["1 – 5, 0", "rate (again: clear)"], ["F", "favourite"], ["↑", "pick, then the next"], ["↓ or X", "reject, then the next"], ["U", "clear the pick or reject"], ["S", "find similar"], [", .", "a video: a frame back, on"], ["Shift+S", "a video: save this frame"], ["P", "slideshow (right-click its button: the pace)"], ["I", "details panel"], ["Delete", "move to the Trash"], ["Esc", "back"]]],
    ["Compare", [["Wheel, drag, double-click", "zoom and pan them all together"], ["← → ↑ ↓", "the next picture"], ["+ −", "zoom them all"], ["Shift+arrows", "pan them all, zoomed in"], ["0", "fit them all"], ["1 – 5", "rate it"], ["F", "favourite"], ["X", "drop it (again: bring it back)"], ["Space", "play or pause the videos"], ["Esc", "back"]]],
    ["Swipe", [["A or ←", "delete (to the Trash)"], ["D or →", "keep"], ["W or ↑", "favourite and keep"], ["1 – 5", "rate and keep"], ["Z", "take the last one back"]]],
    ["To review", [["Y / N", "yes, it's them / no"], ["← →", "next card"]]]];
  const words = [["lighthouse dusk", "words in the prompt, name, models or tags"], ['"paper cut"', "a phrase"], ["model:  lora:  vae:", "a model by (part of) its name"],
    ["lora:aurelia@0.6-0.8", "a LoRA at that strength (strength: any LoRA)"], ["tag:  album:  character:", "your tags, albums, characters"],
    ["rating:4  rating:2-4  rating:0", "rated 4 or more, 2 to 4, unrated"], ["is:fav  is:video  is:review", "favourites, videos, waiting for review"],
    ["date:today  date:7d  date:2026-10", "when it was made (also after: before: on:)"], ["seed:  steps:  cfg:  sampler:  size:1024x1024", "settings"],
    ["has:workflow  no:prompt  neg:blurry", "what's saved in it; words in the negative prompt"],
    ["artist:  site:pixiv  has:artist  has:source", "who made it, where it's from"],
    ["name:INK-*  name:*_v2  name:=a.png  name:/^ink-\\d+/", "its name begins, ends, is, a regex (also note: url: prompt: dir:)"],
    ["width:>1000  filesize:>2mb  shape:portrait", "its size and shape (height: duration: too)"],
    ["imported:7d  modified:>=2026-10-01", "when it came in, was changed (created: too)"],
    ["similar:<id>", "the pictures that look most like that file (S on it, or Find similar in its menu)"],
    ["(lora:a OR lora:b)  -(tag:wip OR tag:draft)", "either one; none of them (OR in capitals)"]];
  const table = (rows) => h("dl.help-list", {}, rows.map(([k, v]) => [h("dt", {}, h("kbd", {}, k)), h("dd", {}, v)]));
  const dlg = h("dialog.dialog.wide.help", { "aria-label": "Shortcuts and search" },
    h("div.help-body", {},
      h("h2", {}, "Shortcuts and search"),
      h("div.help-cols", {},
        h("div", {}, keys.map(([t, rows]) => [h("h3", {}, t), table(rows)])),
        h("div", {}, h("h3", {}, "Search"), table(words))),
      h("div.row.end", {}, h("button.btn.primary", { type: "button", onclick: () => dlg.close() }, "Done"))));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}

// an error in the page itself goes into the log on this PC (log.py), for Copy details in Settings: ten at most, no more often
let troubles = 0;
const trouble = (ex, at = "") => {
  const text = `${ex?.name || "Error"}: ${ex?.message || ex} ${/\/ui\/([\w.-]+)[^:]*:(\d+)/.exec(ex?.stack || at)?.slice(1).join(":") || ""}`;
  if (ex?.status !== undefined || ex?.offline || /ResizeObserver loop/.test(text) || troubles++ >= 10) return;  // (an answer from the Gallery is in there already)
  api("/trouble", { method: "POST", body: { text } }).catch(() => {});
};
addEventListener("error", (e) => trouble(e.error || e.message, `${e.filename}:${e.lineno}`));
addEventListener("unhandledrejection", (e) => trouble(e.reason));

document.addEventListener("keydown", (e) => {
  if (e.ctrlKey && e.shiftKey && !e.altKey && e.key.toLowerCase() === "p") {  // what's Private: shown, or away again (over anything that's open)
    e.preventDefault();
    e.stopPropagation();
    if (!e.repeat && (privateNow().shown || !document.querySelector("dialog[open], .swipe, .cmp"))) showPrivate(!privateNow().shown);
  }
}, true);
document.addEventListener("keydown", (e) => {
  const inField = e.target.closest?.("input, select, textarea");
  if (e.key === "?" && !inField && !document.querySelector("dialog[open], .menu, .preview, .swipe, .cmp")) { e.preventDefault(); showHelp(); return; }
  if (!$("viewer").hidden && inField && e.key === "Escape" && !document.querySelector("dialog[open], .menu")) {
    e.preventDefault();  // (the zoom slider, a list: Esc closes the viewer; a box you type in: Esc leaves it first)
    if (e.target.matches("input[type=range], select")) closeViewer();
    else e.target.blur();
    return;
  }
  if (slides && !$("viewer").hidden && !(e.key.toLowerCase() === "p" && !inField) && e.key !== " ") slideshow(false);  // anything else you do stops it (typing a tag too)
  if (document.querySelector("dialog[open], .preview, .menu, .swipe, .cmp")) return;  // (an overlay has the keys)
  const inSide = !!e.target.closest?.("#side");
  if (!$("viewer").hidden && !inField && !inSide && viewerKey(e)) { e.preventDefault(); return; }
  if (e.ctrlKey && ["=", "+", "-", "0"].includes(e.key) && $("viewer").hidden && !isPage()) {
    e.preventDefault();
    setTile(e.key === "0" ? 176 : state.tile * (e.key === "-" ? 1 / 1.15 : 1.15));
    return;
  }
  if (e.ctrlKey && !e.shiftKey && !e.altKey && ["1", "2", "3"].includes(e.key) && $("viewer").hidden && !isPage() && !inField) {
    e.preventDefault();
    setTile(Number(DENSITY[Number(e.key) - 1].dataset.tile));
    return;
  }
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z" && !inField) {
    e.preventDefault();
    undoHere();
    return;
  }
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "c" && !inField && !inSide && state.view !== "trash" && !String(getSelection())) {
    const at = e.target.closest?.(".tile") ? itemAt(Number(e.target.closest(".tile").dataset.i)) : null;
    const sel = !$("viewer").hidden ? shown && [shown.id] : isPage() ? null : selCount() ? selection() : at && [at.id];
    if (sel) { e.preventDefault(); copyOut(sel); }
    return;
  }
  if (e.key === "ArrowLeft" && e.altKey && !e.ctrlKey && !e.shiftKey && !e.metaKey) {
    e.preventDefault();  // (nor the browser's own Back, out of the Gallery)
    goBack();
    return;
  }
  if ($("viewer").hidden && !inField && !isPage()) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") { e.preventDefault(); selectAll(); return; }
    if (e.key === "Escape" && selCount()) { e.preventDefault(); clearSel(); return; }
    if (e.key.toLowerCase() === "c" && !e.ctrlKey && !e.metaKey && !e.altKey && canCompare() && !inSide) { e.preventDefault(); compareSelected(); return; }
    if (e.key.toLowerCase() === "s" && !e.ctrlKey && !e.metaKey && !e.altKey && !inSide && state.view !== "trash" && e.target.classList?.contains("tile")) {
      e.preventDefault(); findSimilar(itemAt(Number(e.target.dataset.i))); return;
    }
    if (e.key === "Delete" && e.repeat && !inSide) return e.preventDefault();  // (held down: the one, not the next ones too)
    if (e.key === "Delete" && state.view !== "trash" && !inSide) {  // (Delete on a sidebar row is that row's, not the grid's selection)
      const one = !selCount() && e.target.classList?.contains("tile") ? itemAt(Number(e.target.dataset.i)) : null;
      if (selCount()) { e.preventDefault(); org.trashFiles(selection()).then((r) => r && clearSel()); return; }
      if (one) { e.preventDefault(); org.trashFiles([one.id]); return; }
    }
  }
  // (a key held down answers for one picture, not for each that comes up after it)
  if (!$("viewer").hidden && !inField && !inSide && e.key === "Delete" && state.view !== "trash") { e.preventDefault(); if (!e.repeat) deleteViewing(); return; }
  if (e.ctrlKey && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "b") {
    e.preventDefault();
    setSide(!$("app").classList.contains("side-hidden"));
    return;
  }
  if ((e.ctrlKey && e.key.toLowerCase() === "f") || (e.key === "/" && !inField)) {
    if (!$("viewer").hidden) { if (e.ctrlKey) e.preventDefault(); return; }  // (not the browser's find bar over the picture)
    e.preventDefault();
    $("q").focus();
    $("q").select();
    return;
  }
  if (inField || e.ctrlKey || e.altKey || e.metaKey) return;
  if (inSide && !$("viewer").hidden && e.key !== "Escape") return;  // (the viewer's keys only from the viewer)
  if ($("viewer").hidden) {
    if (isPage()) return;  // (a page of its own scrolls with the arrows; the grid behind it is hidden)
    if (gridKey(e)) e.preventDefault();
    else if (e.key === "ArrowDown" || e.key === "ArrowRight") { if (state.total && !e.target.classList?.contains("tile")) { e.preventDefault(); focusTile(Math.max(0, state.focus)); } }
    return;
  }
  if (e.repeat && (/^[xuf0-5]$/i.test(e.key) || e.key === "ArrowUp" || e.key === "ArrowDown")) { e.preventDefault(); return; }
  if (e.key === "Escape") closeViewer();
  else if (e.key.toLowerCase() === "p") slideshow(!slides);
  else if (e.key === "ArrowRight") step(1);
  else if (e.key === "ArrowLeft") step(-1);
  else if (e.key.toLowerCase() === "i") setDetails($("viewer").classList.contains("no-details"));
  else if (/^[0-5]$/.test(e.key)) rate(shown, Number(e.key));  // (the picture on show, whatever the list did meanwhile)
  else if (e.key.toLowerCase() === "f") favourite(shown);
  else if (e.key === "S" && e.shiftKey && !$("v-frame").hidden) saveFrame(shown);
  else if ((e.key === "," || e.key === ".") && $("v-media").querySelector("video")) { e.preventDefault(); frameStep(e.key === "." ? 1 : -1); }
  else if (e.key.toLowerCase() === "s" && !e.ctrlKey && !e.metaKey && !e.altKey && state.view !== "trash") findSimilar(shown);
  else if (e.key === "ArrowUp" && !e.ctrlKey && !e.altKey && state.view !== "trash") { e.preventDefault(); flag(shown, 1); }
  else if ((e.key === "ArrowDown" || e.key.toLowerCase() === "x") && !e.ctrlKey && !e.metaKey && !e.altKey && state.view !== "trash") { e.preventDefault(); flag(shown, -1); }
  else if (e.key.toLowerCase() === "u" && !e.ctrlKey && !e.metaKey && !e.altKey && shown?.flag) flag(shown, shown.flag);
  else if (e.key === " ") { // a video plays or pauses
    const vid = $("v-media").querySelector("video");
    const onButton = e.target.closest?.("button, a, [role=button], summary");  // (Space on a focused button presses it)
    if (vid && e.target.tagName !== "VIDEO" && !onButton) { e.preventDefault(); if (vid.paused) vid.play(); else vid.pause(); }
  }
});

setSide(store.get("sideHidden", false));
setDetails(store.get("details", true));
renderChips();
loadCharacters();
loadAlbums();
loadFolders().then(() => { reload(true); poll(); org.jobsGoing(state.folders); });
