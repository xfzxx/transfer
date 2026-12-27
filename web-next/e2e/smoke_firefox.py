# -*- coding: utf-8 -*-
"""Firefox 实机冒烟（Playwright Firefox，非 WebKit/Chromium 内核）：
四页签可切换、无横向溢出、同步对比出计划、弹窗可开可关、无 console/pageerror。
运行：python web-next/e2e/smoke_firefox.py
"""
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import demo_data  # noqa: E402
import server_fixture  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

PROJECT = os.path.dirname(os.path.dirname(HERE))
DIST = os.path.join(PROJECT, "web-next", "dist")


def main():
    demo_data.build()
    proc, base = server_fixture.start_server(8822, env_extra={"TRANSFER_WEB_DIR": DIST})
    results, errors = [], []

    def check(name, cond, extra=""):
        results.append((name, bool(cond), extra))
        print(("PASS " if cond else "FAIL ") + name + (" | " + str(extra) if extra else ""))

    try:
        with sync_playwright() as pw:
            b = pw.firefox.launch(headless=True)
            page = b.new_page(viewport={"width": 1366, "height": 768})
            page.on("pageerror", lambda e: errors.append("PAGEERR:" + str(e)))
            page.on("console", lambda m: errors.append("CONSOLE:" + m.text) if m.type == "error" else None)
            page.goto(base, wait_until="domcontentloaded")
            page.wait_for_selector(".topbar", timeout=20000)
            time.sleep(2.0)
            check("ff_shell_loaded", page.locator(".topbar").count() == 1 and page.locator(".seg button").count() == 4,
                  page.locator(".topbar").inner_text()[:60])
            ok_overflow = True
            for i in range(4):
                page.locator(".seg button").nth(i).click()
                time.sleep(0.9)
                ov = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                if ov > 1:
                    ok_overflow = False
                    print("  overflow tab", i, ov)
            check("ff_no_horizontal_overflow_1366", ok_overflow)
            # 传输页 KPI 卡片与表单
            page.locator(".seg button").nth(0).click(); time.sleep(0.6)
            check("ff_transfer_kpi_and_log", page.locator(".kpi-grid").count() == 1 and page.locator("pre.log-console").count() == 1)
            # 设置页草稿保护
            page.locator(".seg button").nth(1).click(); time.sleep(0.7)
            page.get_by_role("button", name="默认参数", exact=True).click(); time.sleep(0.4)
            inp = page.locator(".settings-layout input.input-num").first
            inp.fill("5"); time.sleep(2.0)  # 跨过多个快照周期，草稿不应被覆盖
            val = inp.input_value()
            check("ff_settings_draft_survives_snapshot", val == "5", val)
            page.get_by_role("button", name="放弃改动").click(); time.sleep(0.4)
            # 定时任务页
            page.locator(".seg button").nth(2).click(); time.sleep(0.7)
            check("ff_schedule_list", page.locator(".sched-layout .inset-list li").count() == 2,
                  page.locator(".sched-layout .inset-list li").count())
            # 同步页：对比 + 搜索 + 右键菜单
            page.locator(".seg button").nth(3).click(); time.sleep(1.0)
            page.get_by_role("button", name="对比").first.click()
            for _ in range(80):
                time.sleep(0.35)
                if page.locator(".ffs-grid-row.ffs-file-row").count() > 0:
                    break
            n_rows = page.locator(".ffs-grid-row.ffs-file-row").count()
            check("ff_sync_compare_rows", n_rows > 0, n_rows)
            page.locator("input[placeholder='搜索文件名…']").fill("image-002"); time.sleep(0.6)
            f_rows = page.locator(".ffs-grid-row.ffs-file-row").count()
            check("ff_sync_search", 0 < f_rows < n_rows, "%d -> %d" % (n_rows, f_rows))
            page.locator("input[placeholder='搜索文件名…']").fill(""); time.sleep(0.4)
            page.locator(".ffs-grid-row.ffs-file-row").first.click(button="right"); time.sleep(0.4)
            check("ff_sync_context_menu", page.locator(".menu").count() >= 1)
            page.keyboard.press("Escape"); time.sleep(0.3)
            # 弹窗：同步设置三页签 + 关闭按钮
            page.get_by_role("button", name="设置…").click(); time.sleep(0.6)
            ok_dlg = page.locator(".dlg-content").count() == 1
            for label in ("过滤", "高级", "同步"):
                page.locator(".dlg-content").get_by_role("button", name=label, exact=True).click(); time.sleep(0.3)
            page.locator(".dlg-content .dlg-head .icon-btn").click(); time.sleep(0.4)
            check("ff_modal_tabs_close", ok_dlg and page.locator(".dlg-content").count() == 0)
            # 设置页维护区（切到「维护与诊断」子导航）
            page.locator(".seg button").nth(1).click(); time.sleep(0.6)
            page.locator(".side-nav button", has_text="维护与诊断").click(); time.sleep(0.5)
            check("ff_settings_maintenance_buttons",
                  page.get_by_role("button", name="下载诊断包").count() >= 1
                  and page.get_by_role("button", name="打开数据目录").count() >= 1)
            b.close()
    finally:
        server_fixture.stop_server(proc)

    real = [e for e in errors if "favicon" not in e and "image" not in e.lower()]
    check("ff_no_page_errors", len(real) == 0, real[:4])
    fails = [r for r in results if not r[1]]
    print("SUMMARY: %d passed, %d failed" % (len(results) - len(fails), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
