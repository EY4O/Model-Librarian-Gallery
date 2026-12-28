// Model Librarian Gallery on a phone: a list to pick from (an album, tags, a character), with a box on top that finds one
// or names a new one. On the PC the dialogs in organize.js have a box that completes what's typed; a phone has no such list.

import { finder, h, icon, media, toast } from "./util.js";

// list(q): what there is, [{name, label, sub, n, cover}] (cover: undefined where there are no pictures); made(text): what its
// row for a new one says; have: names it's in already; many: several at once, with a button at the bottom; take: [Add to,
// Take out of], where it offers both; submit(names, add)
export function pickOne({ title, find, list, made, have = [], many = null, take = null, submit }) {
  const had = new Set(have.map((n) => n.toLowerCase())), chosen = new Map();  // (chosen: by name, in small letters)
  let add = true, run = 0, rows = [], busy = false;
  const err = h("p.form-err", { role: "alert" });
  const box = h("input.p-search", { type: "search", placeholder: find, "aria-label": find, enterKeyHint: "done", autocomplete: "off", autocapitalize: "off", spellcheck: false });
  const out = h("div.pk-list");
  const go = many ? h("button.btn.primary.pk-go", { type: "button", onclick: () => give(names()) }) : null;
  const seg = take ? h("div.seg.pk-seg", { role: "group", "aria-label": "What to do" }, take.map((label, k) => h("button", { type: "button", onclick: () => { add = !k; draw(); } }, label))) : null;
  const dlg = h("dialog.dialog.pk", { "aria-label": title, tabIndex: -1 },
    h("header.pk-head", {}, h("h2", {}, title), h("button.p-icon", { type: "button", "aria-label": "Close", title: "Close", onclick: () => dlg.close() }, icon("remove"))),
    seg, box, err, out, go);

  const typed = () => (many ? box.value.split(",") : [box.value]).map((s) => s.trim()).filter(Boolean);
  const names = () => [...new Map([...chosen, ...typed().map((n) => [n.toLowerCase(), n])]).values()];
  async function give(what) {
    if (busy || !what.length) return;
    busy = true;
    err.textContent = "";
    try { await submit(what, add); dlg.close(); } catch (e) { if (dlg.isConnected) err.textContent = e.message; else toast(e.message, true); }
    busy = false;
  }
  function tap(name) {
    if (!many) return give([name]);
    const key = name.toLowerCase();
    if (chosen.has(key)) chosen.delete(key); else chosen.set(key, name);
    if (box.value) { box.value = ""; look(); }
    draw();
  }
  function row({ name, label = name, sub, n, cover }) {
    const key = name.toLowerCase(), in_ = add && had.has(key), on = in_ || chosen.has(key);
    return h("button.p-row.pk-row" + (on ? ".on" : ""), { type: "button", disabled: in_, "aria-pressed": many ? String(on) : null, onclick: () => tap(name) },
      cover === undefined ? null : h("span.pk-pic", {}, cover ? h("img", { src: media("thumb", cover), alt: "", loading: "lazy", onerror: (e) => e.target.remove() }) : icon("person")),
      h("span.label", {}, label, sub ? h("small", {}, sub) : null), n != null ? h("span.n", {}, n.toLocaleString()) : null, on ? icon("check") : null);
  }
  function draw() {
    const known = new Set(rows.map((r) => r.name.toLowerCase())), fresh = typed().filter((n) => !known.has(n.toLowerCase()) && !had.has(n.toLowerCase()));
    seg?.querySelectorAll("button").forEach((b, k) => { b.classList.toggle("on", add === !k); b.setAttribute("aria-pressed", String(add === !k)); });
    out.replaceChildren(...[
      add && fresh.length ? h("button.p-row.pk-row.pk-new", { type: "button", onclick: () => (many ? (fresh.forEach((n) => chosen.set(n.toLowerCase(), n)), box.value = "", look(), draw()) : give(fresh)) },
        icon("plus"), h("span.label", {}, made(fresh.join(", ")))) : null,
      ...[...chosen.values()].filter((n) => !known.has(n.toLowerCase())).map((name) => row({ name })),
      ...rows.map(row),
      !rows.length && !chosen.size && !(add && fresh.length) ? h("p.p-note.pk-none", {}, box.value.trim() ? "Nothing by that name." : "None yet: type a name for the first.") : null,
      rows.length >= 100 && many ? h("p.p-note.pk-none", {}, "The 100 most used. Type to find the others.") : null].filter(Boolean));
    if (go) { const all = names(); go.disabled = !all.length; go.textContent = many(all, add); }
  }
  async function look() {
    const mine = ++run;
    try {
      const got = await list(box.value.split(many ? "," : "\n").pop().trim());
      if (mine !== run) return;
      rows = got;
      err.textContent = "";
    } catch (e) { if (mine !== run) return; err.textContent = e.message; }
    draw();
  }
  box.addEventListener("input", () => { draw(); look(); });
  box.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const it = rows.find((r) => r.name.toLowerCase() === box.value.trim().toLowerCase());
    if (it && !many && !(add && had.has(it.name.toLowerCase()))) tap(it.name); else box.blur();  // (the keyboard away: the list is all there)
  });
  // as high as what the keyboard leaves
  const fit = () => { dlg.style.height = `${Math.round(visualViewport.height)}px`; dlg.style.top = `${Math.round(visualViewport.offsetTop)}px`; };
  visualViewport?.addEventListener("resize", fit);
  visualViewport?.addEventListener("scroll", fit);
  dlg.addEventListener("close", () => { run++; visualViewport?.removeEventListener("resize", fit); visualViewport?.removeEventListener("scroll", fit); dlg.remove(); });
  document.body.append(dlg);
  if (window.visualViewport) fit();
  dlg.showModal();
  dlg.focus();  // (not the box: the keyboard would cover half the list before it's needed)
  if (go) { go.textContent = many([], add); go.disabled = true; }
  look();
  return dlg;
}

// a list that's all here, for pickOne's list(q): fetched once, then found in as it's typed
export function local(load) {
  let all = null;
  return async (q) => {
    all ||= await load();
    const ok = finder(q);
    return all.filter((r) => ok([r.name, ...(r.also || [])].join(" ")));
  };
}
