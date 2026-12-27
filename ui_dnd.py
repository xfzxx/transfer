# -*- coding: utf-8 -*-
"""可选 Tk 系统拖放（tkinterdnd2）；未安装时安全降级为普通 Tk。"""
import os
import urllib.parse

import tkinter as tk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    DND_AVAILABLE = True
except Exception:                    # noqa: BLE001
    DND_FILES = None
    TkinterDnD = None
    DND_AVAILABLE = False


def create_root():
    if DND_AVAILABLE:
        try:
            return TkinterDnD.Tk()
        except Exception:            # noqa: BLE001
            pass
    return tk.Tk()


def parse_drop_data(widget, data):
    try:
        parts = widget.tk.splitlist(data)
    except Exception:                # noqa: BLE001
        parts = [data]
    out = []
    for p in parts:
        p = str(p).strip()
        if not p:
            continue
        if p.lower().startswith("file://"):
            try:
                u = urllib.parse.urlparse(p)
                p = urllib.parse.unquote(u.path)
                if os.name == "nt" and len(p) > 2 and p[0] == "/" and p[2] == ":":
                    p = p[1:]
            except Exception:        # noqa: BLE001, S112
                continue
        p = p.strip("{}")
        if p:
            out.append(os.path.normpath(p))
    return out


def register_drop(widget, callback):
    if not DND_AVAILABLE or widget is None:
        return False
    try:
        widget.drop_target_register(DND_FILES)
        widget.dnd_bind("<<Drop>>",
                        lambda event: callback(parse_drop_data(widget, event.data)))
        return True
    except Exception:                # noqa: BLE001
        return False
