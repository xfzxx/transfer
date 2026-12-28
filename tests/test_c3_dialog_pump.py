# -*- coding: utf-8 -*-
"""C3（pywebview）档：应答式弹框必须在专用泵线程上泵调度器，否则泵线程被
`ev.wait` 堵死、快照与 `/api/invoke` 全部 `call_on_main` 超时（删除任务等确认框
永远不出现，界面报“主循环没有在跑”）。"""

import threading
import time

import web_app
import web_host


def test_ask_dialog_on_c3_pump_thread_keeps_pump_alive():
    root = web_host.WebRoot()
    bridge = web_app.WebBridge(None, root)
    bridge.DIALOG_TIMEOUT_S = 3.0
    out = {}

    def pump_worker():
        root.set_pump_thread()
        out["answer"] = bridge._dialog("askyesno", "删除定时任务", "确定删除？")

    worker = threading.Thread(target=pump_worker, daemon=True)
    worker.start()

    mid = None
    for _ in range(100):
        with bridge._msg_lock:
            if bridge._msgs:
                mid = bridge._msgs[-1]["id"]
                break
        time.sleep(0.02)
    assert mid is not None, "问答记录没有出现"

    # 模拟 HTTP 线程在等待应答期间请求快照：泵线程必须还能执行 call_on_main 投递
    res = {}

    def http_caller():
        res["value"] = bridge.call_on_main(lambda: 42)

    caller = threading.Thread(target=http_caller, daemon=True)
    caller.start()
    caller.join(2.0)
    assert res.get("value") == 42, "泵线程在等应答时被堵死，call_on_main 没能执行"

    bridge.answer_dialog(mid, True)
    worker.join(2.0)
    assert out.get("answer") is True
