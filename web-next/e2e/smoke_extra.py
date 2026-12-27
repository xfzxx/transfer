# -*- coding: utf-8 -*-
"""补充冒烟：拖放 / 缩略图 / 双向冲突选择 / 清理备份独有 / picker 回退 / 传输 KPI。

运行：python web-next/e2e/smoke_extra.py
全部基于隔离演示数据（D:\\AI\\99-temp\\shot-data），不碰真实 data/。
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


def post_json(base, path, payload):
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(req, timeout=10).read().decode())


def invoke(base, payload):
    return post_json(base, "api/invoke", payload)


def get_json(base, path):
    return json.loads(urllib.request.urlopen(base + path, timeout=10).read().decode())


def wait_until(fn, timeout=15.0, step=0.25):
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
    out_dir = r"D:\AI\99-temp\shot-out-extra"
    in_dir = r"D:\AI\99-temp\shot-in-extra"
    shutil.rmtree(out_dir, ignore_errors=True)
    shutil.rmtree(in_dir, ignore_errors=True)
    os.makedirs(in_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    for i in range(3):
        with open(os.path.join(in_dir, "kpi-%d.dcm" % i), "wb") as f:
            f.write((b"kpi-test-%d-" % i) * 60000)

    proc, base = server_fixture.start_server(8818, env_extra={"TRANSFER_WEB_DIR": DIST})
    results = []
    errors = []

    def check(name, cond, extra=""):
        results.append((name, bool(cond), extra))
        print(("PASS " if cond else "FAIL ") + name + (" | " + str(extra) if extra else ""))

    def tab(page, i):
        page.locator(".seg button").nth(i).click()
        time.sleep(0.8)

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

            # ============ 1. 拖放：源列表（text/uri-list）============
            drop_path = os.path.join(DEMO, "pacs-export", "README.txt").replace("\\", "/")
            page.evaluate(
                """(p) => {
                  const el = document.querySelector('.transfer-grid .inset-list');
                  const dt = new DataTransfer();
                  dt.setData('text/uri-list', 'file:///' + p);
                  dt.setData('text/plain', p);
                  el.dispatchEvent(new DragEvent('dragover', {bubbles: true, cancelable: true, dataTransfer: dt}));
                  el.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: dt}));
                }""",
                drop_path,
            )
            ok = wait_until(lambda: len(get_state(base).get("source_list") or []) == 3, 8)
            check("extra_drop_source_uri_list", bool(ok), get_state(base).get("source_list"))
            # 移除刚拖入的源
            if ok:
                src_items = page.locator(".transfer-grid .inset-list").first.locator("li")
                src_items.last.click(); time.sleep(0.4)
                page.get_by_role("button", name="移除").click(); time.sleep(0.6)
            check("extra_drop_source_cleanup", len(get_state(base).get("source_list") or []) == 2)

            # ============ 2. 拖放：目录对表单输入框（text/plain）============
            tab(page, 3)
            page.get_by_role("button", name="添加目录对").click(); time.sleep(0.6)
            left_inp = page.locator(".dlg-content .card", has_text="左（源）").locator("input").first
            drop_txt = os.path.join(DEMO, "ct-raw")
            left_inp.evaluate(
                """(el, txt) => {
                  const dt = new DataTransfer();
                  dt.setData('text/plain', txt);
                  el.dispatchEvent(new DragEvent('dragover', {bubbles: true, cancelable: true, dataTransfer: dt}));
                  el.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: dt}));
                }""",
                drop_txt,
            )
            time.sleep(0.4)
            check("extra_drop_pair_input_text", left_inp.input_value() == drop_txt, left_inp.input_value())
            page.locator(".dlg-content").get_by_role("button", name="取消").click(); time.sleep(0.3)

            # ============ 3. 同步对比 + 缩略图 ============
            page.get_by_role("button", name="对比").first.click()
            for _ in range(80):
                time.sleep(0.35)
                if page.locator(".ffs-grid-row.ffs-file-row").count() > 0:
                    break
            page.locator("input[placeholder='搜索文件名…']").fill("preview.png"); time.sleep(0.6)
            thumb_ok = wait_until(lambda: page.locator("img.ffs-thumb").count() > 0
                                  and page.evaluate("() => Array.from(document.querySelectorAll('img.ffs-thumb')).some(i => i.complete && i.naturalWidth > 0)"), 8)
            img_src = page.locator("img.ffs-thumb").first.get_attribute("src") if page.locator("img.ffs-thumb").count() else ""
            check("extra_sync_thumbnail_loaded", bool(thumb_ok), img_src)
            if img_src:
                try:
                    r = urllib.request.urlopen(base.rstrip("/") + img_src.replace(" ", "%20"), timeout=5)
                    ct = r.headers.get("Content-Type", "")
                    blob = r.read()
                    check("extra_thumb_endpoint_200_png", r.status == 200 and "image/png" in ct and len(blob) > 50,
                          "%s %d bytes" % (ct, len(blob)))
                except Exception as e:
                    check("extra_thumb_endpoint_200_png", False, e)
            page.locator("input[placeholder='搜索文件名…']").fill("photo.jpg"); time.sleep(0.6)
            jpg_ok = wait_until(lambda: page.locator("img.ffs-thumb").count() > 0
                                and page.evaluate("() => Array.from(document.querySelectorAll('img.ffs-thumb')).some(i => i.complete && i.naturalWidth > 0)"), 8)
            check("extra_thumb_jpg_loaded", bool(jpg_ok))
            page.locator("input[placeholder='搜索文件名…']").fill(""); time.sleep(0.5)

            # ============ 4. 清理备份独有文件（真实删除右端独有）============
            right_only = os.path.join(DEMO, "backup-nas", "study-004", "image-099.dcm")
            cleanup_btn = page.get_by_role("button", name="清理备份独有…")
            check("extra_cleanup_available", os.path.exists(right_only) and cleanup_btn.is_enabled(),
                  "exists=%s enabled=%s" % (os.path.exists(right_only), cleanup_btn.is_enabled()))
            cleanup_btn.click(); time.sleep(0.6)
            modal_txt = page.locator(".dlg-content").inner_text() if page.locator(".dlg-content").count() else ""
            has_item = "study-004/image-099.dcm" in modal_txt.replace("\\", "/")
            check("extra_cleanup_modal_lists_item", has_item, modal_txt[:80])
            page.locator(".dlg-content").get_by_role("button", name="清理选中").click()
            gone = wait_until(lambda: not os.path.exists(right_only), 20)
            check("extra_cleanup_deleted_right_only", bool(gone))
            # 等清理任务彻底收尾（can_edit 恢复）再切任务，否则下拉框还是 disabled
            wait_until(lambda: get_state(base)["sync"].get("can_edit"), 15)
            check("extra_cleanup_left_intact", os.path.exists(os.path.join(DEMO, "pacs-export", "study-004")) is False
                  and os.path.exists(os.path.join(DEMO, "pacs-export", "README.txt")))

            # ============ 5. 双向冲突人工选择 ============
            page.locator("select.ffs-jobselect").select_option("j-demo00000002")
            switched = wait_until(lambda: get_state(base)["sync"].get("active_job") == "j-demo00000002", 8)
            check("extra_switch_two_way_job", bool(switched), get_state(base)["sync"].get("active_job"))
            # 等 can_compare
            wait_until(lambda: get_state(base)["sync"].get("can_compare"), 8)
            time.sleep(0.4)
            page.get_by_role("button", name="对比").first.click()
            for _ in range(80):
                time.sleep(0.35)
                if page.locator(".ffs-grid-row.ffs-file-row").count() > 0:
                    break
            page.locator("input[placeholder='搜索文件名…']").fill("conflict-case.dcm"); time.sleep(0.7)
            row = page.locator(".ffs-grid-row.ffs-file-row", has_text="conflict-case.dcm").first
            row_has_select = row.locator("select").count() > 0 if row.count() else False
            check("extra_two_way_conflict_resolvable_ui", row_has_select)
            if row_has_select:
                row.locator("select").select_option("l2r")
                chosen = wait_until(lambda: any(
                    "conflict-case.dcm" in str(r.get("rel", "")) and r.get("choice") == "l2r"
                    for r in (get_json(base, "api/sync/plan?offset=0&limit=200&category=conflict").get("rows") or [])
                ), 8)
                check("extra_conflict_choice_backend_applied", bool(chosen))
                # 改回跳过，避免影响后续（演示数据反正会重置）
                row = page.locator(".ffs-grid-row.ffs-file-row", has_text="conflict-case.dcm").first
                row.locator("select").select_option("skip"); time.sleep(0.7)
            page.locator("input[placeholder='搜索文件名…']").fill(""); time.sleep(0.4)

            # ============ 6. picker 回退弹窗（拦截 /api/pick 返回失败）============
            page.route("**/api/pick", lambda route: route.fulfill(
                status=200, content_type="application/json", body='{"ok": false, "error": "native disabled"}'))
            tab(page, 0)
            dest_card = page.locator("section.card", has_text="目标文件夹").first
            dest_card.get_by_role("button", name="浏览…").first.click()
            modal = page.locator(".dlg-content")
            ok_modal = wait_until(lambda: modal.count() > 0 and "选择目标文件夹" in modal.inner_text(), 6)
            check("extra_picker_fallback_opens", bool(ok_modal), modal.inner_text()[:40] if modal.count() else "")
            if ok_modal:
                old_dest = get_state(base)["vars"].get("dest_path")
                modal.locator("li", has_text="study-001").first.click(); time.sleep(0.7)
                path_val = modal.locator("input.grow").input_value()
                check("extra_picker_fallback_navigates", path_val.replace("/", "\\").endswith("\\study-001"), path_val)
                modal.get_by_role("button", name="选择当前目录").click(); time.sleep(0.8)
                new_dest = get_state(base)["vars"].get("dest_path")
                check("extra_picker_fallback_sets_var", new_dest.replace("/", "\\").endswith("\\study-001"), new_dest)
                invoke(base, {"action": "set_var", "target": "dest_path", "value": old_dest}); time.sleep(0.4)
            page.unroute("**/api/pick")

            # ============ 7. 传输运行 + KPI 卡片 ============
            # 用隔离的 3 个小文件做一次真实复制（源列表换成 in_dir，目标 out_dir）
            st = get_state(base)
            n_src = len(st.get("source_list") or [])
            invoke(base, {"action": "select_list", "target": "source_listbox", "indices": list(range(n_src))})
            invoke(base, {"action": "semantic", "name": "remove_source", "payload": {}}); time.sleep(0.5)
            invoke(base, {"action": "semantic", "name": "add_source_text", "payload": {"path": in_dir}}); time.sleep(0.5)
            invoke(base, {"action": "set_var", "target": "dest_path", "value": out_dir}); time.sleep(0.3)
            invoke(base, {"action": "set_var", "target": "file_filter", "value": ""}); time.sleep(0.3)
            invoke(base, {"action": "set_var", "target": "transfer_mode", "value": "copy"}); time.sleep(0.3)
            wait_until(lambda: get_state(base)["vars"].get("dest_path") == out_dir, 5)
            time.sleep(0.3)
            page.get_by_role("button", name="开始传输").click()
            done = wait_until(lambda: ("全部完成" in (get_state(base)["widgets"].get("log_text", {}).get("text") or "")) or ("传输完成：" in (get_state(base)["widgets"].get("log_text", {}).get("text") or "")), 25)
            time.sleep(1.2)
            kpi_txt = page.locator(".kpi-grid").inner_text()
            copied = get_state(base)["widgets"]["progress"]["opts"].get("value")
            check("extra_transfer_real_copy_done", bool(done) and len(os.listdir(out_dir)) == 3,
                  "out=%s value=%s" % (os.listdir(out_dir), copied))
            kpi_flat = kpi_txt.replace("\n", " ")
            check("extra_kpi_total_files", "总文件数 3" in kpi_flat and "已复制 3" in kpi_flat, kpi_flat[:200])
            check("extra_kpi_failed_card", "失败" in kpi_txt and "—" not in kpi_txt.split("失败")[1][:6], kpi_txt.replace("\n", " ")[:200])
            check("extra_kpi_speed_and_eta_cards", "速度" in kpi_txt and "剩余时间" in kpi_txt and "总大小" in kpi_txt)
            b.close()
    finally:
        server_fixture.stop_server(proc)
        shutil.rmtree(out_dir, ignore_errors=True)
        shutil.rmtree(in_dir, ignore_errors=True)

    real_errors = [e for e in errors if "favicon" not in e and "image" not in e.lower()]
    check("extra_no_page_errors", len(real_errors) == 0, real_errors[:4])
    fails = [r for r in results if not r[1]]
    print("SUMMARY: %d passed, %d failed" % (len(results) - len(fails), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
