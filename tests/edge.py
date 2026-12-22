"""Drive headless Edge over the DevTools protocol: the UI tests and the README screenshots.

    async with Edge(url, width, height) as page:
        await page.wait("document.querySelector('.tile')")
        await page.shot("docs/images/hero.png")
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request

EDGE_PATHS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]


def find_edge() -> str | None:
    return next((p for p in EDGE_PATHS if os.path.isfile(p)), None) or shutil.which("msedge")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def stray(profile: str) -> None:
    """Close every Edge process still using this profile: one that isn't in the tree taskkill closed (Edge can
    start some of its processes outside it), which would otherwise be left running, a few for every test."""
    if os.name != "nt":
        return
    name = os.path.basename(profile.rstrip("\\/")).replace("'", "")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                    f"Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' AND CommandLine LIKE '%{name}%'\""
                    " | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                   capture_output=True, timeout=30)


class Edge:
    def __init__(self, url: str, width: int = 1440, height: int = 900, init: str = ""):
        self.url, self.width, self.height, self.init = url, width, height, init
        self.n = 0

    async def __aenter__(self):
        import websockets
        self.profile = tempfile.mkdtemp(prefix="mlg-edge-")
        port = free_port()
        self.proc = subprocess.Popen([find_edge(), "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={self.profile}",
                                      "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--hide-scrollbars",
                                      f"--window-size={self.width},{self.height}", "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws_url = None
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json") as r:
                    pages = [p for p in json.load(r) if p.get("type") == "page"]
                if pages:
                    ws_url = pages[0]["webSocketDebuggerUrl"]
                    break
            except OSError:
                pass
            await asyncio.sleep(0.1)
        if not ws_url:
            raise RuntimeError("Edge didn't start")
        self.ws = await websockets.connect(ws_url, max_size=64 * 1024 * 1024)
        scale = float(os.environ.get("MEDIA_SCALE", "1"))  # 2 for high-density screenshots (tools/shots.py); tests run at 1
        await self.call("Emulation.setDeviceMetricsOverride", width=self.width, height=self.height, deviceScaleFactor=scale, mobile=False)
        await self.call("Page.enable")
        await self.call("Runtime.enable")
        # page errors are collected, so a test can check there were none
        await self.call("Page.addScriptToEvaluateOnNewDocument", source=(
            "window.__errors = []; addEventListener('error', (e) => __errors.push(String(e.message)));"
            " addEventListener('unhandledrejection', (e) => __errors.push(String(e.reason)));"))
        if self.init:  # (a test's own, before the page's scripts: a stand-in for what headless Edge doesn't have, say)
            await self.call("Page.addScriptToEvaluateOnNewDocument", source=self.init)
        await self.call("Page.navigate", url=self.url)
        try:  # (its scripts run: a step before that would find nothing to click or type in)
            await self.wait("location.href !== 'about:blank' && document.readyState === 'complete'", 60)
        except BaseException:
            await self.__aexit__()  # (a failed start: the `with` won't close it)
            raise
        return self

    async def __aexit__(self, *exc):
        try:
            await self.ws.close()
        finally:
            # the whole tree: Edge's own child processes would otherwise hold its profile folder open
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], capture_output=True)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            stray(self.profile)
            for _ in range(20):  # (the last of them let go of their files a moment later)
                shutil.rmtree(self.profile, ignore_errors=True)
                if not os.path.exists(self.profile):
                    break
                time.sleep(0.25)

    async def call(self, method, **params):
        self.n += 1
        me = self.n
        await self.ws.send(json.dumps({"id": me, "method": method, "params": params}))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("id") == me:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error']}")
                return m.get("result", {})

    async def js(self, expr: str):
        if re.match(r"\s*(const|let)\b", expr):  # its own block, so the next call can declare the same names
            expr = "{" + expr + "\n}"
        r = await self.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if r.get("exceptionDetails"):
            raise RuntimeError(str(r["exceptionDetails"])[:500])
        return r["result"].get("value")

    async def wait(self, expr: str, timeout: float = 30):
        t = time.time()
        last = None
        while time.time() - t < timeout:
            try:
                if await self.js(f"!!({expr})"):
                    return
            except RuntimeError as ex:
                last = ex
            await asyncio.sleep(0.15)
        raise TimeoutError(f"timed out waiting for {expr}" + (f" ({last})" if last else ""))

    async def key(self, key: str, **mods):
        """A keydown on the document, as the app listens for them."""
        opts = json.dumps({"key": key, "bubbles": True, **mods})
        await self.js(f"document.dispatchEvent(new KeyboardEvent('keydown', {opts})); true")

    async def click(self, selector: str):
        await self.js(f"document.querySelector({json.dumps(selector)}).click(); true")

    async def shot(self, path: str):
        r = await self.call("Page.captureScreenshot", format="png")
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "wb") as f:
            f.write(base64.b64decode(r["data"]))
