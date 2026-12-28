// Model Librarian Gallery: organising - the dialogs for tags, albums and moves, the Duplicates and History
// pages, and Undo. A selection is a list of file ids, or a whole view ({view: {...}}).

import { api, ask, baseName, cantLoad, emptyArt, failed, midName, fmtDate, fmtDur, fmtSize, h, holdFocus, icon, media, passing, plural, showToast, stars, store, toast } from "./util.js";
import { preview } from "./characters.js";

let refreshAll = () => {}, undone = () => {};
export function onChange(fn) { refreshAll = fn; }
export const refresh = (undone = false) => refreshAll(undone);
export function onUndone(fn) { undone = fn; }  // (fn(ids): the files the step undone was about, when they're few)

// a toast with Undo, after anything that changed files
export function done(res, text) {
  said(res, text);
  refreshAll();
}
// the same, where what's on screen is right already (res: {op}, a step in History; or {undo}, what takes it back)
export function said(res, text) {
  const t = showToast(h("div.toast", { role: "status" }, h("span", {}, text),
    res && (res.op || res.undo) ? h("button.btn.small", { type: "button", onclick: () => { t.remove(); if (res.undo) res.undo(); else undo(res.op); } }, "Undo") : null), 8000);
}

const stuck = new Set();  // steps Ctrl+Z has tried that can't be undone (all the way): it goes on to the one before
export async function undo(opId) {
  let r = null;
  try {
    r = await api(`/ops/${opId}/undo`, { method: "POST" });
    if (r.failed?.length) stuck.add(opId);
    toast(r.failed?.length ? `Undone, except ${plural(r.failed.length, "file")} that changed since.`
      : r.gone?.length ? `Undone, except ${plural(r.gone.length, "file")} emptied from the Trash since: look in the Windows Recycle Bin.` : r.what ? `Undone: ${r.what}.` : "Undone.");
  } catch (e) {
    if (passing(e)) return failed(e, () => undo(opId));  // (it can still be undone: not one to step over)
    stuck.add(opId);
    toast(e.message, true);
  }
  await refreshAll(true);
  if (r?.files?.length) await undone(r.files);
}

// a run of steps (History shows it as one line), undone together
async function undoRun(o) {
  try {
    const r = await api("/ops/undo", { method: "POST", body: { ids: o.steps.map((s) => s.id) } });
    const not = r.failed?.length || 0, gone = r.gone?.length || 0;
    toast(r.out ? `Undone, except ${plural(r.out, "file")} of a folder that isn't in the library any more: add it again, and they're in its Trash.`
      : not ? `Undone, except ${plural(not, "file")} that couldn't be put back right now.`
      : gone ? `Undone, except ${plural(gone, "file")} emptied from the Trash since: look in the Windows Recycle Bin.` : `Undone: ${o.summary}.`);
  } catch (e) { return failed(e, () => undoRun(o)); }
  await refreshAll(true);
}

// Ctrl+Z: the latest thing that can be undone (one at a time: two quick presses undo two steps, not the same one twice)
let undoing = Promise.resolve();
export function undoLast() {
  undoing = undoing.then(undoLatest, undoLatest);
  return undoing;
}
async function undoLatest() {
  let ops;
  try { ({ ops } = await api("/ops")); } catch (e) { return toast(e.message, true); }  // (not "Nothing to undo")
  const last = ops.find((o) => o.undoable && !stuck.has(o.id));
  if (!last) return toast("Nothing to undo.");
  await undo(last.id);
}

export function dialog(title, body, { submit, submitLabel = "OK", danger = false, wide = false, focus = null } = {}) {  // (focus: the box to start in, else the first)
  const err = h("p.form-err", { role: "alert" });
  const go = h("button.btn.primary" + (danger ? ".danger" : ""), { type: "submit" }, submitLabel);
  const dlg = h("dialog.dialog" + (wide ? ".wide" : ""), { "aria-label": title },
    h("form", { method: "dialog", onsubmit: async (e) => {
      e.preventDefault();
      go.disabled = true;
      try {
        if ((await submit()) !== false) dlg.close();
      } catch (ex) { err.textContent = ex.message; }
      go.disabled = false;
    } }, h("h2", {}, title), body, err,
      h("div.row.end", {}, h("button.btn", { type: "button", onclick: () => dlg.close() }, "Cancel"), go)));
  dlg.addEventListener("keydown", (e) => { if (e.key !== "Escape") e.stopPropagation(); });
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
  (focus || dlg.querySelector("input, select"))?.focus();
  return { dlg, err, go };
}

const what = (n) => (n === 1 ? "this file" : `these ${n.toLocaleString()} files`);

// ---------------------------------------------------------------- run through a workflow
// each picture through a ComfyUI workflow you've used that starts from a picture (runs.py): what goes, and how many, is said first
const RUN = { video: "To video", upscale: "Upscale", inpaint: "Inpaint", controlnet: "With ControlNet", image: "Image to image" };

