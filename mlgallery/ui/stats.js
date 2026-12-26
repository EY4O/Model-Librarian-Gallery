// Model Librarian Gallery: the Statistics screen. One request (/api/stats) per range; every bar and row
// opens the library filtered to the files behind it.

import { api, baseName, cantLoad, dayLabel, fmtNum, fmtSize, h, keepFocus, lib, plural, stacks, store, toast, who } from "./util.js";
import { preview, thumb } from "./characters.js";

// photos and illustrations: files over time, one series (no model families)
const asFiles = (mw) => ({ by: mw.by, series: [{ name: "Files", color: "#d07f4f", n: mw.series.reduce((a, s) => a + s.n, 0) }],
  points: mw.points.map((p) => ({ at: p.at, Files: Object.entries(p).reduce((a, [k, v]) => (k === "at" ? a : a + v), 0) })) });

const RANGES = [["7", "7 days"], ["30", "30 days"], ["90", "90 days"], ["365", "1 year"], ["all", "All time"]];
const KIND = { checkpoint: "CKPT", unet: "UNET", lora: "LORA" };

let range = store.get("statsRange", "30");
let gen = 0;

// in a library for more than one kind of file: which of them Statistics counts (one or more; all of them to start)
const PARTS = [["ai", "ai", "AI generations"], ["photos", "photo", "Photos"], ["illustrations", "illustration", "Illustrations"]];
const offered = () => PARTS.filter(([kind]) => (lib.kinds || ["ai"]).includes(kind)).map(([, part]) => part);
function chosen() {
  const have = offered(), keep = (store.get("statsParts", null) || have).filter((p) => have.includes(p));
  return keep.length ? keep : have;
}
const only = () => (chosen().length < offered().length ? chosen() : null);  // null: every file
const shows = (part) => chosen().includes(part);
// the same files in the library: is:photo for one of them, -is:illustration for two of three
function partChips() {
  const o = only();
  if (!o) return [];
  if (o.length === 1) return [{ key: "is", value: o[0] }];
  const left = PARTS.map(([, p]) => p).filter((p) => !o.includes(p));
  return left.map((p) => ({ key: "-is", value: p }));
}

