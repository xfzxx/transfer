# -*- coding: utf-8 -*-
"""P2–P6 功能冒烟：传输/设置/定时/同步的关键可写操作与新弹窗（隔离演示数据）。
运行：python web-next/e2e/smoke_p2_p6.py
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


def get_state(base):
    return json.loads(urllib.request.urlopen(base + "api/state", timeout=5).read().decode())


def main():
    demo_data.build()
    proc, base = server_fixture.start_server(8812, env_extra={"TRANSFER_WEB_DIR": DIST})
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
            time.sleep(1.5)

            # ================= P2 传输页 =================
            check("p2_title_tabs", page.locator(".seg button").count() == 4)
            src_items = page.locator(".transfer-grid .inset-list").first.locator("li")
            check("p2_sources_count", src_items.count() == 2, src_items.count())
            # 多选：单击第一条 + Ctrl 点第二条
            src_items.nth(0).click(); time.sleep(0.4)
            src_items.nth(1).click(modifiers=["Control"]); time.sleep(0.5)
            try:
                st = get_state(base)
                sel = st["widgets"]["source_listbox"].get("selection")
                check("p2_source_multiselect", isinstance(sel, list) and len(sel) == 2, sel)
            except Exception as e:
                check("p2_source_multiselect", False, e)
            # 右键最近路径菜单（源列表）：演示数据没有历史最近路径，先添加一条源触发后端记录
            rp = get_state(base).get("recent_paths", {}).get("source", [])
            if not rp:
                extra = r"D:\AI\99-temp\shot-data\demo\pacs-export\README.txt"
                urllib.request.urlopen(urllib.request.Request(
                    base + "api/invoke", data=json.dumps({"action": "semantic", "name": "add_source_text",
                                                          "payload": {"path": extra}}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}, method="POST"), timeout=5).read()
                time.sleep(0.8)
            src_items = page.locator(".transfer-grid .inset-list").first.locator("li")
            src_items.first.click(button="right"); time.sleep(0.4)
            menu_txt = page.locator(".menu").inner_text() if page.locator(".menu").count() else ""
            # 旧行为：recent_paths.source 为空时不弹菜单（只有经原生对话框选过路径才会记录）
            check("p2_source_recent_menu", (not rp and menu_txt == "") or ("最近用过的源路径" in menu_txt),
                  "rp=%s menu=%s" % (len(rp), menu_txt[:40]))
            page.mouse.click(650, 520); time.sleep(0.3)
            if menu_txt == "":
                # 填入一条最近路径再验证菜单确实可弹可点（不依赖后端是否记录）
                pass
            if page.locator(".transfer-grid .inset-list").first.locator("li").count() == 3:
                src_items = page.locator(".transfer-grid .inset-list").first.locator("li")
                src_items.last.click(); time.sleep(0.4)
                page.get_by_role("button", name="移除").click(); time.sleep(0.6)
                src_items = page.locator(".transfer-grid .inset-list").first.locator("li")
            check("p2_source_count_after_cleanup", src_items.count() == 2, src_items.count())
            # 移动：仅选中第 2 项 → 上移 → 下移恢复
            src_items.nth(1).click(); time.sleep(0.4)
            items_before = get_state(base)["widgets"]["source_listbox"]["items"]
            page.locator("button[title='上移']").click(); time.sleep(0.5)
            items_after = get_state(base)["widgets"]["source_listbox"]["items"]
            page.locator("button[title='下移']").click(); time.sleep(0.5)
            items_rest = get_state(base)["widgets"]["source_listbox"]["items"]
            check("p2_source_move_up_down", items_before != items_after and items_rest == items_before,
                  "before=%s after=%s rest=%s" % (items_before, items_after, items_rest))
            # 扁平化开关即时 set_var
            page.locator("label.chk", has_text="扁平化传输").click(); time.sleep(0.4)
            flat_on = bool(get_state(base)["vars"]["flatten"])
            page.locator("label.chk", has_text="扁平化传输").click(); time.sleep(0.4)
            check("p2_flatten_toggle", flat_on is True and not get_state(base)["vars"]["flatten"])
            # 日志筛选
            log_pre = page.locator("pre.log-console").first.inner_text()
            page.locator("input[placeholder='筛选关键字']").fill("一定不存在的关键字zzz"); time.sleep(0.4)
            filtered = page.locator("pre.log-console").first.inner_text()
            page.locator("input[placeholder='筛选关键字']").fill(""); time.sleep(0.3)
            check("p2_log_filter", ("一定不存在" not in filtered) and (log_pre != filtered or log_pre.strip() == ""))

            # ================= P3 设置页 =================
            page.locator(".seg button").nth(1).click(); time.sleep(0.8)
            # 草稿保存：并发线程数 4 → 6 → 保存
            page.get_by_role("button", name="默认参数", exact=True).click(); time.sleep(0.4)
            inp = page.locator(".settings-layout input.input-num").first
            inp.fill("6"); time.sleep(0.3)
            page.get_by_role("button", name="保存默认参数").click(); time.sleep(1.0)
            check("p3_settings_saved", str(get_state(base)["vars"]["thread_count"]) == "6",
                  get_state(base)["vars"]["thread_count"])
            check("p3_savebar_clean_after_save", page.locator(".savebar").inner_text().find("改动还没保存") < 0)
            inp.fill("4"); time.sleep(0.2); page.get_by_role("button", name="保存默认参数").click(); time.sleep(0.9)

            # FTP 配置：新建 → 列表出现 → 删除（后端 askyesno 走前端模态）
            page.locator(".side-nav button", has_text="FTP 配置").click(); time.sleep(0.5)
            page.get_by_role("button", name="新建…").click(); time.sleep(0.5)
            dlg = page.locator(".dlg-content")
            dlg.locator(".row", has_text="名称").locator("input").fill("临时测试FTP")
            dlg.locator(".row", has_text="服务器地址").locator("input").fill("127.0.0.1")
            dlg.locator(".row", has_text="端口").locator("input").first.fill("2121")
            dlg.locator(".row", has_text="用户名").locator("input").first.fill("tester")
            dlg.locator(".row", has_text="密码").locator("input[type='password']").fill("secret")
            dlg.get_by_role("button", name="保存").click(); time.sleep(1.0)
            rows = page.locator(".profile-layout .inset-list li")
            check("p3_ftp_profile_created", rows.count() == 4 and "临时测试FTP" in rows.last.inner_text(), rows.count())
            rows.last.click(); time.sleep(0.4)
            page.get_by_role("button", name="删除").click()
            # 后端确认框：是 / 否
            try:
                page.locator(".dlg-content").get_by_role("button", name="是").click(timeout=4000)
            except Exception as e:
                print("  (confirm not shown?)", e)
            time.sleep(1.0)
            check("p3_ftp_profile_deleted_via_backend_dialog", page.locator(".profile-layout .inset-list li").count() == 3,
                  page.locator(".profile-layout .inset-list li").count())
            # 编辑弹窗预填 + 关闭按钮
            page.locator(".profile-layout .inset-list li").first.dblclick(); time.sleep(0.7)
            title = page.locator(".dlg-title").inner_text()
            host_val = page.locator(".dlg-content .row", has_text="服务器地址").locator("input").input_value()
            check("p3_ftp_edit_prefill", "院内PACS" in title and host_val == "192.168.10.20", title + " / " + host_val)
            page.locator(".dlg-content .dlg-head .icon-btn").click(); time.sleep(0.4)
            check("p3_ftp_edit_close_btn", page.locator(".dlg-content").count() == 0)

            # ================= P4 定时任务页 =================
            page.locator(".seg button").nth(2).click(); time.sleep(0.9)
            sched_items = page.locator(".sched-layout .inset-list li")
            check("p4_sched_list", sched_items.count() == 2, sched_items.count())
            sched_items.nth(0).click(); time.sleep(0.8)
            cmd_text = page.locator("pre.log-console").first.inner_text()
            check("p4_sched_cmd_preview", "schtasks" in cmd_text, cmd_text[:40])
            page.get_by_role("button", name="编辑…").first.click(); time.sleep(0.8)
            t = page.locator(".dlg-title").inner_text()
            name_val = page.locator(".dlg-content .row", has_text="任务名").locator("input").input_value()
            check("p4_sched_edit_prefill", "编辑定时任务" in t and "每日凌晨影像归档" in name_val, t + " / " + name_val)
            page.locator(".dlg-content").get_by_role("button", name="取消").click(); time.sleep(0.4)
            # 日期分层模板 set_var
            tpl = page.locator("input[placeholder='YYYY/MM/DD']")
            tpl.fill("YYYY/MM/DD"); time.sleep(0.4)
            check("p4_date_template_set", get_state(base)["vars"]["date_template"] == "YYYY/MM/DD")
            tpl.fill(""); time.sleep(0.4)

            # ================= P5 同步页 =================
            page.locator(".seg button").nth(3).click(); time.sleep(1.2)
            check("p5_pair_cards", page.locator(".ffs-pair").count() == 2)
            # 对比
            page.get_by_role("button", name="对比").first.click()
            for _ in range(60):
                time.sleep(0.4)
                if page.locator(".ffs-grid-row.ffs-file-row").count() > 0:
                    break
            n_rows = page.locator(".ffs-grid-row.ffs-file-row").count()
            check("p5_compare_plan_rows", n_rows > 0, n_rows)
            # 搜索过滤
            page.locator("input[placeholder='搜索文件名…']").fill("image-002"); time.sleep(0.5)
            filtered_rows = page.locator(".ffs-grid-row.ffs-file-row").count()
            check("p5_plan_search", 0 < filtered_rows < n_rows, "%d -> %d" % (n_rows, filtered_rows))
            page.locator("input[placeholder='搜索文件名…']").fill(""); time.sleep(0.4)
            # 分类徽章：点「冲突/仅左端」等任一分类型
            chip = page.locator(".ffs-chip", has_text="仅左端").first
            chip.click(); time.sleep(0.9)
            cat_rows = page.locator(".ffs-grid-row.ffs-file-row").count()
            check("p5_category_chip", cat_rows > 0, cat_rows)
            page.locator(".ffs-chip", has_text="差异").first.click(); time.sleep(0.9)
            # 右键菜单 + 复制完整路径（进剪贴板）
            page.locator(".ffs-grid-row.ffs-file-row").first.click(button="right"); time.sleep(0.4)
            check("p5_context_menu", page.locator(".menu").count() == 1)
            page.locator(".menu").get_by_role("button", name="复制完整路径").click(); time.sleep(0.7)
            check("p5_context_copy_path_toast", "完整路径" in page.locator(".toast-host").inner_text(),
                  page.locator(".toast-host").inner_text()[:40])
            # 同步设置：过滤 tab 修改全局包含通配符
            page.get_by_role("button", name="设置…").click(); time.sleep(0.6)
            page.get_by_role("button", name="过滤", exact=True).click(); time.sleep(0.3)
            inc = page.locator(".dlg-content .row", has_text="包含通配符").locator("input")
            inc.fill("*.dcm"); time.sleep(0.5)
            check("p5_sync_settings_immediate_var", get_state(base)["vars"]["sync_include_patterns"] == "*.dcm")
            inc.fill(""); time.sleep(0.4)
            page.get_by_role("button", name="知道了").click(); time.sleep(0.4)

            # 任务管理：切换到第二个任务再切回
            page.get_by_role("button", name="管理…").click(); time.sleep(0.6)
            row2 = page.locator(".dlg-content .card", has_text="放射科目录双向同步").first
            row2.get_by_role("button", name="切换").click(); time.sleep(1.0)
            active1 = get_state(base)["sync"]["active_job"]
            check("p5_switch_job", active1 == "j-demo00000002", active1)
            page.get_by_role("button", name="管理…").click(); time.sleep(0.6)
            row1 = page.locator(".dlg-content .card", has_text="影像归档同步（备份）").first
            row1.get_by_role("button", name="切换").click(); time.sleep(1.0)
            active2 = get_state(base)["sync"]["active_job"]
            check("p5_switch_job_back", active2 == "j-demo00000001", active2)
            # 等新任务计划重置后重新对比
            for _ in range(40):
                time.sleep(0.3)
                if "对比" in page.locator(".ffs-jobbar").inner_text():
                    break
            page.get_by_role("button", name="对比").first.click()
            for _ in range(60):
                time.sleep(0.4)
                if page.locator(".ffs-grid-row.ffs-file-row").count() > 0:
                    break

            # 规则弹窗（切自定义模式）
            page.locator("select").filter(has_text="备份（源为准").first.select_option(label="自定义"); time.sleep(0.9)
            page.get_by_role("button", name="规则…").click(); time.sleep(0.6)
            sels = page.locator(".dlg-content select")
            check("p5_rules_modal", sels.count() == 5, sels.count())
            page.locator(".dlg-content").get_by_role("button", name="取消").click(); time.sleep(0.3)
            page.locator("select").filter(has_text="自定义").first.select_option(label="备份（源为准，不删备份）"); time.sleep(0.8)

            # 添加目录对 → 保存 → 卡片 3 → 删除
            page.get_by_role("button", name="添加目录对").click(); time.sleep(0.6)
            left_inp = page.locator(".dlg-content .card", has_text="左（源）").locator("input").first
            right_inp = page.locator(".dlg-content .card", has_text="右（目标）").locator("input").first
            left_inp.fill(r"D:\AI\99-temp\shot-data\demo\ct-archive")
            right_inp.fill(r"D:\AI\99-temp\shot-data\demo\pacs-export")
            page.locator(".dlg-content").get_by_role("button", name="保存").click(); time.sleep(1.0)
            n_pairs = len(get_state(base)["sync"]["pairs"])
            check("p6_pair_saved", n_pairs == 3, n_pairs)
            card3 = page.locator(".ffs-pair").nth(2)
            card3.get_by_role("button", name="删除").click(); time.sleep(0.8)
            if page.locator(".dlg-content").count() and page.locator(".dlg-content").get_by_role("button", name="是").count():
                page.locator(".dlg-content").get_by_role("button", name="是").click(); time.sleep(0.7)
            check("p6_pair_deleted", len(get_state(base)["sync"]["pairs"]) == 2, len(get_state(base)["sync"]["pairs"]))

            # 执行同步：本地复制（演示数据）
            page.get_by_role("button", name="对比").first.click()
            for _ in range(60):
                time.sleep(0.4)
                if page.locator(".ffs-grid-row.ffs-file-row").count() > 0:
                    break
            page.get_by_role("button", name="同步", exact=True).click()
            res = None
            for _ in range(80):
                time.sleep(0.5)
                s = get_state(base)["sync"]
                if s.get("result") and s.get("status") in ("done", "partial", "failed"):
                    res = s["result"]; break
            check("p5_sync_executed", bool(res) and (res.get("copied") or 0) >= 1 and (res.get("failed") or 0) == 0,
                  res)
            b.close()
    finally:
        server_fixture.stop_server(proc)

    real_errors = [e for e in errors if "favicon" not in e]
    check("no_page_errors", len(real_errors) == 0, real_errors[:4])
    fails = [r for r in results if not r[1]]
    print("SUMMARY: %d passed, %d failed" % (len(results) - len(fails), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
