# -*- coding: utf-8 -*-
r"""「同步」页（Tk 侧，L6）—— FreeFileSync 式同步的界面与后台线程调度。

引擎在 sync_core.py（同步方法）；这里只做：
  * 变量/控件（Web 档由 web_kit 换成替身，快照里带 public_state()）；
  * 点「对比」「开始同步」「停止」时起后台线程、轮询状态、写日志/计划表；
  * 目录对的新增/编辑/删除（Tk 用模态对话框；Web 走 web_app._semantic → save_pair）。

与现有页同一套纪律：控件一次建好永不销毁；数据都在引擎里，本类只做展示与调用。
"""

import collections
import csv
import os
import subprocess
import threading
import time
import traceback

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import ttkbootstrap

import config
import notify_win
import run_history
import state_db
import sync_core
import sync_realtime
import sync_rules as R
import ui_dialogs
import ui_dnd

_VARIANT_LABELS = [config.SYNC_VARIANT_LABELS[v] for v in R.SUPPORTED_VARIANTS]
_COMPARE_LABELS = [config.SYNC_COMPARE_LABELS[c] for c in config.SYNC_COMPARE_MODES]
_LABEL_TO_VARIANT = {v: k for k, v in config.SYNC_VARIANT_LABELS.items()}
_LABEL_TO_COMPARE = {v: k for k, v in config.SYNC_COMPARE_LABELS.items()}
_VERSION_NAMING_LABELS = [
    config.SYNC_VERSION_NAMING_LABELS[v] for v in config.SYNC_VERSION_NAMINGS]
_LABEL_TO_VERSION_NAMING = {
    v: k for k, v in config.SYNC_VERSION_NAMING_LABELS.items()}
_DELETE_MODE_LABELS = [
    config.SYNC_DELETE_MODE_LABELS[v] for v in config.SYNC_DELETE_MODES]
_LABEL_TO_DELETE_MODE = {
    v: k for k, v in config.SYNC_DELETE_MODE_LABELS.items()}
_SYMLINK_MODE_LABELS = [
    config.SYNC_SYMLINK_MODE_LABELS[v] for v in config.SYNC_SYMLINK_MODES]
_LABEL_TO_SYMLINK_MODE = {
    v: k for k, v in config.SYNC_SYMLINK_MODE_LABELS.items()}
_TICK_MS = 250
_MAX_LOG_LINES = 500
_TK_SORT_VALUES = ["名称 ↑", "名称 ↓", "左侧大小 ↑", "左侧大小 ↓",
                   "右侧大小 ↑", "右侧大小 ↓", "状态 ↑", "状态 ↓"]
_TK_SORT_KEYS = {"名称": "name", "左侧大小": "left",
                 "右侧大小": "right", "状态": "status"}
_TK_ACT_COLORS = {
    "equal": "#8a94a0", "new": "#23721a", "update": "#1c5fb8",
    "delete": "#a52b27", "conflict": "#a0520a", "manual": "#a0520a",
    "rename": "#6b21a8", "skip": "#7e8081",
}


def _tk_act_meta(d):
    """(图标, 颜色类) —— 与 Web 端的 syncActMeta 同一条判断。"""
    if d.get("category") == "equal":
        return "＝", "equal"
    act = d.get("action")
    if act in ("copy_l2r", "copy_r2l"):
        if d.get("category") in ("left_newer", "right_newer"):
            return "↑", "update"
        return "＋", "new"
    if act == "copy_dated_l2r":
        return "↻", "update"
    if act in ("delete_l", "delete_r"):
        return "✕", "delete"
    if act == "manual":
        return "!", "manual"
    if act == "keep_both":
        return "⇄", "conflict"
    if act in ("rename_r", "rename_l"):
        return "↪", "rename"
    if act == "none" and d.get("category") == "equal":
        return "＝", "equal"
    return "·", "skip"


def _fmt_size(n):
    try:
        v = int(n)
    except Exception:
        return str(n)
    if v < 1024:
        return "%d B" % v
    if v < 1024 * 1024:
        return "%.1f KB" % (v / 1024.0)
    if v < 1024 * 1024 * 1024:
        return "%.1f MB" % (v / 1048576.0)
    return "%.2f GB" % (v / 1073741824.0)


