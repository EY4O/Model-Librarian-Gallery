"""Answers that are late, or never come, in headless Edge: what's typed meanwhile stays, and no page says something untrue."""
import asyncio
import json

import pytest

from conftest import image
from edge import Edge, find_edge
from test_ui_places import N, press, server, until  # noqa: F401

pytestmark = pytest.mark.skipif(not find_edge(), reason="needs Microsoft Edge")

# window.fetch as the test says: __how(path, how many of its kind so far, method) -> "fail" (no answer at all), "hold" (none until
# __release()), {status, error} or {json} (an answer of its own), or nothing (the Gallery's own answer). __sent: what was asked
FETCH = """window.__sent = []; window.__held = []; window.__lost = false; window.__how = () => ''; window.__total = 0;
const real = window.fetch, seen = {};
window.fetch = async (u, o) => {
  let url = String(u);
  const kind = url.split('?')[0], method = o?.method || 'GET', key = method + ' ' + kind;
  seen[key] = (seen[key] || 0) + 1;
  __sent.push({ path: url, method, body: o?.body ? JSON.parse(o.body) : null });
  const how = __how(url, seen[key], method), gone = () => { throw new TypeError('Failed to fetch'); };
  if (how === 'fail') { await new Promise((r) => setTimeout(r, 20)); gone(); }  // (a moment, as a real one takes)
  if (how === 'hold') { await new Promise((r) => __held.push(r)); if (__lost) gone(); }
  if (how?.error) return new Response(JSON.stringify({ error: how.error }), { status: how.status });
  if (how?.json) return new Response(JSON.stringify(how.json), { headers: { 'Content-Type': 'application/json' } });
  if (kind === '/api/sort') url = url.replace('limit=40', 'limit=3');  // (a few at a time: the queue runs out soon)
  const res = await real(url, o);
  if (kind !== '/api/files' || !__total) return res;
  return new Response(JSON.stringify({ ...await res.json(), total: __total }), { headers: { 'Content-Type': 'application/json' } });
};
window.__release = (lost = false) => { __lost = lost; __how = () => ''; __held.splice(0).forEach((r) => r()); };
"""
PLAIN = "The Gallery isn\\'t answering. Is it still open on the PC?"


async def how(e, fn="() => ''"):
    await e.js(f"window.__how = {fn}; true")


def phone(url):
    return Edge(url.replace("/?t=", "/m?t="), 390, 844, init=FETCH)


async def tab(e, name):
    await e.js(f"[...document.querySelectorAll('.p-bar .p-tab')].find(b => b.innerText === '{name}').click(); true")


async def typed(e, text):
    await e.js(f"const q = document.querySelector('.p-search'); q.value = {json.dumps(text)}; q.dispatchEvent(new Event('input')); true")


async def long_press(e, k):
    ev = "document.querySelectorAll('.p-tile')[%d].dispatchEvent(new PointerEvent('%s', {bubbles: true, clientX: 5, clientY: 5})); true"
    await e.js(ev % (k, "pointerdown"))
    await e.wait("document.querySelector('.p-app').classList.contains('selecting')")
    await e.js(ev % (k, "pointerup"))


