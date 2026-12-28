# -*- coding: utf-8 -*-
"""计划任务 XML 的 <Command> 带引号时，_same_exe 不能误判为“指向旧位置”。"""

import sched_tab


def test_same_exe_strips_quotes_and_spaces():
    exe = r"D:\Program Files\文件传输工具\文件传输工具.exe"
    assert sched_tab._same_exe(exe, exe)
    assert sched_tab._same_exe('"' + exe + '"', exe)
    assert sched_tab._same_exe("  \"" + exe + "\"  ", exe)
    assert not sched_tab._same_exe(r"C:\Other\文件传输工具.exe", exe)