export async function runDialog(selection) {
  const list = h("div.run-list", { role: "radiogroup", "aria-label": "Workflow" }, h("p.note", {}, "Looking through your pictures for workflows…"));
  const node = h("select", { "aria-label": "Your picture goes into" }), nodeRow = h("label.field-row", { hidden: true }, h("span", {}, "Goes into"), node);
  const seeds = h("select", { "aria-label": "Seeds" }, h("option", { value: "new" }, "A new random one for each"), h("option", { value: "same" }, "The workflow's own, the same for all"));
  const seedRow = h("label.field-row", { hidden: true }, h("span", {}, "Seed"), seeds);
  const said = h("p.dialog-text", { role: "status" });
  let pick = null, n = 0;
  const { dlg, go } = dialog("Run through a workflow", h("div", {}, list, nodeRow, seedRow, said), { wide: true, submitLabel: "Queue", submit: async () => {
    const r = await api("/runs", { method: "POST", body: { selection, workflow: pick.file_id, node: node.value, seeds: seeds.value } });
    toast(`${plural(r.queued, "picture")} queued in ComfyUI. What it makes arrives here if its output folder is in the library.`);
  } });
  go.disabled = true;
  const choose = (w) => {
    pick = w;
    node.replaceChildren(...w.loaders.map((l) => h("option", { value: l.id }, `${l.title} (${l.image.split("/").pop()})`)));
    nodeRow.hidden = w.loaders.length < 2;
    seedRow.hidden = !w.seeds;
    go.disabled = !n;
  };
  try {
    const [got, count] = await Promise.all([api("/runs"), api("/runs", { method: "POST", body: { selection, check: true } })]);
    if (!dlg.isConnected) return;
    if (!got.workflows.length) {
      list.replaceChildren(h("p.dialog-text", {}, `None of your ${got.all ? "" : "newest "}pictures was made by a ComfyUI workflow that starts from a picture (with a Load Image node). Run one in ComfyUI once, on any picture, and it's offered here.`));
      return;
    }
    n = count.n <= got.most ? count.n : 0;
    const left = count.left ? ` ${plural(count.left, "video")} or file that isn't here ${count.left === 1 ? "is" : "are"} left out.` : "";
    said.textContent = !count.n ? "None of the files you picked is a picture that's here right now."
      : count.n > got.most ? `You picked ${count.n.toLocaleString()} pictures: up to ${got.most} go at a time.`
      : `${plural(count.n, "picture")}: ${count.n === 1 ? "one run is" : `${count.n} runs are`} queued in ComfyUI at ${got.comfy}, with a copy of each picture in its input folder (model-librarian-gallery).${left} ${got.most} at a time at the most.`;
    go.textContent = n ? `Queue ${n}` : "Queue";
    list.replaceChildren(...got.workflows.map((w, i) => {
      const box = h("input", { type: "radio", name: "run-wf", checked: i === 0, onchange: () => choose(w) });
      return h("label.run-wf", {}, box, h("img", { src: media("thumb", w.file_id), alt: "", loading: "lazy" }),
        h("span", {}, h("b", {}, RUN[w.kind]), h("span.run-of", {}, [w.model, plural(w.nodes, "node"), `made ${w.n === 1 ? "one file" : `${w.n.toLocaleString()} files`}, last on ${fmtDate(w.last)}`].filter(Boolean).join(" · ")),
          w.text ? h("span.run-text", { title: w.text }, w.text) : null));
    }));
    choose(got.workflows[0]);
    list.querySelector("input").focus();
  } catch (e) { list.replaceChildren(h("p.form-err", { role: "alert" }, e.message)); }
}

// ---------------------------------------------------------------- export
// copies in a folder you pick: as they are, or smaller and/or in another format, with what made them kept or taken out
// (export.py); in the background, a toast saying how far it's got
export function exportDialog(selection, count) {
  const last = store.get("export", {});
  const dest = h("input", { type: "text", value: last.dest || "", placeholder: "E:\\Exports", "aria-label": "Folder", spellcheck: false });
  const choose = h("button.btn", { type: "button", onclick: async () => {
    try {
      const p = (await api("/folders/pick", { method: "POST" })).path;
      if (p) dest.value = p;
    } catch (e) { if (e.status !== 501) toast(e.message, true); else dest.focus(); }
  } }, "Choose…");
  const sel = (label, value, opts) => h("select", { "aria-label": label }, opts.map(([v, t]) => h("option", { value: v, selected: String(v) === String(value) }, t)));
  const format = sel("Format", last.format || "original", [["original", "As it is"], ["jpeg", "JPEG"], ["png", "PNG"], ["webp", "WebP"]]);
  const size = sel("Size", last.size || "", [["", "Full size"], [4096, "4096 px, the longest side"], [2048, "2048 px"], [1600, "1600 px"], [1024, "1024 px"], [512, "512 px"]]);
  const quality = sel("Quality", last.quality || 92, [[98, "Best (98)"], [92, "High (92)"], [85, "Good (85)"], [75, "Smaller (75)"]]);
  const keep = sel("What made it", last.keep === false ? "0" : "1", [["1", "Keep it (prompt, workflow, EXIF)"], ["0", "Take it out"]]);
  const qRow = h("label.field-row", {}, h("span", {}, "Quality"), quality);
  const note = h("p.note", {});
  const paint = () => {
    qRow.hidden = !["jpeg", "webp"].includes(format.value);
    note.textContent = keep.value !== "1" ? "Videos and animated pictures are copied as they are: what made them stays in them."
      : format.value === "original" && !size.value ? "Copied byte for byte. Videos are always copied as they are."
      : format.value === "jpeg" ? "A JPEG holds 64 KB of metadata: a workflow larger than that is left out (WebP and PNG keep it)."
      : "Videos and animated pictures are copied as they are. Names already in the folder get a number: nothing there is replaced.";
  };
  [format, size, keep].forEach((x) => { x.onchange = paint; });
  paint();
  dialog(`Export ${what(count)}`, h("div", {},
    h("label.field-row", {}, h("span", {}, "To"), h("div.row", {}, dest, choose)),
    h("label.field-row", {}, h("span", {}, "Format"), format),
    h("label.field-row", {}, h("span", {}, "Size"), size), qRow,
    h("label.field-row", {}, h("span", {}, "What made it"), keep), note), {
    submitLabel: "Export",
    submit: async () => {
      const body = { selection, dest: dest.value.trim(), format: format.value, size: size.value ? Number(size.value) : null,
        quality: Number(quality.value), keep: keep.value === "1" };
      const st = await api("/export", { method: "POST", body });
      store.set("export", { dest: body.dest, format: body.format, size: body.size || "", quality: body.quality, keep: body.keep });
      exporting(st);
    },
  });
}

// a job in the background (an export, an import): a toast with how far it's got and Stop, then what it did
function follow(path, st, doing, said, after = null, heed = () => false) {  // (heed: its last message says something not to miss)
  const text = h("span", {}, "");
  const stop = h("button.btn.small", { type: "button", onclick: () => api(`${path}/stop`, { method: "POST" }).catch(() => {}) }, "Stop");
  const t = h("div.toast.job", { role: "status" }, text, stop);  // (stays till it's done: other messages come above it)
  document.querySelectorAll(".toast.job").forEach((x) => x.remove());
  document.body.append(t);
  const tick = async () => {
    try { st = await api(path); } catch { /* the next one */ }
    if (st.state === "running" || st.state === "planning") {
      text.textContent = st.state === "planning" ? `${doing}: looking through them…` : `${doing} ${st.done.toLocaleString()} of ${plural(st.total, "file")}…`;
      return setTimeout(tick, 400);
    }
    t.remove();
    if (st.state === "failed") return toast(st.error || "It didn't work.", true);
    const failed = st.failed?.length ? ` ${plural(st.failed.length, "file")} couldn't be: ${st.failed[0].name}, ${st.failed[0].error}.` : "";
    const did = `${st.state === "stopped" ? "Stopped: " : ""}${said(st)}${failed}`;
    if (heed(st)) showToast(h("div.toast" + (failed ? ".err" : ""), { role: "alert" }, did), 30_000);
    else toast(did, !!failed);
    if (after) after(st);
  };
  text.textContent = st.total ? `${doing} ${plural(st.total, "file")}…` : `${doing}…`;
  setTimeout(tick, 300);
}

