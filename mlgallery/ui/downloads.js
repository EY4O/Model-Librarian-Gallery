// Model Librarian Gallery: New downloads - the pictures in your Downloads folder (and others set in Settings), offered
// for filing into the library: who made each and where it's from, as far as it says, and whether the library has it.
// One saved from a booru post with the Chrome extension offers its characters you don't have yet: a new character, or
// added to one of yours (its booru tag, then, makes this picture and the next ones theirs).

import { TOKEN, api, ask, baseName, cantLoad, emptyArt, midName, fmtDate, fmtSize, h, icon, plural, showToast, toast } from "./util.js";
import { preview } from "./characters.js";
import { openLink } from "./artists.js";
import * as org from "./organize.js";

const PAGE = 60;
const pic = (kind, it) => `/api/inbox/${kind}/${it.key}?t=${encodeURIComponent(TOKEN)}&v=${Math.round(it.mtime)}-${it.size}`;  // (a new download of the same name: its own picture)
const FROM = { note: "from the page it was saved from", file: "from the file", download: "from where it was downloaded", name: "from its name" };

// what's selected, how many are shown and the card the keyboard was on: kept while the page is drawn again (after filing, an Undo)
const kept = { sel: new Set(), shown: PAGE, focusAt: -1, skipped: new Set() };

