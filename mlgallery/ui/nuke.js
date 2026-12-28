// Model Librarian Gallery: the nuclear option (Settings, at the bottom) - forget the whole library and start again with an
// empty one (nuke.py). A switch shows the button; what goes is said in numbers, a word is typed, and a countdown can be
// stopped. Your pictures and videos stay where they are.

import { api, copyText, fmtSize, h, icon, plural, toast } from "./util.js";
import { dialog } from "./organize.js";

const SECONDS = 5;
// what this window remembers with names of yours in it (folders, albums, tags, a prompt's settings): gone too
const REMEMBERED = ["open", "phone-open", "swipe-albums", "export", "import", "variations", "recipes-filter"];

// the card: the switch isn't kept, so it's off again each time Settings is drawn
export function nuclear({ field, pickFolder, show }) {
  const go = h("div.nk-go", { hidden: true }, h("button.btn.danger", { type: "button", id: "nk-button", onclick: async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    try { await steps(pickFolder, show); } catch (ex) { toast(ex.message, true); } finally { b.disabled = false; }
  } }, icon("trefoil"), "Nuke this library…"));
  const arm = h("input", { type: "checkbox", id: "set-nuke", onchange: () => { go.hidden = !arm.checked; } });
  return h("section.st-card.set", { "aria-label": "Nuclear option" },
    h("div.st-card-head", {}, h("h2", {}, "Nuclear option")),
    field("Start over", h("div", {}, h("label.check", { for: "set-nuke" }, arm, " Show the nuke button"), go),
      "Makes the Gallery forget everything about this library: ratings, tags, albums, notes, prompts, History, and the backups of them. Your pictures and videos stay where they are. You're asked again before anything happens."));
}