const importing = (st) => follow("/import", st, "Importing", (st) => `Imported ${plural(st.copied, "file")} into ${baseName(st.dest)}${st.already ? `; ${plural(st.already, "was", "were")} there already` : ""}.${leftBehind(st) ? ` ${leftBehind(st)}` : ""}`, () => refreshAll(), (st) => !!leftBehind(st));
const exporting = (st) => follow("/export", st, "Exporting", (st) => {
  const lost = st.lost ? ` In ${plural(st.lost, "file")} not all of what made it fit (a large workflow in a JPEG).` : "";
  return `Exported ${plural(st.written, "file")} to ${baseName(st.dest)}.${lost}${stillIn(st)}`;
}, null, (st) => !st.keep && st.asis > 0);
// (a prompt that was to be taken out, and may still be there: not to miss)
const stillIn = ({ asis, keep }) => !asis ? "" : keep ? ` ${plural(asis, "animated picture")} ${asis === 1 ? "was" : "were"} copied as ${asis === 1 ? "it is" : "they are"}.`
  : ` ${plural(asis, "video or animated picture", "videos or animated pictures")} ${asis === 1 ? "was" : "were"} copied as ${asis === 1 ? "it is: what made it is" : "they are: what made them is"} still inside. Check before you share ${asis === 1 ? "it" : "them"}.`;

// the window opened (or loaded again) with one running: it's followed on; or an import cut short last time: said once
export async function jobsGoing(folders) {
  try {
    const [im, ex] = await Promise.all([api("/import"), api("/export")]);
    if (im.state === "running" || im.state === "planning") return importing(im);
    if (ex.state === "running") return exporting(ex);
    if (im.state !== "cut") return;
    const t = showToast(h("div.toast", { role: "alert" }, h("span", {}, `The import from ${im.src} was cut short: the Gallery ended ${im.done.toLocaleString()} of ${plural(im.total, "file")} in. Import again and only the rest is copied.`),
      h("button.btn.small", { type: "button", onclick: () => { t.remove(); importDialog(folders, { path: im.src }); } }, "Import again…")), 60_000);
    await api("/import/stop", { method: "POST" });  // (it's been said)
  } catch { /* the page says itself when it can't reach the Gallery */ }
}

// what an import leaves on the card: kinds the Gallery doesn't show ({".cr3": 12}), files in hidden folders, empty ones: said before and after
function leftBehind({ other, skipped }) {
  const { hidden = 0, empty = 0 } = skipped || {};
  return [leftKinds(other), hidden ? `${plural(hidden, "file")} in hidden folders (their names start with a dot) ${hidden === 1 ? "isn't" : "aren't"} copied.` : "",
    empty ? `${plural(empty, "file is", "files are")} empty (0 bytes): nothing to copy.` : ""].filter(Boolean).join(" ");
}
function leftKinds(other) {
  const kinds = Object.entries(other || {}).sort((a, b) => b[1] - a[1]);
  if (!kinds.length) return "";
  const n = kinds.reduce((sum, [, k]) => sum + k, 0);
  return `${plural(n, "file")} of kinds the Gallery doesn't show (${kinds.slice(0, 4).map(([ext, k]) => `${k.toLocaleString()} ${ext.slice(1).toUpperCase()}`).join(", ")}${kinds.length > 4 ? "…" : ""}) ${n === 1 ? "stays" : "stay"} on the card: copy ${n === 1 ? "it" : "them"} yourself before you clear it.`;
}

// ---------------------------------------------------------------- import from a camera card (cardimport.py)
// a card's DCIM folder (found by itself), or any folder; into one of the library folders, by day or month taken
export async function importDialog(folders, { drive = null, path: again = null } = {}) {  // (drive: the card just put in; path: a folder to begin with)
  const online = folders.filter((f) => f.online);
  if (!online.length) return toast("Add a folder to the library first: the pictures are copied into one of yours.", true);
  const { cards } = await api("/import/cards").catch(() => ({ cards: [] }));
  const src = cards.find((c) => (again ? c.path === again : c.drive === drive))?.path;
  const last = store.get("import", {});
  const from = h("select", { "aria-label": "From" },
    ...cards.map((c) => h("option", { value: c.path, selected: c.path === src }, `${c.label} (${c.drive.replace(/\\$/, "")})`)),
    h("option", { value: "", selected: !!again && !src }, "A folder…"));
  const path = h("input", { type: "text", placeholder: "E:\\DCIM", "aria-label": "Folder to import", spellcheck: false, value: again && !src ? again : "" });
  const pathRow = h("label.field-row", {}, h("span", {}, "Folder"), h("div.row", {}, path, h("button.btn", { type: "button", onclick: async () => {
    try { const p = (await api("/folders/pick", { method: "POST" })).path; if (p) { path.value = p; check(); } } catch (e) { if (e.status !== 501) toast(e.message, true); }
  } }, "Choose…")));
  const into = h("select", { "aria-label": "Into" }, online.map((f) => h("option", { value: f.id, selected: f.id === last.folder }, `${baseName(f.path)}  —  ${f.path}`)));
  const layout = h("select", { "aria-label": "Laid out" }, [["day", "By day taken: 2026/2026-12-18"], ["month", "By month: 2026/2026-12"], ["none", "All in the folder itself"]]
    .map(([v, t]) => h("option", { value: v, selected: v === (last.layout || "day") }, t)));
  const plan = h("div.plan", { "aria-live": "polite" });
  const source = () => from.value || path.value.trim();
  let timer = null, ok = false;
  const check = () => {
    pathRow.hidden = !!from.value;
    clearTimeout(timer);
    ok = false;
    go.disabled = true;
    if (!source()) return plan.replaceChildren(h("p.note", {}, "Pick the folder to import from."));
    plan.replaceChildren(h("p.note", {}, "Looking through it…"));
    timer = setTimeout(async () => {
      try {
        const p = await api("/import/plan", { method: "POST", body: { src: source(), layout: layout.value } });
        ok = p.count > 0;
        plan.replaceChildren(
          h("p", {}, p.count ? `${plural(p.count, "file")} (${fmtSize(p.size)}) to copy, the first as ` : "Nothing new to copy.", p.example ? h("code", {}, p.example) : null),
          p.already ? h("p.note", {}, `${plural(p.already, "file is", "files are")} in the library already: not copied again.`) : null,
          p.unread?.length ? h("p.form-err", {}, `${plural(p.unread.length, "file or folder", "files or folders")} couldn't be read: ${p.unread[0].name}, ${p.unread[0].error}.`) : null,
          leftBehind(p) ? h("p.note", {}, leftBehind(p)) : null);
        go.disabled = !ok;
      } catch (e) { plan.replaceChildren(h("p.form-err", {}, e.message)); }
    }, 250);
  };
  from.onchange = check;
  path.oninput = check;
  layout.onchange = check;
  const { go } = dialog("Import from a camera card", h("div", {},
    h("label.field-row", {}, h("span", {}, "From"), from), pathRow,
    h("label.field-row", {}, h("span", {}, "Into"), into),
    h("label.field-row", {}, h("span", {}, "Laid out"), layout), plan,
    h("p.note", {}, "Copied and checked; nothing on the card is changed or deleted. A phone that only shows up as a device (not a drive) can't be read here: copy its pictures to a folder first.")), {
    submitLabel: "Import",
    submit: async () => {
      if (!ok) return false;
      const body = { src: source(), folder: Number(into.value), layout: layout.value };
      const st = await api("/import", { method: "POST", body });
      store.set("import", { folder: body.folder, layout: body.layout });
      importing(st);
    },
  });
  check();
}

