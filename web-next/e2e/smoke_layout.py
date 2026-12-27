# -*- coding: utf-8 -*-
"""P7 布局冒烟：1280×800 基准 / 1366×768 硬性验收 / 1024×768 降级单栏，无横向溢出。"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import demo_data  # noqa: E402
import server_fixture  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

CHROME = r"D:\AI\05-code\transfer\installer\vendor\chromium\chrome.exe"
DIST = r"D:\AI\05-code\transfer\web-next\dist"
TABS = ["传输", "设置", "定时任务", "同步"]


def main():
    demo_data.build()
    proc, base = server_fixture.start_server(8814, env_extra={"TRANSFER_WEB_DIR": DIST})
    results = []
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True)
            for w, h in ((1280, 800), (1366, 768), (1024, 768)):
                page = b.new_page(viewport={"width": w, "height": h})
                page.goto(base, wait_until="domcontentloaded")
                page.wait_for_selector(".topbar", timeout=15000)
                time.sleep(1.5)
                for i, name in enumerate(TABS):
                    if i:
                        page.locator(".seg button").nth(i).click()
                        time.sleep(1.0)
                    metrics = page.evaluate("""() => {
                        const de = document.documentElement;
                        const main = document.querySelector('.main');
                        const bad = [];
                        document.querySelectorAll('body *').forEach(el => {
                            const r = el.getBoundingClientRect();
                            if (r.width > 0 && (r.right > window.innerWidth + 1 || r.left < -1)) {
                                const cs = getComputedStyle(el);
                                if (cs.visibility !== 'hidden' && cs.display !== 'none' && cs.position !== 'fixed')
                                    bad.push((el.className || el.tagName) + ':' + Math.round(r.right));
                            }
                        });
                        return {sw: de.scrollWidth, cw: de.clientWidth, msw: main ? main.scrollWidth : 0,
                                mcw: main ? main.clientWidth : 0, bad: bad.slice(0, 4)};
                    }""")
                    ok = metrics["sw"] <= metrics["cw"] and metrics["msw"] <= metrics["mcw"] + 1 and not metrics["bad"]
                    results.append((w, name, ok, metrics))
                    print(("PASS " if ok else "FAIL ") + f"{w}x{h} {name} | {metrics}")
                page.close()
            b.close()
    finally:
        server_fixture.stop_server(proc)
    fails = [r for r in results if not r[2]]
    print("SUMMARY: %d passed, %d failed" % (len(results) - len(fails), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
