# -*- coding: utf-8 -*-
"""启动带隔离演示数据的后端（--c4 --no-browser），返回 (proc, base_url)；供冒烟脚本复用。"""
import os
import subprocess
import sys
import time
import urllib.request

PROJECT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY = sys.executable
SHOT_DATA = r"D:\AI\99-temp\shot-data"


def start_server(port=8790, env_extra=None, log_path=None, wait_s=30):
    env = dict(os.environ)
    env["FTP_TRANSFER_DATA_DIR"] = SHOT_DATA
    if env_extra:
        env.update(env_extra)
    log = open(log_path or os.path.join(SHOT_DATA, "server-%d.log" % port), "w",
              encoding="utf-8") if os.path.isdir(SHOT_DATA) else subprocess.DEVNULL
    proc = subprocess.Popen([PY, "web_app.py", "--c4", "--port", str(port), "--no-browser"],
                            cwd=PROJECT, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = "http://127.0.0.1:%d/" % port
    for _ in range(int(wait_s * 2)):
        time.sleep(0.5)
        try:
            with urllib.request.urlopen(base + "api/ping", timeout=1) as r:
                if b"transfer" in r.read():
                    return proc, base
        except Exception:
            if proc.poll() is not None:
                raise RuntimeError("server exited early rc=%s" % proc.returncode)
    proc.kill()
    raise RuntimeError("server start timeout")


def stop_server(proc):
    try:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       capture_output=True, timeout=20)
    except Exception:
        pass
