// Model Librarian Gallery: swipe review - the pictures of a view, one at a time, big: swipe left (or A) to delete,
// right (or D) to keep, up (or W) to keep as a favourite, a star (or 1-5) to rate and keep, an album to put it in and keep,
// Z to take the last one back. The picker at the top switches what's gone through: the view it was opened from, recent
// days, an album or a folder. Kept pictures are remembered as reviewed, so the next review of a view starts with the ones
// you haven't seen; deleted ones go to the Gallery's Trash (one History step each, as ever).

import { albumName, api, ask, fmtDate, h, holdFocus, icon, leafName, media, menu, plural, store, toast } from "./util.js";

const FAR = 110;  // pixels a swipe must go to count
const LINGER = 900;  // ms a rated picture stays, its stars lit, before it goes
const quote = (v) => (/[\s"]/.test(v) ? `"${v.replaceAll('"', "")}"` : v);

export function swipeReview(opened, openedTitle, { onClose } = {}) {
  let view = opened, title = openedTitle;
  let queue = [], left = 0, reviewed = 0, done = 0, busy = false, loading = null;
  let moves = 0;            // (swipes and undos begun: a count asked for before one and answered after it can't be told apart)
  let none = false;         // (the Gallery said so, asked with nothing left here: every picture is reviewed)
  let decided = new Set();  // (ids swiped this time: not offered again while the server catches up)
  let history = [];         // what Z takes back: {item, kind: "delete" | "keep" | "album", op, was}
  const tally = { kept: 0, deleted: 0 };
  let albums = [], folders = [], dirs = {};
  const params = () => {
    const p = new URLSearchParams({ sort: view.sort || "newest", q: view.q || "", seed: String(view.seed || 0), limit: "40" });
    if (view.folder) p.set("folder", view.folder);
    if (view.kind) p.set("kind", view.kind);
    return p;
  };

  const stage = h("div.sw-stage");
  const where = h("p.sw-where", { "aria-live": "polite" });
  const pick = h("button.sw-pick", { type: "button", "aria-haspopup": "menu", onclick: () => pickView() });
  let closing = false;
  const close = async () => {
    if (closing) return;
    closing = true;
    if (lingering) { const n = lingering.n; stopLingering(); await decide("rate", n); }  // (closed while it showed: given, as chosen)
    box.remove(); document.removeEventListener("keydown", key, true); letGo?.(); onClose?.(tally);
  };
  let letGo = null;
  const rates = h("div.sw-rate", { role: "group", "aria-label": "Rate and keep (1 to 5)" },
    [1, 2, 3, 4, 5].map((n) => h("button.sw-star", { type: "button", title: `Rate ${n} and keep (${n})`, "aria-label": `Rate ${n} and keep`, onclick: () => rate(n) }, icon("star"))));
  const shelf = h("div.sw-albums", { role: "group", "aria-label": "Sort to album" });
  const box = h("div.swipe", { role: "dialog", "aria-modal": "true", "aria-label": `Swipe review: ${title}` },
    h("header.sw-bar", {},
      h("button.sw-icon", { type: "button", "aria-label": "Close the review", title: "Close (Esc)", onclick: close }, icon("remove")),
      pick,
      h("button.sw-icon", { type: "button", "aria-label": "Take the last one back", title: "Take the last one back (Z)", onclick: () => undo() }, icon("restore"))),
    where,
    stage,
    h("footer.sw-foot", {},
      h("div.sw-acts", {},
        rates,
        h("button.sw-act.fav", { type: "button", title: "Favourite and keep (W, or swipe up)", onclick: () => decide("fav") }, icon("heart"), h("span", {}, "Favourite"), h("kbd", {}, "W")),
        h("button.sw-act.del", { type: "button", title: "Delete (A, or swipe left)", onclick: () => decide("delete") }, icon("remove"), h("span", {}, "Delete"), h("kbd", {}, "A"))),
      h("div.sw-sort", {}, h("p.sw-sort-head", {}, "Sort to album", h("span.sw-hint", {}, "Swipe right ", h("span.sw-key", {}, "or press D "), "to keep as it is")), shelf)));

  const counter = () => {
    const item = queue[0];
    pick.replaceChildren(h("span", {}, title), icon("twist"));
    where.textContent = item ? [`${(done + 1).toLocaleString()} / ${(done + left).toLocaleString()}`, item.shot ? fmtDate(item.shot) : null].filter(Boolean).join(" · ") : "";
  };
  // more pictures, one fetch at a time. The answer shows by itself when there's no card up (the first ones, or the last was
  // swiped before it came); an answer for a set switched away from, or after closing, is dropped
  const fetchMore = () => {
    if (loading) return;
    const last = !queue.length;
    if (last) decided.clear();  // (every swipe is saved by now: what's offered is really still to review)
    none = false;
    const at = busy ? -1 : moves;
    const bare = () => !busy && !stage.querySelector(".sw-card");  // (busy: the swipe or undo under way shows what's next itself)
    const p = api(`/sort?${params()}`).then((d) => {
      if (loading !== p || closing) return;
      loading = null;
      reviewed = d.reviewed;
      const have = new Set(queue.map((i) => i.id));
      queue.push(...d.items.filter((i) => !have.has(i.id) && !decided.has(i.id)));
      left = Math.max(queue.length, last || at === moves ? d.left : left);  // (a swipe meanwhile: the server may have counted it or not, so ours stays)
      none = last && !d.items.length;
      if (bare()) show();
    }, (e) => {
      if (loading !== p || closing) return;
      loading = null;
      if (bare()) failed(e); else toast(e.message, true);  // (cards left: the next swipe asks again)
    });
    loading = p;
  };

  // the card on top, and the next one waiting under it (its picture fetched ahead)
  function show() {
    if (closing) return;
    counter();
    const item = queue[0];
    if (!item) return none ? finished() : wait();
    const pic = (it) => (it.kind === "video"
      ? h("video", { src: media("file", it.id), autoplay: true, muted: true, loop: true, playsInline: true })
      : h("img", { src: media("file", it.id), alt: it.name, draggable: false }));
    // the card that was waiting underneath comes up (kept, not drawn again: it grows into place, its picture already there)
    const under = stage.querySelector(".sw-card.under");
    const card = under?.dataset.id === String(item.id) ? under : h("div.sw-card", { "data-id": item.id }, pic(item));
    card.classList.remove("under");
    card.removeAttribute("aria-hidden");
    card.title = "Swipe right to keep, left to delete, up for a favourite";
    card.append(h("span.sw-tag.keep", {}, "KEEP"), h("span.sw-tag.del", {}, "DELETE"), h("span.sw-tag.fav", {}, "FAVOURITE"),
      h("div.sw-name", {}, item.name, item.rating ? h("span.sw-had", {}, "★".repeat(item.rating)) : null, item.favorite ? icon("heart") : null));
    const next = queue[1] ? h("div.sw-card.under", { "aria-hidden": "true", "data-id": queue[1].id }, pic(queue[1])) : null;
    if (queue[2] && queue[2].kind !== "video") new Image().src = media("file", queue[2].id);
    for (const c of [...stage.children]) if (c !== card) c.remove();  // (the card itself stays put: moved, it would jump)
    if (!card.isConnected) stage.append(card);
    if (next) stage.prepend(next);
    drag(card);
    if (queue.length < 8 && left > queue.length) fetchMore();
  }

  function drag(card) {
    let x0 = 0, y0 = 0, dx = 0, dy = 0, on = false;
    card.addEventListener("pointerdown", (e) => {
      if (busy) return;
      on = true; x0 = e.clientX; y0 = e.clientY;
      try { card.setPointerCapture(e.pointerId); } catch {}
      card.classList.add("held");
    });
    card.addEventListener("pointermove", (e) => {
      if (!on) return;
      dx = e.clientX - x0; dy = e.clientY - y0;
      card.style.transform = `translate(${dx}px, ${dy}px) rotate(${dx / 18}deg)`;
      card.style.setProperty("--keep", Math.max(0, Math.min(1, dx / FAR)));
      card.style.setProperty("--del", Math.max(0, Math.min(1, -dx / FAR)));
      card.style.setProperty("--fav", Math.max(0, Math.min(1, -dy / FAR)) * (Math.abs(dx) < FAR / 2 ? 1 : 0));
    });
    const up = () => {
      if (!on) return;
      on = false;
      card.classList.remove("held");
      if (dx > FAR) decide("keep");
      else if (dx < -FAR) decide("delete");
      else if (dy < -FAR && Math.abs(dx) < FAR / 2) decide("fav");
      else { card.style.transform = ""; for (const p of ["--keep", "--del", "--fav"]) card.style.setProperty(p, 0); }
      dx = dy = 0;
    };
    card.addEventListener("pointerup", up);
    card.addEventListener("pointercancel", up);
  }

  // a star: every one up to it lights, the rating shows on the picture, and the picture stays a moment before it goes, so
  // you see what you gave it (another star meanwhile changes it and starts the moment again; Z takes it back)
  let lingering = null;
  const lightStars = (n) => [...rates.children].forEach((b, i) => b.classList.toggle("on", i < n));
  function rate(n) {
    const card = stage.querySelector(".sw-card:not(.under)");
    if (!queue[0] || !card || (busy && !lingering)) return;
    clearTimeout(lingering?.timer);
    busy = true;  // (no swipe or other answer while it lingers)
    lightStars(n);
    card.querySelector(".sw-tag.rated")?.remove();
    card.append(h("span.sw-tag.rated", { "aria-live": "polite", "aria-label": `Rated ${n}` }, "★".repeat(n), h("span.off", {}, "☆".repeat(5 - n))));
    lingering = { n, timer: setTimeout(() => { lingering = null; busy = false; decide("rate", n); }, LINGER) };
  }
  function stopLingering() {
    clearTimeout(lingering.timer);
    lingering = null;
    busy = false;
    lightStars(0);
    stage.querySelector(".sw-card:not(.under) .sw-tag.rated")?.remove();
  }

  // kind: delete, keep, fav, rate (value: 1-5), album (value: its name)
  async function decide(kind, value) {
    const item = queue[0];
    if (!item || busy) return;
    busy = true;
    moves++;
    const card = stage.querySelector(".sw-card:not(.under)");
    if (card) card.style.transform = "";  // (where it was dragged to: thrown on from there, not left hanging as it fades)
    card?.classList.add(kind === "delete" ? "out-left" : kind === "fav" ? "out-up" : kind === "album" ? "out-down" : "out-right");
    try {
      if (kind === "delete") {
        const r = await api("/ops/trash", { method: "POST", body: { selection: [item.id] } });
        if (!r.trashed) throw new Error(`It couldn't go to the Trash: ${r.failed?.[0]?.error || "it isn't reachable"}.`);  // (in use, or its drive's gone)
        history.push({ item, kind: "delete", op: r.op });
        tally.deleted++;
      } else {
        let op = null;
        if (kind === "album") {
          op = (await api("/ops/bulk", { method: "POST", body: { selection: [item.id], action: "album", value } })).op;
          used(value);
        }
        const r = await api("/sort", { method: "POST", body: { file: item.id, verdict: kind === "album" ? "keep" : kind, value } });
        history.push({ item, kind: kind === "album" ? "album" : "keep", op, was: r.was });
        tally.kept++;
      }
      if (queue[0] === item) {  // (not when another set was picked meanwhile)
        decided.add(item.id);
        queue.shift();
        left = Math.max(0, left - 1);
        done++;
      }
    } catch (e) {
      toast(e.message, true);
      card?.classList.remove("out-left", "out-up", "out-right", "out-down");
    }
    await new Promise((r) => setTimeout(r, 160));
    busy = false;
    lightStars(0);
    show();
    if (kind === "album") shelve();
  }

  async function undo() {
    if (lingering) return stopLingering();  // (a rating still showing: not given yet, so nothing to take back but it)
    if (busy) return;  // (a swipe still going: the step it makes is the one to take back, once it's there)
    const last = history.pop();
    if (!last) return toast("Nothing to take back yet.");
    busy = true;
    moves++;
    try {
      if (last.kind === "delete") {
        await api(`/ops/${last.op}/undo`, { method: "POST" });
        tally.deleted--;
      } else {
        if (last.op) await api(`/ops/${last.op}/undo`, { method: "POST" });  // (out of the album again)
        await api("/sort/undo", { method: "POST", body: { file: last.item.id, was: last.was } });
        tally.kept--;
      }
      decided.delete(last.item.id);
      queue = [last.item, ...queue.filter((i) => i.id !== last.item.id)];  // (offered again meanwhile: once is enough)
      none = false;
      left++;
      done = Math.max(0, done - 1);
    } catch (e) {
      history.push(last);  // it can be tried again
      toast(e.message, true);
    }
    busy = false;
    show();
  }

  // no card to show: the next ones are on their way (asked for here, if they weren't yet), or couldn't be fetched
  function wait() {
    stage.replaceChildren(h("p.sw-wait", { role: "status" }, "Gathering the pictures…"));
    fetchMore();
  }
  function failed(e) {
    stage.replaceChildren(h("div.sw-done", { role: "alert" },
      h("h2", {}, "Couldn't load the next pictures."),
      h("p", {}, e.message),
      h("div.row.center", {},
        h("button.btn.primary", { type: "button", onclick: wait }, "Try again"),
        h("button.btn", { type: "button", onclick: close }, "Close"))));
  }

  function finished() {
    stage.replaceChildren(h("div.sw-done", {},
      h("h2", {}, tally.kept + tally.deleted ? "All reviewed" : "Nothing to review here"),
      h("p", {}, tally.kept + tally.deleted ? `This time: ${plural(tally.kept, "kept", "kept")}, ${plural(tally.deleted, "deleted", "deleted")} (in the Trash, to put back any time).`
        : `Every picture here has been reviewed${reviewed ? ` (${reviewed.toLocaleString()})` : ""}.`),
      h("div.row.center", {},
        reviewed ? h("button.btn", { type: "button", onclick: async () => {
          if (!await ask("Review these again?", "Every picture here counts as not reviewed yet, and the review starts from the first one.", { ok: "Start again" })) return;
          try { await api("/sort/reset", { method: "POST", body: { view } }); } catch (e) { return toast(e.message, true); }
          done = 0;
          wait();
        } }, "Start again") : null,
        h("button.btn", { type: "button", onclick: () => pickView() }, "Something else…"),
        h("button.btn.primary", { type: "button", onclick: close }, "Done"))));
  }

  // ---------------------------------------------------------------- what's gone through: the view it came from, days, albums, folders
  async function lists() {
    const [a, f] = await Promise.all([api("/albums").catch(() => null), api("/folders").catch(() => null)]);
    albums = (a?.albums || []).filter((x) => x.query == null).map((x) => albumName(x.name)).sort((x, y) => x.localeCompare(y, undefined, { sensitivity: "base" }));
    folders = (f?.folders || []).filter((x) => x.online);
    await Promise.all(folders.map(async (x) => { try { dirs[x.id] = (await api(`/folders/${x.id}/dirs`)).dirs; } catch {} }));
  }

  function switchTo(v, t) {
    if (lingering) stopLingering();  // (another set of pictures: the rating shown wasn't given)
    view = v;
    title = t;
    loading = null;  // (a fetch for the set before is no answer for this one)
    queue = []; left = 0; done = 0; reviewed = 0;
    decided = new Set();
    history = [];  // (what was done before stays in History)
    box.setAttribute("aria-label", `Swipe review: ${t}`);
    counter();
    wait();
  }

  function pickView() {
    const base = (q) => ({ sort: "newest", q });
    const day = (label, q) => ({ label, icon: "clock", onclick: () => switchTo(base(q), label) });
    const head = (text) => ({ node: h("p.sw-menu-head", {}, text) });
    const name = (p) => p.split(/[\\/]/).filter(Boolean).pop() || p;
    menu(pick, [
      { label: openedTitle, icon: "grid", onclick: () => switchTo(opened, openedTitle) },
      null, day("Today", "date:today"), day("Last 7 days", "date:7d"), day("Last 30 days", "date:30d"),
      { label: "Everything", icon: "grid", onclick: () => switchTo(base(""), "Everything") },
      ...(albums.length ? [null, head("Albums"), ...albums.map((n) => ({ label: n, icon: "album", onclick: () => switchTo(base(`album:${quote(n)}`), leafName(n)) }))] : []),
      ...(folders.length ? [null, head("Folders"), ...folders.flatMap((f) => [
        { label: name(f.path), icon: "folder", onclick: () => switchTo({ sort: "newest", folder: f.id, q: "" }, name(f.path)) },
        ...(dirs[f.id] || []).map((d) => ({ label: `${name(f.path)} / ${d.rel.replaceAll("/", " / ")}`, icon: "folder",
          onclick: () => switchTo({ sort: "newest", folder: f.id, q: `path:${quote(d.rel)}` }, name(d.rel)) }))])] : []),
    ], { cls: "sw-menu" });
  }

  // ---------------------------------------------------------------- sort to album: the ones used lately first, then the rest; Choose… for any
  const recent = () => store.get("swipe-albums", []);
  function used(name) {
    const n = albumName(name);
    if (!albums.some((x) => x.toLowerCase() === n.toLowerCase())) albums = [...albums, n].sort((x, y) => x.localeCompare(y, undefined, { sensitivity: "base" }));  // (just made)
    store.set("swipe-albums", [n, ...recent().filter((x) => x.toLowerCase() !== n.toLowerCase())].slice(0, 12));
  }
  function shelve() {
    const have = new Map(albums.map((n) => [n.toLowerCase(), n]));
    const first = recent().map((n) => have.get(n.toLowerCase())).filter(Boolean);
    const rest = albums.filter((n) => !first.some((x) => x.toLowerCase() === n.toLowerCase()));
    const leaves = albums.map((n) => leafName(n).toLowerCase());
    const label = (n) => (leaves.filter((l) => l === leafName(n).toLowerCase()).length > 1 ? n.split(" / ").slice(-2).join(" / ") : leafName(n));
    shelf.replaceChildren(...[...first, ...rest].slice(0, 30).map((n) => h("button.sw-album", { type: "button", title: `Put it in ${n} and keep it`, onclick: () => decide("album", n) },
      icon("album"), h("span", {}, label(n)))),
    h("button.sw-album.more", { type: "button", title: "Pick any album, or make one", onclick: chooseAlbum }, icon("more"), h("span", {}, "Choose…")));
  }

  function chooseAlbum() {
    const input = h("input", { type: "text", placeholder: "Find an album, or name a new one", "aria-label": "Album", autocomplete: "off", spellcheck: false });
    const list = h("div.sw-choose");
    const dlg = h("dialog.dialog.sw-choose-dlg", { "aria-label": "Sort to album" },
      h("form", { method: "dialog", onsubmit: (e) => { e.preventDefault(); const n = input.value.trim(); if (n) go(albums.find((x) => x.toLowerCase() === albumName(n).toLowerCase()) || n); } },
        h("h2", {}, "Sort to album"), input, list,
        h("div.row.end", {}, h("button.btn", { type: "button", onclick: () => dlg.close() }, "Cancel"))));
    const go = (n) => { dlg.close(); decide("album", n); };
    const fill = () => {
      const q = input.value.trim().toLowerCase();
      const found = albums.filter((n) => !q || n.toLowerCase().includes(q));
      list.replaceChildren(...found.slice(0, 200).map((n) => h("button.menu-item", { type: "button", onclick: () => go(n) }, icon("album"), h("span", {}, n))),
        q && !albums.some((n) => n.toLowerCase() === albumName(q).toLowerCase())
          ? h("button.menu-item", { type: "button", onclick: () => go(input.value.trim()) }, icon("plus"), h("span", {}, `New album: ${albumName(input.value)}`)) : null);
    };
    input.addEventListener("input", fill);
    dlg.addEventListener("close", () => dlg.remove());
    fill();
    document.body.append(dlg);
    dlg.showModal();
    input.focus();
  }

  // every key is the review's while it's open: none reaches the grid behind it (Delete there would trash a selection,
  // Enter would open a second review, Ctrl+Z would undo behind its back); Tab and Enter still work its own buttons
  function key(e) {
    if (document.querySelector("dialog[open]") || document.querySelector(".menu")) return;  // (a question, the album chooser, the picker)
    e.stopPropagation();
    const k = e.key.toLowerCase(), mod = e.ctrlKey || e.altKey || e.metaKey;
    if (e.key === "Escape") close();
    else if (mod) { if (k !== "c") e.preventDefault(); return; }
    else if (e.repeat && k !== "z" && k !== "tab") { e.preventDefault(); return; }  // (held down: one picture's answer, not the next ones' too)
    else if (k === "a" || e.key === "ArrowLeft") decide("delete");
    else if (k === "d" || e.key === "ArrowRight") decide("keep");
    else if (k === "w" || e.key === "ArrowUp") decide("fav");
    else if (k === "z") undo();
    else if (/^[1-5]$/.test(e.key)) rate(Number(e.key));
    else if (e.key === "Tab" || ((e.key === "Enter" || e.key === " ") && e.target.closest?.(".swipe button"))) return;
    e.preventDefault();
  }
  document.addEventListener("keydown", key, true);
  document.body.append(box);
  box.tabIndex = -1;
  letGo = holdFocus(box);  // (the page behind out of reach; focus on the review, not the sidebar's Swipe button: Enter there would open another)
  counter();
  shelve();
  lists().then(shelve);
  wait();
}