def test_the_phones_search_box_keeps_what_is_typed(server):  # noqa: F811
    url, api, g = server
    tiles, box = "document.querySelectorAll('.p-tile').length", "document.querySelector('.p-search')"
    same = f"{box}?.dataset.mine === '1'"

    async def go():
        async with phone(url) as e:
            await e.wait(f"{tiles} === {N}")
            await tab(e, "Search")
            await e.wait(f"{box} && document.activeElement === {box}")
            await e.js(f"{box}.dataset.mine = 1; true")
            # typed on while an answer is on its way: nothing is lost, and the keyboard is still in the box
            await how(e, "(p) => (p.startsWith('/api/files?') ? 'hold' : '')")
            await typed(e, "p00 ")
            await e.wait("__held.length === 1")
            await e.js(f"{box}.value = 'p00 OR  p0'; __release(); true")  # (as the letters come, before the box says so)
            await e.wait(f"{tiles} === 1")
            assert await e.js(f"{box}.value") == "p00 OR  p0" and await e.js(same)
            assert await e.js(f"document.activeElement === {box}")
            await typed(e, "p00 OR p01 ")
            await e.wait(f"{tiles} === 2")
            assert await e.js(f"{box}.value") == "p00 OR p01 " and await e.js(same)
            # some selected, and back: the search is as it was
            await long_press(e, 0)
            await e.wait("document.querySelector('.p-title')?.textContent === '1 selected'")
            await e.js("document.querySelector('.p-top .p-icon').click(); true")
            await e.wait(f"{same} && {box}.value === 'p00 OR p01 ' && {tiles} === 2")
            # a picture opened, and the phone's Back
            await e.js("document.querySelectorAll('.p-tile')[1].click(); true")  # (not the one just pressed for long: its click is still that press)
            await e.wait("document.querySelector('.p-viewer .pv-pos')")
            await e.js("history.back(); true")
            await e.wait(f"!document.querySelector('.p-viewer') && {same} && {tiles} === 2")
            # Enter searches at once and puts the keyboard away
            await typed(e, "p00")
            await e.js(f"{box}.focus(); {box}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter', bubbles: true}})); true")
            await e.wait(f"{tiles} === 1 && document.activeElement !== {box}")
            # Browse and back: the same search; Library ends it
            await tab(e, "Browse")
            await e.wait("document.querySelector('.p-browse')?.innerText.includes('LIBRARY') && document.querySelector('.p-title')?.textContent === 'Browse'")
            await tab(e, "Search")
            await e.wait(f"{same} && {box}.value === 'p00' && {tiles} === 1")
            await tab(e, "Library")
            await e.wait(f"!{box} && {tiles} === {N}")
            # Cancel: everything again, what was typed a moment ago isn't searched for after it, and the next search starts empty
            await tab(e, "Search")
            assert await e.js(f"{box}.value") == ""
            await typed(e, "p03")
            await e.wait(f"{tiles} === 1")
            await typed(e, "p04")
            await e.js("[...document.querySelectorAll('.p-top .p-text')].find(b => b.innerText === 'Cancel').click(); true")
            await e.wait(f"!{box} && {tiles} === {N}")
            await asyncio.sleep(0.7)  # (longer than the moment typing waits)
            assert await e.js(tiles) == N and not await e.js("__sent.some(s => s.path.includes('p04'))")
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
    asyncio.run(go())


def test_swipe_counts_each_picture_once(server):  # noqa: F811
    """More pictures are fetched while a swipe is being saved: the count that comes with them has it already."""
    url, api, g = server

    async def go():
        async with Edge(url, init=FETCH) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N}")
            await how(e, "(p, n) => (p.startsWith('/api/sort?') && n > 1 ? 'hold' : '')")
            await e.js("""const f = window.fetch; window.fetch = async (u, o) => {
                const r = await f(u, o);
                if (o?.method === 'POST' && String(u) === '/api/sort' && !window.__let) await new Promise((k) => { window.__let = k; });
                return r;
            }; true""")
            await e.click("#view-swipe")
            await e.wait(f"document.querySelector('.sw-card') && document.querySelector('.sw-where').textContent.startsWith('1 / {N}') && __held.length === 1")
            await e.key("d")
            await e.wait("!!window.__let")  # (saved, and the window doesn't know yet)
            await e.js("__release(); true")
            await asyncio.sleep(0.6)
            await e.js("__let(); true")
            await e.wait("document.querySelector('.sw-where').textContent.startsWith('2 / ')")
            assert (await e.js("document.querySelector('.sw-where').textContent")).startswith(f"2 / {N}")
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
    asyncio.run(go())


