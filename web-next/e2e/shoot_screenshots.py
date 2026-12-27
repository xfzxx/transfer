# -*- coding: utf-8 -*-
"""生成 docs/screenshots/ 的 19 张新前端截图（隔离演示数据，不碰真实 data/）。
运行：python web-next/e2e/shoot_screenshots.py
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import demo_data  # noqa: E402
import server_fixture  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

PROJECT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(PROJECT, "docs", "screenshots")
CHROME = os.path.join(PROJECT, "installer", "vendor", "chromium", "chrome.exe")
DIST = os.path.join(PROJECT, "web-next", "dist")


def main():
    os.makedirs(OUT, exist_ok=True)
    demo_data.build()
    proc, base = server_fixture.start_server(8815, env_extra={"TRANSFER_WEB_DIR": DIST})
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True)
            page = b.new_page(viewport={"width": 1280, "height": 800}, device_scale_factor=1)
            page.goto(base, wait_until="domcontentloaded")
            page.wait_for_selector(".topbar", timeout=15000)
            time.sleep(2.0)

            def shot(name, full=True):
                page.screenshot(path=os.path.join(OUT, name), full_page=full)
                print("shot", name, os.path.getsize(os.path.join(OUT, name)))

            def tab(i):
                page.locator(".seg button").nth(i).click()
                time.sleep(0.9)

            def close_modal():
                btn = page.locator(".dlg-content .dlg-head .icon-btn")
                if btn.count():
                    btn.click()
                else:
                    page.locator(".dlg-foot").get_by_role("button", name="取消").last.click()
                time.sleep(0.35)

            # 01 传输页
            shot("01-transfer.png")
            # 02 设置页
            tab(1); shot("02-settings.png")
            # 03 定时任务页（选中第一条任务显示命令预览）
            tab(2); page.locator(".sched-layout .inset-list li").first.click(); time.sleep(0.9); shot("03-schedule.png")
            # 04 同步页初始
            tab(3); time.sleep(0.8); shot("04-sync-initial.png")
            # 05 同步对比后的计划表
            page.get_by_role("button", name="对比").first.click()
            for _ in range(60):
                time.sleep(0.4)
                if page.locator(".ffs-grid-row.ffs-file-row").count() > 0:
                    break
            time.sleep(1.0); shot("05-sync-compare.png")
            # 16 计划行右键菜单
            page.locator(".ffs-grid-row.ffs-file-row").first.click(button="right"); time.sleep(0.5)
            shot("16-sync-row-context-menu.png", full=False)
            page.keyboard.press("Escape"); time.sleep(0.3)
            page.mouse.click(900, 680); time.sleep(0.3)
            # 17 清理备份独有
            page.get_by_role("button", name="清理备份独有…").click(); time.sleep(0.6)
            shot("17-sync-cleanup.png", full=False)
            close_modal()
            # 09 同步任务管理
            page.get_by_role("button", name="管理…").click(); time.sleep(0.6)
            shot("09-sync-job-manager.png", full=False); close_modal()
            # 10 添加目录对
            page.get_by_role("button", name="添加目录对").click(); time.sleep(0.6)
            shot("10-sync-pair-add.png", full=False); close_modal()
            # 19 编辑目录对
            page.locator(".ffs-pair").first.get_by_role("button", name="编辑…").click(); time.sleep(0.7)
            shot("19-sync-pair-edit.png", full=False); close_modal()
            # 11-13 同步设置三页签
            page.get_by_role("button", name="设置…").click(); time.sleep(0.6)
            shot("11-sync-settings-basic.png", full=False)
            page.get_by_role("button", name="过滤", exact=True).click(); time.sleep(0.4)
            shot("12-sync-settings-filter.png", full=False)
            page.get_by_role("button", name="高级", exact=True).click(); time.sleep(0.4)
            shot("13-sync-settings-advanced.png", full=False)
            page.get_by_role("button", name="知道了").click(); time.sleep(0.4)
            # 14 自定义规则
            page.locator("select").filter(has_text="备份（源为准").first.select_option(label="自定义"); time.sleep(0.8)
            page.get_by_role("button", name="规则…").click(); time.sleep(0.6)
            shot("14-sync-custom-rules.png", full=False); close_modal()
            page.locator("select").filter(has_text="自定义").first.select_option(label="备份（源为准，不删备份）"); time.sleep(0.6)

            # 07 FTP 编辑 / 18 新建 FTP（设置页）
            tab(1); time.sleep(0.6)
            page.locator(".profile-layout .inset-list li").first.dblclick(); time.sleep(0.7)
            shot("07-ftp-profile-edit.png", full=False); close_modal()
            page.get_by_role("button", name="新建…").click(); time.sleep(0.6)
            shot("18-ftp-profile-new.png", full=False); close_modal()

            # 08 新建定时任务
            tab(2); time.sleep(0.6)
            page.get_by_role("button", name="新建…").first.click(); time.sleep(0.8)
            shot("08-schedule-new.png", full=False); close_modal()

            # 06 失败清单抽屉（传输页）
            tab(0); time.sleep(0.7)
            page.get_by_role("button", name="失败清单").click(); time.sleep(0.8)
            shot("06-failed-list.png", full=False)
            page.locator(".drawer .icon-btn").click(); time.sleep(0.4)

            # 15 传输完成（真实执行一次演示传输）
            page.get_by_role("button", name="开始传输").click()
            for _ in range(80):
                time.sleep(0.4)
                if "全部完成" in page.locator("pre.log-console").inner_text():
                    break
            time.sleep(0.8); shot("15-transfer-done.png")
            b.close()
    finally:
        server_fixture.stop_server(proc)
    print("done")


if __name__ == "__main__":
    main()