async function steps(pickFolder, show) {
  const d = await api("/nuke");
  const inTheWay = d.trash || d.unseen;
  const some = (n, one, many) => (n ? plural(n, one, many) : null);
  const had = [some(d.rated, "rating or favourite", "ratings and favourites"), some(d.tagged, "picture you tagged", "pictures you tagged"),
    some(d.albums, "album"), some(d.notes, "note"), some(d.characters, "character or person", "characters and people")].filter(Boolean);
  const body = h("div.nk-steps");
  const { dlg, go, err } = dialog("Nuke this library?", body, { wide: true, danger: true, submitLabel: "Next", submit: () => next() });
  const cancel = dlg.querySelector(".row.end button[type=button]");
  let next = () => false;

  // 1: what goes, what stays, and a copy of it first
  const look = () => {
    const kept = h("div.nk-copy", {}, h("button.btn.small", { type: "button", id: "nk-copy", onclick: async (e) => {
      const b = e.currentTarget;
      const folder = await pickFolder("Save a copy of the index", "Save here");
      if (!folder) return;
      b.disabled = true;
      try {
        const { path } = await api("/nuke/copy", { method: "POST", body: { folder } });
        kept.replaceChildren(icon("check"), h("span", { role: "status" }, "Saved: ", h("code", {}, path)),
          h("button.btn.small", { type: "button", onclick: () => copyText(path, "Path copied") }, "Copy the path"));
      } catch (ex) { toast(ex.message, true); b.disabled = false; }
    } }, "Save a copy of it first…"), h("span.st-none", {}, "The only way back. The guide says how to use it."));
    body.replaceChildren(...[
      h("div", {}, h("h3", {}, "Gone for good"), h("ul", {},
        h("li", {}, `What the Gallery knows of ${plural(d.pictures, "picture and video", "pictures and videos")}${had.length ? `, with ${had.join(", ")}` : ""}`),
        h("li", {}, `History, prompts, and ${d.backups ? plural(d.backups, "backup") : "any backups"} (${fmtSize(d.bytes)} with the thumbnails)`),
        h("li", {}, "What's marked Private, shown or not: those folders are ordinary ones if you add them again"))),
      h("div", {}, h("h3", {}, "Stays"), h("ul", {},
        h("li", {}, "Your pictures and videos, and the .xmp files beside them"),
        h("li", {}, "Settings and paired devices, and your other libraries"),
        h("li", {}, "Model Librarian's own characters and recipes. Its characters show up here again"),
        d.edits ? h("li", {}, `Originals kept for undoing edits (${fmtSize(d.edits)}), in the hidden .mlg-trash folders beside your pictures. Undo can't bring them back afterwards`) : null)),
      inTheWay ? h("div.nk-way", { role: "alert" }, h("p", {}, d.trash
        ? `${plural(d.trash, "file is", "files are")} still in the Trash. They're yours, and only this library knows where they belong: put them back or empty the Trash first.`
        : "There's still something in the Trash that's out of sight. Show what's Private, then put it back or empty the Trash."),
        h("button.btn.small", { type: "button", onclick: () => { dlg.close(); show("trash"); } }, "Open the Trash"))
        : !d.can ? h("div.nk-way", { role: "alert" }, h("p", {}, "This Gallery can't restart itself (it runs as a server only), and this needs that.")) : kept,
    ].filter(Boolean));
    go.disabled = !!inTheWay || !d.can;
    cancel.focus();  // (Enter goes nowhere by itself)
  };

  // 2: a word to type
  const word = () => {
    const box = h("input.nk-word", { type: "text", id: "nk-word", "aria-label": "Type NUKE", spellcheck: false, autocomplete: "off", maxLength: 12,
      oninput: () => { go.disabled = said() !== "NUKE"; } });
    const said = () => box.value.trim().toUpperCase();
    body.replaceChildren(h("label", { for: "nk-word" }, "Still sure? Type ", h("b", {}, "NUKE"), " to arm it."), box);
    go.textContent = "Launch";
    setTimeout(() => { go.disabled = said() !== "NUKE"; });  // (dialog lets it be pressed again after each step)
    box.focus();
    next = () => { if (said() === "NUKE") count(box.value); return false; };
    return false;
  };

  // 3: the countdown. Closing the dialog, however that's done, stops it
  const count = (typed) => {
    let n = SECONDS, timer = null;
    const num = h("span.nk-n", { "aria-hidden": "true" }, String(n)), aloud = h("p.dialog-text", { role: "status" }, `Launching in ${SECONDS}… Abort, and nothing is deleted.`);
    const abort = h("button.btn.nk-abort", { type: "button", id: "nk-abort", onclick: () => dlg.close() }, "Abort");
    body.replaceChildren(h("div.nk-count", {}, h("div.nk-dial", {}, icon("trefoil"), num), aloud, abort));
    err.textContent = "";
    next = () => false;
    go.closest(".row.end").hidden = true;
    abort.focus();
    const away = () => { if (document.hidden) dlg.close(); };  // (never while nobody's looking)
    document.addEventListener("visibilitychange", away);
    const gone = () => dlg.close();
    window.addEventListener("blur", gone);  // (another window in front, or this one minimised)
    let fired = false;
    dlg.addEventListener("close", () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", away);
      window.removeEventListener("blur", gone);
      toast(fired ? "Too late to stop it: the Gallery closes now and opens again, empty." : "Aborted. Nothing was deleted.");
    }, { once: true });
    timer = setInterval(async () => {
      n -= 1;
      num.textContent = String(n);
      if (n > 0) aloud.textContent = `Launching in ${n}… Abort, and nothing is deleted.`;
      if (n > 0) return;
      clearInterval(timer);
      window.removeEventListener("blur", gone);
      fired = true;
      abort.disabled = true;
      dlg.addEventListener("cancel", (e) => e.preventDefault());  // (too late for Escape)
      try {
        await api("/nuke", { method: "POST", body: { word: typed, key: d.key } });
        for (const k of REMEMBERED) try { localStorage.removeItem("mlg." + k); } catch {}
        aloud.textContent = "Done. The Gallery closes now and opens again, empty.";
        abort.remove();
      } catch (ex) { dlg.addEventListener("close", () => toast(ex.message, true), { once: true }); dlg.close(); }
    }, 1000);
  };

  next = word;
  look();
}

// the empty library after it: a cat, hanging in there
export function freshAir() {
  return [h("div.hang-cat", {}, h("img", { src: "/ui/hang-in-there.webp", width: 320, height: 320, alt: "A black cat hanging on, and the words Hang in there" })),
    h("p", {}, "The library is empty, and your pictures are where you left them. Take a breath, then start again.")];
}