export async function renderDownloads(root, ctx) {
  const sel = kept.sel;
  let data = null;
  const where = (s, folders) => {
    if (!s) return "";
    const f = folders.find((x) => x.id === s.folder);
    return f ? [baseName(f.path), ...(s.sub ? s.sub.split("/") : [])].join(" \\ ") : "";
  };
  const load = async () => {
    root.setAttribute("aria-busy", "true");
    try { data = await api(`/inbox?limit=${kept.shown}`); } catch (e) { cantLoad(root, e, load); return false; } finally { root.removeAttribute("aria-busy"); }
    for (const k of [...sel]) if (!data.items.some((it) => it.key === k)) sel.delete(k);
    draw();
    return true;
  };
  const after = (r, text) => org.done(r, text);  // (which draws this screen again, as Undo does)
  // each: every one into the folder suggested for it (dest: for any with no suggestion)
  const fileThem = async (keys, dest, artist, each = false, inDialog = false) => {
    try {
      const r = await api("/inbox/file", { method: "POST", body: { items: keys, folder: dest.folder, sub: dest.sub, ...(artist !== undefined ? { artist } : {}), ...(each ? { each } : {}) } });
      keys.forEach((k) => sel.delete(k));
      after(r, `Filed ${plural(r.filed, "download")} in ${r.folders > 1 ? `${r.folders} folders` : baseName(r.dest)}${r.failed.length ? `; ${r.failed.length} couldn't be: ${r.failed[0].error}` : ""}.`);
    } catch (e) {
      if (inDialog) throw e;  // (said in it, and it stays open)
      toast(e.message, true);
    }
  };
  const dismiss = async (keys) => {
    try {
      await api("/inbox/dismiss", { method: "POST", body: { items: keys } });
      keys.forEach((k) => sel.delete(k));
      const t = showToast(h("div.toast", { role: "status" }, h("span", {}, `${plural(keys.length, "download")} won't be offered again.`),
        h("button.btn.small", { type: "button", onclick: async () => {
          t.remove();
          try { await api("/inbox/undismiss", { method: "POST", body: { items: keys } }); } catch (e) { return toast(e.message, true); }
          toast(`${keys.length === 1 ? "It's" : "They're"} offered again.`);
          ctx.counts();
          if (root.isConnected) load();
        } }, "Undo")), 8000);
      ctx.counts();
      load();
    } catch (e) { toast(e.message, true); }
  };
  const recycle = async (keys) => {
    const n = keys.length;
    const dups = data.items.filter((it) => keys.includes(it.key) && it.have).length;
    const gone = data.items.filter((it) => keys.includes(it.key) && it.forever).length;
    if (!await ask(`Delete ${n === 1 ? "this download" : `these ${n} downloads`}?`,
      `${dups === n ? (n === 1 ? "The library has it already." : "The library has each of them already.") : dups ? `${dups} of them ${dups === 1 ? "is" : "are"} in the library already; the rest aren't.` : n === 1 ? "The library doesn't have it." : "The library doesn't have them."} ${gone ? `Your Downloads folder is on a network or removable drive, which has no Recycle Bin: ${n === 1 ? "it's" : "they're"} deleted for good.` : `${n === 1 ? "It goes" : "They go"} to the Windows Recycle Bin, where you can get ${n === 1 ? "it" : "them"} back.`}`,
      { ok: "Delete", danger: true })) return;
    try {
      const r = await api("/inbox/recycle", { method: "POST", body: { items: keys } });
      keys.forEach((k) => sel.delete(k));
      toast(`${gone ? "Deleted" : "Sent"} ${plural(r.recycled, "download")}${gone ? "" : " to the Recycle Bin"}${r.failed.length ? `; ${r.failed.length} couldn't go: ${r.failed[0].error}` : ""}.`);
      ctx.counts();
      load();
    } catch (e) { toast(e.message, true); }
  };
  const fileDialog = (keys) => {
    const first = data.items.find((it) => it.key === keys[0]);
    const folders = ctx.folders().filter((f) => f.online);
    if (!folders.length) return toast("Add a folder to the library first: downloads are filed into your library folders.", true);
    const picked = data.items.filter((it) => keys.includes(it.key));
    const differ = new Set(picked.map((it) => (it.suggest ? `${it.suggest.folder}/${it.suggest.sub}` : ""))).size > 1;
    // (several with different suggestions - other artists' folders, say: each into its own, unless you untick it and
    // pick one place for them all; an artist typed makes them one artist's, so they go to one place)
    const s = differ ? { folder: first?.suggest?.folder || folders[0].id, sub: "" } : first?.suggest || { folder: folders[0].id, sub: "" };
    const folder = h("select", { "aria-label": "Folder" }, folders.map((f) => h("option", { value: f.id, selected: f.id === s.folder }, `${baseName(f.path)}  —  ${f.path}`)));
    const sub = h("input", { type: "text", value: s.sub || "", placeholder: "Optional: a folder inside it, e.g. Artists/their name", "aria-label": "Folder inside", spellcheck: false });
    const list = h("datalist", { id: "file-artists" });
    const artist = h("input", { type: "text", placeholder: keys.length === 1 && first?.artist ? first.artist : "Leave empty to keep what was found", "aria-label": "Artist", autocomplete: "off", spellcheck: false });
    artist.setAttribute("list", list.id);
    const each = h("input", { type: "checkbox", checked: differ, id: "file-each" });
    const eachNow = () => differ && each.checked && !artist.value.trim();
    const sync = () => {
      each.disabled = !!artist.value.trim();
      folder.disabled = sub.disabled = eachNow();
    };
    each.addEventListener("change", sync);
    artist.addEventListener("input", sync);
    sync();
    artist.addEventListener("input", async () => {
      const { items } = await api(`/suggest?field=artist&q=${encodeURIComponent(artist.value)}`).catch(() => ({ items: [] }));
      list.replaceChildren(...items.map((it) => h("option", { value: it.name })));
    });
    org.dialog(keys.length === 1 ? `File ${first.name}` : `File ${keys.length} downloads`, h("div", {},
      h("label.field-row", {}, h("span", {}, "Into"), folder),
      h("label.field-row", {}, h("span", {}, "Folder inside"), sub),
      h("label.field-row", {}, h("span", {}, "Artist"), h("div", {}, artist, list)),
      differ ? h("label.check", { for: each.id }, each, h("span", {}, "Each into its own artist's folder, as suggested")) : null,
      h("p.note", {}, `${differ ? "They're suggested for different folders: ticked, each goes to the one its card shows; unticked, they all go where you pick here. " : ""}They're moved out of the downloads folder into the library, with who made them and where they're from. History can undo it.`)), {
      submitLabel: "File",
      submit: () => fileThem(keys, { folder: Number(folder.value), sub: sub.value }, artist.value.trim() ? artist.value.trim() : undefined, eachNow(), true),
    });
  };
  // a character from the picture's note: made (character null), or added to one of yours
  // (from a dialog: its error is said in it, which stays open; from the card: the row waits, so a second click isn't a second one)
  const takeCharacter = async (it, ch, character, { row = null, inDialog = false } = {}) => {
    row?.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    try {
      const r = await api("/inbox/character", { method: "POST", body: { key: it.key, tag: ch.tag, character } });
      toast(r.created ? `${r.character.name} is one of your characters now: this picture is theirs once it's filed.`
        : `Added ${ch.name} to ${r.character.name}: this picture is theirs once it's filed.`);
      ctx.counts?.();
      load();
    } catch (e) {
      row?.querySelectorAll("button").forEach((b) => { b.disabled = false; });
      if (inDialog) throw e;
      toast(e.message, true);
    }
  };
  const linkDialog = async (it, ch) => {
    let yours = [];
    try { yours = (await api("/characters")).characters.filter((c) => c.who !== "person"); } catch (e) { return toast(e.message, true); }
    if (!yours.length) return toast("You have no characters yet: Add makes this one.", true);
    let picked = ch.suggest?.[0]?.id ?? null;
    const list = h("div.dl-link-list", { role: "radiogroup", "aria-label": "Your characters" });
    const find = h("input.dl-link-find", { type: "search", placeholder: "Find one of yours", "aria-label": "Find one of your characters", autocomplete: "off", spellcheck: false });
    const fill = () => {
      const words = find.value.trim().toLowerCase().replace(/[_-]+/g, " ").split(/\s+/).filter(Boolean);  // (in any order)
      const shown = yours.filter((c) => words.every((w) => [c.name, ...(c.aliases || [])].some((n) => n.toLowerCase().replace(/[_-]+/g, " ").includes(w)))).slice(0, 40);
      list.replaceChildren(...(shown.length ? shown.map((c) => h("label.dl-link", {},
        h("input", { type: "radio", name: "dl-link", checked: c.id === picked, onchange: () => { picked = c.id; } }),
        h("span", {}, c.name), c.n ? h("span.dim", {}, plural(c.n, "picture")) : null)) : [h("p.dim", {}, "None of yours is called that.")]));
    };
    find.addEventListener("input", fill);
    fill();
    org.dialog(`Add ${ch.name} to one of yours`, h("div", {}, find, list,
      h("p.note", {}, `Pictures saved with ${ch.name} become theirs (its booru tag goes to the one you pick, or one of its names when it has a tag of its own); this post's look is added too, and the name stays yours.`)), {
      submitLabel: "Add",
      submit: async () => {
        if (picked == null) throw new Error("Pick one of yours.");
        await takeCharacter(it, ch, picked, { inDialog: true });
      },
    });
  };
  const characterRow = (it, ch) => {
    if (ch.have) return h("p.dl-char.have", { title: "One of your characters: the picture is theirs once it's filed" }, icon("person"), ch.have.name);
    if (kept.skipped.has(`${it.key} ${ch.tag}`)) return null;
    const s = ch.suggest?.[0];
    const take = (character) => (e) => takeCharacter(it, ch, character, { row: e.currentTarget.closest(".dl-char") });
    return h("div.dl-char", { role: "group", "aria-label": `${ch.name}, not one of your characters` },
      h("span.dl-char-name", { title: [ch.name, ch.series].filter(Boolean).join(" · ") }, icon("person"), ch.name),
      s ? h("button.btn.small", { type: "button", title: `Add ${ch.name}'s tag and look to ${s.name}`, onclick: take(s.id) }, `Add to ${s.name}`) : null,
      h("button.btn.small", { type: "button", title: "Make a new character of it, its look from this post", onclick: take(null) }, s ? "New" : "Add"),
      h("button.btn.small", { type: "button", title: "Add it to one of your characters", onclick: () => linkDialog(it, ch) }, s ? "Other…" : "Link…"),
      h("button.icon-btn.small", { type: "button", "aria-label": `Not ${ch.name}`, title: "Not now", onclick: () => { kept.skipped.add(`${it.key} ${ch.tag}`); draw(); } }, icon("remove")));
  };
  const card = (it) => {
    const picked = sel.has(it.key);
    const toggle = () => { if (sel.has(it.key)) sel.delete(it.key); else sel.add(it.key); draw(); };
    const img = h("img", { src: pic("thumb", it), alt: it.name, loading: "lazy", decoding: "async" });
    img.onerror = () => img.replaceWith(h("span.dl-none", {}, it.kind === "video" ? "Video" : it.name.split(".").pop().toUpperCase()));
    return h("article.dl-card" + (picked ? ".picked" : ""), { "aria-label": it.name, tabIndex: 0 },
      h("label.dl-pick", { title: "Select" }, h("input", { type: "checkbox", checked: picked, onchange: toggle, "aria-label": `Select ${it.name}` })),
      h("button.dl-thumb", { type: "button", title: "Look closer", onclick: () => preview({ name: it.name, kind: it.kind, src: pic("file", it) }) }, img),
      h("div.dl-body", {},
        h("p.dl-name", { title: it.title ? `${it.title}\n${it.name}` : it.name }, it.title || midName(it.name)),
        h("p.dl-sub", {}, `${fmtSize(it.size)} · ${fmtDate(it.mtime)}`),
        it.artist ? h("p.dl-artist", { title: FROM[it.artist_from] || "" }, it.artist, h("span.credit-from", {}, ` ${FROM[it.artist_from] || ""}`)) : h("p.dl-artist.dim", {}, "Artist not known"),
        it.site ? h("p.dl-site", {}, it.url ? h("button.link", { type: "button", title: it.url, onclick: () => openLink(it.url) }, it.site_name) : it.site_name,
          it.tags ? h("span.credit-from", {}, ` · ${plural(it.tags, "tag")}`) : null) : null,
        it.have ? h("p.dl-have", { title: it.have.path }, icon("check"), it.have.trash ? "In the library's Trash already" : "In the library already") : null,
        ...(it.characters || []).map((ch) => characterRow(it, ch)),
        it.suggest ? h("p.dl-dest", { title: it.suggest.why ? `Suggested: ${it.suggest.why}` : "" }, "→ ", where(it.suggest, ctx.folders())) : null),
      h("div.dl-acts", {},
        it.have
          ? h("button.btn.small", { type: "button", title: "The library has it: send this copy to the Recycle Bin", onclick: () => recycle([it.key]) }, icon("trash"), "Delete")
          : h("button.btn.small.primary", { type: "button", disabled: !it.suggest, title: it.suggest ? `File it in ${where(it.suggest, ctx.folders())}` : "", onclick: () => fileThem([it.key], it.suggest) }, icon("move"), "File"),
        h("button.btn.small", { type: "button", onclick: () => fileDialog([it.key]) }, it.have ? "File anyway…" : "Elsewhere…"),
        h("button.icon-btn.small", { type: "button", "aria-label": `Dismiss ${it.name}`, title: "Dismiss: don't offer it again", onclick: () => dismiss([it.key]) }, icon("remove"))));
  };
  // the keyboard: arrows between the cards, and a letter for what to do with the one you're on
  const grid = (cards) => {
    const el = h("div.dl-grid", {}, cards);
    el.addEventListener("pointerdown", () => { kept.focusAt = -1; });  // (the mouse again: a redraw doesn't pull the page back to a card)
    el.addEventListener("keydown", (e) => {
      const at = e.target.closest?.(".dl-card");
      if (!at || e.ctrlKey || e.altKey || e.metaKey || e.target.closest("button, input") && e.target !== at) return;
      const list = [...el.querySelectorAll(".dl-card")], i = list.indexOf(at), it = data.items[i];
      const cols = Math.max(1, list.filter((c) => c.offsetTop === list[0].offsetTop).length);
      const go = (j) => { if (list[j]) { list[j].focus(); kept.focusAt = j; } };
      const k = e.key.toLowerCase();
      if (e.key === "ArrowRight") go(i + 1);
      else if (e.key === "ArrowLeft") go(i - 1);
      else if (e.key === "ArrowDown") go(i + cols);
      else if (e.key === "ArrowUp") go(i - cols);
      else if (e.repeat) { /* held down: the one download, not the next ones too */ }
      else if (k === "f") {
        kept.focusAt = i;
        if (it.have) recycle([it.key]);
        else if (it.suggest) fileThem([it.key], it.suggest);
        else toast("There's no folder to suggest for it: E picks one.");
      }
      else if (k === "e") { kept.focusAt = i; fileDialog([it.key]); }
      else if (k === "d") { kept.focusAt = i; dismiss([it.key]); }
      else if (k === "x") { kept.focusAt = i; if (sel.has(it.key)) sel.delete(it.key); else sel.add(it.key); draw(); }
      else if (e.key === " " || e.key === "Enter") preview({ name: it.name, kind: it.kind, src: pic("file", it) });
      else return;
      e.preventDefault();
      e.stopPropagation();
    });
    return el;
  };
  const draw = () => {
    const folders = data.folders.filter((f) => f.ok);
    const keys = [...sel];
    const bar = keys.length ? h("div.dl-bar", {},
      h("span.sel-n", {}, `${keys.length.toLocaleString()} selected`),
      h("button.btn.primary", { type: "button", onclick: () => fileDialog(keys) }, icon("move"), "File…"),
      h("button.btn", { type: "button", onclick: () => dismiss(keys) }, "Dismiss"),
      h("button.btn.danger", { type: "button", onclick: () => recycle(keys) }, icon("trash"), "Delete the downloads"),
      h("button.icon-btn", { type: "button", "aria-label": "Clear the selection", onclick: () => { sel.clear(); draw(); } }, icon("remove"))) : null;
    root.replaceChildren(...[
      h("header.st-head", {}, h("div", {}, h("h1", {}, "New downloads"),
        h("p.st-none", {}, folders.length ? `In ${folders.map((f) => baseName(f.path)).join(", ")}` : "No downloads folder set: Settings, New downloads."),
        data.items.length ? h("p.dl-keys", {}, h("kbd", {}, "← → ↑ ↓"), " move ", h("kbd", {}, "F"), " file (or delete one the library has) ", h("kbd", {}, "E"), " elsewhere ",
          h("kbd", {}, "D"), " dismiss ", h("kbd", {}, "X"), " select ", h("kbd", {}, "Space"), " look closer") : null),
        h("div.row", {},
          h("button.btn", { type: "button", title: "Look in the folders again", onclick: async (e) => {
            const btn = e.currentTarget;
            btn.disabled = true;
            if (!await load()) { btn.disabled = false; return; }  // (the folders are read afresh each time; it said why not)
            ctx.counts();
            toast(data.total ? `${plural(data.total, "download")} to file.` : "Nothing new to file.");
          } }, icon("rescan"), "Refresh"),
          data.items.length ? h("button.btn", { type: "button", onclick: () => { data.items.forEach((it) => sel.add(it.key)); draw(); } }, `Select all ${data.items.length.toLocaleString()}`) : null,
          h("button.btn", { type: "button", onclick: () => ctx.show("settings") }, "Folders…"))),
      bar,
      data.items.length ? grid(data.items.map(card))
        : h("div.c-empty", {}, emptyArt("save"), h("h2", {}, "Nothing new"),
          h("p", {}, "Pictures and videos you download show up here, with who made them and where they're from when that's known, to file into the library in one click."),
          h("button.link", { type: "button", onclick: async () => { let r; try { r = await api("/inbox/undismiss", { method: "POST" }); } catch (e) { return toast(e.message, true); } toast(r.back ? `${plural(r.back, "dismissed download")} offered again.` : "None were dismissed."); ctx.counts(); load(); } }, "Offer the dismissed ones again")),
      data.total > data.items.length ? h("div.row.center", {}, h("button.btn", { type: "button", onclick: () => { kept.shown += PAGE * 2; load(); } }, `Show more (${(data.total - data.items.length).toLocaleString()} more)`)) : null,
    ].filter(Boolean));
    const cards = root.querySelectorAll(".dl-card");  // back on the card you were on (or the one that took its place)
    if (kept.focusAt >= 0 && cards.length) cards[Math.min(kept.focusAt, cards.length - 1)].focus({ preventScroll: false });
  };
  await load();
}
