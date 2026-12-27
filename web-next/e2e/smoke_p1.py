# -*- coding: utf-8 -*-
"""P1 冒烟：全局壳 + api 适配 + 四条隐性行为（草稿保护 / toast 2.5s / logClearedTo / SSE 回退轮询）+ 按需分包。
运行：先 npm run build（dist 为 web-next/dist），再 python web-next/e2e/smoke_p1.py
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

CHROME = r"D:\AI\05-code\transfer\installer\vendor\chromium\chrome.exe"
DIST = r"D:\AI\05-code\transfer\web-next\dist"


def post_invoke(base, payload):
    req = urllib.request.Request(base + "api/invoke", data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(req, timeout=5).read().decode())


def main():
    demo_data.build()
    proc, base = server_fixture.start_server(8811, env_extra={"TRANSFER_WEB_DIR": DIST})
    results = []
    errors = []

    def check(name, cond, extra=""):
        results.append((name, bool(cond), extra))
        print(("PASS " if cond else "FAIL ") + name + (" | " + str(extra) if extra else ""))

    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True)
            page = b.new_page(viewport={"width": 1280, "height": 800})
            page.on("pageerror", lambda e: errors.append("PAGEERR:" + str(e)))
            page.on("console", lambda m: errors.append("CONSOLE:" + m.text) if m.type == "error" else None)
            page.goto(base, wait_until="domcontentloaded")
            page.wait_for_selector(".topbar", timeout=15000)
            page.wait_for_selector(".topbar .badge-green", timeout=10000)
            time.sleep(1.0)

            # --- 壳 ---
            check("shell_topbar", page.locator(".topbar .brand").count() == 1)
            check("shell_four_tabs", page.locator(".seg button").count() == 4)
            check("shell_statusbar", page.locator(".statusbar").count() == 1)
            check("shell_connected_badge", "已连接" in page.locator(".topbar").inner_text())
            scripts0 = page.evaluate("performance.getEntriesByType('resource').map(e=>e.name)")
            check("code_split_initial_transfer_only",
                  any("Transfer-" in s for s in scripts0) and not any("Sync-" in s for s in scripts0),
                  [s.split("/")[-1] for s in scripts0 if "assets" in s])

            # --- 1) 设置草稿保护 ---
            page.locator(".seg button").nth(1).click()
            page.wait_for_selector(".side-nav", timeout=10000)
            time.sleep(0.5)
            page.get_by_role("button", name="默认参数", exact=True).click()
            time.sleep(0.4)
            inp = page.locator(".settings-layout input.input-num").first
            check("draft_initial_value", inp.input_value() == "4", inp.input_value())
            inp.fill("9")
            time.sleep(0.3)
            check("draft_dirty_dot", page.locator(".seg .dirty-dot").count() == 1)
            # 让后端产生一次状态变化（SSE 推新快照）→ 草稿仍保持 9，不被拽回
            post_invoke(base, {"action": "set_var", "target": "file_filter", "value": ".dcm,.txt"})
            time.sleep(1.5)
            check("draft_protected_from_snapshot", inp.input_value() == "9", inp.input_value())
            page.get_by_role("button", name="放弃改动").click()
            time.sleep(0.5)
            check("draft_revert_restores_backend", inp.input_value() == "4", inp.input_value())
            check("draft_dot_cleared", page.locator(".seg .dirty-dot").count() == 0)

            # --- 2) toast 2.5s 不被连接状态覆盖 ---
            check("toast_shown", page.locator(".toast").count() >= 1)
            time.sleep(0.6)
            post_invoke(base, {"action": "set_var", "target": "file_filter", "value": ".dcm"})  # 触发连接状态刷新事件
            time.sleep(0.6)
            check("toast_survives_conn_update_1_2s", page.locator(".toast").count() >= 1)
            time.sleep(2.0)
            check("toast_expired_after_2_5s", page.locator(".toast").count() == 0)

            # --- 3) 日志清屏 + logClearedTo 增量（新日志重新出现） ---
            page.locator(".seg button").nth(0).click()
            time.sleep(0.8)
            page.get_by_role("button", name="开始传输").click()
            log_el = page.locator("pre.log-console")
            got = False
            for _ in range(60):
                time.sleep(0.5)
                if "全部完成" in log_el.inner_text():
                    got = True
                    break
            check("transfer_log_completed", got, log_el.inner_text()[-60:].replace("\n", " | "))
            page.get_by_role("button", name="清屏").click()
            cleared = False
            for _ in range(20):
                time.sleep(0.3)
                if "暂无日志" in log_el.inner_text() or log_el.inner_text().strip() == "":
                    cleared = True
                    break
            check("log_cleared", cleared, log_el.inner_text()[:50])
            page.get_by_role("button", name="开始传输").click()
            again = False
            for _ in range(60):
                time.sleep(0.5)
                if "全部完成" in log_el.inner_text() or "完成" in log_el.inner_text():
                    again = True
                    break
            check("log_new_lines_visible_after_clear", again, log_el.inner_text()[-60:].replace("\n", " | "))

            # --- 4) 按需加载后续页 chunk ---
            page.locator(".seg button").nth(1).click()
            time.sleep(1.0)
            page.locator(".seg button").nth(3).click()
            time.sleep(1.5)
            page.get_by_role("button", name="对比").first.click()
            for _ in range(50):
                time.sleep(0.4)
                if page.locator(".ffs-grid-row").count() > 0:
                    break
            scripts1 = page.evaluate("performance.getEntriesByType('resource').map(e=>e.name)")
            names = [s.split("/")[-1] for s in scripts1 if "assets" in s]
            check("code_split_sync_lazy", any(n.startswith("Sync-") for n in names), names[:8])
            check("code_split_plan_table_lazy", any("PlanTreeTable-" in s for s in scripts1), names[:10])
            b.close()

            # --- 5) SSE 断开 → 5s 兜底轮询 ---
            b2 = pw.chromium.launch(executable_path=CHROME, headless=True)
            page2 = b2.new_page(viewport={"width": 1280, "height": 800})
            page2.route("**/api/events", lambda route: route.abort())
            page2.goto(base, wait_until="domcontentloaded")
            page2.wait_for_selector(".topbar", timeout=15000)
            page2.locator(".seg button").nth(1).click()
            page2.wait_for_selector(".side-nav", timeout=10000)
            page2.get_by_role("button", name="默认参数", exact=True).click()
            time.sleep(0.6)
            inp2 = page2.locator(".settings-layout input.input-num").first
            before = inp2.input_value()
            post_invoke(base, {"action": "set_var", "target": "thread_count", "value": "7"})
            updated = False
            t0 = time.time()
            while time.time() - t0 < 7.5:
                time.sleep(0.4)
                if inp2.input_value() == "7":
                    updated = True
                    break
            check("sse_abort_fallback_polling_updates", before == "4" and updated,
                  "before=%s after=%s elapsed=%.1fs" % (before, inp2.input_value(), time.time() - t0))
            b2.close()
    finally:
        server_fixture.stop_server(proc)

    real_errors = [e for e in errors if "favicon" not in e]
    check("no_page_errors", len(real_errors) == 0, real_errors[:4])
    fails = [r for r in results if not r[1]]
    print("SUMMARY: %d passed, %d failed" % (len(results) - len(fails), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