// ---------------------------------------------------------------- tags and albums
// what the dialogs below do, and the phone's lists (pick.js): each says what it did, with Undo
export async function giveTags(selection, count, tags, add = true) {
  const r = await api("/ops/bulk", { method: "POST", body: { selection, action: add ? "tag" : "untag", value: tags } });
  done(r, r.count ? `${add ? "Tagged" : "Untagged"} ${plural(r.count, "file")}.`
    : add ? (count === 1 ? "It's tagged so already." : "They're all tagged so already.") : `${count === 1 ? "It doesn't have" : "None of them has"} ${tags.length === 1 ? "that tag" : "those tags"}.`);
}
export async function giveAlbum(selection, count, name, add = true) {
  const r = await api("/ops/bulk", { method: "POST", body: { selection, action: add ? "album" : "unalbum", value: name } });
  done(r, r.count ? `${add ? "Added" : "Took"} ${plural(r.count, "file")} ${add ? "to" : "out of"} ${name}.`
    : `${count === 1 ? "It" : add ? "They all" : "None of them"} ${add ? `${count === 1 ? "is" : "are"} in ${name} already` : `${count === 1 ? "isn't" : "is"} in ${name}`}.`);
}
export async function giveCharacter(selection, count, name) {
  const r = await api("/ops/bulk", { method: "POST", body: { selection, action: "character", value: name } });
  done(r, r.count ? `${plural(r.count, "file")} added to ${name}.` : `${count === 1 ? "It's" : "They're all"} ${name}'s already.`);
}

export function tagDialog(selection, count) {
  const input = h("input", { type: "text", placeholder: "dusk, coast", "aria-label": "Tags", autocomplete: "off" });
  const list = h("datalist", { id: "bulk-tags" });
  input.setAttribute("list", list.id);
  input.addEventListener("input", async () => {
    const { items } = await api(`/suggest?field=tag&q=${encodeURIComponent(input.value.split(",").pop().trim())}`).catch(() => ({ items: [] }));
    list.replaceChildren(...items.map((t) => h("option", { value: t.name })));
  });
  const mode = h("select", { "aria-label": "Add or remove" }, h("option", { value: "tag" }, "Add"), h("option", { value: "untag" }, "Remove"));
  dialog(`Tags for ${what(count)}`, h("div.field-row", {}, mode, h("div", {}, input, list)), {
    submitLabel: "Apply", focus: input,
    submit: async () => {
      const tags = input.value.split(",").map((s) => s.trim()).filter(Boolean);
      if (!tags.length) throw new Error("Type a tag (several: separated by commas).");
      await giveTags(selection, count, tags, mode.value === "tag");
    },
  });
}

// the artist of many files at once: a name, no artist, or back to what was found in them
export function artistDialog(selection, count) {
  const input = h("input", { type: "text", placeholder: "Their name", "aria-label": "Artist", autocomplete: "off", spellcheck: false });
  const list = h("datalist", { id: "bulk-artists" });
  input.setAttribute("list", list.id);
  input.addEventListener("input", async () => {
    const { items } = await api(`/suggest?field=artist&q=${encodeURIComponent(input.value)}`).catch(() => ({ items: [] }));
    list.replaceChildren(...items.map((t) => h("option", { value: t.name })));
  });
  const mode = h("select", { "aria-label": "What to do" }, h("option", { value: "set" }, "Set to"), h("option", { value: "none" }, "No artist"),
    h("option", { value: "found" }, "What was found in them"));
  mode.onchange = () => { input.disabled = mode.value !== "set"; };
  dialog(`Artist of ${what(count)}`, h("div", {}, h("div.field-row", {}, mode, h("div", {}, input, list)),
    h("p.note", {}, "What you set wins over what's found in the files, their names and their folders.")), {
    submitLabel: "Apply", focus: input,
    submit: async () => {
      const value = mode.value === "set" ? input.value.trim() : mode.value === "none" ? "" : null;
      if (mode.value === "set" && !value) throw new Error("Type the artist's name.");
      const r = await api("/ops/bulk", { method: "POST", body: { selection, action: "artist", value } });
      done(r, value ? `${plural(r.count, "file")} by ${value} now.` : value === "" ? `${plural(r.count, "file")} with no artist.` : `${plural(r.count, "file")} with the artist found in them.`);
    },
  });
}

