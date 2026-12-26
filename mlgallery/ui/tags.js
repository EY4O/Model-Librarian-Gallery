// Model Librarian Gallery: the Tags page - every tag with how many pictures have it, to rename, merge or delete in all of
// them at once. Each change is one step in History, with Undo.

import { api, ask, askText, cantLoad, emptyArt, h, icon, keepFocus, media, menu, modal, plural, store } from "./util.js";
import { done } from "./organize.js";
import { isPrivate, lockIcon, privateItem } from "./private.js";

const PAGE = 300;  // rows drawn at once; the rest with Show more
const picked = new Set();  // (kept while a change draws the page again; names)
let find = "", many = PAGE;

const SORTS = { n: ["Most used", (a, b) => b.n - a.n || a.name.localeCompare(b.name)], few: ["Least used", (a, b) => a.n - b.n || a.name.localeCompare(b.name)],
  name: ["Name", (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" })] };

// where a tag is from, when it isn't (only) yours
function from(t) {
  const of = [t.workflow ? "workflow" : "", t.site ? "website" : ""].filter(Boolean).join(" and ");
  return !of ? "" : t.workflow + t.site >= t.n ? `from the ${of}` : `partly from the ${of}`;
}

// some of its pictures, side by side (one large, two beside it); a click shows them all, as its name does
function pictures(t, open) {
  const of = (t.covers || []).map((id) => {
    const img = h("img", { src: media("thumb", id), alt: "", loading: "lazy", decoding: "async" });
    img.onerror = () => { img.remove(); box.dataset.n = box.querySelectorAll("img").length; };
    return img;
  });
  const box = h("span.tg-pics", { "aria-hidden": "true", "data-n": of.length, onclick: open }, icon("tag"), of);
  return box;
}

async function change(names, to, text) {
  const r = await api("/tags/change", { method: "POST", body: { names, to } });
  for (const n of names) picked.delete(n);
  done(r, text(r));
  return true;
}

async function rename(t, all) {
  const to = await askText(`Rename ${t.name}`, "New name", t.name, { ok: "Rename" });
  if (!to || to === t.name) return;
  const there = all.find((x) => x.name !== t.name && x.name.toLowerCase() === to.toLowerCase());
  if (there && !await ask(`Merge ${t.name} into ${there.name}?`, `There's a tag ${there.name} already, on ${plural(there.n, "picture")}. The ${plural(t.n, "picture")} with ${t.name} get it too. Undo takes them apart again.`, { ok: "Merge" })) return;
  await quietly(() => change([t.name], there ? there.name : to, (r) => (there ? `Merged ${t.name} into ${there.name}.${r.private ? ` ${there.name} is Private now.` : ""}` : `Renamed ${t.name} to ${to}.`)));
}

async function merge(tags, all, into = null) {
  const names = tags.map((t) => t.name);
  const list = h("datalist", { id: "tag-merge" }, all.slice(0, 2000).map((t) => h("option", { value: t.name })));
  const input = h("input", { type: "text", value: into || (tags.length > 1 ? [...tags].sort(SORTS.n[1])[0].name : ""), placeholder: "Another tag", "aria-label": "Merge into", autocomplete: "off", spellcheck: false });
  input.setAttribute("list", list.id);
  await modal(tags.length === 1 ? `Merge ${names[0]} into…` : `Merge ${plural(tags.length, "tag")}`, h("div", {},
    h("p.dialog-text", {}, tags.length === 1 ? `Every picture with ${names[0]} gets the other tag instead.` : `${say(names)} become one tag, in every picture that has any of them.`),
    h("label.field-row", {}, h("span", {}, "Into"), input, list),
    h("p.note", {}, "Smart albums and characters that look for them follow. Undo takes them apart again.")), {
    ok: "Merge", onok: () => {
      const to = input.value.trim();
      if (!to || (tags.length === 1 && to.toLowerCase() === names[0].toLowerCase())) throw new Error("Into which other tag?");
      const there = all.find((t) => t.name === to) || all.find((t) => t.name.toLowerCase() === to.toLowerCase());
      return change([...new Set([...names, ...(there ? [there.name] : [])])], there ? there.name : to, (r) => `Merged into ${r.name}: ${plural(r.count, "picture")}.${r.private ? ` ${r.name} is Private now.` : ""}`);
    } });
}

async function remove(tags) {
  const names = tags.map((t) => t.name), n = tags.reduce((a, t) => a + t.n, 0);
  if (!await ask(tags.length === 1 ? `Delete the tag ${names[0]}?` : `Delete ${plural(tags.length, "tag")}?`,
    `${tags.length === 1 ? `It's taken off ${plural(n, "picture")}` : `${say(names)}: taken off every picture that has one (${plural(n, "tagging")} in all)`}. The pictures stay${tags.some((t) => isPrivate("tag", t.name)) ? ", but aren't Private any more by it" : ""}. Undo puts ${tags.length === 1 ? "it" : "them"} back.`, { ok: "Delete", danger: true })) return;
  await quietly(() => change(names, null, (r) => `Deleted ${tags.length === 1 ? `the tag ${names[0]}` : plural(tags.length, "tag")}.${r.smart.length ? ` Still looked for by ${say(r.smart)}.` : ""}`));
}

const say = (names) => (names.length > 5 ? `${names.slice(0, 4).join(", ")} and ${names.length - 4} more` : names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0]);
async function quietly(fn) {
  try { await fn(); } catch (e) { done(null, e.message); }
}

export async function renderTags(root, ctx) {
  root.setAttribute("aria-busy", "true");
  let data;
  try { data = await api("/tags/all"); } catch (e) { cantLoad(root, e, () => renderTags(root, ctx)); return; } finally { root.removeAttribute("aria-busy"); }
  const all = data.tags, byName = new Map(all.map((t) => [t.name, t]));
  for (const n of [...picked]) if (!byName.has(n)) picked.delete(n);
  const at = root.contains(document.activeElement) ? document.activeElement.closest("li")?.dataset.tag : null;
  const box = h("input.a-find", { type: "search", placeholder: "Find a tag", "aria-label": "Find a tag", autocomplete: "off", spellcheck: false, value: find });
  const sort = h("select", { "aria-label": "Sort tags" }, Object.entries(SORTS).map(([k, [label]]) => h("option", { value: k, selected: (store.get("tagSort") || "n") === k }, label)));
  const VIEWS = [["pictures", "Pictures"], ["list", "List"]];
  const views = h("div.seg.tg-view", { role: "group", "aria-label": "Show tags as" });
  const drawViews = () => {
    const on = store.get("tagView") === "list" ? "list" : "pictures";
    list.classList.toggle("cards", on === "pictures");
    views.replaceChildren(...VIEWS.map(([v, label]) => h("button" + (v === on ? ".on" : ""), { type: "button", "aria-pressed": String(v === on), onclick: () => {
      store.set("tagView", v);
      drawViews();
      views.querySelector(".on").focus();
    } }, label)));
  };
  const list = h("ol.tg-list"), bar = h("div.tg-bar", { role: "status" }), more = h("div.row");
  const matching = () => {
    const q = find.trim().toLowerCase().replaceAll("_", " ");
    return all.filter((t) => !q || t.name.toLowerCase().replaceAll("_", " ").includes(q)).sort((SORTS[sort.value] || SORTS.n)[1]);
  };
  const drawBar = (rows) => {
    const sel = all.filter((t) => picked.has(t.name));
    list.classList.toggle("picking", sel.length > 0);
    bar.replaceChildren(...(sel.length ? [h("span", {}, `${plural(sel.length, "tag")} picked`),
      sel.length > 1 ? h("button.btn.small", { type: "button", onclick: () => merge(sel, all) }, "Merge…") : h("button.btn.small", { type: "button", onclick: () => rename(sel[0], all) }, "Rename…"),
      h("button.btn.small", { type: "button", onclick: () => remove(sel) }, "Delete…"),
      h("button.btn.small", { type: "button", onclick: () => { picked.clear(); draw(); } }, "Clear")]
      : [h("span", {}, rows.length === all.length ? plural(all.length, "tag") : `${rows.length.toLocaleString()} of ${plural(all.length, "tag")}`)]));
  };
  const tagMenu = (e, t, point) => menu(e.currentTarget, [
    { label: "Show its pictures", icon: "grid", onclick: () => ctx.open([{ key: "tag", value: t.name }]) },
    { label: "Rename…", icon: "pen", onclick: () => rename(t, all) },
    all.length > 1 ? { label: "Merge into…", icon: "tag", onclick: () => merge([t], all) } : false,
    privateItem("tag", { name: t.name }, t.name, t.name),
    null,
    { label: "Delete…", icon: "trash", danger: true, onclick: () => remove([t]) },
  ].filter((x) => x !== false), { at: point });
  const draw = () => {
    const rows = matching();
    list.replaceChildren(...rows.slice(0, many).map((t) => {
      const open = () => ctx.open([{ key: "tag", value: t.name }]);
      const tick = h("input", { type: "checkbox", checked: picked.has(t.name), "aria-label": `Pick ${t.name}`, onchange: () => {
        if (tick.checked) picked.add(t.name); else picked.delete(t.name);
        li.classList.toggle("on", tick.checked);
        drawBar(rows);
      } });
      const li = h("li" + (picked.has(t.name) ? ".on" : ""), { "data-tag": t.name, oncontextmenu: (e) => { e.preventDefault(); tagMenu(e, t, e.clientX || e.clientY ? { x: e.clientX, y: e.clientY } : null); } },
        tick, pictures(t, open), h("button.link", { type: "button", title: `Show the pictures with ${t.name}`, onclick: open }, t.name),
        h("span.tg-from", {}, lockIcon("tag", t.name), from(t)), h("span.tg-n", {}, t.n ? plural(t.n, "picture") : "in the Trash"),
        h("button.btn.icon.small", { type: "button", "aria-label": `More for ${t.name}`, "aria-haspopup": "menu", title: "More", onclick: (e) => tagMenu(e, t, null) }, icon("more")));
      return li;
    }));
    list.hidden = !rows.length;
    more.replaceChildren(...(rows.length > many ? [h("button.btn", { type: "button", onclick: () => { many += PAGE; draw(); } }, `Show ${Math.min(PAGE, rows.length - many).toLocaleString()} more`)] : []));
    drawBar(rows);
  };
  box.addEventListener("input", () => { find = box.value; many = PAGE; draw(); });
  box.addEventListener("keydown", (e) => e.stopPropagation());
  sort.addEventListener("change", () => { store.set("tagSort", sort.value); draw(); });
  drawViews();
  draw();
  const back = keepFocus(root);
  root.replaceChildren(...[
    h("header.st-head", {}, h("h1", {}, "Tags"), all.length ? h("div.row", {}, all.length > 12 ? box : null, h("label.select", {}, sort), views) : null),
    data.alike.length ? h("section.st-card", { "aria-label": "Written two ways" },
      h("div.st-card-head", {}, h("h2", {}, "Written two ways"), h("span", {}, "Only capitals, spaces, dashes or underscores apart")),
      h("ul.tg-alike", {}, data.alike.slice(0, 12).map((names) => h("li", {}, h("span", {}, names.join("  ·  ")),
        h("button.btn.small", { type: "button", "aria-label": `Merge ${names.join(", ")}`, onclick: () => merge(names.map((n) => byName.get(n)), all, names[0]) }, "Merge…")))),
      data.alike.length > 12 ? h("p.st-none", {}, `and ${data.alike.length - 12} more`) : null) : null,
    ...(all.length ? [bar, list, more] : [h("div.c-empty", {}, emptyArt("tag"), h("h2", {}, "No tags yet"),
      h("p", {}, "Tag a picture in its details, or several at once with Tag in the bar under a selection. Tags that come with a picture, from its workflow or the site it's from, are listed here too."))]),
  ].filter(Boolean));
  if (at) [...list.children].find((li) => li.dataset.tag === at)?.querySelector(".link")?.focus();
  back();
}
