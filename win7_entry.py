# -*- coding: utf-8 -*-
"""Win7 兼容包入口（Python 3.8 + 封存 Tk 界面，只保留「传输 / 设置 / 定时任务」）。

只用于 Win7 x64 的一次性交付包：把 `config.TRANSFER_ONLY` 置 True 后复用原有 Tk 装配，
不导入 sync_tab / sync_core / sync_native / watchdog / paramiko。
正常 2.8.x 构建入口是 web_app.py，与本文件无关。
"""
import sys

import config

# 必须在 import 业务模块之前置位：app_bootstrapper 按它决定是否 import sync_tab。
config.TRANSFER_ONLY = True
# Python 3.8 只能用 ttkbootstrap 1.11，它没有 bootstrap-light 主题；回到迁移前的 cosmo。
config.C_UI_THEME = "cosmo"

import tkinter as tk                                    # noqa: E402
from tkinter import messagebox                          # noqa: E402

import ui_dnd                                           # noqa: E402
import file_transfer                                    # noqa: E402
import sched_tab                                        # noqa: E402


def main():
    # Windows 计划任务走 `--run-task <任务名>`：沿用原来的无头入口。
    task_name = sched_tab._parse_run_task_arg(sys.argv[1:])
    if task_name is not None:
        sys.exit(file_transfer.run_headless(task_name))
    msg = file_transfer._coupling_error_text()
    if msg:
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("配置错误", msg)
        r.destroy()
        sys.exit(1)
    root = ui_dnd.create_root()
    file_transfer.FileTransferApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
