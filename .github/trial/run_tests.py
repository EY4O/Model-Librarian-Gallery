"""The trial's test run: every test file in a pytest of its own, so one that can't be imported, crashes Python or hangs
costs only itself. A test has --test-timeout seconds, a file --file-timeout.

    python .github/trial/run_tests.py --out DIR [--jobs N] [--only FILE...] [--skip FILE...]

DIR gets <file>.txt (all it printed), <file>.xml (JUnit), and summary.md: the counts, and each failure with its reason.
"""
import argparse
import concurrent.futures
import os
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run(name, a):
    stem = os.path.join(a.out, name[:-3])
    cmd = [sys.executable, "-m", "pytest", "-v", "-rA", "--tb=long", "--continue-on-collection-errors", "-p", "no:cacheprovider",
           f"--timeout={a.test_timeout}", f"--junitxml={stem}.xml", f"tests/{name}"]
    began, cut = time.time(), False
    with open(stem + ".txt", "w", encoding="utf-8") as out:
        p = subprocess.Popen(cmd, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
                             env={**os.environ, "PYTHONFAULTHANDLER": "1", "PYTHONUNBUFFERED": "1"})
        try:
            code = p.wait(a.file_timeout)
        except subprocess.TimeoutExpired:
            code, cut = None, True
        try:  # (and anything a test left running)
            os.killpg(p.pid, signal.SIGKILL) if os.name != "nt" else p.kill()
        except OSError:
            pass
        p.wait()
    return {"file": name, "code": code, "cut": cut, "took": time.time() - began, **read(stem)}


def read(stem):
    got = {"passed": 0, "failed": [], "skipped": []}
    try:
        cases = list(ET.parse(stem + ".xml").iter("testcase"))
    except (OSError, ET.ParseError):  # it was cut off, or Python crashed: what it had printed by then
        with open(stem + ".txt", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        seen = [m.groups() for m in (re.match(r"tests/\S+?::(.+?) (PASSED|FAILED|ERROR|SKIPPED)", x) for x in lines) if m]
        got["passed"] = sum(r == "PASSED" for _, r in seen)
        got["failed"] = [(t, "(see the output)") for t, r in seen if r in ("FAILED", "ERROR")]
        got["skipped"] = [(t, "") for t, r in seen if r == "SKIPPED"]
        got["last"] = next((x for x in reversed(lines) if "::" in x), lines[-1] if lines else "nothing printed")
        return got
    for c in cases:
        bad = next((e for e in c if e.tag in ("failure", "error")), None)
        skip = c.find("skipped")
        if bad is not None:
            why = bad.get("message") or ""
            if why in ("", "collection failure"):  # (the reason is the last line that pytest marks with an E)
                why = next((x[1:] for x in reversed((bad.text or "").splitlines()) if x.startswith("E ")), why)
            got["failed"].append((c.get("name"), " ".join(why.split())[:300]))
        elif skip is not None:
            got["skipped"].append((c.get("name"), " ".join((skip.get("message") or "").split())[:200]))
        else:
            got["passed"] += 1
    return got


def cell(s):
    return s.replace("|", "\\|").replace("<", "&lt;")


def report(res, took):
    n = {k: sum(r[k] if k == "passed" else len(r[k]) for r in res) for k in ("passed", "failed", "skipped")}
    broken = [r for r in res if r["cut"] or r["code"] not in (0, 1, 5)]
    out = [f"## {sys.platform}: {n['passed']} passed, {n['failed']} failed, {n['skipped']} skipped, in {took / 60:.0f} min", ""]
    if broken:
        out += ["Files that didn't get to their end, or couldn't be imported:", ""]
        for r in broken:
            why = "cut off: out of time" if r["cut"] else f"pytest ended with {r['code']}"
            out.append(f"- `{r['file']}`: {why}" + (f"; the last line was `{r['last'][:200]}`" if r.get("last") else ""))
        out.append("")
    out += ["| File | Passed | Failed | Skipped | Seconds |", "|---|---|---|---|---|"]
    out += [f"| {r['file']} | {r['passed']} | {len(r['failed'])} | {len(r['skipped'])} | {r['took']:.0f} |" for r in res]
    for key, title in (("failed", "Failed"), ("skipped", "Skipped")):
        if n[key]:
            out += ["", f"### {title}", "", "| Test | Why |", "|---|---|"]
            out += [f"| {r['file'][:-3]}::{cell(t)} | {cell(why)} |" for r in res for t, why in r[key]]
    return "\n".join(out) + "\n", bool(n["failed"] or broken)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--only", nargs="*", default=[])
    ap.add_argument("--skip", nargs="*", default=[])
    ap.add_argument("--test-timeout", type=int, default=120)
    ap.add_argument("--file-timeout", type=int, default=1200)
    a = ap.parse_args()
    a.out = os.path.abspath(a.out)
    os.makedirs(a.out, exist_ok=True)
    names = a.only or [n for n in sorted(os.listdir(os.path.join(ROOT, "tests"))) if n.startswith("test_") and n.endswith(".py") and n not in a.skip]
    began, res = time.time(), []
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for f in concurrent.futures.as_completed([pool.submit(run, n, a) for n in names]):
            r = f.result()
            res.append(r)
            print(f"{r['file']}: {r['passed']} passed, {len(r['failed'])} failed, {len(r['skipped'])} skipped, {r['took']:.0f} s"
                  + (" (cut off)" if r["cut"] else "" if r["code"] in (0, 1, 5) else f" (pytest ended with {r['code']})"), flush=True)
    text, bad = report(sorted(res, key=lambda r: r["file"]), time.time() - began)
    with open(os.path.join(a.out, "summary.md"), "w", encoding="utf-8") as f:
        f.write(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("\n" + text)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