// these files are that character (or person): one you have, or a new name
export function characterDialog(selection, count, { characters = [], label = "Character", onDone } = {}) {
  const input = h("input", { type: "text", placeholder: characters.length ? characters[0].name : "Their name", "aria-label": label, autocomplete: "off", spellcheck: false });
  const list = h("datalist", { id: "bulk-characters" }, characters.map((c) => h("option", { value: c.name })));
  input.setAttribute("list", list.id);
  dialog(`${label} in ${what(count)}`, h("div", {}, h("label.field-row", {}, h("span", {}, label), h("div", {}, input, list)),
    h("p.note", {}, `A name that's new makes a new one. They count as confirmed, as a yes in To review does; you can undo it.`)), {
    submitLabel: "Add",
    submit: async () => {
      const name = input.value.trim();
      if (!name) throw new Error("Pick one, or type a new name.");
      await giveCharacter(selection, count, name);
      onDone?.();
    },
  });
}

export async function albumDialog(selection, count, { remove = null } = {}) {
  const { albums } = await api("/albums").catch(() => ({ albums: [] }));
  const input = h("input", { type: "text", placeholder: "An album, or a new name", "aria-label": "Album", autocomplete: "off", value: remove || "" });
  const list = h("datalist", { id: "bulk-albums" }, albums.filter((a) => a.query == null).map((a) => h("option", { value: a.name })));  // (a smart album's search decides)
  input.setAttribute("list", list.id);
  const mode = h("select", { "aria-label": "Add or take out" }, h("option", { value: "album" }, "Add to"), h("option", { value: "unalbum", selected: !!remove }, "Take out of"));
  dialog(`Album for ${what(count)}`, h("div.field-row", {}, mode, h("div", {}, input, list)), {
    submitLabel: "Apply", focus: input,
    submit: async () => {
      const name = input.value.trim();
      if (!name) throw new Error("Pick an album, or type a name for a new one.");
      await giveAlbum(selection, count, name, mode.value === "album");
    },
  });
}

// ---------------------------------------------------------------- rename by a pattern
const TOKENS = [["{artist}", "who made it"], ["{date}", "when it was taken (else modified)"], ["{n}", "1, 2, 3…"], ["{name}", "its name now"],
  ["{model}", "its checkpoint"], ["{seed}", "its seed"], ["{lora}", "its first LoRA"]];

export function renameDialog(selection, count, { pattern = "{date}_{n}" } = {}) {
  const input = h("input", { type: "text", value: pattern, "aria-label": "Pattern", spellcheck: false, autocomplete: "off" });
  const start = h("input", { type: "number", value: 1, min: 0, "aria-label": "Start at", style: { width: "80px" } });
  const chips = h("div.rn-tokens", {}, TOKENS.map(([t, what]) => h("button.btn.small", { type: "button", title: what, onclick: () => {
    const at = input.selectionStart ?? input.value.length;
    input.value = input.value.slice(0, at) + t + input.value.slice(input.selectionEnd ?? at);
    input.focus();
    check();
  } }, t)));
  const plan = h("div.plan", { "aria-live": "polite" });
  let timer = null, last = null;
  const check = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      try {
        const p = await api("/ops/rename/plan", { method: "POST", body: { selection, pattern: input.value, start: Number(start.value) || 0 } });
        last = p;
        if (p.limited) p.preview.push({ from: "…", to: `only the first ${p.count.toLocaleString()} at once` });
        plan.replaceChildren(
          p.preview.length ? h("ol.rn-preview", {}, p.preview.map((x) => h("li", {}, h("span.rn-from", {}, x.from), h("span.rn-arrow", { "aria-label": "to" }, "→"), h("span.rn-to", {}, x.to)))) : null,
          h("p.note", {}, p.count ? `${plural(p.count, "file")} will be renamed${p.count > p.preview.length ? ` (the first ${p.preview.length} shown)` : ""}.` : "Nothing would change."),
          p.same ? h("p.note", {}, `${plural(p.same, "file has", "files have")} that name already.`) : null,
          p.unavailable ? h("p.note", {}, `${plural(p.unavailable, "file isn't", "files aren't")} reachable right now.`) : null);
        go.disabled = !p.count;
      } catch (e) {
        last = null;
        plan.replaceChildren(h("p.form-err", {}, e.message));
        go.disabled = true;
      }
    }, 200);
  };
  input.addEventListener("input", check);
  start.addEventListener("input", check);
  const { go } = dialog(`Rename ${what(count)}`, h("div", {},
    h("label.field-row", {}, h("span", {}, "Pattern"), input),
    chips,
    h("label.field-row", {}, h("span", {}, "Start {n} at"), start),
    plan,
    h("p.note", {}, "Each keeps its folder and its extension; a name that's taken gets a number, like \"name (2)\". What a file doesn't have is left out. You can undo it.")), {
    submitLabel: "Rename", wide: true,
    submit: async () => {
      if (!last || !last.count) return false;
      const r = await api("/ops/rename", { method: "POST", body: { selection, pattern: input.value, start: Number(start.value) || 0 } });
      done(r, `Renamed ${plural(r.renamed, "file")}${r.failed.length ? `; ${r.failed.length} couldn't be` : ""}.`);
    },
  });
  go.disabled = true;
  check();
}

