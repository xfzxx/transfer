# -*- coding: utf-8 -*-
"""冒烟：运行历史按历史重传失败项（--run-sync 历史由后端单测覆盖，这里走浏览器真实界面）。

流程：制造一个必失败的同步项（左端文件 vs 右端同名目录）→ 界面「对比」→「同步」→
确认失败项记入历史 → 去掉冲突 → 同步页「运行历史」→「重传失败项」→ 确认 → 只重传该项。

运行：python web-next/e2e/smoke_sync_history_retry.py
"""
import json
import os
import shutil
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import demo_data  # noqa: E402
import server_fixture  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

PROJECT = os.path.dirname(os.path.dirname(HERE))
CHROME = os.path.join(PROJECT, "installer", "vendor", "chromium", "chrome.exe")
DIST = os.path.join(PROJECT, "web-next", "dist")
ROOT = r"D:\AI\99-temp\shot-data"
DEMO = os.path.join(ROOT, "demo")


def get_state(base):
    return json.loads(urllib.request.urlopen(base + "api/state", timeout=5).read().decode())


def get_history(base, kind="sync"):
    return json.loads(urllib.request.urlopen(base + "api/history?limit=100&kind=" + kind,
                                             timeout=5).read().decode()).get("items") or []


def wait_until(fn, timeout=20.0, step=0.25):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            v = fn()
            if v:
                return v
        except Exception:
            pass
        time.sleep(step)
    return None


def main():
    demo_data.build()
    left = os.path.join(DEMO, "pacs-export")
    right = os.path.join(DEMO, "backup-nas")
    conflict = os.path.join(right, "retry-only.txt")
    with open(os.path.join(left, "retry-only.txt"), "wb") as f:
        f.write(b"RETRY-ME")
    os.makedirs(conflict, exist_ok=True)          # 右端同名目录 → 复制必失败

    proc, base = server_fixture.start_server(8819, env_extra={"TRANSFER_WEB_DIR": DIST})
    results = []
    errors = []

    def check(name, cond, extra=""):
        results.append((name, bool(cond), extra))
        print(("PASS " if cond else "FAIL ") + name + (" | " + str(extra) if extra else ""))

    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True)
            ctx = b.new_context(viewport={"width": 1280, "height": 800}, accept_downloads=True)
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append("PAGEERR:" + str(e)))
            page.on("console", lambda m: errors.append("CONSOLE:" + m.text) if m.type == "error" else None)
            page.goto(base, wait_until="domcontentloaded")
            page.wait_for_selector(".topbar", timeout=15000)
            time.sleep(1.5)

            # 同步页
            page.locator(".seg button").nth(3).click()
            time.sleep(0.8)
            check("shr_sync_history_btn_visible",
                  page.get_by_role("button", name="运行历史").count() >= 1)

            # 对比 → 同步
            page.get_by_role("button", name="对比").first.click()
            ok = wait_until(lambda: get_state(base)["sync"].get("status") == "ready", 30)
            check("shr_compare_ready", bool(ok), get_state(base)["sync"].get("status"))
            page.get_by_role("button", name="同步", exact=True).click()
            done = wait_until(lambda: (get_state(base)["sync"].get("result")
                                       and get_state(base)["sync"].get("status")
                                       not in ("comparing", "running", "stopping")), 40)
            st = get_state(base)["sync"]
            check("shr_first_sync_has_failure", bool(done) and st["result"]["failed"] >= 1, st.get("result"))
            hist = wait_until(lambda: [r for r in get_history(base)
                                       if r.get("trigger") == "manual"
                                       and any(x.get("rel") == "retry-only.txt"
                                               for x in (r.get("failed_items") or []))], 8)
            check("shr_history_has_failed_item", bool(hist), [r.get("summary") for r in get_history(base)])
            rec = hist[0] if hist else {}
            check("shr_history_fields", rec.get("task") == "影像归档同步（备份）"
                  and rec.get("job_id") == "j-demo00000001" and rec.get("status") == "partial",
                  {k: rec.get(k) for k in ("task", "job_id", "status", "failed")})
            check("shr_target_still_broken", os.path.isdir(conflict))

            # 去掉冲突目录，按历史重传
            shutil.rmtree(conflict)
            page.get_by_role("button", name="运行历史").first.click()
            page.wait_for_selector(".dlg-content", timeout=5000)
            time.sleep(0.8)
            btn = page.locator(".dlg-content").get_by_role("button", name="重传失败项")
            check("shr_retry_button_present", btn.count() >= 1, btn.count())
            btn.first.click()
            time.sleep(0.6)
            confirm = page.get_by_role("button", name="重传", exact=True)
            check("shr_retry_confirm_shown", confirm.count() == 1)
            confirm.first.click()
            retry_rec = wait_until(lambda: [r for r in get_history(base)
                                            if r.get("trigger") == "retry"], 40)
            check("shr_retry_history_written", bool(retry_rec), [r.get("trigger") for r in get_history(base)])
            if retry_rec:
                r0 = retry_rec[0]
                check("shr_retry_only_failed_item", r0.get("status") == "ok" and r0.get("copied") == 1
                      and r0.get("failed") == 0, {k: r0.get(k) for k in ("status", "copied", "failed", "elapsed_s")})
            check("shr_target_file_ok", os.path.isfile(conflict)
                  and open(conflict, "rb").read() == b"RETRY-ME")
            # 历史弹窗关闭并切到同步页，状态/结果更新
            time.sleep(0.8)
            check("shr_history_modal_closed", page.locator(".dlg-content", has_text="运行历史").count() == 0)
            sync_txt = page.locator(".card", has_text="上次执行").inner_text()
            check("shr_sync_page_shows_result", "上次执行" in sync_txt or "按历史重传" in sync_txt,
                  sync_txt.replace("\n", " ")[:160])
            # 未修改的其他文件未重复复制（retry 只 1 项）
            if retry_rec:
                check("shr_retry_not_full_resync", retry_rec[0].get("copied") == 1
                      and retry_rec[0].get("skipped") == 0, retry_rec[0].get("summary"))
            b.close()
    finally:
        server_fixture.stop_server(proc)

    real_errors = [e for e in errors if "favicon" not in e and "image" not in e.lower()]
    check("shr_no_page_errors", len(real_errors) == 0, real_errors[:4])
    fails = [r for r in results if not r[1]]
    print("SUMMARY: %d passed, %d failed" % (len(results) - len(fails), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
