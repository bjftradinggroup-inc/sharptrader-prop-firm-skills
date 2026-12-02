#!/usr/bin/env python3
"""Render the Control Center page with a data file and report problems per tab.

Optional developer check; needs Playwright with Chromium (pip install playwright; playwright install chromium).
    python3 tools/check_control_center.py <data.json> [--shots DIR]
Exit code 1 when a tab shows a script error, an unformatted value or sideways scrolling."""
import asyncio, http.server, os, shutil, socketserver, sys, tempfile, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABS = ["overview", "rules", "settings-compliance", "risk", "sessions", "preflight", "progress", "reports", "alerts", "automation"]
BAD = r"undefined|NaN|\[object Object\]|\bnull\b|Infinity"


async def run(data_file, shots):
    from playwright.async_api import async_playwright
    site = tempfile.mkdtemp(prefix="cc-check-")
    os.makedirs(os.path.join(site, "data"))
    shutil.copyfile(os.path.join(ROOT, "control-center", "index.html"), os.path.join(site, "index.html"))
    shutil.copyfile(data_file, os.path.join(site, "data", "control-center.json"))

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=site, **k)

        def log_message(self, *a):
            pass
    srv = socketserver.TCPServer(("127.0.0.1", 0), Quiet)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    failed, errors = 0, []
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            for width in (1360, 400):
                page = await browser.new_page(viewport={"width": width, "height": 900})
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append("PAGEERROR " + str(e)))
                for tab in TABS:
                    await page.goto("http://127.0.0.1:%d/index.html#%s" % (port, tab))
                    await page.reload()
                    await page.wait_for_timeout(500)
                    chars = await page.evaluate("document.getElementById('view').innerText.length")
                    bad = await page.evaluate("(document.getElementById('view').innerText.match(/%s/g)||[]).join(',')" % BAD)
                    side = await page.evaluate("document.documentElement.scrollWidth>document.documentElement.clientWidth")
                    ok = chars > 200 and not bad and not side
                    failed += 0 if ok else 1
                    print("%s  %4dpx  %-20s chars %-6d bad: %-12s sideways scroll: %s" % ("PASS" if ok else "FAIL", width, tab, chars, bad or "-", side))
                    if shots:
                        os.makedirs(shots, exist_ok=True)
                        await page.screenshot(path=os.path.join(shots, "%s-%d.png" % (tab, width)), full_page=True)
                await page.close()
            await browser.close()
    finally:
        srv.shutdown()
        shutil.rmtree(site, ignore_errors=True)
    real = [e for e in errors if "fonts.g" not in e and "ERR_" not in e]
    print("script errors:", real or "none")
    return 1 if failed or real else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    shots = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
    sys.exit(asyncio.run(run(sys.argv[1], shots)))
