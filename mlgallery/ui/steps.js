// Model Librarian Gallery on a phone: what the phone's Back does. Whatever opens over something else (a place in the library,
// a search, a selection, a picture, its details, Swipe) is a step, and Back closes the last one opened, until there's none:
// then it leaves the Gallery, as in any app.
//
// Each step has an entry in the browser's history. Closing a step here takes its entry back too, which the browser does a
// moment later: until it has, nothing else is added (sync goes by how many there are and how many there should be).

const steps = [];  // {close(last)}: last, when several close at once: the lowest of them
history.scrollRestoration = "manual";  // (each step puts the page where it was itself; the browser would move it after that)
let depth = history.state?.depth || 0, going = null;  // (depth: the entries there are now; going: a way back that's on its way)

export const count = () => steps.length;
export const last = (is) => steps.findLast(is);

export function open(step) {
  steps.push(step);
  sync();
  return step;
}

// closed by itself already: only its place in the history goes
export function closed(step) {
  const i = steps.indexOf(step);
  if (i < 0) return;
  steps.splice(i, 1);
  sync();
}

// this one closed, with all that's over it; or only what's over it
export const close = (step) => { const i = steps.indexOf(step); if (i >= 0) closeTo(i); };
export const closeOver = (step) => { const i = steps.indexOf(step); if (i >= 0) closeTo(i + 1); };
export function closeTo(n) {
  while (steps.length > n) steps.pop().close(steps.length === n);
  sync();
}

function sync() {
  if (going) return;
  if (depth > steps.length) {
    going = setTimeout(arrived, 1500);  // (if the browser never says so)
    history.go(steps.length - depth);
  } else while (depth < steps.length) history.pushState({ depth: ++depth }, "");
}

function arrived() {
  clearTimeout(going);
  going = null;
  depth = history.state?.depth || 0;
}

addEventListener("popstate", () => {
  const ours = going;
  arrived();
  if (!ours && depth < steps.length) {
    // a question or a menu over it all goes first (where the browser's own Back hasn't closed it)
    const menu = document.querySelector(".menu"), dlg = [...document.querySelectorAll("dialog[open]")].at(-1);
    if (menu?._close) menu._close();
    else if (dlg) dlg.close();
    else return closeTo(depth);
  }
  sync();
});
sync();  // (loaded again with steps from before: those are gone)