def test_swipe_says_reviewed_only_when_it_is(server):  # noqa: F811
    url, api, g = server
    pos, text = "document.querySelector('.sw-where').textContent", "document.querySelector('.sw-stage').innerText"
    again = "[...document.querySelectorAll('.sw-done .btn')].find(b => b.textContent === 'Try again')"
    card = "document.querySelector('.sw-card:not(.under):not(.out-right)')"

    async def keep(e, n):  # D, once the card is there
        await e.wait(f"{card} && {pos}.startsWith('{n} / {N}')")
        await e.key("d")

    async def go():
        async with Edge(url, init=FETCH) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N}")
            # the first ones can't be fetched: said, and tried again
            await how(e, "(p) => (p.startsWith('/api/sort?') ? 'fail' : '')")
            await e.click("#view-swipe")
            await e.wait(f"{text}.includes(\"Couldn't load the next pictures.\")")
            assert "eviewed" not in await e.js(text) and "isn't answering" in await e.js(text)
            # the next ones are late: said, then they show by themselves
            await how(e, "(p, n) => (p.startsWith('/api/sort?') && n > 2 ? 'hold' : '')")
            await e.js(f"{again}.click(); true")
            for n in (1, 2, 3):
                await keep(e, n)
            await e.wait(f"!document.querySelector('.sw-card') && {text}.trim()")
            assert "Gathering" in await e.js(text) and "eviewed" not in await e.js(text)
            assert await e.js("__held.length") == 1
            await e.js("__release(); true")
            await e.wait(f"{card} && {pos}.startsWith('4 / {N}')")
            # they stop coming: the cards there are go on, then it says so; Z brings the last one back from there
            await how(e, "(p) => (p.startsWith('/api/sort?') ? 'fail' : '')")
            n = 4
            while not await e.js(f"!!{again}"):  # (three or six, as the ones ahead came before the lines went down)
                if await e.js(f"!!{card} && {pos}.startsWith('{n} / {N}')"):
                    await e.key("d")
                    n += 1
                await asyncio.sleep(0.1)
            assert n < N and "eviewed" not in await e.js(text)
            await e.key("z")
            await keep(e, n - 1)
            await e.wait(again)
            await how(e)
            await e.js(f"{again}.click(); true")
            for k in range(n, N + 1):
                await keep(e, k)
            await e.wait(f"{text}.includes('All reviewed')")
            assert api("/sort")["left"] == 0
            await e.key("z")  # and back from there too
            await keep(e, N)
            await e.wait(f"{text}.includes('All reviewed')")
            await e.key("Escape")
            await e.wait("!document.querySelector('.swipe')")
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
            # a set switched away from while its pictures were on their way: what comes of that is nobody's any more
            api("/sort/reset", {"view": {"sort": "newest", "q": ""}})
            await how(e, "(p) => (p.startsWith('/api/sort?') ? 'hold' : '')")
            await e.click("#view-swipe")
            await e.wait("__held.length === 1")
            await how(e)
            await e.click(".sw-pick")
            await e.wait("document.querySelector('.sw-menu')")
            await e.js("[...document.querySelectorAll('.sw-menu .menu-item')].find(b => b.textContent === 'Last 7 days').click(); true")
            await e.wait(f"{card} && {pos}.startsWith('1 / {N}')")
            await e.js("document.querySelectorAll('.toast').forEach(t => t.remove()); __release(true); true")
            await keep(e, 1)
            await e.wait(f"{card} && {pos}.startsWith('2 / {N}')")
            assert not await e.js("!!document.querySelector('.toast.err')")
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
    asyncio.run(go())


def test_a_page_that_cant_load_says_so_and_tries_again(server):  # noqa: F811
    url, api, g = server
    api("/library/kind", {"kinds": ["ai", "illustrations"]})
    api("/characters", {"name": "Aurelia", "rules": []})
    api("/artists", {"name": "Mika"})
    failed = "document.querySelector('.stats .cant-load')"
    pages = [("stats", "/api/stats", "Statistics"), ("characters", "/api/characters", "Characters"), ("review", "/api/characters/review", "To review"),
             ("artists", "/api/artists", "Artists"), ("duplicates", "/api/duplicates", "Duplicates"), ("settings", "/api/settings", "Settings"),
             ("history", "/api/ops", "History"), ("downloads", "/api/inbox", "New downloads"), ("recipes", "/api/recipes", "Recipes")]

    async def one(e, path, show, title):
        at = f"(p, n, m) => (m === 'GET' && p.split('?')[0] === '{path}' ? %s : '')"
        await how(e, at % "'fail'")
        await e.js(f"{show}; true")
        await e.wait(f"{failed}?.innerText.includes(\"Couldn't load this.\") && {failed}.innerText.includes('{PLAIN}')")
        await e.js(f"{failed}.dataset.old = 1; true")
        await how(e, at % "{status: 500, error: 'The disk is full.'}")  # (still not: it says why now, and can be tried once more)
        await e.js(f"{failed}.querySelector('.btn').click(); true")
        await e.wait(f"{failed} && !{failed}.dataset.old && {failed}.innerText.includes('The disk is full.') && !{failed}.querySelector('.btn').disabled")
        await how(e, at % "{json: {recipes: [], tags: []}}" if path == "/api/recipes" else "() => ''")
        await e.js(f"{failed}.querySelector('.btn').click(); true")
        await e.wait(f"!{failed} && document.querySelector('.stats h1')?.textContent.startsWith('{title}')")

    async def go():
        async with Edge(url, 1300, 850, init=FETCH) as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N}")
            for view, path, title in pages:
                await one(e, path, f"mlgOpen('{view}')", title)
            for view, name in (("characters", "Aurelia"), ("artists", "Mika")):  # one of them: it stays on their page
                await e.js(f"mlgOpen('{view}'); true")
                await e.wait("document.querySelector('.stats .c-card')")
                await one(e, f"/api/{view}/{api('/' + view)[view][0]['id']}", "document.querySelector('.stats .c-card').click()", name)
            # a page that shows something keeps it when a newer answer doesn't come
            await e.js("mlgOpen('stats'); true")
            await e.wait("document.querySelector('.stats .kpis')")
            await how(e, "(p) => (/^.api.(stats|inbox)/.test(p) ? 'fail' : '')")
            await e.js("[...document.querySelectorAll('.st-head .seg button')].find(b => b.textContent === '90 days').click(); true")
            await e.wait(f"document.querySelector('.toast.err')?.textContent === '{PLAIN}'")
            assert await e.js(f"!!document.querySelector('.stats .kpis') && !{failed}")
            await how(e)
            await e.js("mlgOpen('downloads'); true")
            await e.wait("document.querySelector('.stats h1')?.textContent === 'New downloads'")
            await how(e, "(p) => (p.startsWith('/api/inbox') ? 'fail' : '')")
            refresh = "[...document.querySelectorAll('.st-head .btn')].find(b => b.textContent === 'Refresh')"
            await e.js(f"document.querySelectorAll('.toast').forEach(t => t.remove()); {refresh}.click(); true")
            await e.wait(f"document.querySelector('.toast.err')?.textContent === '{PLAIN}' && !{refresh}.disabled")
            # Ctrl+Z with no answer isn't "Nothing to undo"
            await how(e, "(p) => (p === '/api/ops' ? 'fail' : '')")
            await e.js("document.querySelectorAll('.toast').forEach(t => t.remove()); true")
            await e.key("z", ctrlKey=True)
            await e.wait(f"document.querySelector('.toast')?.textContent === '{PLAIN}'")
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
    asyncio.run(go())