const isoDay = (t) => { const d = new Date(t * 1000); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
// (the range's first day: today and the days before it, whole, as the server counts them)
const sinceChip = () => (range === "all" ? [] : [{ key: "after", value: isoDay(Date.now() / 1000 - (Number(range) - 1) * 86400) }]);
const quote = (v) => (/[\s"]/.test(v) ? `"${v.replaceAll('"', "")}"` : v);

export async function renderStats(root, { open }) {
  const me = ++gen;
  root.setAttribute("aria-busy", "true");
  let data, rated;
  const room = Math.max(4, Math.min(16, Math.floor(((root.closest(".stats")?.clientWidth || 1100) - 38) / 134)));  // (one row of them, as wide as the page is)
  const best = { key: "rating", value: ">=4" };
  try {
    [data, rated] = await Promise.all([api(`/stats?days=${range === "all" ? 0 : range}${only() ? `&parts=${only().join(",")}` : ""}`),
      api(`/files?limit=${room}&q=${encodeURIComponent([best, ...sinceChip(), ...partChips()].map((c) => `${c.key}:${c.value}`).join(" "))}`).catch(() => ({ items: [] }))]);
  } catch (e) {
    if (me === gen) cantLoad(root, e, () => renderStats(root, { open }));  // (not for a range since changed)
    return;
  } finally {
    if (me === gen) root.removeAttribute("aria-busy");
  }
  if (me !== gen) return;
  if (data.stale) setTimeout(() => { if (me === gen && root.isConnected && !root.hidden) renderStats(root, { open }); }, 3000); // a fresh count is on its way
  const go = (...chips) => open([...chips, ...sinceChip(), ...partChips()]);
  const ai = shows("ai");  // models, LoRAs, prompts and settings only mean something for AI generations
  const again = () => renderStats(root, { open });
  const kinds = offered().length > 1 ? h("div.seg", { role: "group", "aria-label": "Which files" }, PARTS.filter(([, p]) => offered().includes(p)).map(([, p, label]) => {
    const on = shows(p);
    return h("button" + (on ? ".on" : ""), { type: "button", "aria-pressed": String(on), title: on ? `Leave out ${label.toLowerCase()}` : `Count ${label.toLowerCase()} too`,
      onclick: () => {
        const next = on ? chosen().filter((x) => x !== p) : [...chosen(), p];
        if (!next.length) return toast("Statistics counts one kind of file at least.");
        store.set("statsParts", next);
        again();
      } }, label);
  })) : null;
  const back = keepFocus(root);
  root.replaceChildren(...[
    h("header.st-head", {},
      h("h1", {}, "Statistics"),
      h("div.st-filters", {}, kinds, h("div.seg", { role: "group", "aria-label": "Time range" }, RANGES.map(([v, label]) => h("button" + (v === range ? ".on" : ""),
        { type: "button", "aria-pressed": String(v === range), onclick: () => { range = v; store.set("statsRange", v); again(); } }, label))))),
    data.totals.n ? null : h("p.st-empty", {}, only() ? `No ${chosen().map((p) => PARTS.find((x) => x[1] === p)[2].toLowerCase()).join(" or ")} in this time range.`
      : range === "all" ? "Nothing indexed yet: add a folder to see statistics." : "Nothing made in this time range."),
    kpis(data),
    data.totals.n && rated.items.length ? h("section.c-latest", { "aria-label": "Rated best" },
      h("div.st-card-head", {}, h("h2", {}, "Rated best"), h("span", {}, "4 or 5 stars, the newest first"), h("button.link", { type: "button", onclick: () => go(best) }, "Show all")),
      h("div.c-files", {}, rated.items.map((f) => h("button.c-file", { type: "button", title: f.name, onclick: () => preview(f) }, thumb(f.id, f.name))))) : null,
    data.totals.n && data.made_with.series.length ? (ai ? timeline(data.made_with, go, {
      title: "Made with, over time", sub: "by the model family each file was made with", caption: "Files made over time, by model family" })
      : timeline(asFiles(data.made_with), go, { title: "Over time", sub: shows("photo") ? "by the day each was taken (else modified)" : "how many files", caption: "Files over time" })) : null,
    data.totals.n && data.colors && data.colors.series.length ? timeline(data.colors, go, {
      title: "Colours, over time", sub: "the colours of your pictures, as shares of each column", caption: "The colours of the pictures over time, in percent",
      full: true, strip: true, fmt: (v) => `${fmtNum(v)}%`, pick: (s) => go({ key: "color", value: s.name }) }) : null,
    data.totals.n ? stacks([
      ai && card("Checkpoints", "Most used", bars(data.checkpoints, { kind: "ckpt", label: (r) => [r.family ? h("span.fam", { style: { color: r.color, borderColor: r.color + "88" } }, r.family.toUpperCase()) : null, r.name],
        fill: (r) => r.color, onclick: (r) => go({ key: "model", value: r.name }),
        empty: "No checkpoint recorded in these files." })),
      ai && card("LoRAs", "Most used, with their average strength", bars(data.loras, { kind: "lora", label: (r) => r.name,
        extra: (r) => (r.strength != null ? `avg ${fmtNum(r.strength)}` : ""), onclick: (r) => go({ key: "lora", value: r.name }), empty: "No LoRAs used." })),
      data.characters.length ? card(who(), "In the most files", bars(data.characters, { kind: "char", label: (r) => r.name,
        onclick: (r) => go({ key: "character", value: r.name }) })) : null,
      ai && card("Prompt", "The parts used most; one opens every prompt with those words in it", bars(data.prompt_tags, { kind: "tag", label: (r) => r.name,
        onclick: (r) => go({ key: "text", value: `"${r.name.replaceAll('"', "")}"` }), empty: "No prompts in these files." })),
      ai && settingsCard(data, go),
      storageCard(data, go),
      ai && libraryCard(data, go),
    ].filter(Boolean)) : null,
  ].filter(Boolean));
  back();
}

function card(title, sub, ...body) {
  return h("section.st-card", { "aria-label": title }, h("div.st-card-head", {}, h("h2", {}, title), sub ? h("span", {}, sub) : null), ...body);
}

function kpis(d) {
  const t = d.totals;
  const pct = t.n ? Math.round((t.with_data / t.n) * 100) : 0;
  const tile = (label, value, note) => h("div.kpi", {}, h("span.k", {}, label), h("span.v", {}, value), note ? h("span.n", {}, note) : null);
  const ai = shows("ai");  // generation data, checkpoints and LoRAs: only AI generations have them
  const mixed = chosen().length > 1;  // more than one kind counted: what its files are
  return h("div.kpis", {},
    tile(ai && !mixed ? "Made" : "Files", t.n.toLocaleString(), `${plural(t.images, "image")} · ${plural(t.videos, "video")}`),
    mixed && h("div.kpi.words", {}, h("span.k", {}, "What they are"), h("span.v", {}, [shows("ai") ? `${t.with_data.toLocaleString()} AI` : null, shows("photo") ? `${t.photos.toLocaleString()} photos` : null,
      shows("illustration") ? `${t.illustrations.toLocaleString()} illustrations` : null].filter(Boolean).join(" · ")),
      h("span.n", {}, [shows("ai") ? "AI: generation data" : null, shows("photo") ? "photos: a date taken" : null, shows("illustration") ? "illustrations: neither" : null].filter(Boolean).join("; "))),
    ai && !mixed && tile("With generation data", `${pct}%`, `${t.with_data.toLocaleString()} of ${t.n.toLocaleString()}`),
    ai && tile("Checkpoints used", d.models_used.toLocaleString(), d.checkpoints[0] ? `most: ${d.checkpoints[0].name}` : null),
    ai && tile("LoRAs used", d.loras_used.toLocaleString(), d.loras[0] ? `most: ${d.loras[0].name}` : null),
    tile("On disk", fmtSize(t.size || 0), d.drives.length ? `all folders: ${d.drives.map((x) => `${x.drive} ${fmtSize(x.size)}`).join(" · ")}` : null));
}

// a row per item: its name, a bar for its share, and its count; the row opens those files
function bars(rows, { kind, label, extra, onclick, empty, fill: fillColor, value = (r) => r.n, fmt = (r) => r.n.toLocaleString() }) {
  if (!rows || !rows.length) return h("p.st-none", {}, empty || "Nothing yet.");
  const max = Math.max(...rows.map(value), 1);
  return h("ol.bars." + kind, {}, rows.map((r) => h("li", {},
    h("button.bar-row" + (r.cover ? ".pic" : ""), { type: "button", title: onclick ? `Show these files` : null, onclick: onclick ? () => onclick(r) : null, disabled: !onclick },
      r.cover ? h("span.bar-pic", { "aria-hidden": "true" }, thumb(r.cover)) : null,  // (the newest of its files)
      h("span.bar-label", {}, label(r)),
      extra && extra(r) ? h("span.bar-extra", {}, extra(r)) : null,
      h("span.bar-n", {}, fmt(r)),
      h("span.bar-track", { "aria-hidden": "true" }, h("span.bar-fill", { style: { width: `${Math.max(1.5, (value(r) / max) * 100)}%`, ...(fillColor && fillColor(r) ? { background: fillColor(r) } : {}) } }))))));
}

function settingsCard(d, go) {
  const s = d.settings;
  const tabs = [["Sampler", "sampler"], ["Scheduler", "scheduler"], ["Steps", "steps"], ["CFG", "cfg"], ["Size", "size"]];
  const body = h("div.st-tab-body");
  let cur = store.get("statsSetting", "sampler");
  const seg = h("div.seg.small", { role: "tablist", "aria-label": "Setting" });
  const show = () => {
    seg.replaceChildren(...tabs.map(([label, k]) => h("button" + (k === cur ? ".on" : ""), { type: "button", role: "tab", "aria-selected": String(k === cur),
      onclick: () => { cur = k; store.set("statsSetting", k); show(); } }, label)));
    body.replaceChildren(bars(s[cur], { kind: "set", label: (r) => (typeof r.name === "number" ? fmtNum(r.name) : r.name),
      onclick: (r) => go({ key: cur, value: String(r.name) }), empty: "Not recorded in these files." }));
  };
  show();
  return card("Settings", "What you generate with", seg, body);
}

function storageCard(d, go) {
  return card("Folders", "Files made in this range, by folder",
    bars(d.folders, { kind: "folder", label: (r) => baseName(r.path), extra: (r) => plural(r.n, "file"), value: (r) => r.size, fmt: (r) => fmtSize(r.size),
      onclick: (r) => go({ key: "folder", value: String(r.id) }) }));
}

function libraryCard(d, go) {
  const lib = d.library;
  if (!lib || !lib.found) {
    return card("Never used", "Models you have that none of these files were made with",
      h("p.st-none", {}, "Model Librarian's library wasn't found. Set its data folder in Settings to see which of your models you never use."));
  }
  const c = lib.unused_count;
  const total = c.checkpoint + c.unet + c.lora;
  return card("Never used", `Models in your library that no file in the Gallery was made with (any time)`,
    h("p.st-sum", {}, total ? `${plural(c.checkpoint, "checkpoint")}, ${plural(c.unet, "diffusion model")} and ${plural(c.lora, "LoRA")}, ${fmtSize(lib.unused_size)} in all, of ${lib.total.toLocaleString()} models.`
      : "Every model in your library appears in at least one file."),
    total ? h("ol.unused", {}, lib.unused.map((m) => h("li", {},
      h("span.kind." + m.kind, {}, KIND[m.kind] || m.kind),
      h("span.u-name", { title: m.file }, m.name),
      h("span.u-meta", {}, [m.size ? fmtSize(m.size) : "", m.archived ? "archived" : "", m.last_used ? `last used in ComfyUI ${new Date(m.last_used * 1000).toLocaleDateString()}` : ""].filter(Boolean).join(" · "))))) : null,
    total > lib.unused.length ? h("p.st-none", {}, `and ${(total - lib.unused.length).toLocaleString()} more (largest first)`) : null);
}

// a day in a column's own words, and the first day of the one after it
const BY = {
  day: { head: "Day", per: "Per day", label: (d) => dayLabel(ymd(d)), next: (d) => d.setDate(d.getDate() + 1) },
  week: { head: "Week of", per: "Per week", label: (d) => `Week of ${d.toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" })}`, next: (d) => d.setDate(d.getDate() + 7) },
  month: { head: "Month", per: "Per month", label: (d) => d.toLocaleDateString(undefined, { month: "long", year: "numeric" }), next: (d) => d.setMonth(d.getMonth() + 1) },
  year: { head: "Year", per: "Per year", label: (d) => String(d.getFullYear()), next: (d) => d.setFullYear(d.getFullYear() + 1) },
};
const ymd = (d) => `${String(d.getFullYear()).padStart(4, "0")}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

// a timeline: one column per day (or week, month, year), stacked by series (model families in Model Librarian's colours,
// or colour families); hover for the numbers, click a column for those files (a legend entry too, with `pick`).
// `full`: each column is shares of 100, all the same height; `strip`: a short band of them, no axis (the colours: their
// own hues, where model families are quieted so the pictures stay the brightest thing on the screen)
function timeline(mw, go, { title, sub, caption, full = false, strip = false, fmt = (v) => v.toLocaleString(), pick = null }) {
  const series = mw.series;
  const pts = fill(mw);
  const val = (p, s) => p[s.name] || 0;
  const sum = (p) => series.reduce((t, s) => t + val(p, s), 0);
  const nice = full ? 100 : niceMax(Math.max(...pts.map(sum), 2));
  const tip = h("div.tl-tip", { role: "status", hidden: true });
  const swatch = (s) => h("i.sw", { style: { background: s.color } });
  const cols = pts.map((p) => {
    const total = sum(p);
    const label = BY[mw.by].label(new Date(p.at + "T00:00:00"));
    const parts = series.filter((s) => val(p, s));
    return h("button.tl-col", { type: "button", "aria-label": `${label}: ${parts.map((s) => `${s.name} ${val(p, s)}`).join(", ") || "nothing"}`, disabled: !total,
      onclick: () => {
        const end = new Date(p.at + "T00:00:00");
        BY[mw.by].next(end);
        go({ key: "after", value: p.at }, { key: "before", value: ymd(end) });
      },
      onmouseenter: (e) => showTip(e.currentTarget, label, p, parts), onfocus: (e) => showTip(e.currentTarget, label, p, parts),
      onmouseleave: () => { tip.hidden = true; }, onblur: () => { tip.hidden = true; } },
      // the biggest family at the bottom, so its band stays level from day to day
      h("span.tl-stack", { style: { height: `${(total / nice) * 100}%` } },
        [...parts].reverse().map((s) => h("span", { style: { flexGrow: val(p, s), background: s.color } }))));
  });
  function showTip(el, label, p, parts) {
    tip.replaceChildren(h("strong", {}, label), ...parts.map((s) => h("span", {}, swatch(s), h("span.tt-name", {}, s.name), h("b", {}, fmt(val(p, s))))),
      parts.length > 1 && !full ? h("span.tt-total", {}, `${sum(p).toLocaleString()} in all`) : null);
    tip.hidden = false;
    const box = el.parentElement.getBoundingClientRect(), r = el.getBoundingClientRect();
    tip.style.left = `${Math.min(box.width - 190, Math.max(0, r.left - box.left + r.width / 2 - 90))}px`;
  }
  const ticks = [0, Math.floor(pts.length / 2), pts.length - 1].filter((v, i, a) => a.indexOf(v) === i);
  const table = h("table.sr-only", {}, h("caption", {}, caption),
    h("tr", {}, h("th", {}, BY[mw.by].head), series.map((s) => h("th", {}, s.name))),
    pts.filter(sum).map((p) => h("tr", {}, h("td", {}, p.at), series.map((s) => h("td", {}, val(p, s))))));
  const legend = (s) => [swatch(s), s.name, h("span.lg-n", {}, fmt(s.n))];
  const box = card(title, `${BY[mw.by].per}, ${sub}`,
    h("div.tl-legend", {}, series.map((s) => pick ? h("button.lg-pick", { type: "button", title: `Show files with ${s.name}`, onclick: () => pick(s) }, ...legend(s))
      : h("span", {}, ...legend(s)))),
    h("div.tl" + (strip ? ".strip" : ""), {},
      h("div.tl-axis", { "aria-hidden": "true" }, h("span", {}, full ? "100%" : nice.toLocaleString()), h("span", {}, full ? "50%" : Math.round(nice / 2).toLocaleString()), h("span", {}, full ? "0%" : "0")),
      h("div.tl-plot", {}, h("div.tl-grid", { "aria-hidden": "true" }, h("i"), h("i"), h("i")), h("div.tl-cols", {}, cols), tip)),
    h("div.tl-x", { "aria-hidden": "true" }, ticks.map((i) => h("span", { style: { left: `${((i + 0.5) / pts.length) * 100}%` } }, short(pts[i].at, mw.by)))),
    table);
  if (!strip) box.classList.add("calm");
  return box;
}

export function niceMax(v) {
  const p = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 3, 4, 5, 6, 8, 10].map((m) => m * p).find((m) => m >= v && m % 2 === 0); // (even: its half, in the middle, is a whole number)
}

function short(day, by) {
  const [y, m, dd] = day.split("-").map(Number);
  const dt = new Date(y, m - 1, dd);
  if (by === "year") return String(y);
  if (by === "month") return dt.toLocaleDateString(undefined, { month: "short", year: "numeric" });
  return dt.toLocaleDateString(undefined, by === "week" ? { day: "numeric", month: "short", year: "2-digit" } : { day: "numeric", month: "short" });
}

// every day (or week, month, year) in the range, including the empty ones, so gaps show as gaps
function fill(tl) {
  if (!tl.points.length) return [];
  const have = new Map(tl.points.map((p) => [p.at, p]));
  const out = [];
  const first = new Date(tl.points[0].at + "T00:00:00");
  const last = new Date(tl.points[tl.points.length - 1].at + "T00:00:00");
  if (range !== "all") {
    const start = new Date(); start.setHours(0, 0, 0, 0); start.setDate(start.getDate() - Number(range) + 1);
    if (tl.by === "week") start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
    if (start < first) first.setTime(start.getTime());
    const today = new Date(); today.setHours(0, 0, 0, 0);
    if (today > last) last.setTime(today.getTime());
  }
  for (const d = new Date(first); d <= last && out.length < 1000; BY[tl.by].next(d)) {
    const at = ymd(d);
    out.push(have.get(at) || { at });
  }
  return out;
}

export { quote };