// ---------------------------------------------------------------- move
export async function moveDialog(selection, count, folders, { at = null, after = null } = {}) {
  if (!folders.length) return toast("Add a folder to the library first: files move into your library folders.", true);
  const folder = h("select", { "aria-label": "Folder" }, folders.filter((f) => f.online).map((f) => h("option", { value: f.id, selected: f.id === at }, `${baseName(f.path)}  —  ${f.path}`)));
  const sub = h("input", { type: "text", placeholder: "Optional: a folder inside it, e.g. sorted/coast", "aria-label": "Folder inside", spellcheck: false });
  const plan = h("div.plan", { "aria-live": "polite" });
  let timer = null, last = null;
  const check = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      try {
        const p = await api("/ops/move/plan", { method: "POST", body: { selection, folder: Number(folder.value), sub: sub.value } });
        last = p;
        plan.replaceChildren(
          h("p", {}, p.count ? `${plural(p.count, "file")} (${fmtSize(p.size)}) will move to ` : "Nothing would move to ", h("code", {}, p.dest)),
          p.copies ? h("p.note", {}, `${plural(p.copies, "file")} on another drive: copied, checked, and only then removed from where ${p.copies === 1 ? "it is" : "they are"}.`) : null,
          p.renamed ? h("p.note", {}, `${plural(p.renamed, "name")} already taken there: they get a number, like "name (2)".`) : null,
          p.already ? h("p.note", {}, `${plural(p.already, "file is", "files are")} already there.`) : null,
          p.unavailable ? h("p.note", {}, `${plural(p.unavailable, "file isn't", "files aren't")} reachable right now and will stay where ${p.unavailable === 1 ? "it is" : "they are"}.`) : null);
        go.disabled = !p.count;
      } catch (e) {
        last = null;
        plan.replaceChildren(h("p.form-err", {}, e.message));
        go.disabled = true;
      }
    }, 200);
  };
  folder.onchange = check;
  sub.oninput = check;
  const { go } = dialog(`Move ${what(count)}`, h("div", {},
    h("label.field-row", {}, h("span", {}, "Into"), folder),
    h("label.field-row", {}, h("span", {}, "Folder inside"), sub), plan,
    h("p.note", {}, "Ratings, tags, albums and characters move with the files. You can undo it.")), {
    submitLabel: "Move",
    submit: async () => {
      if (!last || !last.count) return false;
      const r = await api("/ops/move", { method: "POST", body: { selection, folder: Number(folder.value), sub: sub.value } });
      done(r, `Moved ${plural(r.moved, "file")}${r.failed.length ? `; ${r.failed.length} couldn't be: ${r.failed[0].error}` : ""}.`);
      if (r.moved && after) after();
    },
  });
  go.disabled = true;
  check();
}