def test_to_review_counts_an_answer_once_and_a_failed_one_not_at_all(server):  # noqa: F811
    url, api, g = server
    ids = [i["id"] for i in api("/files")["items"]][:5]
    api("/ops/bulk", {"selection": ids, "action": "tag", "value": "bluehat"})
    api("/characters", {"name": "Aurelia", "rules": [{"kind": "tag", "value": "bluehat", "strength": "weak"}]})
    until(lambda: len(api("/characters/review")["items"]) == 5)
    cards, count = "document.querySelectorAll('.r-card').length", "document.querySelector('.r-n').textContent"
    answers = "__sent.filter(s => s.method === 'POST' && s.path.endsWith('/review')).length"
    late, lost = ("(p, n, m) => (m === 'POST' && p.endsWith('/review') ? '%s' : '')" % x for x in ("hold", "fail"))
    alive = "[...document.querySelectorAll('%s button')].every(b => !b.disabled)"

    async def go():
        async with Edge(url, 1300, 850, init=FETCH + "localStorage.setItem('mlg.reviewMode', '\"all\"');") as e:
            await e.wait(f"document.querySelectorAll('.tile').length === {N}")
            await e.js("mlgOpen('review'); true")
            await e.wait(f"{cards} === 5 && {count} === '5'")
            # Y twice before the answer is there: one
            await how(e, late)
            await e.js("document.querySelector('.r-card').focus(); true")
            await press(e, "y")
            await press(e, "y")
            await e.wait("__held.length >= 1")
            assert await e.js(answers) == 1
            await e.js("__release(); true")
            await e.wait(f"{cards} === 4 && {count} === '4'")
            # one that fails: the card waits as it was, and can be answered
            await how(e, lost)
            await e.js("document.querySelector('.r-card .btn.yes').click(); true")
            await e.wait(f"document.querySelector('.toast.err')?.textContent === '{PLAIN}'")
            assert await e.js(alive % ".r-card") and await e.js(count) == "4" and not await e.js("!!document.querySelector('.r-card.yes')")
            # all of them at once, failed: they're all still there
            await e.js("document.querySelectorAll('.toast').forEach(t => t.remove()); [...document.querySelectorAll('.st-card .btn')].find(b => b.textContent === 'All are Aurelia').click(); true")
            await e.wait("document.querySelector('dialog[open]')")
            await e.js("document.querySelector('dialog[open] button[type=submit]').click(); true")
            await e.wait(f"document.querySelector('.toast.err')?.textContent === '{PLAIN}'")
            assert await e.js(cards) == 4
            await how(e)
            await e.js("document.querySelector('.r-card .btn.yes').click(); true")
            await e.wait(f"{cards} === 3 && {count} === '3'")
            # one at a time: the same
            await e.js("[...document.querySelectorAll('.st-head .seg button')].find(b => b.textContent === 'One at a time').click(); true")
            await e.wait("document.querySelector('.rf-n')?.textContent === '1 of 3'")
            await e.js("document.querySelectorAll('.toast').forEach(t => t.remove()); true")
            await how(e, lost)
            await e.key("y")
            await e.wait("document.querySelector('.toast.err')")
            assert await e.js("document.querySelector('.rf-n').textContent") == "1 of 3" and await e.js(alive % ".rf-acts")
            await how(e, late)
            before = await e.js(answers)
            await e.key("y")
            await e.key("y")
            await e.wait("__held.length >= 1")
            assert await e.js(answers) == before + 1
            # gone on with an arrow before the answer: it's the one answered that goes, not the one now shown
            shown = "document.querySelector('.rf-stage').getAttribute('aria-label')"
            one = await e.js(shown)
            await e.key("ArrowRight")
            two = await e.js(shown)
            await e.js("__release(); true")
            await e.wait("document.querySelector('.rf-n')?.textContent === '1 of 2'")
            assert one != two and await e.js(shown) == two
            # the last one answered, and what's next can't be fetched: not that picture with dead buttons
            await e.key("n")
            await e.wait("document.querySelector('.rf-n')?.textContent === '1 of 1'")
            await how(e, "(p, n, m) => (m === 'GET' && p === '/api/characters/review' ? 'fail' : '')")
            await e.key("n")
            await e.wait("document.querySelector('.stats .cant-load') && !document.querySelector('.rf')")
            await how(e)
            await e.click(".cant-load .btn")
            await e.wait("document.querySelector('.stats .c-empty h2')?.textContent === 'Nothing to review'")
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
    asyncio.run(go())