class SyncTab(object):
    def __init__(self, host, root, db):
        self._host = host
        self.root = root
        self._db = db
        self._doc = config.load_sync_jobs()
        job = self._active_job()
        self._lock = threading.Lock()
        self._log_lock = threading.Lock()
        self._log_lines = collections.deque(maxlen=_MAX_LOG_LINES)
        self._log_version = 0
        self._log_shown_version = -1
        self._run_log = None
        self._status = "idle"
        self._message = "先选好目录对，点「对比」看计划。"
        self._plan = None
        self._plan_valid = False
        self._cleanup_list = []
        self._result = None
        self._progress = {}
        self._worker = None
        self._stop_event = None
        self._shown_plan = None
        self._shown_status = None
        self._shown_plan_rev = -1
        self._page_rows = []
        self._page_offset = 0
        self._page_size = 200
        self._page_category = ""
        self._built = False
        self._realtime_watcher = None
        self._realtime_thread = None
        self._realtime_event = threading.Event()
        self._realtime_job = None
        self._realtime_profiles = None
        self._realtime_retry = 0
        self._realtime_timeout = 10

        # ---- 变量（名字与 web/index.html 的 data-var 逐字一致）----
        self.sync_variant = tk.StringVar(
            value=config.SYNC_VARIANT_LABELS.get(job.get("variant"),
                                                 _VARIANT_LABELS[0]))
        self.sync_compare = tk.StringVar(
            value=config.SYNC_COMPARE_LABELS.get(job.get("compare"),
                                                 _COMPARE_LABELS[0]))
        self.sync_tolerance = tk.IntVar(value=int(job.get("mtime_tolerance_s", 2)))
        self.sync_threads = tk.IntVar(value=int(job.get("threads", 2)))
        self.sync_allow_delete = tk.BooleanVar(value=bool(job.get("allow_delete")))
        self.sync_empty_dirs = tk.BooleanVar(value=bool(job.get("sync_empty_dirs", True)))
        self.sync_file_filter = tk.StringVar(value=job.get("file_filter", ""))
        self.sync_include_patterns = tk.StringVar(
            value=job.get("include_patterns", ""))
        self.sync_exclude_patterns = tk.StringVar(
            value=job.get("exclude_patterns", ""))
        self.sync_min_size_kb = tk.IntVar(value=int(job.get("min_size_kb", 0) or 0))
        self.sync_max_size_kb = tk.IntVar(value=int(job.get("max_size_kb", 0) or 0))
        self.sync_min_age_days = tk.IntVar(value=int(job.get("min_age_days", 0) or 0))
        self.sync_max_age_days = tk.IntVar(value=int(job.get("max_age_days", 0) or 0))
        self.sync_version_keep_days = tk.IntVar(
            value=int(job.get("version_keep_days", 30) or 0))
        self.sync_version_keep_max = tk.IntVar(
            value=int(job.get("version_keep_max", 0) or 0))
        self.sync_version_keep_min = tk.IntVar(
            value=int(job.get("version_keep_min", 0) or 0))
        self.sync_version_naming = tk.StringVar(
            value=config.SYNC_VERSION_NAMING_LABELS.get(
                job.get("version_naming", "time_folder"),
                _VERSION_NAMING_LABELS[0]))
        self.sync_delete_mode = tk.StringVar(
            value=config.SYNC_DELETE_MODE_LABELS.get(
                job.get("delete_mode", "version"), _DELETE_MODE_LABELS[0]))
        self.sync_verify_copied_files = tk.BooleanVar(
            value=bool(job.get("verify_copied_files", False)))
        self.sync_detect_moves = tk.BooleanVar(
            value=bool(job.get("detect_moves", False)))
        self.sync_symlink_mode = tk.StringVar(
            value=config.SYNC_SYMLINK_MODE_LABELS.get(
                job.get("symlink_mode", "skip"), _SYMLINK_MODE_LABELS[0]))
        self.sync_background_priority = tk.BooleanVar(
            value=bool(job.get("background_priority", False)))
        self.sync_version_dir = tk.StringVar(
            value=job.get("version_dir", config.SYNC_VERSION_DIR))
        self.sync_cancel_on_error = tk.BooleanVar(
            value=bool(job.get("cancel_on_error", False)))
        self.sync_lock_directories = tk.BooleanVar(
            value=bool(job.get("lock_directories", False)))
        self.sync_custom_use_changes = tk.BooleanVar(
            value=bool(job.get("custom_use_changes", False)))
        self.sync_vss = tk.BooleanVar(value=bool(job.get("vss", False)))
        self.sync_copy_permissions = tk.BooleanVar(
            value=bool(job.get("copy_permissions", False)))
        self.sync_long_paths = tk.BooleanVar(
            value=bool(job.get("long_paths", False)))
        # 只在 Tk 用的展示辅助
        self._page_var = tk.StringVar(value="第 0/0 页（共 0 条）")
        self._summary_var = tk.StringVar(value="还没有对比结果")
        self._tk_only_diff = tk.BooleanVar(value=True)
        self._tk_sort_var = tk.StringVar(value=_TK_SORT_VALUES[0])
        self._tk_search = tk.StringVar(value="")
        self._tk_sort_key = "name"
        self._tk_sort_dir = 1
        self._tk_collapsed = set()
        self._tk_all_dir_keys = set()
        self._tk_last_plan_refresh = 0.0

    # ==================== 数据 / 配置 ====================

    def _active_job(self):
        jobs = self._doc.get("jobs") or []
        for j in jobs:
            if j.get("id") == self._doc.get("active"):
                return j
        if not jobs:
            self._doc = config.default_sync_jobs()
            return self._doc["jobs"][0]
        return jobs[0]

    def job_list(self):
        return [{"id": j["id"], "name": j["name"],
                 "pairs": len(j.get("pairs", [])),
                 "variant": j.get("variant", "backup"),
                 "active": j["id"] == self._doc.get("active")}
                for j in self._doc.get("jobs", [])]

    def _job_by_id(self, job_id):
        for j in self._doc.get("jobs", []):
            if j["id"] == job_id:
                return j
        return None

    def _job_by_name(self, name):
        for j in self._doc.get("jobs", []):
            if j["name"] == name:
                return j
        return None

    @staticmethod
    def _name_problem(name):
        name = (name or "").strip()
        if not name:
            return "任务名不能为空"
        if len(name) > 60:
            return "任务名不能超过 60 个字"
        if any(c in name for c in '\\/:*?"<>|') or any(ord(c) < 32 for c in name):
            return '任务名不能包含 \\ / : * ? " < > | 或控制字符'
        return ""

    def _load_job_vars(self, job):
        self.sync_variant.set(config.SYNC_VARIANT_LABELS.get(
            job.get("variant"), _VARIANT_LABELS[0]))
        self.sync_compare.set(config.SYNC_COMPARE_LABELS.get(
            job.get("compare"), _COMPARE_LABELS[0]))
        self.sync_tolerance.set(int(job.get("mtime_tolerance_s", 2)))
        self.sync_threads.set(int(job.get("threads", 2)))
        self.sync_allow_delete.set(bool(job.get("allow_delete")))
        self.sync_empty_dirs.set(bool(job.get("sync_empty_dirs", True)))
        self.sync_file_filter.set(job.get("file_filter", ""))
        self.sync_include_patterns.set(job.get("include_patterns", ""))
        self.sync_exclude_patterns.set(job.get("exclude_patterns", ""))
        self.sync_min_size_kb.set(int(job.get("min_size_kb", 0) or 0))
        self.sync_max_size_kb.set(int(job.get("max_size_kb", 0) or 0))
        self.sync_min_age_days.set(int(job.get("min_age_days", 0) or 0))
        self.sync_max_age_days.set(int(job.get("max_age_days", 0) or 0))
        self.sync_version_keep_days.set(int(job.get("version_keep_days", 30) or 0))
        self.sync_version_keep_max.set(int(job.get("version_keep_max", 0) or 0))
        self.sync_version_keep_min.set(int(job.get("version_keep_min", 0) or 0))
        self.sync_version_naming.set(config.SYNC_VERSION_NAMING_LABELS.get(
            job.get("version_naming", "time_folder"), _VERSION_NAMING_LABELS[0]))
        self.sync_delete_mode.set(config.SYNC_DELETE_MODE_LABELS.get(
            job.get("delete_mode", "version"), _DELETE_MODE_LABELS[0]))
        self.sync_verify_copied_files.set(
            bool(job.get("verify_copied_files", False)))
        self.sync_detect_moves.set(bool(job.get("detect_moves", False)))
        self.sync_symlink_mode.set(config.SYNC_SYMLINK_MODE_LABELS.get(
            job.get("symlink_mode", "skip"), _SYMLINK_MODE_LABELS[0]))
        self.sync_background_priority.set(
            bool(job.get("background_priority", False)))
        self.sync_version_dir.set(job.get("version_dir", config.SYNC_VERSION_DIR))
        self.sync_cancel_on_error.set(bool(job.get("cancel_on_error", False)))
        self.sync_lock_directories.set(bool(job.get("lock_directories", False)))
        self.sync_custom_use_changes.set(
            bool(job.get("custom_use_changes", False)))
        self.sync_vss.set(bool(job.get("vss", False)))
        self.sync_copy_permissions.set(
            bool(job.get("copy_permissions", False)))
        self.sync_long_paths.set(bool(job.get("long_paths", False)))

    def _reset_plan_state(self, message):
        with self._lock:
            self._plan = None
            self._plan_valid = False
            self._cleanup_list = []
            self._result = None
            self._progress = {}
            self._status = "idle"
            self._message = message
            self._page_offset = 0
            self._page_category = ""
            self._page_rows = []
        if self._built:
            try:
                self._tk_search.set("")
                self._tk_only_diff.set(True)
                self._tk_sort_combo.set(_TK_SORT_VALUES[0])
            except Exception:
                pass
        self._tk_sort_key = "name"
        self._tk_sort_dir = 1
        self._tk_collapsed = set()
        self._tk_all_dir_keys = set()
        self._refresh_pairs_list()
        self._refresh_job_combo()
        self._refresh_plan_view()

    def _refresh_job_combo(self):
        if not self._built:
            return
        try:
            names = [j["name"] for j in self._doc.get("jobs", [])]
            self.sync_job_combo.configure(values=names)
            self.sync_job_combo.set(self._active_job().get("name", ""))
        except Exception:
            pass

    def select_job(self, job_id):
        if self._is_busy():
            return False, "任务运行中，不能切换同步任务"
        if job_id == self._doc.get("active"):
            return True, ""
        if self._job_by_id(job_id) is None:
            return False, "同步任务不存在"
        self._persist_options()
        self._doc["active"] = job_id
        if not config.save_sync_jobs(self._doc):
            return False, "保存失败"
        job = self._active_job()
        self._load_job_vars(job)
        self._reset_plan_state("已切换到同步任务：%s；请重新对比" % job.get("name", ""))
        self._log_line("切换到同步任务：%s" % job.get("name", ""))
        return True, ""

    def new_job(self, name):
        if self._is_busy():
            return False, "任务运行中，不能新建同步任务"
        name = (name or "").strip()
        problem = self._name_problem(name)
        if problem:
            return False, problem
        if self._job_by_name(name) is not None:
            return False, "已有同名同步任务：%s" % name
        self._persist_options()
        job = config._clean_sync_job({"name": name, "pairs": []})
        job["pairs"] = []
        self._doc.setdefault("jobs", []).append(job)
        self._doc["active"] = job["id"]
        if not config.save_sync_jobs(self._doc):
            return False, "保存失败"
        self._load_job_vars(job)
        self._reset_plan_state("已新建同步任务：%s；请添加目录对并对比" % name)
        self._log_line("新建同步任务：%s" % name)
        return True, ""

    def import_ffs_job_file(self, path):
        """从 .ffs_batch/.ffs_gui 导入为一个命名同步任务。"""
        if self._is_busy():
            return False, "任务运行中，不能导入同步任务"
        try:
            from sync_ffs import import_ffs_batch
            job = import_ffs_batch(path)
        except Exception as e:              # noqa: BLE001
            return False, "读取 FFS 配置失败：%s" % e
        if not job:
            return False, "FFS 配置没有有效任务"
        jobs = self._doc.setdefault("jobs", [])
        names = {j.get("name", "") for j in jobs}
        base = job.get("name") or "ffs-import"
        name = base
        n = 2
        while name in names:
            name = "%s_%d" % (base, n)
            n += 1
        job["name"] = name
        job["id"] = "ffs-%d-%s" % (int(time.time() * 1000),
                                   os.urandom(2).hex())
        jobs.append(job)
        self._doc["active"] = job["id"]
        if not config.save_sync_jobs(self._doc):
            jobs.pop()
            return False, "保存失败"
        self._load_job_vars(job)
        self._refresh_job_combo()
        self._reset_plan_state("已导入 FFS 配置：%s；请对比后同步" % name)
        return True, name

    def export_ffs_job_file(self, path, job_id=None):
        """把当前（或指定）命名同步任务导出为 FFS BATCH XML。"""
        if self._is_busy():
            return False, "任务运行中，不能导出同步任务"
        job = self._job_by_id(job_id) if job_id else self._active_job()
        if job is None:
            return False, "同步任务不存在"
        try:
            from sync_ffs import export_ffs_batch
            profiles, _active = config.load_profiles()
            export_ffs_batch(job, path, profiles=profiles)
        except Exception as e:              # noqa: BLE001
            return False, "导出 FFS 配置失败：%s" % e
        return True, path

    def save_job_as(self, name):
        if self._is_busy():
            return False, "任务运行中，不能另存同步任务"
        name = (name or "").strip()
        problem = self._name_problem(name)
        if problem:
            return False, problem
        if self._job_by_name(name) is not None:
            return False, "已有同名同步任务：%s" % name
        self._persist_options()
        src = self._active_job()
        job = config._clean_sync_job(src)
        job["id"] = config.new_sync_id("j-")
        job["name"] = name
        for p in job.get("pairs", []):
            p["id"] = config.new_sync_id("p-")
        self._doc.setdefault("jobs", []).append(job)
        self._doc["active"] = job["id"]
        if not config.save_sync_jobs(self._doc):
            return False, "保存失败"
        self._load_job_vars(job)
        self._reset_plan_state("已另存为同步任务：%s（同步记录从头开始）" % name)
        self._log_line("另存为同步任务：%s" % name)
        return True, ""

    def delete_job(self, job_id=None):
        if self._is_busy():
            return False, "任务运行中，不能删除同步任务"
        job_id = job_id or self._doc.get("active")
        job = self._job_by_id(job_id)
        if job is None:
            return False, "同步任务不存在"
        if len(self._doc.get("jobs", [])) <= 1:
            return False, "至少保留一个同步任务"
        try:
            ids = [p["id"] for p in job.get("pairs", [])]
            if ids:
                self._db.clear_sync_state(ids)
        except Exception as e:              # noqa: BLE001
            return False, "清理同步记录失败：%s" % e
        self._doc["jobs"] = [j for j in self._doc["jobs"] if j["id"] != job_id]
        if self._doc.get("active") == job_id:
            self._doc["active"] = self._doc["jobs"][0]["id"]
        if not config.save_sync_jobs(self._doc):
            return False, "保存失败"
        job = self._active_job()
        self._load_job_vars(job)
        self._reset_plan_state("已删除同步任务；当前任务：%s" % job.get("name", ""))
        self._log_line("删除同步任务：%s" % (job_id,))
        return True, ""

    def rename_job(self, job_id, name):
        if self._is_busy():
            return False, "任务运行中，不能重命名同步任务"
        name = (name or "").strip()
        problem = self._name_problem(name)
        if problem:
            return False, problem
        for j in self._doc.get("jobs", []):
            if j["id"] != job_id and j["name"] == name:
                return False, "已有同名同步任务：%s" % name
        job = self._job_by_id(job_id)
        if job is None:
            return False, "同步任务不存在"
        job["name"] = name
        if not config.save_sync_jobs(self._doc):
            return False, "保存失败"
        if job_id == self._doc.get("active"):
            self._reset_plan_state("已重命名同步任务：%s；请重新对比" % name)
        else:
            self._refresh_job_combo()
        self._log_line("重命名同步任务：%s" % name)
        return True, ""

    def pairs(self):
        return [dict(p) for p in self._active_job().get("pairs", [])]

    def _profiles(self):
        try:
            return list(getattr(self._host, "ftp_profiles", []) or [])
        except Exception:
            return []

    def _int_of(self, var, default):
        try:
            return int(var.get())
        except Exception:
            return default

    def _job_from_vars(self, base=None):
        job = dict(base if base is not None else self._active_job())
        job["variant"] = _LABEL_TO_VARIANT.get(self.sync_variant.get(), "backup")
        job["compare"] = _LABEL_TO_COMPARE.get(self.sync_compare.get(), "time_size")
        job["mtime_tolerance_s"] = self._int_of(
            self.sync_tolerance, config.SYNC_DEFAULT_TOLERANCE_S)
        job["threads"] = self._int_of(self.sync_threads, config.SYNC_DEFAULT_THREADS)
        job["allow_delete"] = bool(self.sync_allow_delete.get())
        job["sync_empty_dirs"] = bool(self.sync_empty_dirs.get())
        job["file_filter"] = str(self.sync_file_filter.get() or "").strip()
        job["include_patterns"] = str(self.sync_include_patterns.get() or "").strip()
        job["exclude_patterns"] = str(self.sync_exclude_patterns.get() or "").strip()
        job["min_size_kb"] = self._int_of(self.sync_min_size_kb, 0)
        job["max_size_kb"] = self._int_of(self.sync_max_size_kb, 0)
        job["min_age_days"] = self._int_of(self.sync_min_age_days, 0)
        job["max_age_days"] = self._int_of(self.sync_max_age_days, 0)
        job["version_keep_days"] = self._int_of(self.sync_version_keep_days, 30)
        job["version_keep_max"] = self._int_of(self.sync_version_keep_max, 0)
        job["version_keep_min"] = self._int_of(self.sync_version_keep_min, 0)
        job["version_naming"] = _LABEL_TO_VERSION_NAMING.get(
            self.sync_version_naming.get(), "time_folder")
        job["delete_mode"] = _LABEL_TO_DELETE_MODE.get(
            self.sync_delete_mode.get(), "version")
        job["verify_copied_files"] = bool(self.sync_verify_copied_files.get())
        job["detect_moves"] = bool(self.sync_detect_moves.get())
        job["symlink_mode"] = _LABEL_TO_SYMLINK_MODE.get(
            self.sync_symlink_mode.get(), "skip")
        job["background_priority"] = bool(self.sync_background_priority.get())
        job["version_dir"] = str(self.sync_version_dir.get() or "").strip()
        job["cancel_on_error"] = bool(self.sync_cancel_on_error.get())
        job["lock_directories"] = bool(self.sync_lock_directories.get())
        job["custom_use_changes"] = bool(self.sync_custom_use_changes.get())
        job["vss"] = bool(self.sync_vss.get())
        job["copy_permissions"] = bool(self.sync_copy_permissions.get())
        job["long_paths"] = bool(self.sync_long_paths.get())
        return config._clean_sync_job(job)

    def _preview_job(self):
        return self._job_from_vars()

    def _persist_options(self):
        curr = self._active_job()
        cleaned = self._job_from_vars(curr)
        jobs = self._doc.get("jobs") or []
        for i, j in enumerate(jobs):
            if j.get("id") == curr.get("id"):
                jobs[i] = cleaned
                break
        self._doc["jobs"] = jobs
        if not config.save_sync_jobs(self._doc):
            self._log_line("[警告] 同步设置写入失败（本次仍按当前界面执行）")
        return cleaned

    def _find_pair(self, pair_id):
        for p in self._active_job().get("pairs", []):
            if p.get("id") == pair_id:
                return p
        return None

    def save_pair(self, payload):
        """Web/Tk 共用：新增或编辑一条目录对。payload = {id?, left{...}, right{...}}。"""
        p = config._clean_sync_pair(payload)
        if p is None:
            return False, "目录对不完整：两端都要有路径，且不能两端都是 FTP、不能是同一个目录"
        for other in self._active_job().get("pairs", []):
            if other.get("id") == p.get("id"):
                continue
            if other["left"] == p["left"] and other["right"] == p["right"]:
                return False, "这条目录对已经存在"
        job = self._active_job()
        pairs = job.setdefault("pairs", [])
        old = self._find_pair(p["id"]) if payload.get("id") else None
        if old is not None:
            if old["left"] != p["left"] or old["right"] != p["right"]:
                try:
                    self._db.clear_sync_state([p["id"]])
                except Exception as e:      # noqa: BLE001
                    return False, "清理旧同步记录失败：%s" % e
            pairs[pairs.index(old)] = p
        else:
            if not payload.get("id"):
                p["id"] = config.new_sync_id("p-")
            pairs.append(p)
        if not config.save_sync_jobs(self._doc):
            return False, "保存同步配置失败"
        with self._lock:
            self._plan_valid = False
        self._refresh_pairs_list()
        self._log_line("已保存目录对：%s → %s" % (
            self._endpoint_text(p["left"]), self._endpoint_text(p["right"])))
        return True, ""

    def exclude_rel(self, pair_id, rel):
        """右键排除：把当前 pair 的相对路径追加到本对 exclude_patterns。"""
        if self._is_busy():
            return False, "任务运行中，不能修改排除"
        job = self._persist_options()
        p = next((x for x in job.get("pairs", [])
                  if x.get("id") == pair_id), None)
        if p is None:
            return False, "目录对不存在"
        rel = (rel or "").strip().replace("\\", "/")
        if not rel:
            return False, "没有选中文件"
        pat = "\\" + rel
        cur = p.get("exclude_patterns") or ""
        if pat.lower() not in cur.lower():
            p["exclude_patterns"] = (cur + "\n" + pat).strip()
            if not config.save_sync_jobs(self._doc):
                return False, "保存失败"
        if self._built:
            self.sync_exclude_patterns.set(job.get("exclude_patterns") or "")
        self._reset_plan_state("已排除：%s；请重新对比" % rel)
        return True, ""

    def _local_file_info(self, pair_id, side, rel):
        job = self._active_job()
        pair = next((p for p in job.get("pairs", [])
                     if p.get("id") == pair_id), None)
        if pair is None or side not in ("left", "right"):
            return None
        ep = pair.get(side) or {}
        if ep.get("kind") != "local":
            return None
        root = config.expand_local_path(ep.get("path") or "")
        if not root:
            return None
        path = os.path.join(root, *(rel or "").replace("\\", "/").split("/"))
        return path, pair, job

    def file_action(self, action, pair_id, side, rel, command=None):
        """外部程序/宏上下文菜单动作（本地端点）。返回 (ok, 路径或错误)。"""
        info = self._local_file_info(pair_id, side, rel)
        if info is None:
            return False, "仅本地端点支持外部程序/打开"
        path, pair, _job = info
        if not os.path.exists(path):
            return False, "文件不存在：%s" % path
        if action == "copy":
            return True, path
        if action == "reveal":
            try:
                explorer = os.path.join(
                    os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe")
                subprocess.Popen([explorer, "/select,", path])
                return True, path
            except Exception as e:          # noqa: BLE001
                return False, str(e)
        if action == "open":
            try:
                os.startfile(path)          # type: ignore[attr-defined]  # noqa: S606
                return True, path
            except Exception as e:          # noqa: BLE001
                return False, str(e)
        if action == "command":
            if not (command or "").strip():
                return False, "命令为空"
            macros = {
                "%file%": path, "%name%": os.path.basename(path),
                "%dir%": os.path.dirname(path),
                "%rel%": (rel or "").replace("\\", "/"),
                "%side%": side, "%pair%": pair.get("name") or pair.get("id") or "",
            }
            cmd = command
            for k, v in macros.items():
                cmd = cmd.replace(k, v)
            try:
                subprocess.Popen(cmd, cwd=os.path.dirname(path),  # noqa: S602
                                 shell=True)
                return True, cmd
            except Exception as e:          # noqa: BLE001
                return False, str(e)
        return False, "未知操作"

    def thumbnail(self, pair_id, side, rel, size=96):
        """返回 (mime, bytes) 或 None；只处理本地图片。"""
        info = self._local_file_info(pair_id, side, rel)
        if info is None:
            return None
        path = info[0]
        if os.path.splitext(path)[1].lower() not in (
                ".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp",
                ".tif", ".tiff"):
            return None
        if not os.path.isfile(path):
            return None
        try:
            import io
            from PIL import Image
            with Image.open(path) as im:
                im.thumbnail((int(size), int(size)))
                out = io.BytesIO()
                im.convert("RGBA").save(out, "PNG")
            return "image/png", out.getvalue()
        except Exception:                  # noqa: BLE001
            return None

    def remove_pair(self, pair_id):
        job = self._active_job()
        old = self._find_pair(pair_id)
        if old is None:
            return False, "目录对不存在"
        job["pairs"] = [p for p in job.get("pairs", []) if p.get("id") != pair_id]
        try:
            self._db.clear_sync_state([pair_id])
        except Exception as e:              # noqa: BLE001
            return False, "清理同步记录失败：%s" % e
        if not config.save_sync_jobs(self._doc):
            return False, "保存同步配置失败"
        with self._lock:
            self._plan_valid = False
        self._refresh_pairs_list()
        self._log_line("已删除目录对（连同它的同步记录）")
        return True, ""

    def reset_baseline(self):
        ids = [p["id"] for p in self._active_job().get("pairs", [])]
        try:
            n = self._db.clear_sync_state(ids) if ids else 0
        except Exception as e:              # noqa: BLE001
            self._set_error("清空同步记录失败：%s" % e)
            return
        with self._lock:
            self._plan_valid = False
        self._log_line("已清空同步记录 %d 条；下次对比按首次处理" % n)
        self._message = "已清空同步记录，请重新对比。"

    # ---------- 自定义同步规则 ----------

    def custom_rules(self):
        return dict(self._active_job().get("custom_rules")
                    or config.SYNC_DEFAULT_CUSTOM_RULES)

    def save_custom_rules(self, rules):
        if not isinstance(rules, dict):
            return False, "规则格式不对"
        clean = {}
        for k in config.SYNC_CUSTOM_CATEGORIES:
            v = rules.get(k)
            if v not in config.SYNC_CUSTOM_ACTIONS:
                return False, "未知动作：%r（%s）" % (
                    v, config.SYNC_CUSTOM_CATEGORY_LABELS.get(k, k))
            clean[k] = v
        job = self._active_job()
        job["custom_rules"] = clean
        if not config.save_sync_jobs(self._doc):
            return False, "保存失败"
        with self._lock:
            self._plan_valid = False
        self._log_line("已保存自定义规则")
        return True, ""

    # ---------- 加入 Windows 定时任务 ----------

    def _sync_schedule_prefill(self):
        """同步任务的定时表单初值：已有同名同步计划则编辑它，否则给默认每天 02:30。"""
        job = self._persist_options()
        if not job.get("pairs"):
            return job, None
        for rec in config.load_schedules():
            if rec.get("kind") == "sync" and rec.get("job") == job.get("name"):
                return job, dict(rec)
        name = ("同步-" + str(job.get("name") or "默认同步"))[:60]
        rec = {"name": name, "enabled": True,
               "trigger": {"type": "daily", "time": "02:30"},
               "params": {"kind": "sync", "job": job.get("name")},
               "kind": "sync", "job": job.get("name")}
        return job, config._clean_schedule(rec)

    def schedule_job(self):
        """把当前同步任务加成一条每天 02:30 的 Windows 计划任务（可在「定时任务」页改）。"""
        if self._is_busy():
            return False, "任务运行中"
        job = self._persist_options()
        if not job.get("pairs"):
            return False, "请先给同步任务添加目录对"
        sched_name = ("同步-" + str(job.get("name") or "默认同步"))[:60]
        rec = {"name": sched_name, "enabled": True,
               "trigger": {"type": "daily", "time": "02:30"},
               "params": {"kind": "sync", "job": job.get("name")},
               "kind": "sync", "job": job.get("name")}
        clean = config._clean_schedule(rec)
        if clean is None:
            return False, "生成定时任务记录失败（任务名可能不合法）"
        sched = getattr(self._host, "_sched", None)
        if sched is None:
            return False, "定时任务页不可用"
        try:
            sched._sched_save(clean)
        except Exception as e:              # noqa: BLE001
            return False, "写入定时任务失败：%s" % e
        self._log_line("已加入定时任务：%s（每天 02:30；可在「定时任务」页修改）" % sched_name)
        return True, sched_name

    # ==================== 日志 ====================

    def _log_line(self, msg):
        line = time.strftime("%H:%M:%S ") + str(msg)
        with self._log_lock:
            self._log_lines.append(line)
            self._log_version += 1
        rl = self._run_log
        if rl is not None:
            rl.log(msg)

    def _begin_run_log(self, kind, job):
        try:
            self._run_log = sync_core.SyncRunLog(job.get("name"), kind, job)
            self._log_line("运行日志：%s" % self._run_log.path)
        except Exception as e:              # noqa: BLE001
            self._run_log = None
            self._log_line("运行日志文件创建失败：%s" % e)

    # ==================== 引擎 / 后台线程 ====================

    def _make_engine(self):
        retry = self._int_of(getattr(self._host, "retry_count", None), 0) \
            if getattr(self._host, "retry_count", None) is not None else 0
        timeout = self._int_of(getattr(self._host, "ftp_timeout", None), 10) \
            if getattr(self._host, "ftp_timeout", None) is not None else 10
        return sync_core.SyncEngine(self._db, log=self._log_line,
                                    retry_count=retry, ftp_timeout=timeout)

    def _on_progress(self, d):
        with self._lock:
            self._progress = dict(d)
        rl = self._run_log
        if rl is not None:
            rl.progress(d)

    def _is_busy(self):
        with self._lock:
            return self._status in ("comparing", "running", "stopping")

    def is_active(self):
        return (self._is_busy() or self._realtime_watcher is not None
                or (self._worker is not None and self._worker.is_alive()))

    def _set_error(self, msg):
        with self._lock:
            self._status = "error"
            self._message = msg
        self._log_line("[错误] " + msg)
        self._notify_state()

    def _notify_state(self):
        """Web 档：状态一变就唤醒 SSE 推送（Tk 档没有 bridge，自动 no-op）。"""
        try:
            root = getattr(self._host, "root", None)
            bridge = getattr(root, "bridge", None)
            ev = getattr(bridge, "_state_wakeup", None)
            if ev is not None:
                ev.set()
        except Exception:
            pass

    def shutdown(self):
        if self._realtime_watcher is not None:
            try:
                self.stop_realtime()
            except Exception:
                pass
        ev = self._stop_event
        if ev is not None:
            ev.set()
        w = self._worker
        if w is not None and w.is_alive():
            w.join(timeout=5.0)

    def compare(self):
        if self._is_busy():
            return False
        job = self._persist_options()
        if not job.get("pairs"):
            self._set_error("请先添加目录对")
            return False
        profiles = self._profiles()
        with self._lock:
            self._status = "comparing"
            self._message = "正在扫描两端…"
            self._plan = None
            self._plan_valid = False
            self._result = None
            self._progress = {}
            self._page_offset = 0
            self._stop_event = threading.Event()
        self._begin_run_log("compare", job)
        self._log_line("开始对比：%s" % job.get("name", ""))
        self._notify_state()

        def work():
            t0 = time.perf_counter()
            try:
                plan = self._make_engine().build_plan(
                    job, profiles, stop_event=self._stop_event,
                    progress=self._on_progress)
                old_plan = self._plan
                with self._lock:
                    self._plan = plan
                    self._plan_valid = True
                    self._cleanup_list = [
                        {"pair_id": it.pair_id, "rel": it.rel, "size": it.r_size}
                        for it in plan.real_items
                        if plan.job.get("variant") == "backup"
                        and it.category in (R.CAT_RIGHT_ONLY,
                                            R.CAT_RIGHT_AFTER_LEFT_DELETE)]
                    self._progress = {}
                    self._status = "ready"
                    self._message = self._plan_summary(plan)
                self._log_line("对比完成：" + self._plan_summary(plan))
                dt = max(0.001, time.perf_counter() - t0)
                self._log_line("对比耗时：%.3fs，%.0f 项/s，计划 %d 项" % (
                    dt, plan.total() / dt, plan.total()))
                if old_plan is not None and old_plan is not plan:
                    old_plan.close()
                self._notify_state()
            except state_db.TaskLockedError:
                self._set_error("已有任务在运行（传输或同步），请等它结束再试")
            except sync_core.SyncCancelled:
                with self._lock:
                    self._status = "stopped"
                    self._message = "对比已停止"
                self._log_line("对比已停止")
                self._notify_state()
            except sync_core.SyncError as e:
                self._set_error(str(e))
            except Exception as e:          # noqa: BLE001
                self._set_error("对比失败：%s" % e)
                self._log_line(traceback.format_exc())

        self._worker = threading.Thread(target=work, name="sync-compare", daemon=True)
        self._worker.start()
        return True

    def start(self):
        if self._is_busy():
            return False
        job = self._preview_job()
        with self._lock:
            plan = self._plan
            valid = self._plan_valid
        if plan is None or not valid:
            self._set_error("还没有可用的计划：请先点「对比」")
            return False
        if plan.job_token != sync_core.job_token(job):
            self._set_error("设置或目录对已变化，请重新对比后再开始")
            return False
        profiles = self._profiles()
        self._persist_options()
        with self._lock:
            self._status = "running"
            self._message = "正在同步…"
            self._result = None
            self._progress = {}
            self._stop_event = threading.Event()
        self._begin_run_log("run", job)
        self._log_line("开始同步（%s）" % config.SYNC_VARIANT_LABELS.get(
            job.get("variant"), job.get("variant")))
        self._notify_state()
        stop_event = self._stop_event

        def work():
            t0 = time.perf_counter()
            try:
                res = self._make_engine().execute(
                    job, plan, profiles, stop_event=stop_event,
                    progress=self._on_progress)
                with self._lock:
                    self._result = res
                    # 用户点停止后保留同一份计划，已完成的项不再重做，可继续剩余项。
                    self._plan_valid = (res.status == "stopped")
                    self._progress = {}
                    self._status = res.status
                    self._message = self._run_summary(res)
                    if res.status == "stopped":
                        self._message += " · 已停止，可点「开始同步」继续"
                self._notify_state()
                try:
                    notify_win.notify(
                        "同步完成" if res.status == "done" else "同步结束",
                        self._run_summary(res), error=(res.status != "done"))
                except Exception:
                    pass
                dt = max(0.001, time.perf_counter() - t0)
                try:
                    run_history.append_sync_result(
                        job, res, trigger="manual", elapsed_s=dt)
                except Exception:                      # noqa: BLE001
                    pass
                self._log_line(
                    "同步结束：%s 耗时 %.3fs 字节 %.1f MB 速度 %.1f MB/s "
                    "复制 %.0f 文件/s（%s）" % (
                        res.status, dt, res.bytes_done / 1048576.0,
                        res.bytes_done / 1048576.0 / dt,
                        (res.copied + res.deleted + res.renamed) / dt,
                        self._run_summary(res)))
                if res.status == "stopped":
                    self._log_line("已停止：已完成的项保留，未开始项保持待处理；再次点「开始同步」只继续剩余项。")
            except state_db.TaskLockedError:
                self._set_error("已有任务在运行（传输或同步），请等它结束再试")
                with self._lock:
                    self._plan_valid = True
            except sync_core.SyncError as e:
                self._set_error(str(e))
            except Exception as e:          # noqa: BLE001
                self._set_error("同步失败：%s" % e)
                self._log_line(traceback.format_exc())

        self._worker = threading.Thread(target=work, name="sync-run", daemon=True)
        self._worker.start()
        return True

    # ---------- 按运行历史重传失败项 ----------

    def retry_latest_failed(self):
        """用当前任务最近一条带失败明细的历史记录重传。返回 (ok, msg)。"""
        job = self._active_job()
        jid = str(job.get("id") or "")
        name = str(job.get("name") or "")
        for rec in run_history.load_records(run_history.MAX_RECORDS, kind="sync"):
            if not (rec.get("failed_items") or []):
                continue
            if (rec.get("job_id") and rec.get("job_id") == jid) or \
                    (not rec.get("job_id") and rec.get("task") == name):
                return self.retry_from_history(rec.get("id"))
        return False, "最近没有带失败明细的同步记录可重传"

    def retry_from_history(self, rec_id):
        """按历史记录里保存的失败项（pair_id + rel），只重传这些项。返回 (ok, msg)。"""
        if self._realtime_watcher is not None:
            return False, "实时监控中，请先停止实时监控"
        if self._is_busy():
            return False, "任务运行中，请等它结束再试"
        rec = run_history.find_record(rec_id)
        if rec is None:
            return False, "历史记录不存在（可能已被清理）"
        if rec.get("kind") != "sync":
            return False, "只有同步记录支持按历史重传"
        target = set()
        for x in (rec.get("failed_items") or []):
            if isinstance(x, dict) and x.get("rel"):
                target.add((str(x.get("pair_id") or ""), str(x.get("rel") or "")))
        if not target:
            return False, "这条记录没有失败项明细，无法按项重传"
        job = None
        if rec.get("job_id"):
            job = self._job_by_id(rec.get("job_id"))
        if job is None:
            job = self._job_by_name(rec.get("task") or "")
        if job is None:
            return False, "历史记录对应的同步任务已不存在：%s" % (rec.get("task") or "?")
        if job.get("id") != self._doc.get("active"):
            ok, msg = self.select_job(job.get("id"))
            if not ok:
                return False, msg
        job = self._persist_options()
        if not job.get("pairs"):
            return False, "这个同步任务还没有目录对"
        profiles = self._profiles()
        with self._lock:
            self._result = None
            self._progress = {}
            self._status = "comparing"
            self._message = "按历史重传：正在重新扫描对比…"
            self._stop_event = threading.Event()
        self._begin_run_log("run", job)
        self._log_line("按历史重传：记录 %s 的 %d 个失败项（任务 %s）" % (
            rec.get("ts") or "", len(target), job.get("name") or ""))
        self._notify_state()
        stop_event = self._stop_event

        def work():
            t0 = time.perf_counter()
            plan = None
            try:
                engine = self._make_engine()
                plan = engine.build_plan(job, profiles, stop_event=stop_event,
                                         progress=self._on_progress)
                wanted = []
                skipped_action = 0
                for it in plan.real_items:
                    if (it.pair_id, it.rel) not in target:
                        continue
                    if it.action not in (
                            R.ACT_COPY_L2R, R.ACT_COPY_R2L, R.ACT_COPY_DATED,
                            R.ACT_DELETE_L, R.ACT_DELETE_R, R.ACT_KEEP_BOTH,
                            R.ACT_RENAME_R, R.ACT_RENAME_L):
                        skipped_action += 1
                        continue
                    it.status = "pending"
                    it.error = None
                    wanted.append(it)
                if not wanted:
                    with self._lock:
                        self._status = "idle"
                        self._result = None
                        self._plan_valid = False
                        self._progress = {}
                        self._message = ("按历史重传：失败项当前都不需要再处理"
                                         "（可能已修复或已删除）")
                    self._log_line(self._message)
                    self._notify_state()
                    return
                with self._lock:
                    self._status = "running"
                    self._message = "按历史重传：%d 个失败项" % len(wanted)
                self._log_line("开始按历史重传 %d 项…" % len(wanted))
                if skipped_action:
                    self._log_line("另有 %d 项失败记录当前不是可执行动作，已跳过"
                                   % skipped_action)
                pair_ids = {it.pair_id for it in wanted}
                retry_plan = sync_core.SyncPlan(
                    plan.job_token, job, wanted, plan.pair_infos,
                    {pid: dirs for pid, dirs in (plan.dirs_to_create or {}).items()
                     if pid in pair_ids},
                    {}, plan.created_at, elapsed_s=0.0,
                    dirs_to_delete=None, equal_rows=None)
                self._notify_state()
                res = engine.execute(job, retry_plan, profiles,
                                     stop_event=stop_event,
                                     progress=self._on_progress)
                dt = max(0.001, time.perf_counter() - t0)
                with self._lock:
                    self._result = res
                    self._plan_valid = False
                    self._progress = {}
                    self._status = res.status
                    msg = self._run_summary(res)
                    self._message = "按历史重传：" + msg
                    if res.status == "stopped":
                        self._message += " · 已停止"
                self._notify_state()
                try:
                    run_history.append_sync_result(
                        job, res, trigger="retry", elapsed_s=dt)
                except Exception:                      # noqa: BLE001
                    pass
                self._log_line("按历史重传结束：%s（耗时 %.3fs）" % (
                    self._run_summary(res), dt))
            except state_db.TaskLockedError:
                self._set_error("已有任务在运行（传输或同步），请等它结束再试")
            except sync_core.SyncCancelled:
                with self._lock:
                    self._status = "stopped"
                    self._progress = {}
                    self._message = "按历史重传已停止"
                self._log_line("按历史重传已停止")
                self._notify_state()
            except sync_core.SyncError as e:
                self._set_error("按历史重传失败：%s" % e)
            except Exception as e:          # noqa: BLE001
                self._set_error("按历史重传异常：%s" % e)
                self._log_line(traceback.format_exc())
            finally:
                if plan is not None:
                    try:
                        plan.close()
                    except Exception:                  # noqa: BLE001
                        pass

        self._worker = threading.Thread(target=work, name="sync-retry-history",
                                        daemon=True)
        self._worker.start()
        return True, "已开始按历史重传 %d 个失败项" % len(target)

    def stop(self):
        ev = self._stop_event
        if ev is None:
            return
        ev.set()
        with self._lock:
            if self._status in ("comparing", "running"):
                self._status = "stopping"
                self._message = "正在停止（等当前文件收尾）…"

    # ---------- 清理备份独有 ----------

    # ---------- 实时监控（只盯左端本地目录）----------

    def _realtime_active(self):
        return self._realtime_watcher is not None

    def start_realtime(self):
        if self._realtime_watcher is not None:
            return False, "已经在实时监控"
        if self._is_busy():
            return False, "正在运行，稍后再试"
        job = self._persist_options()
        if not job.get("pairs"):
            return False, "请先添加目录对"
        roots = []
        for p in job["pairs"]:
            if p["left"]["kind"] == "local":
                path = p["left"]["path"]
                if path and os.path.isdir(path):
                    roots.append(path)
        if not roots:
            return False, "实时监控只支持左端（源）是本地目录的同步任务"
        self._realtime_job = job
        self._realtime_profiles = self._profiles()
        self._realtime_retry = self._int_of(getattr(self._host, "retry_count", None), 0) \
            if getattr(self._host, "retry_count", None) is not None else 0
        self._realtime_timeout = self._int_of(getattr(self._host, "ftp_timeout", None), 10) \
            if getattr(self._host, "ftp_timeout", None) is not None else 10
        self._realtime_event.clear()
        try:
            watcher = sync_realtime.RealtimeWatcher(
                roots, self._on_realtime_change, debounce_s=2.0,
                log=self._log_line)
            watcher.start()
        except Exception as e:              # noqa: BLE001
            return False, "启动实时监控失败：%s" % e
        self._realtime_watcher = watcher
        with self._lock:
            self._status = "watching"
            self._message = "实时监控中（左端本地目录有变化时自动同步；停止前不能手动对比）"
            self._progress = {}
        self._realtime_thread = threading.Thread(
            target=self._realtime_worker, name="sync-realtime-worker", daemon=True)
        self._realtime_thread.start()
        self._log_line("实时监控已启动：%s" % "；".join(roots))
        return True, ""

    def stop_realtime(self):
        watcher = self._realtime_watcher
        if watcher is None:
            return False, "没有在实时监控"
        self._realtime_watcher = None
        try:
            watcher.stop()
        except Exception:
            pass
        self._realtime_event.set()
        th = self._realtime_thread
        if th is not None and th is not threading.current_thread():
            th.join(timeout=5.0)
        self._realtime_thread = None
        with self._lock:
            if self._status == "watching":
                self._status = "idle"
                self._message = "实时监控已停止"
            elif self._status in ("running", "stopping"):
                self._message = "实时监控已停止（当前这次同步会收尾）"
        self._log_line("实时监控已停止")
        return True, ""

    def _on_realtime_change(self):
        if self._is_busy():
            return
        self._realtime_event.set()

    def _realtime_worker(self):
        while self._realtime_watcher is not None:
            if not self._realtime_event.wait(0.5):
                continue
            self._realtime_event.clear()
            if self._realtime_watcher is None:
                break
            if self._is_busy():
                continue
            job = self._realtime_job
            profiles = self._realtime_profiles or []
            if job is None:
                break
            stop_ev = threading.Event()
            self._stop_event = stop_ev
            with self._lock:
                self._status = "running"
                self._message = "实时同步中…"
                self._result = None
                self._progress = {}
            try:
                eng = sync_core.SyncEngine(
                    self._db, log=self._log_line, retry_count=self._realtime_retry,
                    ftp_timeout=self._realtime_timeout)
                plan = eng.build_plan(job, profiles, stop_event=stop_ev,
                                      progress=self._on_progress)
                res = eng.execute(job, plan, profiles, stop_event=stop_ev,
                                  progress=self._on_progress)
                with self._lock:
                    self._plan = plan
                    self._plan_valid = False
                    self._result = res
                    self._progress = {}
                    self._status = "watching"
                    self._message = "实时监控中：上次同步 " + self._run_summary(res)
                self._log_line("实时同步结束：" + self._run_summary(res))
            except state_db.TaskLockedError:
                self._log_line("实时同步跳过：已有任务在运行")
                with self._lock:
                    self._status = "watching"
                    self._message = "实时监控中（上次触发时另一个任务在跑，已跳过）"
            except sync_core.SyncError as e:
                self._log_line("实时同步失败：%s" % e)
                with self._lock:
                    self._status = "watching"
                    self._message = "实时监控中：上次同步失败：%s" % e
            except Exception as e:          # noqa: BLE001
                self._log_line("实时同步异常：%s" % e)
                with self._lock:
                    self._status = "watching"
                    self._message = "实时监控中：上次同步异常：%s" % e
            finally:
                self._realtime_event.clear()
        with self._lock:
            if self._status == "watching":
                self._status = "idle"
                self._message = "实时监控已停止"

    def _on_realtime(self):
        if self._realtime_watcher is not None:
            self.stop_realtime()
            return
        if self._is_busy():
            return
        job = self._preview_job()
        if job.get("allow_delete") and job.get("variant") in ("mirror", "two-way", "custom"):
            if not messagebox.askyesno(
                    "实时监控",
                    "实时监控会按当前设置自动执行；你开了「允许删除」，\n"
                    "所以源端删除/镜像删除会不经再次确认就执行（文件仍会进版本目录）。\n\n"
                    "确定开始吗？"):
                return
        ok, msg = self.start_realtime()
        if not ok:
            messagebox.showerror("实时监控", msg)

    # ---------- 清理备份独有 ----------

    def cleanup_candidates(self):
        with self._lock:
            return [dict(x) for x in self._cleanup_list]

    def cleanup(self, selected=None):
        """清理备份独有文件。selected=None → 全部候选；否则只清理选中的 {pair_id, rel}。"""
        if self._is_busy():
            return False
        with self._lock:
            plan = self._plan
            valid = self._plan_valid
        if plan is None or not valid:
            self._set_error("请先对比")
            return False
        job = self._preview_job()
        if plan.job_token != sync_core.job_token(job):
            self._set_error("设置或目录对已变化，请重新对比")
            return False
        cands = self.cleanup_candidates()
        if selected is not None:
            want = {(str(x.get("pair_id")), str(x.get("rel")))
                    for x in selected if isinstance(x, dict)}
            cands = [c for c in cands if (c["pair_id"], c["rel"]) in want]
        if not cands:
            self._set_error("没有可清理的备份独有文件")
            return False
        targets = [(c["pair_id"], c["rel"]) for c in cands]
        profiles = self._profiles()
        self._persist_options()
        with self._lock:
            self._status = "running"
            self._message = "正在清理备份独有文件…"
            self._result = None
            self._progress = {}
            self._stop_event = threading.Event()
        self._log_line("开始清理备份独有文件：%d 项" % len(targets))
        stop_event = self._stop_event

        def work():
            try:
                res = self._make_engine().cleanup_backup_only(
                    job, targets, profiles, stop_event=stop_event,
                    progress=self._on_progress)
                with self._lock:
                    self._result = res
                    self._plan_valid = False
                    self._progress = {}
                    self._status = res.status
                    self._message = "清理完成：%s删除 %d / 失败 %d" % (
                        "" if res.status == "done" else res.status + "；",
                        res.deleted, res.failed)
                self._log_line("清理结束：" + self._message)
            except state_db.TaskLockedError:
                self._set_error("已有任务在运行（传输或同步），请等它结束再试")
                with self._lock:
                    self._plan_valid = True
            except sync_core.SyncError as e:
                self._set_error(str(e))
            except Exception as e:          # noqa: BLE001
                self._set_error("清理失败：%s" % e)
                self._log_line(traceback.format_exc())

        self._worker = threading.Thread(target=work, name="sync-cleanup", daemon=True)
        self._worker.start()
        return True

    # ---------- 状态文字 ----------

    @staticmethod
    def _plan_summary(plan):
        c = plan.counts
        a = plan.action_counts
        parts = [R.CATEGORY_LABELS.get(k, k) + " %d" % v
                 for k, v in sorted(c.items()) if k != R.CAT_EQUAL]
        head = "共 %d 项（相同 %d）" % (plan.total(), c.get(R.CAT_EQUAL, 0))
        will = []
        if a.get(R.ACT_COPY_L2R):
            will.append("复制 %d" % a[R.ACT_COPY_L2R])
        if a.get(R.ACT_COPY_R2L):
            will.append("复制(右→左) %d" % a[R.ACT_COPY_R2L])
        if a.get(R.ACT_COPY_DATED):
            will.append("日期副本 %d" % a[R.ACT_COPY_DATED])
        if a.get(R.ACT_DELETE_R, 0) + a.get(R.ACT_DELETE_L, 0):
            will.append("删除 %d" % (a.get(R.ACT_DELETE_R, 0) + a.get(R.ACT_DELETE_L, 0)))
        if a.get(R.ACT_SKIP):
            will.append("跳过 %d" % a[R.ACT_SKIP])
        if a.get(R.ACT_MANUAL):
            will.append("待人工处理 %d" % a[R.ACT_MANUAL])
        if plan.dirs_to_create and sum(len(v) for v in plan.dirs_to_create.values()):
            will.append("建空目录 %d" % sum(len(v) for v in plan.dirs_to_create.values()))
        txt = head + ("；将" + "，".join(will) if will else "；没有要执行的动作")
        if parts:
            txt += " ｜ " + "，".join(parts)
        return txt

    @staticmethod
    def _run_summary(res):
        return "复制 %d / 删除 %d / 改名 %d / 跳过 %d / 失败 %d / 版本 %d" % (
            res.copied, res.deleted, res.renamed, res.skipped, res.failed,
            res.versioned)

    def _status_text(self, status, message, progress):
        if status == "comparing" and progress.get("phase") == "scan":
            side = "左端" if progress.get("side") == "left" else "右端"
            return "扫描中：%s已发现 %d 个文件（%.1f MB）" % (
                side, int(progress.get("files", 0)),
                float(progress.get("bytes", 0)) / (1024.0 * 1024.0))
        if status == "comparing" and progress.get("phase") == "classify":
            total = int(progress.get("total", 0) or 0)
            if total > 0:
                return "正在生成计划：已处理 %d / %d 个文件" % (
                    min(int(progress.get("files", 0)), total), total)
            return "正在生成计划：已处理 %d 个文件" % int(progress.get("files", 0))
        if status == "comparing" and progress.get("phase") == "sort":
            total = int(progress.get("total", 0) or 0)
            if total > 0:
                return "正在排序扫描结果：已处理 %d / %d 个文件" % (
                    min(int(progress.get("files", 0)), total), total)
            return "正在排序扫描结果：已处理 %d 个文件" % int(progress.get("files", 0))
        if (status in ("running", "stopping")
                and progress.get("phase") == "baseline"):
            total = int(progress.get("total", 0) or 0)
            return "正在写入同步基线：%d / %d 个文件" % (
                min(int(progress.get("files", 0)), total) if total else
                int(progress.get("files", 0)), total)
        base = message or ""
        if status in ("running", "stopping") and progress.get("total"):
            base = "同步中：%d / %d（复制 %d，删除 %d，失败 %d）" % (
                int(progress.get("done", 0)), int(progress.get("total", 0)),
                int(progress.get("copied", 0)), int(progress.get("deleted", 0)),
                int(progress.get("failed", 0)))
        cur = progress.get("current")
        if cur and base:
            base += "  当前：" + os.path.basename(str(cur))
        if progress.get("bytes_total"):
            base += "  %.1f / %.1f MB" % (
                float(progress.get("bytes_done", 0)) / 1048576.0,
                float(progress.get("bytes_total", 0)) / 1048576.0)
            if status == "stopping":
                base += "（正在停止…）"
        if status == "running" and progress.get("phase") == "cleanup":
            return "清理中：%d / %d" % (int(progress.get("done", 0)),
                                     int(progress.get("total", 0)))
        if status in ("running", "stopping") and progress.get("total"):
            return base
        return message

    def public_state(self):
        """给 Web 快照 / Tk 轮询用的一份状态（里面不含大列表）。"""
        try:
            token = sync_core.job_token(self._preview_job())
        except Exception:
            token = ""
        with self._lock:
            plan = self._plan
            valid = self._plan_valid
            status = self._status
            message = self._message
            result = self._result
            progress = dict(self._progress)
        stale = bool(plan is not None and plan.job_token != token)
        busy = status in ("comparing", "running", "stopping")
        cleanup = self.cleanup_candidates() if (plan is not None and valid and not stale) else []
        text = self._status_text(status, message, progress)
        realtime = self._realtime_watcher is not None
        can_start = bool(plan is not None and valid and not stale and not busy
                         and not realtime)
        return {
            "status": status, "message": message, "text": text,
            "stale": stale, "plan_valid": valid,
            "plan": plan.summary() if plan is not None else None,
            "plan_rev": plan.rev if plan is not None else 0,
            "result": result.to_dict() if result is not None else None,
            "progress": progress,
            "pairs": self.pairs(),
            "can_compare": not busy and not realtime, "can_start": can_start,
            "can_stop": busy, "can_edit": not busy and not realtime,
            "can_cleanup": bool(can_start and not realtime and cleanup),
            "realtime": realtime, "can_realtime": (not busy) or realtime,
            "cleanup_items": [{"pair_id": c["pair_id"], "rel": c["rel"],
                               "size": c["size"]} for c in cleanup[:500]],
            "cleanup_total": len(cleanup),
            "variant": _LABEL_TO_VARIANT.get(self.sync_variant.get(), "backup"),
            "custom_rules": self.custom_rules(),
            "jobs": self.job_list(),
            "active_job": self._doc.get("active", ""),
            "page": {"offset": self._page_offset, "limit": self._page_size,
                     "category": self._page_category},
            "log": self._public_log(120),
        }

    def _public_log(self, n=120):
        with self._log_lock:
            return list(self._log_lines)[-n:]

    def plan_page(self, offset=0, limit=200, category=None, hide_equal=False):
        with self._lock:
            plan = self._plan
        if plan is None:
            return {"ok": False, "error": "还没有对比结果", "total": 0,
                    "offset": 0, "limit": 0, "rows": []}
        page = plan.page(offset, limit, category, hide_equal=hide_equal)
        page["ok"] = True
        return page

    def export_plan_csv(self, path):
        text = self.plan_csv_text()
        if text is None:
            return False, "还没有对比结果"
        try:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        except Exception as e:              # noqa: BLE001
            return False, "导出失败：%s" % e
        return True, path

    def plan_csv_text(self):
        """完整计划 CSV 文本（带 BOM）；没有计划返回 None。Web 导出直接下载它。"""
        with self._lock:
            plan = self._plan
        if plan is None:
            return None
        import io
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["目录对", "分类", "相对路径", "左端大小", "左端修改时间",
                    "右端大小", "右端修改时间", "动作", "原因", "状态", "错误"])
        for it in plan.iter_rows():
            d = it.to_dict(plan.job.get("variant"))
            w.writerow([it.pair_id, d["category_label"], it.rel,
                        d["l_size"], d["l_mtime"], d["r_size"], d["r_mtime"],
                        d["action_label"], d["reason"],
                        d["status"], d["error"] or ""])
        return "\ufeff" + buf.getvalue()

    # ==================== 界面 ====================

    def _endpoint_text(self, ep):
        if ep.get("kind") == "ftp":
            return "FTP %s%s%s" % (
                ("[" + ep.get("profile", "") + "] ") if ep.get("profile") else "",
                ep.get("path", ""), "")
        return "本地 " + ep.get("path", "")

    def _pair_line(self, p):
        return "%s  →  %s" % (self._endpoint_text(p["left"]),
                              self._endpoint_text(p["right"]))

    def _build_sync_tab(self, main):
        self._tab = main
        main.columnconfigure(0, weight=1)

        # ---- ① 目录对 ----
        pg = ttkbootstrap.Labelframe(main, text="目录对（左端 = 源 / 备份来源，右端 = 备份 / 目标）")
        pg.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        pg.columnconfigure(0, weight=1)
        jrow = ttkbootstrap.Frame(pg)
        jrow.grid(row=0, column=0, columnspan=3, sticky="ew", padx=6, pady=(4, 0))
        ttkbootstrap.Label(jrow, text="同步任务").pack(side="left")
        self.sync_job_combo = ttk.Combobox(jrow, state="readonly", width=16)
        self.sync_job_combo.pack(side="left", padx=(4, 8))
        self.sync_job_combo.bind("<<ComboboxSelected>>", self._on_job_select)
        self.sync_job_new_btn = ttkbootstrap.Button(
            jrow, text="新建…", command=self._on_job_new,
            bootstyle="secondary-outline")
        self.sync_job_new_btn.pack(side="left", padx=(0, 3))
        self.sync_job_saveas_btn = ttkbootstrap.Button(
            jrow, text="另存为…", command=self._on_job_save_as,
            bootstyle="secondary-outline")
        self.sync_job_saveas_btn.pack(side="left", padx=(0, 3))
        self.sync_job_delete_btn = ttkbootstrap.Button(
            jrow, text="删除", command=self._on_job_delete,
            bootstyle="secondary-outline")
        self.sync_job_delete_btn.pack(side="left")
        self.sync_jobs_manage_btn = ttkbootstrap.Button(
            jrow, text="管理…", command=self._on_jobs_manage,
            bootstyle="secondary-outline")
        self.sync_jobs_manage_btn.pack(side="left", padx=(3, 0))
        self.sync_sched_btn = ttkbootstrap.Button(
            jrow, text="定时…", command=self._on_schedule_sync,
            bootstyle="secondary-outline")
        self.sync_sched_btn.pack(side="left", padx=(4, 0))
        self.sync_realtime_btn = ttkbootstrap.Button(
            jrow, text="实时监控", command=self._on_realtime,
            bootstyle="secondary-outline")
        self.sync_realtime_btn.pack(side="left", padx=(4, 0))
        # 列表仍是"当前选中项"的唯一模型（Web 替身也靠它）；Tk 档画成左右并排的卡片
        self.sync_pairs_list = tk.Listbox(
            pg, height=2, exportselection=False, activestyle="none",
            relief="flat", borderwidth=0, highlightthickness=1)
        self.sync_pair_canvas = tk.Canvas(
            pg, height=84, relief="flat", borderwidth=0, highlightthickness=1,
            highlightbackground="#dfe3e8", highlightcolor="#dfe3e8")
        self.sync_pair_canvas.grid(row=1, column=0, sticky="ew", padx=(6, 4), pady=4)
        ui_dnd.register_drop(self.sync_pair_canvas, self._on_drop_pair_cards)
        self._pair_cards_inner = tk.Frame(self.sync_pair_canvas)
        self._pair_cards_window = self.sync_pair_canvas.create_window(
            (0, 0), window=self._pair_cards_inner, anchor="nw")
        self._pair_sb = ttkbootstrap.Scrollbar(pg, orient="vertical",
                                               command=self.sync_pair_canvas.yview)
        self._pair_sb.grid(row=1, column=1, sticky="ns", pady=4)
        self.sync_pair_canvas.configure(yscrollcommand=self._pair_sb.set)
        self._pair_cards_inner.bind(
            "<Configure>",
            lambda e: self.sync_pair_canvas.configure(
                scrollregion=self.sync_pair_canvas.bbox("all")))
        self.sync_pair_canvas.bind(
            "<Configure>",
            lambda e: self.sync_pair_canvas.itemconfigure(
                self._pair_cards_window, width=e.width))
        pbtns = ttkbootstrap.Frame(pg)
        pbtns.grid(row=1, column=2, sticky="ne", padx=6, pady=4)
        self.sync_add_pair_btn = ttkbootstrap.Button(
            pbtns, text="添加目录对…", command=self._on_add_pair,
            bootstyle="secondary-outline")
        self.sync_add_pair_btn.pack(fill="x", pady=(0, 3))
        self.sync_edit_pair_btn = ttkbootstrap.Button(
            pbtns, text="编辑…", command=self._on_edit_pair,
            bootstyle="secondary-outline")
        self.sync_edit_pair_btn.pack(fill="x", pady=(0, 3))
        self.sync_remove_pair_btn = ttkbootstrap.Button(
            pbtns, text="删除", command=self._on_remove_pair,
            bootstyle="secondary-outline")
        self.sync_remove_pair_btn.pack(fill="x")

        # ---- ② 同步设置 ----
        og = ttkbootstrap.Labelframe(main, text="同步设置")
        og.grid(row=1, column=0, sticky="ew", pady=(0, 4))
        r1 = ttkbootstrap.Frame(og)
        r1.pack(fill="x", padx=6, pady=(4, 0))
        ttkbootstrap.Label(r1, text="模式").pack(side="left")
        ttk.OptionMenu(r1, self.sync_variant, _VARIANT_LABELS[0], *_VARIANT_LABELS
                       ).pack(side="left", padx=(4, 10))
        ttkbootstrap.Label(r1, text="比较").pack(side="left")
        ttk.OptionMenu(r1, self.sync_compare, _COMPARE_LABELS[0], *_COMPARE_LABELS
                       ).pack(side="left", padx=(4, 10))
        ttkbootstrap.Label(r1, text="容差(秒)").pack(side="left")
        ttkbootstrap.Spinbox(r1, from_=config.SYNC_TOLERANCE_RANGE[0],
                             to=config.SYNC_TOLERANCE_RANGE[1], width=5,
                             textvariable=self.sync_tolerance).pack(side="left", padx=(4, 10))
        ttkbootstrap.Label(r1, text="并发(扫描/复制)").pack(side="left")
        ttkbootstrap.Spinbox(r1, from_=config.SYNC_THREADS_RANGE[0],
                             to=config.SYNC_THREADS_RANGE[1], width=3,
                             textvariable=self.sync_threads).pack(side="left", padx=(4, 0))

        r2 = ttkbootstrap.Frame(og)
        r2.pack(fill="x", padx=6, pady=(4, 0))
        ttkbootstrap.Checkbutton(r2, text="允许删除（镜像/双向；删除的文件进版本目录）",
                                 variable=self.sync_allow_delete,
                                 bootstyle="round-toggle").pack(side="left", padx=(0, 10))
        ttkbootstrap.Checkbutton(r2, text="同步空目录", variable=self.sync_empty_dirs,
                                 bootstyle="round-toggle").pack(side="left")

        r3 = ttkbootstrap.Frame(og)
        r3.pack(fill="x", padx=6, pady=(4, 4))
        ttkbootstrap.Label(r3, text="文件类型过滤").pack(side="left")
        self.sync_filter_entry = ttkbootstrap.Entry(
            r3, textvariable=self.sync_file_filter, width=30)
        self.sync_filter_entry.pack(side="left", padx=(4, 0), fill="x", expand=True)
        ttkbootstrap.Label(r3, text="如 .dcm,.txt").pack(side="left", padx=(6, 0))
        self.sync_custom_rules_btn = ttkbootstrap.Button(
            r3, text="自定义规则…", command=self._on_custom_rules,
            bootstyle="secondary-outline")
        self.sync_custom_rules_btn.pack(side="left", padx=(8, 0))
        self.sync_filter_btn = ttkbootstrap.Button(
            r3, text="高级设置…", command=self._on_advanced_filter,
            bootstyle="secondary-outline")
        self.sync_filter_btn.pack(side="left", padx=(4, 0))

        # ---- ③ 操作 + 进度 + 状态 ----
        ag = ttkbootstrap.Frame(main)
        ag.grid(row=2, column=0, sticky="ew", pady=(0, 4))
        ab = ttkbootstrap.Frame(ag)
        ab.pack(fill="x")
        self.sync_compare_btn = ttkbootstrap.Button(
            ab, text="对比", command=self.compare, bootstyle="primary", width=8)
        self.sync_compare_btn.pack(side="left", padx=(0, 4))
        self.sync_start_btn = ttkbootstrap.Button(
            ab, text="开始同步", command=self._on_start, bootstyle="success", width=10)
        self.sync_start_btn.pack(side="left", padx=(0, 4))
        self.sync_stop_btn = ttkbootstrap.Button(
            ab, text="停止", command=self.stop, bootstyle="secondary-outline", width=6)
        self.sync_stop_btn.pack(side="left", padx=(0, 4))
        self.sync_cleanup_btn = ttkbootstrap.Button(
            ab, text="清理备份独有文件…", command=self._on_cleanup,
            bootstyle="secondary-outline")
        self.sync_cleanup_btn.pack(side="left", padx=(0, 4))
        self.sync_reset_btn = ttkbootstrap.Button(
            ab, text="重置同步记录", command=self._on_reset,
            bootstyle="secondary-outline")
        self.sync_reset_btn.pack(side="left")
        self.sync_progress = ttkbootstrap.Progressbar(ag, maximum=100, value=0)
        self.sync_progress.pack(fill="x", pady=(4, 2))
        self.sync_status_label = ttkbootstrap.Label(ag, textvariable=self._summary_var,
                                                     anchor="w", justify="left")
        self.sync_status_label.pack(fill="x")
        self._status_var = tk.StringVar(value="")

        # ---- ④ 计划 ----
        sg = ttkbootstrap.Labelframe(main, text="计划（先对比；确认后才会执行）")
        sg.grid(row=3, column=0, sticky="nsew", pady=(0, 4))
        main.rowconfigure(3, weight=1)
        sg.columnconfigure(0, weight=1)
        top = ttkbootstrap.Frame(sg)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", padx=6, pady=(4, 0))
        ttkbootstrap.Label(top, text="分类筛选").pack(side="left")
        self.sync_category_filter = ttk.Combobox(
            top, state="readonly", width=16,
            values=["全部"] + [R.CATEGORY_LABELS[c] for c in R.CATEGORIES])
        self.sync_category_filter.set("全部")
        self.sync_category_filter.pack(side="left", padx=(4, 6))
        self.sync_category_filter.bind("<<ComboboxSelected>>", self._on_category_change)
        ttkbootstrap.Checkbutton(
            top, text="只看差异", variable=self._tk_only_diff,
            command=self._on_tk_filter_change,
            bootstyle="round-toggle").pack(side="left", padx=(0, 6))
        ttkbootstrap.Label(top, text="搜索").pack(side="left")
        self._tk_search_entry = ttkbootstrap.Entry(
            top, textvariable=self._tk_search, width=10)
        self._tk_search_entry.pack(side="left", padx=(4, 6))
        self._tk_search_entry.bind("<KeyRelease>", lambda e: self._on_tk_filter_change())
        ttkbootstrap.Label(top, text="排序").pack(side="left")
        self._tk_sort_combo = ttk.Combobox(
            top, state="readonly", width=11, values=_TK_SORT_VALUES)
        self._tk_sort_combo.set(_TK_SORT_VALUES[0])
        self._tk_sort_combo.pack(side="left", padx=(4, 6))
        self._tk_sort_combo.bind("<<ComboboxSelected>>", self._on_tk_sort_change)
        self.sync_expand_all_btn = ttkbootstrap.Button(
            top, text="全部折叠", command=self._on_tk_expand_toggle,
            bootstyle="secondary-outline")
        self.sync_expand_all_btn.pack(side="left")
        self.sync_prev_page_btn = ttkbootstrap.Button(
            top, text="上一页", command=lambda: self._page_step(-1),
            bootstyle="secondary-outline")
        self.sync_next_page_btn = ttkbootstrap.Button(
            top, text="下一页", command=lambda: self._page_step(+1),
            bootstyle="secondary-outline")
        self.sync_export_plan_btn = ttkbootstrap.Button(
            top, text="导出 CSV", command=self._on_export_plan,
            bootstyle="secondary-outline")
        self.sync_export_plan_btn.pack(side="right")

        self.sync_plan_list = tk.Listbox(
            sg, height=4, exportselection=False, activestyle="none",
            relief="flat", borderwidth=0, highlightthickness=1)
        self.sync_plan_list.grid(row=1, column=0, sticky="nsew", padx=(6, 4), pady=4)
        sg.rowconfigure(1, weight=1)
        self._plan_sb = ttkbootstrap.Scrollbar(sg, orient="vertical",
                                               command=self.sync_plan_list.yview)
        self._plan_sb.grid(row=1, column=1, sticky="ns", padx=(0, 6), pady=4)
        self.sync_plan_list.configure(yscrollcommand=self._plan_sb.set)
        self.sync_plan_list.bind("<Button-1>", self._on_plan_click)
        self.sync_plan_list.bind("<Double-Button-1>", self._on_plan_double_click)
        self.sync_plan_list.bind("<Button-3>", self._on_plan_context_menu)
        self.sync_summary_label = ttkbootstrap.Label(
            sg, textvariable=self._summary_var, anchor="w")
        self.sync_summary_label.grid(row=2, column=0, columnspan=2, sticky="ew",
                                     padx=6, pady=(0, 4))
        self.sync_thumb_label = tk.Label(sg, text="", anchor="w")
        self.sync_thumb_label.grid(row=3, column=0, columnspan=2, sticky="w",
                                   padx=6, pady=(0, 4))

        # ---- ⑤ 日志 ----
        lg = ttkbootstrap.Labelframe(main, text="同步日志")
        lg.grid(row=4, column=0, sticky="ew")
        lg.columnconfigure(0, weight=1)
        self.sync_log = tk.Text(lg, height=3, wrap="none", relief="flat",
                                borderwidth=0, highlightthickness=0)
        self.sync_log.grid(row=0, column=0, sticky="ew", padx=6, pady=4)
        self._log_sb = ttkbootstrap.Scrollbar(lg, orient="vertical",
                                              command=self.sync_log.yview)
        self._log_sb.grid(row=0, column=1, sticky="ns", padx=(0, 6), pady=4)
        self.sync_log.configure(yscrollcommand=self._log_sb.set, state="disabled")

        self._built = True
        self._refresh_pairs_list()
        self._refresh_job_combo()
        self.root.after(_TICK_MS, self._tick)

    # ---------- 目录对列表 / 对话框 ----------

    def _refresh_pairs_list(self):
        if not self._built:
            return
        self.sync_pairs_list.delete(0, "end")
        for p in self._active_job().get("pairs", []):
            self.sync_pairs_list.insert("end", self._pair_line(p))
        self._refresh_pair_cards()

    # ---------- 目录对卡片（Tk 档；Web 档由页面自己的卡片渲染） ----------

    def _refresh_pair_cards(self):
        if not self._built or hasattr(self.sync_pairs_list, "_kind"):
            return
        inner = self._pair_cards_inner
        for ch in inner.winfo_children():
            ch.destroy()
        pairs = self._active_job().get("pairs", [])
        sel = set(self.sync_pairs_list.curselection())
        if not pairs:
            tk.Label(inner, text="还没有目录对：点右上角「添加目录对…」。",
                     bg="#ffffff", fg="#7e8081").pack(anchor="w", padx=8, pady=12)
        for i, p in enumerate(pairs):
            bg = "#f0f7ff" if i in sel else "#fbfcfe"
            card = tk.Frame(inner, bg=bg, highlightthickness=1,
                            highlightbackground="#7aa7e6" if i in sel else "#dfe6ee")
            card.pack(fill="x", padx=2, pady=2)
            hdr = tk.Frame(card, bg=bg)
            hdr.pack(fill="x")
            idx_lbl = tk.Label(hdr, text="目录对 %d" % (i + 1), bg=bg,
                               fg="#343a40", font=("Segoe UI", 9, "bold"))
            idx_lbl.pack(side="left", padx=(6, 4), pady=(2, 0))
            kind_lbl = tk.Label(
                hdr, text="%s → %s" % (p["left"].get("kind", "").upper(),
                                       p["right"].get("kind", "").upper()),
                bg=bg, fg="#1f6ac0", font=("Segoe UI", 8))
            kind_lbl.pack(side="left", pady=(2, 0))
            for text, cmd, pad in (
                    ("删除", lambda j=i: self._on_pair_card_delete(j), (2, 6)),
                    ("编辑", lambda j=i: self._on_pair_card_edit(j), (2, 0)),
                    ("⇄ 交换", lambda j=i: self._on_pair_swap(j), (2, 0))):
                b = ttkbootstrap.Button(hdr, text=text, command=cmd,
                                        bootstyle="secondary-outline", width=6 if text != "⇄ 交换" else 8)
                b.pack(side="right", padx=pad, pady=(2, 0))
            row = tk.Frame(card, bg=bg)
            row.pack(fill="x", padx=6, pady=(2, 4))
            for side, key in (("左", "left"), ("右", "right")):
                ep = p.get(key) or {}
                txt = "%s %s" % (side, ep.get("path") or "（未设置）")
                lbl = tk.Label(row, text=txt, anchor="w", bg=bg, fg="#495057",
                               font=("Consolas", 9))
                lbl.pack(side="left", fill="x", expand=True)
                lbl.bind("<Button-1>", lambda e, j=i: self._select_pair_index(j))
            for w in (card, hdr, idx_lbl, kind_lbl):
                w.bind("<Button-1>", lambda e, j=i: self._select_pair_index(j))
        inner.update_idletasks()
        try:
            self.sync_pair_canvas.configure(
                scrollregion=self.sync_pair_canvas.bbox("all"))
        except Exception:
            pass

    def _select_pair_index(self, i):
        try:
            self.sync_pairs_list.selection_clear(0, "end")
            self.sync_pairs_list.selection_set(i)
            self.sync_pairs_list.activate(i)
        except Exception:
            pass
        self._refresh_pair_cards()

    def _on_pair_swap(self, i):
        pairs = self._active_job().get("pairs", [])
        if not (0 <= i < len(pairs)) or self._is_busy():
            return
        if not messagebox.askyesno(
                "交换左右端",
                "交换左右端后，这对目录的同步记录会被清空（下次要重新对比）。\n确定交换吗？"):
            return
        ok, msg = self.swap_pair(pairs[i]["id"])
        if not ok:
            messagebox.showerror("交换左右端", msg)

    def _on_pair_card_edit(self, i):
        self._select_pair_index(i)
        self._on_edit_pair()

    def _on_pair_card_delete(self, i):
        self._select_pair_index(i)
        self._on_remove_pair()

    # ---------- 任务管理（Tk） ----------

    def _on_jobs_manage(self):
        top = tk.Toplevel(self.root)
        top.title("同步任务管理")
        top.transient(self.root)
        top.grab_set()
        frm = ttkbootstrap.Frame(top, padding=10)
        frm.pack(fill="both", expand=True)
        lb = tk.Listbox(frm, height=8, width=70, exportselection=False)
        lb.pack(fill="both", expand=True)

        def refresh():
            lb.delete(0, "end")
            for j in self.job_list():
                lb.insert("end", "%s  ·  %s  ·  %d 对目录%s" % (
                    j.get("name", ""),
                    config.SYNC_VARIANT_LABELS.get(j.get("variant"), j.get("variant", "")),
                    j.get("pairs", 0), "  [当前]" if j.get("active") else ""))
            if lb.size() and not lb.curselection():
                lb.selection_set(0)

        def chosen():
            s = lb.curselection()
            if not s:
                return None
            jobs = self.job_list()
            idx = int(s[0])
            return jobs[idx] if 0 <= idx < len(jobs) else None

        def do_switch():
            j = chosen()
            if j is None:
                return
            ok, msg = self.select_job(j["id"])
            if not ok:
                messagebox.showerror("切换同步任务", msg)
                return
            refresh()

        def do_rename():
            j = chosen()
            if j is None:
                return
            name = simpledialog.askstring("重命名同步任务", "新任务名：",
                                          initialvalue=j["name"], parent=top)
            if name is None:
                return
            ok, msg = self.rename_job(j["id"], name)
            if not ok:
                messagebox.showerror("重命名同步任务", msg)
                return
            refresh()

        def do_delete():
            j = chosen()
            if j is None:
                return
            if len(self.job_list()) <= 1:
                messagebox.showinfo("删除同步任务", "至少保留一个同步任务")
                return
            if not messagebox.askyesno(
                    "删除同步任务",
                    "删除同步任务「%s」？\n\n它的目录对设置和同步记录会被删除（两端文件不受影响）。"
                    % j.get("name", ""), parent=top):
                return
            ok, msg = self.delete_job(j["id"])
            if not ok:
                messagebox.showerror("删除同步任务", msg)
                return
            refresh()

        def do_new():
            name = simpledialog.askstring("新建同步任务", "任务名：", parent=top)
            if name is None:
                return
            ok, msg = self.new_job(name)
            if not ok:
                messagebox.showerror("新建同步任务", msg)
                return
            refresh()

        def do_import_ffs():
            path = filedialog.askopenfilename(
                title="导入 FreeFileSync 配置",
                filetypes=[("FFS 配置", "*.ffs_batch *.ffs_gui *.xml"),
                           ("所有文件", "*.*")],
                parent=top)
            if not path:
                return
            ok, msg = self.import_ffs_job_file(path)
            if not ok:
                messagebox.showerror("导入 FFS 配置", msg, parent=top)
                return
            refresh()

        def do_export_ffs():
            j = chosen()
            if j is None:
                return
            path = filedialog.asksaveasfilename(
                title="导出 FreeFileSync 配置",
                defaultextension=".ffs_batch",
                initialfile=(j.get("name") or "sync") + ".ffs_batch",
                filetypes=[("FFS 配置", "*.ffs_batch"), ("所有文件", "*.*")],
                parent=top)
            if not path:
                return
            ok, msg = self.export_ffs_job_file(path, j["id"])
            if not ok:
                messagebox.showerror("导出 FFS 配置", msg, parent=top)
                return
            messagebox.showinfo("导出 FFS 配置", "已导出：%s" % msg, parent=top)

        btns = ttkbootstrap.Frame(frm)
        btns.pack(fill="x", pady=(8, 0))
        ttkbootstrap.Button(btns, text="切换", command=do_switch,
                            bootstyle="primary").pack(side="left")
        ttkbootstrap.Button(btns, text="重命名…", command=do_rename,
                            bootstyle="secondary-outline").pack(side="left", padx=(4, 0))
        ttkbootstrap.Button(btns, text="删除", command=do_delete,
                            bootstyle="secondary-outline").pack(side="left", padx=(4, 0))
        ttkbootstrap.Button(btns, text="新建…", command=do_new,
                            bootstyle="secondary-outline").pack(side="left", padx=(4, 0))
        ttkbootstrap.Button(btns, text="导入 FFS XML…", command=do_import_ffs,
                            bootstyle="secondary-outline").pack(side="left", padx=(4, 0))
        ttkbootstrap.Button(btns, text="导出 FFS XML…", command=do_export_ffs,
                            bootstyle="secondary-outline").pack(side="left", padx=(4, 0))
        ttkbootstrap.Button(btns, text="关闭", command=top.destroy,
                            bootstyle="secondary-outline").pack(side="right")
        refresh()
        top.wait_window(top)

    def _selected_pair(self):
        sel = self.sync_pairs_list.curselection()
        if not sel:
            return None
        pairs = self._active_job().get("pairs", [])
        i = int(sel[0])
        return pairs[i] if 0 <= i < len(pairs) else None

    def _on_add_pair(self):
        if self._is_busy():
            return
        self._pair_dialog(None)

    def _on_drop_pair_cards(self, paths):
        for p in paths or ():
            if os.path.isdir(p):
                self._pair_dialog({
                    "id": "", "left": {"kind": "local", "path": p,
                                       "profile": ""},
                    "right": {"kind": "local", "path": "", "profile": ""},
                    "include_patterns": "", "exclude_patterns": ""})
                return

    def _on_job_select(self, _event=None):
        name = self.sync_job_combo.get()
        job = self._job_by_name(name)
        if job is None:
            return
        ok, msg = self.select_job(job["id"])
        if not ok:
            messagebox.showerror("同步任务", msg)
            self._refresh_job_combo()

    def _on_job_new(self):
        if self._is_busy():
            return
        name = simpledialog.askstring("新建同步任务", "任务名：", parent=self.root)
        if name is None:
            return
        ok, msg = self.new_job(name)
        if not ok:
            messagebox.showerror("新建同步任务", msg)

    def _on_job_save_as(self):
        if self._is_busy():
            return
        initial = self._active_job().get("name", "") + " 副本"
        name = simpledialog.askstring("另存为同步任务", "任务名：",
                                      initialvalue=initial, parent=self.root)
        if name is None:
            return
        ok, msg = self.save_job_as(name)
        if not ok:
            messagebox.showerror("另存为同步任务", msg)

    def _on_job_delete(self):
        if self._is_busy():
            return
        job = self._active_job()
        if len(self._doc.get("jobs", [])) <= 1:
            messagebox.showinfo("删除同步任务", "至少保留一个同步任务")
            return
        if not messagebox.askyesno(
                "删除同步任务",
                "删除同步任务「%s」？\n\n它的目录对设置和同步记录会被删除（两端文件不受影响）。"
                % job.get("name", "")):
            return
        ok, msg = self.delete_job(job["id"])
        if not ok:
            messagebox.showerror("删除同步任务", msg)

    def _on_schedule_sync(self):
        if self._is_busy():
            return
        job, rec = self._sync_schedule_prefill()
        if rec is None:
            messagebox.showerror("定时同步", "请先给同步任务添加目录对")
            return
        sched = getattr(self._host, "_sched", None)
        if sched is None:
            messagebox.showerror("定时同步", "定时任务页不可用")
            return
        dlg = ui_dialogs.ScheduleDialog(
            self.root, initial=rec, params=dict(rec.get("params") or {}),
            params_preview="同步任务：%s（按同步页当前任务设置执行）" %
                           job.get("name", ""))
        self.root.wait_window(dlg)
        if dlg.result is None:
            return
        try:
            sched._sched_save(dlg.result)
        except Exception as e:              # noqa: BLE001
            messagebox.showerror("定时同步", "保存定时同步失败：%s" % e)
            return
        self._log_line("已保存定时同步：%s" % dlg.result.get("name", ""))
        messagebox.showinfo(
            "定时同步", "已保存：%s\n\n到点由软件后台计划任务执行；"
            "以后点「定时…」可直接修改时间/周期/启停。" %
            dlg.result.get("name", ""))

    def _on_edit_pair(self):
        if self._is_busy():
            return
        p = self._selected_pair()
        if p is None:
            messagebox.showinfo("目录对", "先在列表里选中一条目录对")
            return
        self._pair_dialog(p)

    def _on_remove_pair(self):
        if self._is_busy():
            return
        p = self._selected_pair()
        if p is None:
            messagebox.showinfo("目录对", "先在列表里选中一条目录对")
            return
        if not messagebox.askyesno("删除目录对",
                                   "删除这条目录对？\n\n%s\n\n"
                                   "同时会清掉它的同步记录（不影响两端文件）。" % self._pair_line(p)):
            return
        ok, msg = self.remove_pair(p["id"])
        if not ok:
            messagebox.showerror("目录对", msg)

    def _pair_dialog(self, pair):
        profiles = self._profiles()
        pnames = [p.get("name", "") for p in profiles if p.get("name")]
        top = tk.Toplevel(self.root)
        top.title("编辑目录对" if pair else "添加目录对")
        top.transient(self.root)
        top.grab_set()
        frm = ttkbootstrap.Frame(top, padding=12)
        frm.pack(fill="both", expand=True)

        def side_vars(ep, default_kind):
            ep = ep or {}
            return (tk.StringVar(value=ep.get("kind", default_kind)),
                    tk.StringVar(value=ep.get("path", "")),
                    tk.StringVar(value=ep.get("profile", pnames[0] if pnames else "")))

        lk, lp, lpr = side_vars(pair["left"] if pair else None, "local")
        rk, rp, rpr = side_vars(pair["right"] if pair else None, "ftp" if pnames else "local")
        pinc = tk.StringVar(value=(pair or {}).get("include_patterns", ""))
        pexc = tk.StringVar(value=(pair or {}).get("exclude_patterns", ""))

        def add_side(row, title, kind, path, prof):
            ttkbootstrap.Label(frm, text=title, width=6).grid(row=row, column=0, sticky="w", pady=3)
            ttk.OptionMenu(frm, kind, kind.get(), "local", "ftp", "sftp").grid(
                row=row, column=1, sticky="w")
            ent = ttkbootstrap.Entry(frm, textvariable=path, width=46)
            ent.grid(row=row, column=2, sticky="ew", padx=4)
            ui_dnd.register_drop(
                ent, lambda paths, _kind=kind, _path=path:
                self._drop_pair_path(paths, _kind, _path))
            ttkbootstrap.Button(frm, text="浏览…", bootstyle="secondary-outline",
                                command=lambda: self._browse_into(kind, path, prof)
                                ).grid(row=row, column=3, padx=(0, 4))
            ttk.OptionMenu(frm, prof, prof.get(), *(pnames or [""])).grid(
                row=row, column=4, sticky="w")

        add_side(0, "左端", lk, lp, lpr)
        add_side(1, "右端", rk, rp, rpr)
        frm.columnconfigure(2, weight=1)
        ttkbootstrap.Label(frm, text="本对包含", width=8).grid(
            row=2, column=0, sticky="w", pady=3)
        ttkbootstrap.Entry(frm, textvariable=pinc, width=46).grid(
            row=2, column=2, sticky="ew", padx=4)
        ttkbootstrap.Label(frm, text="本对排除", width=8).grid(
            row=3, column=0, sticky="w", pady=3)
        ttkbootstrap.Entry(frm, textvariable=pexc, width=46).grid(
            row=3, column=2, sticky="ew", padx=4)
        ttkbootstrap.Label(
            frm, text="通配符用逗号/分号分隔；本对过滤与全局过滤同时生效（本对包含需再满足本对包含条件）。",
            justify="left").grid(row=4, column=0, columnspan=5, sticky="w", pady=(6, 0))
        ttkbootstrap.Label(
            frm, text="FTP / SFTP 端点选一个「设置」页里的配置名（SFTP 的端口按该配置的端口，通常 22）；本地端该选项无效。",
            justify="left").grid(row=5, column=0, columnspan=5, sticky="w", pady=(6, 0))
        btns = ttkbootstrap.Frame(frm)
        btns.grid(row=6, column=0, columnspan=5, sticky="e", pady=(10, 0))

        def do_save():
            payload = {
                "id": pair["id"] if pair else "",
                "left": {"kind": lk.get(), "path": lp.get().strip(),
                         "profile": lpr.get() if lk.get() != "local" else ""},
                "right": {"kind": rk.get(), "path": rp.get().strip(),
                          "profile": rpr.get() if rk.get() != "local" else ""},
                "include_patterns": pinc.get().strip(),
                "exclude_patterns": pexc.get().strip(),
            }
            ok, msg = self.save_pair(payload)
            if not ok:
                messagebox.showerror("目录对", msg, parent=top)
                return
            top.destroy()

        ttkbootstrap.Button(btns, text="保存", command=do_save, bootstyle="primary"
                            ).pack(side="left", padx=(0, 4))
        ttkbootstrap.Button(btns, text="取消", command=top.destroy,
                            bootstyle="secondary-outline").pack(side="left")
        top.wait_window(top)

    def _drop_pair_path(self, paths, kind, var):
        for p in paths or ():
            if os.path.isdir(p):
                kind.set("local")
                var.set(os.path.normpath(p))
                return

    def _browse_into(self, kind, var, prof=None):
        if kind.get() == "local":
            d = filedialog.askdirectory(initialdir=var.get() or None)
            if d:
                var.set(d)
            return
        self._remote_browse_dialog(kind.get(), var,
                                   prof.get() if prof is not None else "")

    def browse_remote(self, kind, profile, path):
        """给 Web 语义动作用：列远程子目录。"""
        return sync_core.list_remote_dirs(kind, self._profiles(), profile, path)

    def swap_pair(self, pair_id):
        """交换一个目录对的左右端（左右端对调）；同步基线一并清掉，避免按旧方向误判。"""
        if self._is_busy():
            return False, "任务运行中，不能交换左右"
        self._persist_options()
        job = self._active_job()
        pair = None
        for p in job.get("pairs", []):
            if p["id"] == pair_id:
                pair = p
                break
        if pair is None:
            return False, "目录对不存在"
        pair["left"], pair["right"] = pair["right"], pair["left"]
        if not config.save_sync_jobs(self._doc):
            return False, "保存失败"
        try:
            self._db.clear_sync_state([pair_id])
        except Exception:
            pass
        self._reset_plan_state("已交换目录对左右端；同步记录已清空，请重新对比")
        self._log_line("已交换目录对左右端：%s" % pair_id)
        return True, ""

    def _remote_browse_dialog(self, kind, target_var, profile_name):
        """FTP/SFTP 远程目录浏览（只列子目录；双击进入；选当前目录）。"""
        top = tk.Toplevel(self.root)
        top.title("浏览远程目录（%s）" % kind.upper())
        top.transient(self.root)
        top.grab_set()
        frm = ttkbootstrap.Frame(top, padding=10)
        frm.pack(fill="both", expand=True)
        path_var = tk.StringVar(value=target_var.get() or "/")
        row = ttkbootstrap.Frame(frm)
        row.pack(fill="x")
        ttkbootstrap.Label(row, text="远程目录").pack(side="left")
        ttkbootstrap.Entry(row, textvariable=path_var, width=40).pack(
            side="left", padx=4, fill="x", expand=True)
        lb = tk.Listbox(frm, height=14, width=60, exportselection=False)
        lb.pack(fill="both", expand=True, pady=(6, 4))
        status = ttkbootstrap.Label(frm, text="", anchor="w")
        status.pack(fill="x")
        btns = ttkbootstrap.Frame(frm)
        btns.pack(fill="x", pady=(6, 0))
        state = {"dirs": [], "parent": "/"}

        def load(path):
            r = sync_core.list_remote_dirs(kind, self._profiles(),
                                           profile_name, path or "/")
            if not r.get("ok"):
                status.configure(text="读取失败：%s" % r.get("error", ""))
                return
            state["dirs"] = r.get("dirs") or []
            state["parent"] = r.get("parent") or "/"
            path_var.set(r.get("path") or "/")
            lb.delete(0, "end")
            for d in state["dirs"]:
                lb.insert("end", d + "/")
            status.configure(text="共 %d 个子目录（双击进入）" % len(state["dirs"]))

        def enter(_event=None):
            sel = lb.curselection()
            if not sel:
                return
            name = state["dirs"][int(sel[0])]
            base = path_var.get().rstrip("/")
            load(base + "/" + name)

        def up():
            load(state["parent"])

        def pick():
            target_var.set(path_var.get())
            top.destroy()

        lb.bind("<Double-Button-1>", enter)
        ttkbootstrap.Button(btns, text="上级", command=up,
                            bootstyle="secondary-outline").pack(side="left")
        ttkbootstrap.Button(btns, text="转到", command=lambda: load(path_var.get()),
                            bootstyle="secondary-outline").pack(side="left", padx=(4, 0))
        ttkbootstrap.Button(btns, text="取消", command=top.destroy,
                            bootstyle="secondary-outline").pack(side="right")
        ttkbootstrap.Button(btns, text="选择此目录", command=pick,
                            bootstyle="primary").pack(side="right", padx=(0, 4))
        load(path_var.get())
        top.wait_window(top)

    # ---------- 开始 / 清理 / 重置 / 导出 ----------

    def _on_start(self):
        if self._is_busy():
            return
        with self._lock:
            plan = self._plan
            valid = self._plan_valid
        if plan is None or not valid:
            messagebox.showinfo("开始同步", "还没有可用的计划：请先点「对比」")
            return
        job = self._preview_job()
        if plan.job_token != sync_core.job_token(job):
            messagebox.showinfo("开始同步", "设置或目录对已变化，请重新对比")
            return
        a = plan.action_counts
        nmanual = a.get(R.ACT_MANUAL, 0)
        if nmanual:
            if not messagebox.askyesno(
                    "有冲突未处理",
                    "还有 %d 条冲突没有选择处理方式。\n"
                    "本次会跳过它们（两端都不动），其余按计划执行。\n\n继续吗？" % nmanual):
                return
        ndel = a.get(R.ACT_DELETE_R, 0) + a.get(R.ACT_DELETE_L, 0)
        if ndel:
            msg = ("本次计划会删除 %d 项（左端 %d / 右端 %d）。\n"
                   "被删的文件会先移到该端根目录下的 %s 版本目录，不会直接消失。\n\n"
                   "确定开始吗？") % (
                ndel, a.get(R.ACT_DELETE_L, 0), a.get(R.ACT_DELETE_R, 0),
                config.SYNC_VERSION_DIR)
            if not messagebox.askyesno("确认删除", msg):
                return
        self.start()

    def _on_cleanup(self):
        if self._is_busy():
            return
        cands = self.cleanup_candidates()
        if not cands:
            messagebox.showinfo("清理备份独有文件", "对比结果里没有「仅右端」的文件")
            return
        shown = cands[:500]
        top = tk.Toplevel(self.root)
        top.title("清理备份独有文件")
        top.transient(self.root)
        top.grab_set()
        frm = ttkbootstrap.Frame(top, padding=12)
        frm.pack(fill="both", expand=True)
        ttkbootstrap.Label(
            frm, justify="left",
            text="以下 %d 项是备份端独有文件（源端没有）。\n"
                 "选中的会移到备份端的 %s 版本目录，不会直接删除；\n"
                 "执行前会重新核实源端现在没有它们。"
                 % (len(cands), config.SYNC_VERSION_DIR)).pack(anchor="w")
        lb = tk.Listbox(frm, height=10, width=90, selectmode="extended",
                        exportselection=False)
        lb.pack(fill="both", expand=True, pady=(8, 4))
        sb = ttkbootstrap.Scrollbar(frm, orient="vertical", command=lb.yview)
        sb.pack(side="right", fill="y")
        lb.configure(yscrollcommand=sb.set)
        for c in shown:
            lb.insert("end", c["rel"])
        lb.selection_set(0, "end")
        note = ""
        if len(cands) > len(shown):
            note = "（共 %d 项，这里只列出前 %d 项；可分批清理）" % (
                len(cands), len(shown))
        ttkbootstrap.Label(frm, text=note).pack(anchor="w")
        btns = ttkbootstrap.Frame(frm)
        btns.pack(anchor="e", pady=(8, 0))

        def do_clean():
            idxs = lb.curselection()
            if not idxs:
                messagebox.showinfo("清理备份独有文件", "没有选中任何项", parent=top)
                return
            targets = [{"pair_id": shown[i]["pair_id"], "rel": shown[i]["rel"]}
                       for i in idxs]
            top.destroy()
            self.cleanup(targets)

        ttkbootstrap.Button(btns, text="清理选中", command=do_clean,
                            bootstyle="primary").pack(side="left", padx=(0, 4))
        ttkbootstrap.Button(btns, text="取消", command=top.destroy,
                            bootstyle="secondary-outline").pack(side="left")
        top.wait_window(top)

    def _on_reset(self):
        if self._is_busy():
            return
        if not messagebox.askyesno(
                "重置同步记录",
                "清空当前任务所有目录对的同步记录？\n\n"
                "下次对比会按「首次同步」处理（FTP 上传不保留修改时间时可能误判新/旧）。\n"
                "不会删除两端文件。"):
            return
        self.reset_baseline()

    def _on_custom_rules(self):
        if self._is_busy():
            return
        rules = self.custom_rules()
        label_to_code = {v: k for k, v in config.SYNC_CUSTOM_ACTION_LABELS.items()}
        labels = [config.SYNC_CUSTOM_ACTION_LABELS[a] for a in config.SYNC_CUSTOM_ACTIONS]
        top = tk.Toplevel(self.root)
        top.title("自定义同步规则")
        top.transient(self.root)
        top.grab_set()
        frm = ttkbootstrap.Frame(top, padding=12)
        frm.pack(fill="both", expand=True)
        ttkbootstrap.Label(
            frm, justify="left",
            text="选「自定义」模式时按这张表执行。删除类动作仍受「允许删除」开关约束，"
                 "被删/被覆盖的文件进版本目录。").grid(row=0, column=0, columnspan=2,
                                                        sticky="w", pady=(0, 8))
        vars_ = {}
        for i, key in enumerate(config.SYNC_CUSTOM_CATEGORIES, start=1):
            ttkbootstrap.Label(frm, text=config.SYNC_CUSTOM_CATEGORY_LABELS[key],
                               width=24, anchor="w").grid(row=i, column=0, sticky="w", pady=2)
            var = tk.StringVar(value=config.SYNC_CUSTOM_ACTION_LABELS.get(
                rules.get(key, "skip"), labels[-1]))
            vars_[key] = var
            ttk.OptionMenu(frm, var, var.get(), *labels).grid(row=i, column=1, sticky="w")
        btns = ttkbootstrap.Frame(frm)
        btns.grid(row=len(config.SYNC_CUSTOM_CATEGORIES) + 1, column=0, columnspan=2,
                  sticky="e", pady=(10, 0))

        def do_save():
            chosen = {k: label_to_code.get(v.get(), "skip") for k, v in vars_.items()}
            ok, msg = self.save_custom_rules(chosen)
            if not ok:
                messagebox.showerror("自定义规则", msg, parent=top)
                return
            top.destroy()

        ttkbootstrap.Button(btns, text="保存", command=do_save,
                            bootstyle="primary").pack(side="left", padx=(0, 4))
        ttkbootstrap.Button(btns, text="取消", command=top.destroy,
                            bootstyle="secondary-outline").pack(side="left")
        top.wait_window(top)

    def _on_advanced_filter(self):
        if self._is_busy():
            return
        top = tk.Toplevel(self.root)
        top.title("高级设置")
        top.transient(self.root)
        top.grab_set()
        frm = ttkbootstrap.Frame(top, padding=12)
        frm.pack(fill="both", expand=True)
        ttkbootstrap.Label(
            frm, justify="left", wraplength=560,
            text="通配符用逗号/分号分隔（如 *.tmp, cache/*），匹配相对路径、不区分大小写。\n"
                 "大小单位 KB、年龄单位天；0 = 不限。年龄过滤遇到读不到修改时间的文件会跳过。\n"
                 "扩展名过滤在上面那一行；这里的条件对两端同时生效。\n"
                 "版本保留天数：超过这个天数的 .transfer_versions 版本目录会在同步成功后自动清理；0 = 不清理。\n"
                 "旧文件去向：版本目录 / Windows 回收站（仅本地盘）/ 永久删除（不可恢复）；\n"
                 "UNC、FTP、SFTP 选回收站时仍回退版本目录。").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        fields = [
            ("包含通配符", self.sync_include_patterns, 44),
            ("排除通配符", self.sync_exclude_patterns, 44),
            ("最小大小(KB)", self.sync_min_size_kb, 8),
            ("最大大小(KB)", self.sync_max_size_kb, 8),
            ("最小年龄(天)", self.sync_min_age_days, 8),
            ("最大年龄(天)", self.sync_max_age_days, 8),
            ("版本保留(天)", self.sync_version_keep_days, 8),
            ("版本保留(份)", self.sync_version_keep_max, 8),
            ("至少保留(份)", self.sync_version_keep_min, 8),
        ]
        old_vals = [(var, var.get()) for _label, var, _w in fields]
        old_naming = self.sync_version_naming.get()
        old_vals.append((self.sync_version_naming, old_naming))
        old_delete_mode = self.sync_delete_mode.get()
        old_vals.append((self.sync_delete_mode, old_delete_mode))
        old_verify = bool(self.sync_verify_copied_files.get())
        old_moves = bool(self.sync_detect_moves.get())
        old_symlink = self.sync_symlink_mode.get()
        old_bg = bool(self.sync_background_priority.get())
        old_vdir = self.sync_version_dir.get()
        old_cancel = bool(self.sync_cancel_on_error.get())
        old_lock = bool(self.sync_lock_directories.get())
        old_changes = bool(self.sync_custom_use_changes.get())
        old_vss = bool(self.sync_vss.get())
        old_perms = bool(self.sync_copy_permissions.get())
        old_long = bool(self.sync_long_paths.get())
        for i, (label, var, width) in enumerate(fields, start=1):
            ttkbootstrap.Label(frm, text=label, width=14, anchor="w").grid(
                row=i, column=0, sticky="w", pady=2)
            ttkbootstrap.Entry(frm, textvariable=var, width=width).grid(
                row=i, column=1, sticky="w", pady=2)
        ttkbootstrap.Label(frm, text="版本命名", width=14, anchor="w").grid(
            row=len(fields) + 1, column=0, sticky="w", pady=2)
        ttkbootstrap.Combobox(
            frm, textvariable=self.sync_version_naming,
            values=_VERSION_NAMING_LABELS, state="readonly",
            width=40).grid(row=len(fields) + 1, column=1, sticky="w", pady=2)
        ttkbootstrap.Label(frm, text="旧文件去向", width=14, anchor="w").grid(
            row=len(fields) + 2, column=0, sticky="w", pady=2)
        ttkbootstrap.Combobox(
            frm, textvariable=self.sync_delete_mode,
            values=_DELETE_MODE_LABELS, state="readonly",
            width=40).grid(row=len(fields) + 2, column=1, sticky="w", pady=2)
        ttkbootstrap.Checkbutton(
            frm, text="复制后二进制校验（VerifyCopiedFiles，耗时翻倍）",
            variable=self.sync_verify_copied_files).grid(
                row=len(fields) + 3, column=0, columnspan=2,
                sticky="w", pady=(4, 0))
        ttkbootstrap.Checkbutton(
            frm, text="检测移动文件（保存 file ID 到基线，需下次对比才生效）",
            variable=self.sync_detect_moves).grid(
                row=len(fields) + 4, column=0, columnspan=2,
                sticky="w", pady=(4, 0))
        ttkbootstrap.Label(frm, text="符号链接", width=14, anchor="w").grid(
            row=len(fields) + 5, column=0, sticky="w", pady=2)
        ttkbootstrap.Combobox(
            frm, textvariable=self.sync_symlink_mode,
            values=_SYMLINK_MODE_LABELS, state="readonly",
            width=40).grid(row=len(fields) + 5, column=1, sticky="w", pady=2)
        ttkbootstrap.Checkbutton(
            frm, text="后台低优先级运行（RunWithBackgroundPriority）",
            variable=self.sync_background_priority).grid(
                row=len(fields) + 6, column=0, columnspan=2,
                sticky="w", pady=(4, 0))
        ttkbootstrap.Label(frm, text="版本目录名", width=14, anchor="w").grid(
            row=len(fields) + 7, column=0, sticky="w", pady=2)
        ttkbootstrap.Entry(frm, textvariable=self.sync_version_dir, width=44).grid(
            row=len(fields) + 7, column=1, sticky="w", pady=2)
        ttkbootstrap.Checkbutton(
            frm, text="遇到第一个错误就停止（Cancel；默认忽略继续）",
            variable=self.sync_cancel_on_error).grid(
                row=len(fields) + 8, column=0, columnspan=2,
                sticky="w", pady=(4, 0))
        ttkbootstrap.Checkbutton(
            frm, text="同步时锁住目录（LockDirectoriesDuringSync，仅本地/UNC 根）",
            variable=self.sync_lock_directories).grid(
                row=len(fields) + 9, column=0, columnspan=2,
                sticky="w", pady=(4, 0))
        ttkbootstrap.Checkbutton(
            frm, text="自定义规则按数据库检测到的变化（需先有基线；自定义模式生效）",
            variable=self.sync_custom_use_changes).grid(
                row=len(fields) + 10, column=0, columnspan=2,
                sticky="w", pady=(4, 0))
        ttkbootstrap.Checkbutton(
            frm, text="使用卷影复制读取被占用的源文件（VSS，需管理员；仅本地磁盘）",
            variable=self.sync_vss).grid(
                row=len(fields) + 11, column=0, columnspan=2,
                sticky="w", pady=(4, 0))
        ttkbootstrap.Checkbutton(
            frm, text="复制本地文件权限/ACL（CopyFilePermissions，需权限；默认不复制）",
            variable=self.sync_copy_permissions).grid(
                row=len(fields) + 12, column=0, columnspan=2,
                sticky="w", pady=(4, 0))
        ttkbootstrap.Checkbutton(
            frm, text="使用扩展长路径（\\\\?\\，支持超过 260 字符路径）",
            variable=self.sync_long_paths).grid(
                row=len(fields) + 13, column=0, columnspan=2,
                sticky="w", pady=(4, 0))
        btns = ttkbootstrap.Frame(frm)
        btns.grid(row=len(fields) + 14, column=0, columnspan=2, sticky="e",
                  pady=(10, 0))

        def do_ok():
            self._persist_options()
            self._log_line("已保存高级过滤设置（下次对比生效）")
            top.destroy()

        def do_cancel():
            self.sync_verify_copied_files.set(old_verify)
            self.sync_detect_moves.set(old_moves)
            self.sync_symlink_mode.set(old_symlink)
            self.sync_background_priority.set(old_bg)
            self.sync_version_dir.set(old_vdir)
            self.sync_cancel_on_error.set(old_cancel)
            self.sync_lock_directories.set(old_lock)
            self.sync_custom_use_changes.set(old_changes)
            self.sync_vss.set(old_vss)
            self.sync_copy_permissions.set(old_perms)
            self.sync_long_paths.set(old_long)
            for var, val in old_vals:
                try:
                    var.set(val)
                except Exception:
                    pass
            top.destroy()

        ttkbootstrap.Button(btns, text="确定", command=do_ok,
                            bootstyle="primary").pack(side="left", padx=(0, 4))
        ttkbootstrap.Button(btns, text="取消", command=do_cancel,
                            bootstyle="secondary-outline").pack(side="left")
        top.wait_window(top)

    def _on_export_plan(self):
        with self._lock:
            plan = self._plan
        if plan is None:
            messagebox.showinfo("导出计划", "还没有对比结果")
            return
        path = filedialog.asksaveasfilename(
            title="导出同步计划", defaultextension=".csv",
            initialfile="sync-plan.csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        ok, msg = self.export_plan_csv(path)
        if ok:
            self._log_line("已导出计划：" + msg)
        else:
            messagebox.showerror("导出计划", msg)

    # ---------- 计划表翻页 / 筛选 ----------

    def _on_category_change(self, _event=None):
        label = self.sync_category_filter.get()
        if label == "全部":
            self._page_category = ""
        else:
            self._page_category = {v: k for k, v in R.CATEGORY_LABELS.items()}.get(label, "")
        if self._page_category == "equal" and bool(self._tk_only_diff.get()):
            self._tk_only_diff.set(False)
        self._page_offset = 0
        self._refresh_plan_view()

    def _on_tk_filter_change(self):
        self._page_offset = 0
        self._refresh_plan_view()

    def _on_tk_sort_change(self, _event=None):
        label = (self._tk_sort_combo.get() or _TK_SORT_VALUES[0]).strip()
        self._tk_sort_dir = -1 if label.endswith("↓") else 1
        base = label[:-2].strip() if label.endswith(("↑", "↓")) else label
        self._tk_sort_key = _TK_SORT_KEYS.get(base, "name")
        self._refresh_plan_view()

    def _on_tk_expand_toggle(self):
        if self._tk_collapsed:
            self._tk_collapsed = set()
        else:
            self._tk_collapsed = set(self._tk_all_dir_keys)
        self._refresh_plan_view()

    def _page_step(self, delta):
        """Web 版已改成一页加载；Tk 隐藏的翻页按钮保留为 no-op。"""
        return

    def _load_all_plan_rows(self, cap=None):
        if cap is None:
            if self._page_category == "equal":
                cap = 3000
            elif self._page_category or self._tk_only_diff.get():
                # Tk Listbox 逐行插入，10 万行会让点击/对比完成明显卡顿；先显示前 3000 条，
                # Web 档已有自己的“加载更多”，Tk 档用搜索/分类缩小范围。
                cap = 3000
            else:
                cap = 3000
        rows = []
        total = 0
        off = 0
        while len(rows) < cap:
            page = self.plan_page(off, 1000, self._page_category,
                                  hide_equal=bool(self._tk_only_diff.get()))
            if not page or page.get("ok") is False:
                break
            chunk = page.get("rows") or []
            total = int(page.get("total") or 0)
            rows.extend(chunk)
            off += len(chunk)
            if not chunk or len(rows) >= total:
                break
        return rows, total

    def _tk_sort_files(self, files):
        key = self._tk_sort_key
        rev = self._tk_sort_dir < 0

        def val(d):
            if key == "name":
                return os.path.basename(str(d.get("rel") or "")).lower()
            if key == "left":
                v = d.get("l_size")
                return -1 if v is None else int(v)
            if key == "right":
                v = d.get("r_size")
                return -1 if v is None else int(v)
            if key == "status":
                return str(d.get("category_label") or d.get("category") or "")
            return ""

        try:
            files.sort(key=val, reverse=rev)
        except Exception:
            files.sort(key=lambda d: str(d.get("rel") or ""))

    def _tk_build_tree(self, rows, pairs):
        """把计划行按 pair → 目录 → 文件 分组；返回 (entries, all_dir_keys)。"""
        roots = {}
        for d in rows:
            pid = d.get("pair_id") or ""
            root = roots.get(pid)
            if root is None:
                root = {"children": {}, "files": [], "stats": {}}
                roots[pid] = root
            parts = str(d.get("rel") or "").split("/")
            node = root
            for i in range(len(parts) - 1):
                nm = parts[i]
                ch = node["children"].get(nm)
                if ch is None:
                    ch = {"name": nm, "path": "/".join(parts[:i + 1]),
                          "children": {}, "files": [], "stats": {}}
                    node["children"][nm] = ch
                node = ch
            node["files"].append(d)

        def fin(node):
            st = {"count": 0, "diff": 0, "conflict": 0, "delete": 0}
            for d in node["files"]:
                st["count"] += 1
                if d.get("category") != "equal":
                    st["diff"] += 1
                if d.get("category") in ("conflict", "time_unknown"):
                    st["conflict"] += 1
                if d.get("action") in ("delete_l", "delete_r"):
                    st["delete"] += 1
            for ch in node["children"].values():
                c = fin(ch)
                for k in st:
                    st[k] += c[k]
            node["stats"] = st
            return st

        pair_order = {p.get("id"): i for i, p in enumerate(pairs)}
        ordered_pids = sorted(roots.keys(),
                              key=lambda pid: pair_order.get(pid, 999))
        entries = []
        all_keys = set()

        def flatten(node, depth, pid):
            dirs = sorted(node["children"].values(),
                          key=lambda x: x["name"].lower())
            files = list(node["files"])
            self._tk_sort_files(files)
            for ch in dirs:
                key = pid + ":" + ch["path"]
                all_keys.add(key)
                entries.append({"type": "dir", "key": key, "depth": depth,
                                "label": ch["name"], "stats": ch["stats"]})
                if key not in self._tk_collapsed:
                    flatten(ch, depth + 1, pid)
            for d in files:
                entries.append({"type": "file", "row": d, "depth": depth})

        for pid in ordered_pids:
            root = roots[pid]
            fin(root)
            show_pair = len(pairs) > 1 or len(roots) > 1
            if show_pair:
                key = "pair:" + pid
                all_keys.add(key)
                idx = pair_order.get(pid)
                label = "目录对 %d" % (idx + 1) if idx is not None else "目录对"
                p = pairs[idx] if idx is not None and idx < len(pairs) else None
                if p is not None:
                    label += "：%s → %s" % (self._endpoint_text(p.get("left") or {}),
                                           self._endpoint_text(p.get("right") or {}))
                entries.append({"type": "pair", "key": key, "depth": 0,
                                "label": label, "stats": root["stats"]})
                if key not in self._tk_collapsed:
                    flatten(root, 1, pid)
            else:
                flatten(root, 0, pid)
        return entries, all_keys

    @staticmethod
    def _tk_stats_text(st):
        parts = ["%d 项不同，%d 项" % (st.get("diff", 0), st.get("count", 0))]
        if st.get("conflict"):
            parts.append("%d 冲突" % st["conflict"])
        if st.get("delete"):
            parts.append("%d 删除" % st["delete"])
        return "，".join(parts)

    def _on_plan_click(self, event):
        try:
            idx = int(self.sync_plan_list.nearest(event.y))
        except Exception:
            return
        if 0 <= idx < len(self._page_rows):
            row = self._page_rows[idx]
            if isinstance(row, dict) and "_folder_key" in row:
                key = row["_folder_key"]
                if key in self._tk_collapsed:
                    self._tk_collapsed.discard(key)
                else:
                    self._tk_collapsed.add(key)
                self._refresh_plan_view()
        if 0 <= idx < len(self._page_rows):
            self._show_plan_thumb(self._page_rows[idx])

    def _show_plan_thumb(self, row):
        if not hasattr(self, "sync_thumb_label"):
            return
        if hasattr(self.sync_plan_list, "_kind"):
            return
        if not isinstance(row, dict) or not row.get("rel"):
            self.sync_thumb_label.configure(image="", text="")
            return
        side = "left" if row.get("l_size") is not None else "right"
        res = self.thumbnail(row.get("pair_id"), side, row["rel"])
        if not res:
            self.sync_thumb_label.configure(image="", text="（无缩略图）")
            return
        try:
            import io
            from PIL import Image, ImageTk
            img = Image.open(io.BytesIO(res[1]))
            self._thumb_photo = ImageTk.PhotoImage(img)
            self.sync_thumb_label.configure(image=self._thumb_photo, text="")
        except Exception:                  # noqa: BLE001
            self.sync_thumb_label.configure(image="", text="（缩略图加载失败）")

    def _on_plan_context_menu(self, event):
        try:
            idx = int(self.sync_plan_list.nearest(event.y))
        except Exception:                  # noqa: BLE001
            return
        if not (0 <= idx < len(self._page_rows)):
            return
        row = self._page_rows[idx]
        if not isinstance(row, dict) or not row.get("rel"):
            return
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="排除此文件",
                         command=lambda: self._context_exclude(row))
        menu.add_command(label="复制完整路径",
                         command=lambda: self._context_file_action(row, "copy"))
        menu.add_command(label="打开所在文件夹",
                         command=lambda: self._context_file_action(row, "reveal"))
        menu.add_command(label="用默认程序打开",
                         command=lambda: self._context_file_action(row, "open"))
        menu.add_separator()
        menu.add_command(label="运行外部程序…",
                         command=lambda: self._context_external(row))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _context_side(self, row):
        return "left" if row.get("l_size") is not None else "right"

    def _context_exclude(self, row):
        ok, msg = self.exclude_rel(row.get("pair_id"), row.get("rel"))
        if not ok:
            messagebox.showerror("排除此文件", msg, parent=self.root)

    def _context_file_action(self, row, action, command=None):
        ok, msg = self.file_action(
            action, row.get("pair_id"), self._context_side(row),
            row.get("rel"), command)
        if not ok:
            messagebox.showerror("外部程序", msg, parent=self.root)
            return
        if action == "copy":
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(msg)
            except Exception:              # noqa: BLE001
                pass
        self._log_line("外部操作：%s %s" % (action, msg))

    def _context_external(self, row):
        cmd = simpledialog.askstring(
            "运行外部程序",
            "命令（可用宏：%file% %dir% %name% %rel% %side% %pair%）：",
            parent=self.root)
        if cmd is not None:
            self._context_file_action(row, "command", cmd)

    def _refresh_plan_view(self):
        if not self._built:
            return
        if hasattr(self.sync_plan_list, "_kind"):
            # Web 替身：只维护 Listbox 模型（Web 页面用 /api/sync/plan 自己渲染）
            page = self.plan_page(self._page_offset, self._page_size,
                                  self._page_category)
            rows = page.get("rows") or []
            self._page_rows = rows
            self.sync_plan_list.delete(0, "end")
            for d in rows:
                line = "[%s] %s  →  %s" % (
                    d.get("category_label", ""), d.get("rel", ""),
                    d.get("action_label", ""))
                if d.get("can_resolve") and d.get("action") == R.ACT_MANUAL:
                    line += "（双击选择处理方式）"
                if d.get("error"):
                    line += "  ✖ " + str(d.get("error"))[:120]
                self.sync_plan_list.insert("end", line)
            return

        rows, total = self._load_all_plan_rows()
        q = str(self._tk_search.get() or "").strip().lower()
        sel_rows = [d for d in rows
                    if not (bool(self._tk_only_diff.get())
                            and d.get("category") == "equal")]
        if q:
            sel_rows = [d for d in sel_rows
                        if q in str(d.get("rel") or "").lower()]
        entries, all_keys = self._tk_build_tree(sel_rows, self.pairs())
        self._tk_all_dir_keys = all_keys
        self._tk_collapsed = set(self._tk_collapsed) & all_keys
        self._page_rows = []
        self.sync_plan_list.delete(0, "end")
        running = False
        current = ""
        try:
            with self._lock:
                running = self._status in ("running", "stopping")
                current = str(self._progress.get("current") or "")
        except Exception:
            pass
        for e in entries:
            row = e.get("row")
            if row is not None:
                icon, cls = _tk_act_meta(row)
                color = _TK_ACT_COLORS.get(cls, "#495057")
                lsz = "—" if row.get("l_size") is None else "%s" % _fmt_size(row.get("l_size"))
                rsz = "—" if row.get("r_size") is None else "%s" % _fmt_size(row.get("r_size"))
                mark = ""
                st = row.get("status")
                if st in ("done", "failed", "skipped"):
                    mark = {"done": "✓", "failed": "✖", "skipped": "–"}[st]
                elif running and current and current == row.get("rel"):
                    mark = "…"
                line = "%s%s %s   %s / %s   %s   [%s]%s" % (
                    "   " * e["depth"], icon,
                    os.path.basename(str(row.get("rel") or "")), lsz, rsz,
                    row.get("action_label") or row.get("action") or "",
                    row.get("category_label") or row.get("category") or "",
                    ("  " + mark) if mark else "")
                self.sync_plan_list.insert("end", line)
                idx = self.sync_plan_list.size() - 1
                try:
                    self.sync_plan_list.itemconfig(
                        idx, foreground=color,
                        background=("#f0f7ff" if mark == "…" else "#ffffff"))
                except Exception:
                    pass
                self._page_rows.append(row)
            else:
                mark = "▸" if e["key"] in self._tk_collapsed else "▾"
                line = "%s%s %s   (%s)" % (
                    "   " * e["depth"], mark, e.get("label", ""),
                    self._tk_stats_text(e.get("stats") or {}))
                self.sync_plan_list.insert("end", line)
                idx = self.sync_plan_list.size() - 1
                try:
                    self.sync_plan_list.itemconfig(
                        idx, foreground="#343a40", background="#f4f7fa")
                except Exception:
                    pass
                self._page_rows.append({"_folder_key": e["key"]})
        more = "（上限 3000，已显示 %d / %d 条）" % (len(rows), total) \
            if total > len(rows) else "共 %d 条" % total
        self._page_var.set("%s · 当前显示 %d 条" % (more, len(sel_rows)))
        try:
            self.sync_expand_all_btn.configure(
                text=("展开全部" if self._tk_collapsed else "全部折叠"))
        except Exception:
            pass

    # ---------- 轮询 ----------

    # ---------- 双向冲突：人工选择 ----------

    def set_conflict_choice(self, pair_id, rel, choice):
        """给一条冲突项记下人工选择并刷新计划。返回 (ok, error)。"""
        with self._lock:
            plan = self._plan
            valid = self._plan_valid
        if plan is None or not valid:
            return False, "请先对比"
        if plan.job.get("variant") != "two-way":
            return False, "只有双向同步需要人工处理冲突"
        try:
            if plan.job_token != sync_core.job_token(self._preview_job()):
                return False, "设置或目录对已变化，请重新对比"
            it = plan.set_choice(pair_id, rel, choice)
        except sync_core.SyncError as e:
            return False, str(e)
        with self._lock:
            self._message = self._plan_summary(plan)
        self._log_line("冲突 [%s] 选择：%s" % (
            it.rel, R.CHOICE_LABELS.get(choice, choice)))
        self._refresh_plan_view()
        return True, ""

    def _on_plan_double_click(self, event):
        try:
            idx = int(self.sync_plan_list.nearest(event.y))
        except Exception:
            return
        if idx < 0 or idx >= len(self._page_rows):
            return
        row = self._page_rows[idx]
        if not row.get("can_resolve"):
            return
        self._conflict_dialog(row)

    def _conflict_dialog(self, row):
        top = tk.Toplevel(self.root)
        top.title("解决冲突")
        top.transient(self.root)
        top.grab_set()
        frm = ttkbootstrap.Frame(top, padding=12)
        frm.pack(fill="both", expand=True)
        ttkbootstrap.Label(
            frm, justify="left", wraplength=560,
            text="给这条冲突选处理方式：\n\n%s\n\n"
                 "左→右：把右端变成左端的样子（右端旧版进右端版本目录）\n"
                 "右→左：把左端变成右端的样子（左端旧版进左端版本目录）\n"
                 "保留两份：左端内容保留原名，右端内容另存为 "
                 "*.conflict-时间戳 的副本并同步到两侧\n"
                 "跳过：这次不动，下次对比仍是冲突" % row.get("rel", "")
        ).pack(anchor="w")
        btns = ttkbootstrap.Frame(frm)
        btns.pack(anchor="e", pady=(10, 0))

        def pick(choice):
            ok, msg = self.set_conflict_choice(row["pair_id"], row["rel"], choice)
            if not ok:
                messagebox.showerror("解决冲突", msg, parent=top)
                return
            top.destroy()

        choices = [R.CHOICE_L2R, R.CHOICE_R2L, R.CHOICE_BOTH, R.CHOICE_SKIP]
        for c in choices:
            if c == R.CHOICE_BOTH and not (row.get("l_exists") and row.get("r_exists")):
                continue
            ttkbootstrap.Button(btns, text=R.CHOICE_LABELS[c],
                                command=lambda _c=c: pick(_c),
                                bootstyle="primary" if c == R.CHOICE_L2R
                                else "secondary-outline").pack(side="left", padx=(0, 4))
        ttkbootstrap.Button(btns, text="取消", command=top.destroy,
                            bootstyle="secondary-outline").pack(side="left")
        top.wait_window(top)

    def _apply_log(self):
        if not self._built:
            return
        with self._log_lock:
            ver = self._log_version
            lines = list(self._log_lines)
        if ver == self._log_shown_version:
            return
        self._log_shown_version = ver
        try:
            self.sync_log.configure(state="normal")
            self.sync_log.delete("1.0", "end")
            self.sync_log.insert("end", "\n".join(lines))
            self.sync_log.see("end")
            self.sync_log.configure(state="disabled")
        except Exception:
            pass

    def _tick(self):
        try:
            self._apply_log()
            st = self.public_state()
            status = st.get("status")
            self._summary_var.set(st.get("text") or "")
            self._status_var.set(st.get("text") or "")
            # 计划表：计划换了或一次运行结束 → 重画
            with self._lock:
                plan = self._plan
            rev = getattr(plan, "rev", 0)
            if (plan is not self._shown_plan
                    or rev != self._shown_plan_rev
                    or (status != self._shown_status
                        and status not in ("comparing", "running", "stopping"))):
                self._shown_plan = plan
                self._shown_plan_rev = rev
                self._refresh_plan_view()
            self._shown_status = status
            # 按钮状态
            self._set_enabled(self.sync_compare_btn, st.get("can_compare"))
            self._set_enabled(self.sync_start_btn, st.get("can_start"))
            self._set_enabled(self.sync_stop_btn, st.get("can_stop"))
            self._set_enabled(self.sync_cleanup_btn, st.get("can_cleanup"))
            self._set_enabled(self.sync_reset_btn, st.get("can_edit"))
            self._set_enabled(self.sync_custom_rules_btn, st.get("can_edit"))
            self._set_enabled(self.sync_filter_btn, st.get("can_edit"))
            for b in (self.sync_add_pair_btn, self.sync_edit_pair_btn,
                      self.sync_remove_pair_btn):
                self._set_enabled(b, st.get("can_edit"))
            for b in (self.sync_job_new_btn, self.sync_job_saveas_btn,
                      self.sync_job_delete_btn, self.sync_jobs_manage_btn):
                self._set_enabled(b, st.get("can_edit"))
            self._set_enabled(self.sync_sched_btn, st.get("can_edit"))
            self._set_enabled(self.sync_realtime_btn, st.get("can_realtime"))
            try:
                self.sync_realtime_btn.configure(
                    text=("停止监控" if st.get("realtime") else "开始监控"))
            except Exception:
                pass
            try:
                self.sync_job_combo.configure(
                    state=("readonly" if st.get("can_edit") else "disabled"))
            except Exception:
                pass
            # 进度条
            prog = st.get("progress") or {}
            pct = 0.0
            indet = False
            if (status in ("running", "stopping")
                    and prog.get("phase") == "baseline" and prog.get("total")):
                pct = 100.0 * min(float(prog.get("files", 0)),
                                  float(prog["total"])) / max(1.0, float(prog["total"]))
            elif status in ("running", "stopping") and prog.get("total"):
                pct = 100.0 * float(prog.get("done", 0)) / max(1, int(prog["total"]))
                if prog.get("bytes_total"):
                    pct = 100.0 * float(prog.get("bytes_done", 0)) / max(
                        1, int(prog["bytes_total"]))
            elif prog.get("phase") == "cleanup" and prog.get("total"):
                pct = 100.0 * float(prog.get("done", 0)) / max(1, int(prog["total"]))
            elif (status == "comparing"
                  and prog.get("phase") in ("classify", "sort")
                  and prog.get("total")):
                pct = 100.0 * min(float(prog.get("files", 0)),
                                  float(prog["total"])) / max(1.0, float(prog["total"]))
            elif status == "comparing":
                indet = True
            try:
                if indet:
                    if not getattr(self, "_sync_progress_indet", False):
                        self._sync_progress_indet = True
                        self.sync_progress.configure(mode="indeterminate")
                        self.sync_progress.start(50)
                else:
                    if getattr(self, "_sync_progress_indet", False):
                        self._sync_progress_indet = False
                        self.sync_progress.stop()
                        self.sync_progress.configure(mode="determinate")
                    self.sync_progress.configure(value=pct)
            except Exception:
                pass
            # 运行中：每 ~0.8 秒重画当前列表，让每行显示完成/失败/跳过/当前高亮
            if status in ("running", "stopping") and not hasattr(self.sync_plan_list, "_kind"):
                now = time.time()
                if (now - self._tk_last_plan_refresh > 0.8
                        and len(self._page_rows) <= 3000):
                    self._tk_last_plan_refresh = now
                    self._refresh_plan_view()
        except Exception:                   # noqa: BLE001 —— 轮询绝不能让界面停摆
            pass
        try:
            self.root.after(_TICK_MS, self._tick)
        except Exception:
            pass

    @staticmethod
    def _set_enabled(btn, enabled):
        try:
            btn.configure(state=("normal" if enabled else "disabled"))
        except Exception:
            pass