// ---------------------------------------------------------------- the Trash
// to the Trash straight away: it's undone from the toast (or Ctrl+Z, or History), so no "are you sure"
export async function trashFiles(selection) {
  try {
    const r = await api("/ops/trash", { method: "POST", body: { selection } });
    const why = r.failed.length ? (r.failed[0].error === "not reachable" ? "its folder isn't reachable right now" : r.failed[0].error) : "";
    done(r, r.trashed ? `${plural(r.trashed, "file")} moved to the Trash${r.failed.length ? ` (${r.failed.length} couldn't be: ${why})` : ""}.`
      : `Nothing moved to the Trash: ${why}.`);
    return r;
  } catch (e) { failed(e, () => trashFiles(selection)); return null; }
}

export async function restoreFiles(selection) {
  try {
    const r = await api("/ops/restore", { method: "POST", body: { selection } });
    done(r, `Put back ${plural(r.restored, "file")}.`);
    return r;
  } catch (e) { failed(e, () => restoreFiles(selection)); return null; }
}

export async function emptyTrash(selection, count) {
  const gone = (await api("/status").catch(() => ({}))).trash_forever || 0;  // on a network or removable drive: no Recycle Bin there
  const lost = gone ? ` ${gone >= count ? (count === 1 ? "It's" : "They're") : `${gone.toLocaleString()} in the Trash ${gone === 1 ? "is" : "are"}`} on a network or removable drive, which has no Recycle Bin: from there they're deleted for good.` : "";
  if (!await ask(`Empty ${selection ? what(count) : "the Trash"}?`, (selection
    ? "The files go to the Windows Recycle Bin. The Gallery can't undo this: you'd restore them from the Recycle Bin."
    : "The files go to the Windows Recycle Bin, and so do the originals kept for undoing edits (after this, those edits can't be undone here). The Gallery can't undo this: you'd restore them from the Recycle Bin.") + lost,
    { ok: selection ? "Empty these" : "Empty the Trash", danger: true })) return;
  try {
    const r = await api("/ops/empty", { method: "POST", body: selection ? { selection } : {} });
    const kept = r.failed?.length ? ` ${plural(r.failed.length, "file")} stayed in the Trash (${r.failed[0].error}).` : "";
    done(null, `${plural(r.emptied, "file")}${r.backups ? ` and ${plural(r.backups, "kept original")}` : ""} ${gone ? "emptied from the Trash" : "sent to the Recycle Bin"}.${kept}`);
  } catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- Send to Eagle
export async function sendToEagle(selection, count) {
  let folders;
  try { ({ folders } = await api("/eagle/folders")); } catch (e) { return toast(e.message, true); }
  const folder = h("select", { "aria-label": "Eagle folder" }, h("option", { value: "" }, "No folder (Eagle's All)"), folders.map((f) => h("option", { value: f.id }, f.name)));
  dialog(`Send ${what(count)} to Eagle`, h("div", {},
    h("label.field-row", {}, h("span", {}, "Into"), folder),
    h("p.note", {}, "Eagle adds a copy of each to its own library, with the Gallery's tags and characters, and the prompt and settings as its note. The Gallery's files stay where they are.")), {
    submitLabel: "Send",
    submit: async () => {
      const r = await api("/eagle/send", { method: "POST", body: { selection, folder: folder.value || null } });
      toast(`Sent ${plural(r.sent, "file")} to Eagle.`);
    },
  });
}

// ---------------------------------------------------------------- Duplicates
export async function renderDuplicates(root, at = null) {  // (at: drawn again after an answer for the at-th group: the focus goes on there)
  root.setAttribute("aria-busy", "true");
  let d;
  try { d = await api("/duplicates"); } catch (e) { cantLoad(root, e, () => renderDuplicates(root)); return; } finally { root.removeAttribute("aria-busy"); }
  if (d.stale) setTimeout(() => { if (root.isConnected && !root.hidden && root.querySelector("h1")?.textContent === "Duplicates") renderDuplicates(root); }, 4000);
  const keepOf = new Map();  // each group's file to keep (the first, unless you picked another)
  const extra = (g) => g.files.filter((_, i) => i !== (keepOf.get(g) ?? 0)).map((f) => f.id);
  const spare = () => [...new Set(d.groups.flatMap(extra))];  // (one in two groups, copies and the same picture, counts once)
  const all = spare();
  const bothOf = (g) => (g.files.length === 2 ? "Keep both" : `Keep all ${g.files.length}`);
  // the groups you kept all of: not shown, and how to have them offered again
  const keptLine = () => (d.kept ? h("p.st-none", {}, `${plural(d.kept, "group")} you kept all of ${d.kept === 1 ? "isn't" : "aren't"} shown. `,
    h("button.link", { type: "button", onclick: async () => {
      try { const r = await api("/duplicates/unkeep", { method: "POST" }); done(r, `${plural(r.count, "group")} offered again.`); renderDuplicates(root); } catch (e) { toast(e.message, true); }
    } }, "Show them again")) : null);
  // they're not to be thinned out: the group goes from the list (remembered; it comes back if another copy turns up)
  const keepAll = async (g, card) => {
    try {
      const r = await api("/duplicates/keep", { method: "POST", body: { ids: g.files.map((f) => f.id) } });
      const had = card?.contains(document.activeElement) || !!document.querySelector(".cmp");
      const next = card?.nextElementSibling?.querySelector("button");
      card?.remove();
      if (had) focusIn(root, next);
      d.groups.splice(d.groups.indexOf(g), 1);  // (and not in Keep one of each any more)
      done(r, `${g.files.length === 2 ? "Both kept" : `All ${g.files.length} kept`}: they won't be offered as duplicates again.`);
    } catch (e) { toast(e.message, true); }
  };
  root.replaceChildren(...[
    h("header.st-head", {}, h("h1", {}, "Duplicates"),
      all.length ? h("button.btn", { type: "button", onclick: async () => {
        if (await trashFiles(spare())) renderDuplicates(root);
      } }, `Keep one of each, Trash the other ${all.length.toLocaleString()}`) : null),
    d.groups.length ? h("div.st-lede", {},
      h("p", {}, `${plural(d.groups.length, "group")}, ${fmtSize(d.wasted)} to free.`),
      h("p.st-none", {}, "Each keeps its first file: the one with the most of yours on it (tags, albums, a note, stars), then the one with generation data, then the biggest. Pick another to keep it instead; the rest go to the Trash."))
      : h("div.c-empty", {}, emptyArt("copy"), h("h2", {}, "No duplicates"),
        h("p", {}, "No file is a copy of another, and no picture is saved twice."), keptLine()),
    d.groups.length ? keptLine() : null,
    ...d.groups.map((g, gi) => {
      let keep = 0;
      const files = h("div.d-files");
      const draw = () => (keepOf.set(g, keep), files).replaceChildren(...g.files.map((f, i) => h("div.d-file" + (i === keep ? ".keep" : ""), {},
        h("button.d-thumb", { type: "button", title: "Look closer", onclick: () => preview(f) }, h("img", { src: media("thumb", f.id), alt: "", loading: "lazy" })),
        h("div.d-meta", {},
          h("span.d-name", { title: `${f.folder_path}\\${f.rel}` }, midName(f.name)),
          h("span.d-sub", {}, [[baseName(f.folder_path), ...f.rel.split("/").slice(0, -1)].join(" / "), f.width ? `${f.width} × ${f.height}` : "", fmtSize(f.size), f.meta === 1 ? "generation data" : "", ...saidOf(f)].filter(Boolean).join(" · "),
            f.rating ? stars(f.rating, { size: 10 }) : null),
          i === keep ? h("span.d-keep", {}, "Kept") : h("button.link", { type: "button", onclick: () => { keep = i; draw(); } }, "Keep this one instead")))));
      draw();
      const card = h("section.st-card", { "aria-label": `${g.kind} group` },
        h("div.st-card-head", {}, h("h2", {}, g.kind === "copies" ? "Copies of one file" : g.files.some((f) => f.kind === "video") ? "The same video, saved more than once" : "The same picture, saved more than once"),
          h("button.btn.small", { type: "button", title: "Look at them side by side, at full size (videos play together)", onclick: () => compare(g, keep, async (k) => {
            keep = k;
            draw();
            const others = g.files.filter((_, i) => i !== keep).map((f) => f.id);
            if (await trashFiles(others)) renderDuplicates(root, gi);
          }, { both: bothOf(g), keepAll: () => keepAll(g, card) }) }, "Compare"),
          h("div.d-acts", {},
            h("button.btn.small", { type: "button", title: "They're not duplicates to thin out: don't offer them again", onclick: () => keepAll(g, card) }, bothOf(g)),
            h("button.btn.small.danger", { type: "button", title: "The others go to the Trash; Ctrl+Z puts them back", onclick: async () => {
              const others = g.files.filter((_, i) => i !== keep).map((f) => f.id);
              if (await trashFiles(others)) renderDuplicates(root, gi);
            } }, `Trash the other ${g.files.length - 1}`))),
        files);
      return card;
    }),
  ]);
  const cards = root.querySelectorAll("section.st-card");
  if (at != null && (!document.activeElement || document.activeElement === document.body))  // (the group answered is gone: the one now in its place)
    focusIn(root, (cards[at] || cards[cards.length - 1])?.querySelector("button"));
}

// what you've added to one of a group, besides its rating
function saidOf({ yours: y = {} }) {
  return [y.tags && plural(y.tags, "tag"), y.albums && plural(y.albums, "album"), y.note && "note", y.characters && plural(y.characters, "character"), y.artist && "artist"].filter(Boolean);
}

// the focus onto a button of the page drawn again, else its heading
function focusIn(root, el) {
  const to = el || root.querySelector("h1");
  if (!el && to) to.tabIndex = -1;
  to?.focus({ preventScroll: true });
}

// the copies of one picture side by side (four at a time, ← → for more), filling the window: fitted, or at actual size
// (scrolling together); videos play, pause and seek together, the kept one with sound. Pick the one to keep, or keep them all
const SIDE = 4;
function compare(g, keep, choose, { both = "Keep all", keepAll = null } = {}) {
  let actual = false, page = Math.floor(keep / SIDE);
  const pages = Math.ceil(g.files.length / SIDE);
  const videos = () => panes.map((p) => p.video).filter(Boolean);
  const follow = (v, what) => {  // the others do as this one did
    if (v._quiet) return;
    for (const o of videos()) {
      if (o === v) continue;
      o._quiet = true;
      const settle = () => { clearTimeout(o._settle); o._settle = setTimeout(() => { o._quiet = false; }, 120); };
      if (what === "seek" || Math.abs(o.currentTime - v.currentTime) > 0.3) {
        o.addEventListener("seeked", settle, { once: true });  // (its own seek: not one to pass on)
        o.currentTime = Math.min(v.currentTime, o.duration || v.currentTime);
      } else settle();
      if (what === "play") o.play().catch(() => {});
      if (what === "pause") o.pause();
      setTimeout(() => { if (o._quiet) settle(); }, 1500);  // (a seek that never says it's done)
    }
  };
  const pane = (f, i) => {
    const video = f.kind === "video" ? h("video", { src: media("file", f.id), controls: true, loop: true, playsInline: true, preload: "metadata", muted: i !== keep }) : null;
    if (video) for (const t of ["play", "pause", "seeked"]) video.addEventListener(t, () => follow(video, t === "seeked" ? "seek" : t));
    const img = video || h("img", { src: media("file", f.id), alt: f.name, draggable: false });
    const scroller = h("div.cmp-pic", {}, img);
    scroller.addEventListener("scroll", () => {  // at actual size, the others follow: the same spot in each
      if (!actual || scroller._following) return;
      for (const p of panes) if (p.scroller !== scroller) { p.scroller._following = true; p.scroller.scrollTop = scroller.scrollTop; p.scroller.scrollLeft = scroller.scrollLeft; requestAnimationFrame(() => { p.scroller._following = false; }); }
    });
    return { scroller, video, el: h("figure.cmp-one" + (i === keep ? ".keep" : ""), {}, scroller,
      h("figcaption", {},
        h("span.cmp-name", { title: `${f.folder_path}\\${f.rel}` }, f.name),
        h("span.cmp-sub", {}, [f.width ? `${f.width} × ${f.height}` : "", f.duration ? fmtDur(f.duration) : "", fmtSize(f.size), fmtDate(f.mtime), f.meta === 1 ? "generation data" : ""].filter(Boolean).join(" · ")),
        f.rating ? stars(f.rating, { size: 10 }) : null,
        h("button.btn.small" + (i === keep ? ".primary" : ""), { type: "button", onclick: () => { shut(); choose(i); } }, icon("check"), "Keep this one"))) };
  };
  let panes = [];
  const row = h("div.cmp-row");
  const where = h("span.cmp-where");
  const prev = h("button.icon-btn", { type: "button", "aria-label": "The ones before", title: "The ones before (←)", onclick: () => turn(-1) }, "‹");
  const next = h("button.icon-btn", { type: "button", "aria-label": "The next ones", title: "The next ones (→)", onclick: () => turn(1) }, "›");
  const turn = (d) => {
    const to = Math.max(0, Math.min(pages - 1, page + d));
    if (d && to === page) return;  // (no page that way: what's playing goes on)
    page = to;
    for (const v of videos()) v.pause();
    const from = page * SIDE, shown = g.files.slice(from, from + SIDE);
    panes = shown.map((f, k) => pane(f, from + k));
    row.style.gridTemplateColumns = `repeat(${shown.length}, minmax(0, 1fr))`;
    row.replaceChildren(...panes.map((p) => p.el));
    where.textContent = pages > 1 ? `${from + 1}–${from + shown.length} of ${g.files.length}` : "";
    prev.hidden = next.hidden = pages < 2;
    prev.disabled = page === 0;
    next.disabled = page === pages - 1;
  };
  const size = h("button.btn.small", { type: "button", onclick: () => {
    actual = !actual;
    box.classList.toggle("actual", actual);
    size.textContent = actual ? "Fit to the window" : "Actual size";
  } }, "Actual size");
  const shut = () => { for (const v of videos()) v.pause(); box.remove(); document.removeEventListener("keydown", esc, true); letGo?.(); };
  let letGo = null;
  const esc = (e) => {
    if (e.key === "Escape") shut();
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") turn(e.key === "ArrowLeft" ? -1 : 1);
    else return;
    e.stopPropagation();
    e.preventDefault();
  };
  const box = h("div.cmp", { role: "dialog", "aria-modal": "true", tabIndex: -1, "aria-label": "Compare" },
    h("header.cmp-bar", {}, h("span", {}, `${plural(g.files.length, "copy", "copies")}: keep one, the rest go to the Trash`), h("span.spacer"), prev, where, next,
      keepAll ? h("button.btn.small", { type: "button", title: "They're not duplicates to thin out: don't offer them again", onclick: () => { shut(); keepAll(); } }, both) : null, size,
      h("button.icon-btn", { type: "button", "aria-label": "Close", title: "Close (Esc)", onclick: shut }, icon("remove"))),
    row);
  turn(0);
  document.addEventListener("keydown", esc, true);
  document.body.append(box);
  letGo = holdFocus(box);
}

// ---------------------------------------------------------------- History
export async function renderHistory(root) {
  let ops;
  try { ({ ops } = await api("/ops?runs=1")); } catch (e) { return cantLoad(root, e, () => renderHistory(root)); }
  const button = (o) => (o.undone ? h("span.st-none", {}, "Undone") : o.undoable ? h("button.btn.small", { type: "button", "aria-label": `Undo: ${o.summary}`, onclick: async (e) => {
    e.currentTarget.disabled = true;
    await (o.steps ? undoRun(o) : undo(o.id));
    renderHistory(root);
  } }, o.steps ? "Undo all" : "Undo") : h("span.st-none", { title: "Restore the files from the Windows Recycle Bin" }, "In the Recycle Bin"));
  // a run of deletes, picks or rejects is one line; its steps are in it, for undoing one of them
  const steps = (o) => {
    const box = h("details.h-steps", { ontoggle: () => {
      if (!box.open || box.querySelector("ol")) return;
      box.append(h("ol", {}, o.steps.map((s) => h("li", {}, h("span.h-when", {}, fmtDate(s.at)), h("span.h-what", {}, s.summary), button(s)))));
    } }, h("summary", {}, `${o.steps.length.toLocaleString()} steps, from ${fmtDate(o.since)}`));
    return box;
  };
  root.replaceChildren(
    h("header.st-head", {}, h("h1", {}, "History"), h("span.st-none", {}, "What you changed, last first. Ctrl+Z undoes the latest.")),
    ops.length ? h("ol.history", {}, ops.map((o) => h("li" + (o.undone ? ".undone" : ""), {},
      h("span.h-when", {}, fmtDate(o.at)),
      h("span.h-what", {}, o.summary, o.steps ? steps(o) : null),
      button(o))))
      : h("div.c-empty", {}, emptyArt("clock"), h("h2", {}, "Nothing yet"), h("p", {}, "Moves, deletes and changes to many files at once show up here, each with an Undo.")));
}

export { icon };