def test_the_phone_without_an_answer(server):  # noqa: F811
    url, api, g = server
    asked = "__sent.filter(s => s.path.startsWith('/api/files?')).length"

    async def go():
        async with Edge(url.replace("/?t=", "/m?t="), 390, 844, init=FETCH + "window.__how = (p) => (p.startsWith('/api/files?') ? 'fail' : '');") as e:
            await e.wait("document.querySelector('.p-empty')?.innerText.includes(\"Can't reach the PC\")")
            await asyncio.sleep(0.5)
            assert await e.js(asked) <= 2  # (not asked over and over: the button under the finger stays that button)
            await how(e)
            await e.js("[...document.querySelectorAll('.p-empty button')].find(b => b.innerText === 'Try again').click(); true")
            await e.wait(f"document.querySelectorAll('.p-tile').length === {N} && document.querySelector('.p-empty').hidden")
            # a refresh that isn't answered: what's there stays, and it's said in words
            await how(e, "(p) => (p.startsWith('/api/files?') ? 'fail' : '')")
            await e.js("document.dispatchEvent(new Event('visibilitychange', {bubbles: true})); true")
            await e.wait(f"document.querySelector('.toast.err')?.textContent === '{PLAIN}'")
            assert await e.js("document.querySelectorAll('.p-tile').length") == N
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
    asyncio.run(go())


def test_all_on_the_phone_is_what_an_action_takes(server):  # noqa: F811
    url, api, g = server
    title = "document.querySelector('.p-title')?.textContent"
    all_ = "[...document.querySelectorAll('.p-top .p-text')].find(b => b.innerText === 'All').click(); true"

    async def go():
        async with phone(url) as e:
            await e.wait(f"document.querySelectorAll('.p-tile').length === {N}")
            await long_press(e, 1)
            await e.js(all_)
            await e.wait(f"{title} === 'All {N} selected'")
            # two more arrive: they show, but they aren't in it
            for k in range(2):
                image(g / f"new-{k}.png", (64, 48), seed=200 + k)
            await asyncio.to_thread(until, lambda: api("/status")["files"] == N + 2)
            await e.js("document.dispatchEvent(new Event('visibilitychange', {bubbles: true})); true")
            await e.wait(f"document.querySelectorAll('.p-tile').length === {N + 2}")
            assert await e.js("document.querySelectorAll('.p-tile.sel').length") == N and await e.js(title) == f"All {N} selected"
            await tab(e, "Favourite")
            await e.wait(f"document.querySelector('.toast')?.textContent.startsWith('{N} files made favourites')")
            assert not any(i["favorite"] for i in api("/files")["items"] if i["name"].startswith("new-"))
            await e.wait("!document.querySelector('.p-app').classList.contains('selecting')")
            # more than one action takes: said as the PC's page says it
            await e.js("window.__total = 25000; document.dispatchEvent(new Event('visibilitychange', {bubbles: true})); true")
            await e.wait(f"{title} === 'All25,000'")
            await long_press(e, 0)
            await e.js(all_)
            await e.wait(f"{title} === 'The first 20,000 of 25,000 selected'")
            assert not await e.js("window.__errors.length"), await e.js("window.__errors")
    asyncio.run(go())
