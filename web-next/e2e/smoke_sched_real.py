# -*- coding: utf-8 -*-
"""定时任务真实注册冒烟：经界面「新建」→ 写入 Windows 计划任务 → 查询确认 → 界面删除 → 系统里也消失。
使用唯一临时任务名，finally 里无条件清理；只改隔离演示数据目录。
运行：python web-next/e2e/smoke_sched_real.py
"""
import json
import os
import subprocess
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
FOLDER = "FTP传输工具"


def get_state(base):
    return json.loads(urllib.request.urlopen(base + "api/state", timeout=5).read().decode())


def wait_until(fn, timeout=15.0, step=0.3):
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


def schtasks(*args):
    r = subprocess.run(["schtasks"] + list(args), capture_output=True,
                       encoding="gbk", errors="replace", timeout=30)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    demo_data.build()
    proc, base = server_fixture.start_server(8824, env_extra={"TRANSFER_WEB_DIR": DIST})
    results, errors = [], []
    name = "wb-selftest-%d" % int(time.time())
    full_tn = FOLDER + "\\" + name

    def check(k, cond, extra=""):
        results.append((k, bool(cond), extra))
        print(("PASS " if cond else "FAIL ") + k + (" | " + str(extra) if extra else ""))

    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True)
            page = b.new_page(viewport={"width": 1280, "height": 800})
            page.on("pageerror", lambda e: errors.append("PAGEERR:" + str(e)))
            page.on("console", lambda m: errors.append("CONSOLE:" + m.text) if m.type == "error" else None)
            page.goto(base, wait_until="domcontentloaded")
            page.wait_for_selector(".topbar", timeout=15000)
            time.sleep(1.5)
            page.locator(".seg button").nth(2).click(); time.sleep(0.9)
            check("sched_real_initial_list", page.locator(".sched-layout .inset-list li").count() == 2,
                  page.locator(".sched-layout .inset-list li").count())
            page.locator(".sched-layout").get_by_role("button", name="新建…").click(); time.sleep(0.6)
            dlg = page.locator(".dlg-content")
            check("sched_real_new_modal", dlg.count() == 1)
            dlg.locator(".row", has_text="任务名").locator("input").fill(name)
            dlg.get_by_role("button", name="保存").click()
            listed = wait_until(lambda: any(name in x for x in (get_state(base)["widgets"].get("sched_listbox", {}).get("items") or [])), 20)
            check("sched_real_saved_in_config", bool(listed))
            # 保存后可能弹出「已注册但设置没写进去」通知（非阻塞 toast/message），把文本记下来
            msgs = (get_state(base).get("messages") or [])[-8:]
            warn = [m for m in msgs if m.get("kind") in ("showwarning", "showinfo") and "任务" in (m.get("title") or "")]
            rc, out = schtasks("/Query", "/TN", full_tn, "/XML")
            check("sched_real_registered_in_windows", rc == 0 and ("--run-task" in out or "web_app" in out or "python" in out.lower()),
                  "rc=%s len=%s" % (rc, len(out)))
            check("sched_real_registered_with_expected_name", rc == 0 and (name in out),
                  [m.get("title") for m in warn])
            # 后端刷新状态应显示已注册
            page.get_by_role("button", name="刷新状态").click(); time.sleep(1.5)
            items_txt = page.locator(".sched-layout .inset-list").inner_text()
            check("sched_real_list_shows_new_task", name in items_txt, items_txt[:120])
            # 选中新任务 → 删除（后端 askyesno → 前端模态）
            page.locator(".sched-layout .inset-list li", has_text=name).click(); time.sleep(0.6)
            page.locator(".sched-layout").get_by_role("button", name="删除", exact=True).first.click()
            confirmed = wait_until(lambda: page.locator(".dlg-content").count() > 0
                                   and "确定删除" in page.locator(".dlg-content").inner_text(), 8)
            check("sched_real_delete_confirm_modal", bool(confirmed),
                  page.locator(".dlg-content").inner_text()[:60] if confirmed else "")
            if confirmed:
                page.locator(".dlg-content").get_by_role("button", name="是").click()
            deleted_cfg = wait_until(lambda: not any(name in x for x in (get_state(base)["widgets"].get("sched_listbox", {}).get("items") or [])), 20)
            check("sched_real_deleted_from_config", bool(deleted_cfg))
            gone = wait_until(lambda: schtasks("/Query", "/TN", full_tn)[0] != 0, 10)
            check("sched_real_deleted_from_windows", bool(gone))
            # 配置文件只剩 2 条
            cfg = json.load(open(os.path.join(ROOT, ".ftp_transfer_schedules.json"), encoding="utf-8"))
            check("sched_real_schedules_file_clean",
                  len(cfg.get("schedules") or []) == 2 and all(s.get("name") != name for s in cfg.get("schedules") or []),
                  [s.get("name") for s in cfg.get("schedules") or []])
            b.close()
    finally:
        server_fixture.stop_server(proc)
        # 无条件兜底清理，避免任何路径留下系统任务
        schtasks("/Delete", "/TN", full_tn, "/F")

    # 收尾再确认系统里确实没有（防止恰好在删除前后残留）
    rc_after, _ = schtasks("/Query", "/TN", full_tn)
    check("sched_real_no_leftover_task", rc_after != 0, "rc=%s" % rc_after)
    real = [e for e in errors if "favicon" not in e]
    check("sched_real_no_page_errors", len(real) == 0, real[:3])
    fails = [r for r in results if not r[1]]
    print("SUMMARY: %d passed, %d failed" % (len(results) - len(fails), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
