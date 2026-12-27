# -*- coding: utf-8 -*-
"""P0 基线：旧前端（web/）在隔离演示数据上的冒烟基线。
运行：python web-next/e2e/smoke_p0_legacy.py
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import demo_data  # noqa: E402
import server_fixture  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

CHROME = r"D:\AI\05-code\transfer\installer\vendor\chromium\chrome.exe"


def main():
    demo_data.build()
    proc, base = server_fixture.start_server(8810, env_extra={"TRANSFER_WEB_FRONTEND": "legacy"})
    results = []

    def check(name, cond, extra=""):
        results.append((name, bool(cond), extra))
        print(("PASS " if cond else "FAIL ") + name + (" | " + str(extra) if extra else ""))

    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True)
            page = b.new_page(viewport={"width": 1260, "height": 920})
            page.goto(base, wait_until="domcontentloaded")
            page.wait_for_selector("#source-list li", timeout=15000)
            time.sleep(1.5)
            check("legacy_title", "文件传输工具" in page.title())
            check("legacy_four_tabs", page.locator(".tab").count() == 4)
            check("legacy_sources_rendered", page.locator("#source-list li").count() == 2)
            check("legacy_profiles_rendered", page.locator("#profile-list li").count() == 3)

            page.click('.tab[data-tab="settings"]')
            time.sleep(0.5)
            check("legacy_settings_visible", page.is_visible("#pane-settings"))
            page.click('.tab[data-tab="schedule"]')
            time.sleep(1.0)
            check("legacy_schedule_list", page.locator("#sched-list li").count() == 2)
            page.click('.tab[data-tab="sync"]')
            time.sleep(1.0)
            check("legacy_sync_pairs", page.locator("#sync-pair-cards .ffs-pair").count() == 2)

            page.click('#sync_compare_btn, [data-click="sync_compare_btn"]')
            rows = 0
            for _ in range(60):
                time.sleep(0.5)
                rows = page.locator("#sync-plan-body tr").count()
                if rows:
                    break
            check("legacy_sync_compare_rows", rows > 0, "rows=%d" % rows)
            b.close()
    finally:
        server_fixture.stop_server(proc)
    fails = [r for r in results if not r[1]]
    print("SUMMARY: %d passed, %d failed" % (len(results) - len(fails), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
