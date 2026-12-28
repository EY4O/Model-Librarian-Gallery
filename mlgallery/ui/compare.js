// Compare and Survey: two to eight pictures side by side, filling the window, zoomed and panned together (the
// wheel, a drag, a double-click), each with what made it different from the others (compare.py on the server).
// Survey: drop the ones you don't want (X) until the ones you do are left, then put the dropped ones in the Trash or
// keep the rest selected. Rate the one under the pointer (or picked with the arrows) with 1-5, favourite it with F.
import { api, fmtDate, fmtSize, h, holdFocus, icon, media, plural, toast } from "./util.js";

const ZOOM_MAX = 16;

export async function openCompare(ids, { trash, select, changed } = {}) {
  let data;
  try {
    data = await api(`/compare?ids=${ids.join(",")}`);
  } catch (e) { toast(e.message, true); return; }
  if (data.files.length < 2) { toast("Pick two or more to compare.", true); return; }
  const files = data.files;
  const dropped = new Set();
  let active = 0, touched = false;
  const z = { s: 1, x: 0.5, y: 0.5 };  // the zoom shared by all: scale, and the point of the picture at the middle (0-1)

  // ---------------------------------------------------------------- one picture
  const valueOf = (d, i) => {
    const v = d.values[i];
    if (v == null) return d.lora ? "not used" : "—";
    return d.lora ? `strength ${v}` : String(v);
  };
  const panes = files.map((f, i) => {
    const pic = f.kind === "video"
      ? h("video", { src: media("file", f.id), controls: true, loop: true, playsInline: true, preload: "metadata", muted: i !== 0 })
      : h("img", { src: media("file", f.id) + (f.v ? `&v=${f.v}` : ""), alt: f.name, draggable: false });
    const stage = h("div.cmpx-stage", {}, pic);
    const starBtns = [1, 2, 3, 4, 5].map((n) => h("button.cmpx-star", { type: "button", "aria-label": `Rate ${n}`, title: `Rate ${n} (${n})`,
      onclick: (e) => { e.stopPropagation(); rate(i, f.rating === n ? 0 : n); } }, icon("star")));
    const fav = h("button.icon-btn.cmpx-fav", { type: "button", "aria-label": "Favourite", title: "Favourite (F)",
      onclick: (e) => { e.stopPropagation(); favourite(i); } }, icon("heart"));
    const drop = h("button.icon-btn", { type: "button", "aria-label": `Drop ${f.name}`, title: "Drop it from the comparison (X)",
      onclick: (e) => { e.stopPropagation(); toggleDrop(i); } }, icon("remove"));
    const diffs = data.differs.length ? h("dl.cmpx-diff", {}, data.differs.flatMap((d) => [
      h("dt", {}, d.label), h("dd" + (d.values[i] == null ? ".none" : ""), { title: valueOf(d, i) }, valueOf(d, i))])) : null;
    const own = data.own[i] || [];
    const prompt = own.length ? h("p.cmpx-own", {}, h("span.cmpx-k", {}, "Prompt, only here: "),
      own.slice(0, 12).map((p) => h("span.chip.small", {}, p)), own.length > 12 ? h("span.cmpx-more", {}, `+${own.length - 12}`) : null) : null;
    const neg = (data.neg_own[i] || []).length ? h("p.cmpx-own", {}, h("span.cmpx-k", {}, "Negative, only here: "),
      data.neg_own[i].slice(0, 8).map((p) => h("span.chip.small", {}, p))) : null;
    const el = h("figure.cmpx-one", { tabIndex: -1, "aria-label": f.name, onpointerenter: () => setActive(i, false), onfocusin: () => setActive(i, false), onclick: () => setActive(i) },
      stage,
      h("figcaption", {},
        h("div.cmpx-head", {},
          h("span.cmpx-name", { title: `${f.folder_path}\\${f.rel.replaceAll("/", "\\")}` }, f.name),
          h("span.cmpx-stars", { role: "group", "aria-label": "Rating" }, starBtns), fav, drop),
        h("span.cmpx-sub", {}, [f.width ? `${f.width} × ${f.height}` : "", fmtSize(f.size), fmtDate(f.mtime)].filter(Boolean).join(" · ")),
        diffs, prompt, neg));
    const show = () => {
      starBtns.forEach((b, k) => { b.classList.toggle("on", k < (f.rating || 0)); b.setAttribute("aria-pressed", String(k < (f.rating || 0))); });
      fav.classList.toggle("on", !!f.favorite);
      fav.setAttribute("aria-pressed", String(!!f.favorite));
      el.classList.toggle("dropped", dropped.has(i));
      drop.replaceChildren(icon(dropped.has(i) ? "restore" : "remove"));
      drop.title = dropped.has(i) ? "Bring it back (X)" : "Drop it from the comparison (X)";
    };
    show();
    return { f, el, stage, pic, show };
  });

  // ---------------------------------------------------------------- zoom and pan, the same in every picture
  const apply = () => {
    for (const p of panes) {
      p.pic.style.transform = z.s === 1 ? "" : `scale(${z.s}) translate(${(0.5 - z.x) * 100}%, ${(0.5 - z.y) * 100}%)`;
      p.stage.classList.toggle("zoomed", z.s > 1);
    }
    zoomLabel.textContent = z.s === 1 ? "Fit" : `${Math.round(z.s * 100)}%`;
  };
  const clamp = (v) => Math.max(0, Math.min(1, v));
  const pan = (dx, dy) => {  // by keyboard, a quarter of what's shown at a time
    if (z.s === 1) return;
    z.x = clamp(z.x + dx * 0.25 / z.s);
    z.y = clamp(z.y + dy * 0.25 / z.s);
    apply();
  };
  const zoomAt = (p, factor, cx, cy) => {
    const r = p.pic.getBoundingClientRect();
    const ready = cx !== null && r.width > 0 && r.height > 0;  // (not loaded yet, or by keyboard: about the middle of what's shown)
    const u = ready ? clamp((cx - r.left) / r.width) : z.x, v = ready ? clamp((cy - r.top) / r.height) : z.y;  // the point under the pointer, in the picture
    const s2 = Math.max(1, Math.min(ZOOM_MAX, z.s * factor));
    if (s2 === 1) Object.assign(z, { s: 1, x: 0.5, y: 0.5 });
    else Object.assign(z, { x: clamp(u - (u - z.x) * z.s / s2), y: clamp(v - (v - z.y) * z.s / s2), s: s2 });  // (that point stays put)
    apply();
  };
  for (const p of panes) {
    p.stage.addEventListener("wheel", (e) => { e.preventDefault(); zoomAt(p, Math.exp(-e.deltaY / 400), e.clientX, e.clientY); }, { passive: false });
    p.stage.addEventListener("dblclick", (e) => { if (z.s > 1) { Object.assign(z, { s: 1, x: 0.5, y: 0.5 }); apply(); } else zoomAt(p, 3, e.clientX, e.clientY); });
    p.stage.addEventListener("pointerdown", (e) => {
      if (z.s === 1 || e.button !== 0 || p.pic.tagName === "VIDEO") return;
      const r = p.pic.getBoundingClientRect(), sx = e.clientX, sy = e.clientY, x0 = z.x, y0 = z.y;
      p.stage.setPointerCapture(e.pointerId);
      const move = (m) => { z.x = clamp(x0 - (m.clientX - sx) / r.width); z.y = clamp(y0 - (m.clientY - sy) / r.height); apply(); };
      const up = () => { p.stage.removeEventListener("pointermove", move); p.stage.removeEventListener("pointerup", up); };
      p.stage.addEventListener("pointermove", move);
      p.stage.addEventListener("pointerup", up);
    });
  }

  // ---------------------------------------------------------------- marks, dropping, the bar
  async function rate(i, n) {
    const f = files[i];
    try {
      const r = await api(`/file/${f.id}/mark`, { method: "POST", body: { rating: n } });
      f.rating = r.rating;
      touched = true;
      panes[i].show();
    } catch (e) { toast(e.message, true); }
  }
  async function favourite(i) {
    const f = files[i];
    try {
      const r = await api(`/file/${f.id}/mark`, { method: "POST", body: { favorite: !f.favorite } });
      f.favorite = r.favorite;
      touched = true;
      panes[i].show();
    } catch (e) { toast(e.message, true); }
  }
  function toggleDrop(i) {
    if (dropped.has(i)) dropped.delete(i);
    else if (files.length - dropped.size > 1) dropped.add(i);  // (one is always left)
    panes[i].show();
    bar();
  }
  function setActive(i, focus = true) {
    active = Math.max(0, Math.min(files.length - 1, i));
    panes.forEach((p, k) => p.el.classList.toggle("active", k === active));
    if (focus) panes[active].el.focus({ preventScroll: true });
  }

  const zoomLabel = h("button.btn.small", { type: "button", title: "Fit every picture to its place (0)", onclick: () => { Object.assign(z, { s: 1, x: 0.5, y: 0.5 }); apply(); } }, "Fit");
  const title = h("span.cmpx-title");
  const actions = h("span.cmpx-actions");
  const bar = () => {
    const left = files.filter((_, i) => !dropped.has(i));
    title.textContent = dropped.size ? `${left.length} of ${files.length} left` : `Comparing ${files.length}`;
    actions.replaceChildren(...(dropped.size ? [
      select ? h("button.btn.small", { type: "button", title: "Close, with the ones left selected in the grid", onclick: () => { shut(); select(left.map((f) => f.id)); } },
        icon("check"), `Select the ${left.length.toLocaleString()} left`) : null,
      trash ? h("button.btn.small.danger", { type: "button", title: "The dropped ones to the Trash (Ctrl+Z undoes it)", onclick: async () => {
        const gone = files.filter((_, i) => dropped.has(i)).map((f) => f.id);
        if (await trash(gone)) { touched = true; shut(); }
      } }, icon("trash"), `Delete the ${dropped.size.toLocaleString()} dropped`) : null,
    ] : [h("span.cmpx-hint", {}, "X drops one, 1-5 rates, the wheel or + zooms them all")]));
  };
  const differ = data.differs.length ? null : h("span.cmpx-hint", {}, files.some((f) => f.has_generation) ? "Made the same way" : "");

  const row = h("div.cmpx-row");
  const cols = files.length <= 4 ? files.length : Math.ceil(files.length / 2);
  row.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;
  row.style.gridTemplateRows = `repeat(${files.length <= 4 ? 1 : 2}, minmax(0, 1fr) auto)`;  // (a row of pictures, a row of what's said of them)
  row.style.setProperty("--cap", files.length <= 4 ? "38vh" : "19vh");
  row.append(...panes.map((p) => p.el));
  const common = data.common.length ? h("details.cmpx-common", {}, h("summary", {}, `The same in all: ${plural(data.common.length, "prompt part")}`),
    h("p", {}, data.common.map((p) => h("span.chip.small", {}, p)))) : null;
  const box = h("div.cmp.cmpx", { role: "dialog", "aria-modal": "true", "aria-label": "Compare", tabIndex: -1 },
    h("header.cmp-bar", {}, title, differ, h("span.spacer"), actions, zoomLabel,
      h("button.icon-btn", { type: "button", "aria-label": "Close", title: "Close (Esc)", onclick: () => shut() }, icon("remove"))),
    row, common);

  const vids = panes.filter((p) => p.pic.tagName === "VIDEO").map((p) => p.pic);
  const keys = (e) => {
    if (e.target.closest?.("input, textarea, select")) return;
    const k = e.key.toLowerCase(), move = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (e.key === "Escape") shut();
    else if (move && e.shiftKey && !e.ctrlKey && !e.altKey) pan(...move);
    else if (move && !e.ctrlKey && !e.altKey) { const to = active + move[0] + move[1] * cols; if (to >= 0 && to < files.length) setActive(to); }
    else if (["+", "=", "-"].includes(e.key) && !e.altKey) zoomAt(panes[active], e.key === "-" ? 1 / 1.25 : 1.25, null, null);
    else if (e.key === " " && vids.length && !e.target.closest?.("button, summary")) {  // (on a button it presses it)
      if (vids.some((v) => !v.paused)) vids.forEach((v) => v.pause()); else vids.forEach((v) => v.play().catch(() => {}));
    }
    else if (/^[0-5]$/.test(e.key) && !e.ctrlKey && !e.altKey) { if (e.key === "0") { Object.assign(z, { s: 1, x: 0.5, y: 0.5 }); apply(); } else rate(active, files[active].rating === Number(e.key) ? 0 : Number(e.key)); }
    else if (k === "f" && !e.ctrlKey) favourite(active);
    else if (k === "x" || e.key === "Delete") toggleDrop(active);
    else return;
    e.preventDefault();
    e.stopPropagation();
  };
  function shut() {
    for (const p of panes) if (p.pic.tagName === "VIDEO") p.pic.pause();
    box.remove();
    document.removeEventListener("keydown", keys, true);
    release();
    if (touched) changed?.();
  }
  document.addEventListener("keydown", keys, true);
  document.body.append(box);
  const release = holdFocus(box);  // (Tab stays in here, not in the grid behind it)
  bar();
  apply();
  setActive(0);
  return box;
}
