import React from "react";
import {
  RefreshCcw, Play, Square, Plus, Pencil, Trash2, ArrowLeftRight, FolderSync, Settings2,
  ChevronDown, ChevronRight, Search, Download, Copy, FolderOpen, ExternalLink, Terminal,
  Ban, FileWarning, RotateCcw, Radio, CalendarClock, ArrowUpDown, Save, X, FileSpreadsheet, History,
} from "lucide-react";
import { Button, Check, Badge, ProgressBar, Switch, Segmented } from "../ui";
import { useApp, runSemantic, setVar, selectList, clickBtn } from "../store";
import { SEMANTIC, syncPlanApi } from "../api";
import {
  fmtBytes, copyText, syncKindName, syncEndpointTitle, syncPairLabel, syncCatColor,
  SYNC_CAT_LABELS, SYNC_STATUS_CN,
} from "../utils";
import {
  openOverlay, openPairForm, openCleanupForm, openRulesForm, openSyncSettings, openJobsManager,
  exportSyncPlanCsv, selIndices,
} from "../overlays";

const PlanTreeTable = React.lazy(() => import("./PlanTreeTable"));

type PlanState = {
  key: string; status: string; rev: number; category: string; rows: any[]; total: number;
  loaded: number; loading: boolean; error: string; maxRows: number; lastLoad: number;
  sort: { key: any; dir: 1 | -1 }; collapsed: Set<string>; search: string; diffOnly: boolean;
};
const initialPlan = (): PlanState => ({
  key: "", status: "", rev: 0, category: "", rows: [], total: 0, loaded: 0, loading: false,
  error: "", maxRows: 5000, lastLoad: 0, sort: { key: "name", dir: 1 }, collapsed: new Set(),
  search: "", diffOnly: true,
});
const planMaxRows = (category: string, diffOnly: boolean) =>
  category === "equal" ? 3000 : (category || diffOnly) ? 5000 : 3000;
const planLoadStep = (category: string, diffOnly: boolean) =>
  category === "equal" ? 3000 : (category || diffOnly) ? 50000 : 3000;

function syncProgress(s: any) {
  const prog = s.progress || {};
  const isRun = s.status === "running" || s.status === "stopping";
  const isCompare = s.status === "comparing";
  let pct = 0; let indet = false;
  if (isRun && prog.phase === "baseline" && prog.total) pct = 100 * Number(prog.files || 0) / Math.max(1, Number(prog.total));
  else if (isRun && prog.total) {
    pct = 100 * Number(prog.done || 0) / Math.max(1, Number(prog.total));
    if (prog.bytes_total) pct = 100 * Number(prog.bytes_done || 0) / Math.max(1, Number(prog.bytes_total));
  } else if (prog.phase === "cleanup" && prog.total) pct = 100 * Number(prog.done || 0) / Math.max(1, Number(prog.total));
  else if (isCompare && (prog.phase === "classify" || prog.phase === "sort") && prog.total) pct = 100 * Math.min(Number(prog.files || 0), Number(prog.total)) / Math.max(1, Number(prog.total));
  else if (isCompare) indet = true;
  else if (s.status === "done" || s.status === "partial") pct = 100;
  pct = Math.max(0, Math.min(100, pct));

  let sub = "";
  if (isRun) {
    sub = prog.phase === "baseline" ? "基线 " + (prog.files || 0) + " / " + (prog.total || 0)
      : "文件 " + (prog.done || 0) + " / " + (prog.total || 0);
    if (prog.current) sub += " · 当前 " + prog.current;
    if (prog.bytes_total) sub += " · " + fmtBytes(prog.bytes_done || 0) + " / " + fmtBytes(prog.bytes_total);
    if (s.result) sub += " · 复制 " + (s.result.copied || 0) + " 失败 " + (s.result.failed || 0);
  } else if (isCompare) {
    if (prog.phase === "scan") {
      sub = (prog.side === "right" ? "右端" : "左端") + "扫描：已发现 " + (prog.files || 0) + " 个文件";
      if (prog.bytes) sub += " · " + fmtBytes(prog.bytes);
    } else if (prog.phase === "sort" || prog.phase === "classify") {
      sub = (prog.phase === "sort" ? "排序：" : "生成计划：") + (prog.files || 0) + " / " + (prog.total || 0);
    }
  } else if (s.result) {
    const r = s.result;
    sub = "上次执行：复制 " + (r.copied || 0) + " / 删除 " + (r.deleted || 0) + " / 改名 " + (r.renamed || 0) +
      " / 跳过 " + (r.skipped || 0) + " / 失败 " + (r.failed || 0) + (r.bytes_done ? " / " + fmtBytes(r.bytes_done) : "");
  }
  return { pct, indet, isRun, isCompare, sub };
}

export default function SyncPage() {
  const snap = useApp((s) => s.snapshot);
  const s: any = snap?.sync || {};
  const vars = snap?.vars || {};
  const widgets = snap?.widgets || {};
  const pairs: any[] = s.pairs || [];
  const jobs: any[] = s.jobs || [];
  const activeJob = jobs.find((j) => j.id === s.active_job) || jobs[0];
  const canEdit = s.can_edit !== false;
  const { pct, indet, isRun, isCompare, sub } = syncProgress(s);
  const current = ((s.progress || {}).current || "") as string;

  /* ---------------- 计划分页状态（独立于快照；不塞进全局 store） ---------------- */
  const planRef = React.useRef<PlanState>(initialPlan());
  const [, setTick] = React.useState(0);
  const seqRef = React.useRef(0);
  const bump = () => setTick((v) => v + 1);
  const patchPlan = (p: Partial<PlanState>, reload = false) => {
    planRef.current = { ...planRef.current, ...p };
    bump();
    if (reload) void loadPlan();
  };

  const loadPlan = React.useCallback(async () => {
    const p = planRef.current;
    if (!p.key) { bump(); return; }
    const seq = ++seqRef.current;
    planRef.current = { ...p, loading: true, lastLoad: Date.now() };
    bump();
    const rows: any[] = [];
    let total = 0; let ok = false; let err = "";
    try {
      while (rows.length < p.maxRows) {
        const j = await syncPlanApi({
          offset: rows.length, limit: 5000, category: p.category,
          hideEqual: p.diffOnly && !p.category,
        });
        if (seq !== seqRef.current) return;
        if (!j || j.ok !== true) { err = (j && j.error) || "读取计划失败"; break; }
        ok = true; total = j.total || 0;
        const chunk = j.rows || [];
        rows.push(...chunk);
        if (!chunk.length || rows.length >= total) break;
      }
    } catch (e: any) {
      err = String(e?.message || e);
    }
    if (seq !== seqRef.current) return;
    const cur = planRef.current;
    planRef.current = {
      ...cur, loading: false,
      rows: ok ? rows : cur.rows, total: ok ? total : cur.total,
      loaded: ok ? rows.length : cur.loaded,
      error: err || (ok ? "" : cur.error),
    };
    bump();
  }, []);

  /* 新计划 / 状态变化 / rev 变化时重新拉计划行（与旧 app.js renderSync 同款） */
  const key = s.plan ? (s.plan.job_token + "|" + s.plan.created_at) : "";
  const status = s.status || "";
  const rev = Number(s.plan_rev || 0);
  React.useEffect(() => {
    const p = planRef.current;
    if (key !== p.key) {
      planRef.current = { ...initialPlan(), key, status, rev };
      bump();
      if (key) void loadPlan();
    } else if (status !== p.status) {
      planRef.current = { ...p, status };
      bump();
      if (key && !["comparing", "running", "stopping"].includes(status)) void loadPlan();
    } else if (rev !== p.rev) {
      planRef.current = { ...p, rev };
      bump();
      if (key) void loadPlan();
    }
  }, [key, status, rev, loadPlan]);

  /* 运行中轮询：让每一行显示 完成/失败/跳过/进行中 */
  React.useEffect(() => {
    if (!key || !isRun) return;
    const t = window.setInterval(() => {
      const p = planRef.current;
      if (p.key && !p.loading && p.loaded <= 3000 && Date.now() - p.lastLoad > 250) void loadPlan();
    }, 300);
    return () => window.clearInterval(t);
  }, [key, isRun, loadPlan]);

  /* ---------------- 任务栏动作 ---------------- */
  const askText = useApp.getState().askText;
  const askConfirm = useApp.getState().askConfirm;
  const toast = (t: string, kind: "info" | "err" = "info") => useApp.getState().toast(t, kind);

  const selectJob = async (jobId: string) => {
    const res = await runSemantic(SEMANTIC.syncJobSelect, { job_id: jobId }, true);
    if (!res || res.ok !== true) toast((res && res.error) || "切换失败", "err");
  };
  const newJob = async () => {
    if (!canEdit) return;
    const name = await askText("新建同步任务", "任务名：", "");
    if (!name || !String(name).trim()) return;
    const res = await runSemantic(SEMANTIC.syncJobNew, { name: String(name).trim() }, true);
    if (!res || res.ok !== true) toast((res && res.error) || "新建失败", "err"); else toast("已新建同步任务");
  };
  const saveAs = async () => {
    if (!canEdit) return;
    const name = await askText("另存为同步任务", "任务名：", (activeJob?.name || "") + " 副本");
    if (!name || !String(name).trim()) return;
    const res = await runSemantic(SEMANTIC.syncJobSaveAs, { name: String(name).trim() }, true);
    if (!res || res.ok !== true) toast((res && res.error) || "另存失败", "err"); else toast("已另存为同步任务");
  };
  const deleteJob = async () => {
    if (!canEdit) return;
    if (jobs.length <= 1) { toast("至少保留一个同步任务"); return; }
    const ok = await askConfirm("删除同步任务", "删除同步任务「" + (activeJob?.name || "") + "」？它的目录对设置和同步记录会被删除（两端文件不受影响）。", { danger: true, confirmText: "删除" });
    if (!ok) return;
    const res = await runSemantic(SEMANTIC.syncJobDelete, { job_id: s.active_job || "" }, true);
    if (!res || res.ok !== true) toast((res && res.error) || "删除失败", "err"); else toast("已删除同步任务");
  };
  const swapPair = async (p: any, withConfirm: boolean) => {
    if (!canEdit) return;
    if (withConfirm) {
      const ok = await askConfirm("交换左右端", "交换左右端后，这对目录的同步记录会被清空（下次要重新对比）。\n确定交换吗？", { confirmText: "交换" });
      if (!ok) return;
    }
    const res = await runSemantic(SEMANTIC.syncSwapPair, { pair_id: p.id }, true);
    if (!res || res.ok !== true) toast((res && res.error) || "交换失败", "err");
    else toast("已交换左右端，请重新对比");
  };
  const editPair = async (p: any, idx: number) => {
    if (!canEdit) return;
    await selectList("sync_pairs_list", idx);
    openPairForm(p);
  };
  const deletePair = async (p: any, idx: number) => {
    if (!canEdit) return;
    await selectList("sync_pairs_list", idx);
    await clickBtn("sync_remove_pair_btn");
  };

  /* ---------------- 目录对卡片拖入 ---------------- */
  const [pairDrag, setPairDrag] = React.useState(false);
  const onPairDrop = async (ev: React.DragEvent) => {
    ev.preventDefault(); setPairDrag(false);
    const { dropPathsFromEvent } = await import("../utils");
    const paths = dropPathsFromEvent(ev);
    if (paths.length) {
      openPairForm({
        id: "", left: { kind: "local", path: paths[0], profile: "" },
        right: { kind: "local", path: "", profile: "" },
        include_patterns: "", exclude_patterns: "",
      });
    }
  };

  /* ---------------- 计划表派生数据 ---------------- */
  const plan = planRef.current;
  const p = s.plan;
  const expectedTotal = (pp: any) => {
    if (!pp) return 0;
    if (plan.diffOnly && !plan.category) return Math.max(0, (pp.total || 0) - (((pp.counts || {}).equal) || 0));
    return pp.total || 0;
  };
  const chips: { key: string; label: string; count: number; diff: boolean; dot: string }[] = [];
  if (p) {
    const counts = p.counts || {};
    const total = p.total || 0;
    chips.push({ key: "", label: "全部", count: total, diff: false, dot: "" });
    chips.push({ key: "", label: "差异", count: total - (counts.equal || 0), diff: true, dot: "#007AFF" });
    ["left_only", "right_only", "left_newer", "right_newer", "left_after_right_delete", "right_after_left_delete", "conflict", "time_unknown", "error"].forEach((k) => {
      if (counts[k]) chips.push({ key: k, label: SYNC_CAT_LABELS[k] || k, count: counts[k], diff: false, dot: syncCatColor(k) });
    });
    if (counts.equal) chips.push({ key: "equal", label: "相同", count: counts.equal, diff: false, dot: syncCatColor("equal") });
  }
  const pickChip = (c: { key: string; diff: boolean }) => {
    const category = c.key;
    const diffOnly = c.key === "" && !!c.diff;
    patchPlan({ category, diffOnly, maxRows: planMaxRows(category, diffOnly) }, true);
  };
  const toggleSort = (k: string) => {
    const cur = planRef.current.sort;
    patchPlan({ sort: cur.key === k ? { key: k, dir: (cur.dir * -1) as 1 | -1 } : { key: k as any, dir: 1 } });
  };
  const onOnlyDiff = (v: boolean) => {
    const cur = planRef.current;
    if (v && cur.category === "equal") patchPlan({ diffOnly: v, category: "", maxRows: planMaxRows("", v) }, true);
    else if (!cur.category) patchPlan({ diffOnly: v, maxRows: planMaxRows("", v) }, true);
    else patchPlan({ diffOnly: v });
  };
  const expandAll = () => {
    const cur = planRef.current;
    if (cur.collapsed.size) { patchPlan({ collapsed: new Set() }); return; }
    const keys = new Set<string>(); const pids = new Set<string>();
    (cur.rows || []).forEach((d: any) => {
      const pid = d.pair_id || ""; pids.add(pid);
      const parts = String(d.rel || "").split("/");
      for (let i = 1; i < parts.length; i += 1) keys.add(pid + ":" + parts.slice(0, i).join("/"));
    });
    if (pids.size > 1 || pairs.length > 1) pids.forEach((pid) => keys.add("pair:" + pid));
    patchPlan({ collapsed: keys });
  };

  /* ---------------- 计划行右键菜单 ---------------- */
  const [menu, setMenu] = React.useState<{ x: number; y: number; row: any } | null>(null);
  React.useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    const keyH = (e: KeyboardEvent) => { if (e.key === "Escape") setMenu(null); };
    window.addEventListener("click", close);
    window.addEventListener("keydown", keyH);
    return () => { window.removeEventListener("click", close); window.removeEventListener("keydown", keyH); };
  }, [menu]);
  const openRowMenu = (ev: React.MouseEvent, row: any) => {
    ev.preventDefault();
    setMenu({ x: ev.pageX, y: ev.pageY, row });
  };
  const fileAction = async (row: any, action: "copy" | "reveal" | "open" | "command", command?: string) => {
    const side = (row.l_size !== null && row.l_size !== undefined) ? "left" : "right";
    const payload: any = { action, pair_id: row.pair_id || "", side, rel: row.rel || "" };
    if (command !== undefined) payload.command = command;
    const res = await runSemantic(SEMANTIC.syncFileAction, payload, true);
    if (!res || res.ok !== true) { toast((res && res.error) || (action === "copy" ? "复制失败" : "打开失败"), "err"); return null; }
    return res;
  };
  const conflictChoice = async (row: any, choice: string) => {
    const res = await runSemantic(SEMANTIC.syncConflictChoice, { pair_id: row.pair_id || "", rel: row.rel || "", choice }, true);
    if (!res || res.ok !== true) { toast((res && res.error) || "选择失败", "err"); return; }
    void loadPlan();
  };

  const bannerText = (() => {
    if (p && s.stale) return "设置或目录对已改变，当前计划已过期；请重新点「对比」。";
    if (p && !s.plan_valid && !["comparing", "running", "stopping"].includes(status)) return "当前计划已执行过（或已失效）；要看最新差异请重新点「对比」。";
    if (plan.error) return "读取计划失败：" + plan.error;
    if (p && plan.loaded < expectedTotal(p) && !plan.category) {
      return "计划共 " + p.total + " 项（差异 " + expectedTotal(p) + " 项），当前只加载了 " + plan.loaded + " 项（最多 " + plan.maxRows + "）。可点下方「加载更多」，或用分类/搜索缩小。";
    }
    return "";
  })();

  const acts = (p && p.actions) || {};
  const counts = (p && p.counts) || {};
  const copies = (acts.copy_l2r || 0) + (acts.copy_r2l || 0) + (acts.copy_dated_l2r || 0) + (acts.keep_both || 0);
  const deletes = (acts.delete_l || 0) + (acts.delete_r || 0);
  const renames = (acts.rename_r || 0) + (acts.rename_l || 0);
  const conflicts = (counts.conflict || 0) + (counts.time_unknown || 0);
  const shownFiles = plan.rows.filter((d) => (!plan.diffOnly || d.category !== "equal") &&
    (!plan.search.trim() || String(d.rel || "").toLowerCase().includes(plan.search.trim().toLowerCase()))).length;
  const moreCount = p && plan.loaded < expectedTotal(p);
  const selPairs = new Set(selIndices(widgets.sync_pairs_list));

  return (
    <div className="page">
      {/* 任务栏 + 模式栏 + 目录对 */}
      <section className="card">
        <div className="ffs-toolbar">
          <div className="ffs-jobbar">
            <span className="ffs-brand">同步</span>
            <span className="lbl">任务</span>
            <select className="select ffs-jobselect" value={s.active_job || ""} disabled={!canEdit} onChange={(e) => selectJob(e.target.value)}>
              {jobs.map((j) => <option key={j.id} value={j.id}>{j.name}</option>)}
            </select>
            <Button size="sm" disabled={!canEdit} onClick={newJob}><Plus size={12} />新建…</Button>
            <Button size="sm" disabled={!canEdit} onClick={saveAs}><Save size={12} />另存为…</Button>
            <Button size="sm" disabled={!canEdit} onClick={deleteJob}><Trash2 size={12} />删除</Button>
            <Button size="sm" onClick={openJobsManager}>管理…</Button>
          </div>
          <div className="head-actions">
            <Button size="sm" onClick={() => openSchedFormSync(activeJob)}><CalendarClock size={12} />定时同步…</Button>
            <Button size="sm" disabled={!s.can_realtime} onClick={() => clickBtn("sync_realtime_btn")}>
              <Radio size={12} />{s.realtime ? "停止实时监控" : "开始实时监控"}
            </Button>
            <Button size="sm" onClick={() => openOverlay("history")}><History size={12} />运行历史</Button>
          </div>
        </div>

        <div className="row wrap" style={{ marginTop: 9, gap: 8 }}>
          <span className="lbl">模式</span>
          <select className="select" style={{ width: 190 }} value={String(vars.sync_variant ?? "")} onChange={(e) => setVar("sync_variant", e.target.value)}>
            <option value="备份（源为准，不删备份）">备份（源为准，不删备份）</option>
            <option value="镜像">镜像</option>
            <option value="更新">更新</option>
            <option value="双向">双向</option>
            <option value="自定义">自定义</option>
          </select>
          <span className="lbl">比较</span>
          <select className="select" style={{ width: 120 }} value={String(vars.sync_compare ?? "")} onChange={(e) => setVar("sync_compare", e.target.value)}>
            <option value="时间+大小">时间+大小</option>
            <option value="内容">内容</option>
            <option value="仅大小">仅大小</option>
          </select>
          <Button size="sm" disabled={!canEdit} onClick={openRulesForm}><Settings2 size={12} />规则…</Button>
          <Button size="sm" disabled={!canEdit} onClick={openSyncSettings}><Settings2 size={12} />设置…</Button>
          <Switch checked={!!vars.sync_allow_delete} disabled={!canEdit} onChange={(v) => setVar("sync_allow_delete", v)}
            label={<span style={{ fontSize: 12 }}>允许删除</span>} />
          <Badge color={vars.sync_allow_delete ? "red" : ""} dot>允许删除：{vars.sync_allow_delete ? "开" : "关"}</Badge>
          {isCompare && <Badge color="purple" dot>对比中</Badge>}
          {isRun && <Badge color="blue" dot>执行中</Badge>}
        </div>

        <div className="row between" style={{ marginTop: 12 }}>
          <span className="card-title"><FolderSync size={14} className="ico" />文件夹对</span>
          <div className="head-actions">
            <Button size="sm" disabled={!canEdit} onClick={() => openPairForm(null)}><Plus size={12} />添加目录对</Button>
            <Button size="sm" disabled={!canEdit} onClick={() => {
              const idx = selIndices(widgets.sync_pairs_list);
              if (!idx.length) { toast("先点一下要编辑的目录对卡片"); return; }
              openPairForm(pairs[idx[0]]);
            }}><Pencil size={12} />编辑选中…</Button>
            <Button size="sm" disabled={!canEdit} onClick={() => clickBtn("sync_remove_pair_btn")}><Trash2 size={12} />删除选中</Button>
          </div>
        </div>

        <div className="ffs-pair-cards" style={{ outline: pairDrag ? "2px dashed var(--blue)" : "none", outlineOffset: 4, borderRadius: 12 }}
          onDragOver={(e) => { e.preventDefault(); setPairDrag(true); }}
          onDragLeave={() => setPairDrag(false)}
          onDrop={onPairDrop}>
          {pairs.length === 0 && <div className="muted" style={{ padding: "10px 4px", gridColumn: "1 / -1" }}>还没有目录对：点右上角「添加目录对」，或把路径文本拖到此处。</div>}
          {pairs.map((p2, i) => (
            <div key={p2.id || i} className={"ffs-pair" + (selPairs.has(i) ? " is-sel" : "")} onClick={() => selectList("sync_pairs_list", i)}>
              <div className="ffs-pair-head">
                <span className="ffs-pair-idx">目录对 {i + 1}</span>
                <span className="ffs-pair-type">{syncKindName(p2.left?.kind)} → {syncKindName(p2.right?.kind)}</span>
                <div className="ffs-pair-actions">
                  <Button size="xs" disabled={!canEdit} title="左右端对调（会清空这对目录的同步记录）" onClick={(e) => { e.stopPropagation(); void swapPair(p2, true); }}><ArrowLeftRight size={11} />交换左右</Button>
                  <Button size="xs" disabled={!canEdit} onClick={(e) => { e.stopPropagation(); void editPair(p2, i); }}><Pencil size={11} />编辑…</Button>
                  <Button size="xs" disabled={!canEdit} onClick={(e) => { e.stopPropagation(); void deletePair(p2, i); }}><Trash2 size={11} />删除</Button>
                </div>
              </div>
              <div className="ffs-pair-paths">
                <div className="ffs-side left">
                  <div className="ffs-side-label">左（源）</div>
                  <div className="ffs-path" title={p2.left?.path || ""}>{p2.left?.path || "（未设置）"}</div>
                  <div className="ffs-path-sub">{syncEndpointTitle(p2.left)}</div>
                </div>
                <Button className="ffs-swap" size="sm" disabled={!canEdit} title="交换左右" onClick={(e) => { e.stopPropagation(); void swapPair(p2, false); }}><ArrowLeftRight size={13} /></Button>
                <div className="ffs-side right">
                  <div className="ffs-side-label">右（目标）</div>
                  <div className="ffs-path" title={p2.right?.path || ""}>{p2.right?.path || "（未设置）"}</div>
                  <div className="ffs-path-sub">{syncEndpointTitle(p2.right)}</div>
                </div>
              </div>
              {(p2.include_patterns || p2.exclude_patterns) && (
                <div className="hint" style={{ marginTop: 5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {p2.include_patterns ? "包含：" + p2.include_patterns : ""}{p2.include_patterns && p2.exclude_patterns ? "　" : ""}{p2.exclude_patterns ? "排除：" + p2.exclude_patterns : ""}
                </div>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* 操作栏 + 进度 + KPI */}
      <section className="card">
        <div className="row wrap" style={{ gap: 8 }}>
          <Button variant="primary" disabled={!s.can_compare} onClick={() => clickBtn("sync_compare_btn")}><RefreshCcw size={14} />对比</Button>
          <Button variant="primary" disabled={!s.can_start} onClick={() => clickBtn("sync_start_btn")} style={{ background: "var(--green)", borderColor: "var(--green)" }}><Play size={14} />同步</Button>
          <Button disabled={!s.can_stop} onClick={() => clickBtn("sync_stop_btn")}><Square size={13} />停止</Button>
          <div className="grow" />
          <Button size="sm" disabled={!s.can_cleanup} onClick={openCleanupForm}><Trash2 size={12} />清理备份独有…</Button>
          <Button size="sm" disabled={!canEdit} onClick={() => clickBtn("sync_reset_btn")}><RotateCcw size={12} />重置同步记录</Button>
        </div>
        <div style={{ marginTop: 10 }}>
          <div className="row between">
            <span style={{ fontSize: 12.5, fontWeight: 550 }}>{s.text || ""}</span>
            <span className="mono" style={{ fontSize: 12, color: "var(--text-2)" }}>{indet ? "…" : pct.toFixed(pct >= 100 || pct === 0 ? 0 : 1) + "%"}</span>
          </div>
          <div style={{ marginTop: 5 }}><ProgressBar pct={pct} indet={indet} ok={pct >= 100} /></div>
          {sub && <div className="hint" style={{ marginTop: 4 }}>{sub}</div>}
        </div>
        {p && (
          <div className="ffs-plan-summary" style={{ marginTop: 9, paddingTop: 8, borderTop: "1px solid var(--border)" }}>
            <span className="strong">计划 {p.total || 0} 项</span>
            <span>差异 {(p.total || 0) - (counts.equal || 0)}</span>
            {copies > 0 && <span className="ok">将复制 {copies}</span>}
            {deletes > 0 && <span className="err">将删除 {deletes}</span>}
            {renames > 0 && <span>将改名 {renames}</span>}
            {conflicts > 0 && <span className="warn">冲突待处理 {conflicts}</span>}
            {p.dirs_to_create > 0 && <span>建目录 {p.dirs_to_create}</span>}
            {p.dirs_to_delete > 0 && <span className="err">删空目录 {p.dirs_to_delete}</span>}
            <span>对比耗时 {p.elapsed_s || 0}s</span>
            {s.result && (<>
              <span className="strong">上次执行：{SYNC_STATUS_CN[s.result.status] || s.result.status || ""}</span>
              <span className="ok">复制 {s.result.copied || 0} / 删除 {s.result.deleted || 0} / 改名 {s.result.renamed || 0}</span>
              {s.result.failed > 0 && <span className="err">失败 {s.result.failed}</span>}
              {s.result.failed > 0 && (
                <Button size="xs" title="按运行历史里最近一次带失败明细的记录，只重传这些失败项"
                  onClick={async () => {
                    const res = await runSemantic(SEMANTIC.syncRetryHistory, {}, true);
                    if (!res || res.ok !== true) { toast((res && res.error) || "重传启动失败", "err"); return; }
                    toast(res.message || "已开始按历史重传失败项");
                  }}><RotateCcw size={11} />按历史重传失败项</Button>
              )}
              {s.result.skipped > 0 && <span>跳过 {s.result.skipped}</span>}
            </>)}
          </div>
        )}
      </section>

      {/* 比较结果 */}
      <section className="card">
        <div className="card-head">
          <span className="card-title"><FileSpreadsheet size={14} className="ico" />比较结果
            {p && <Badge color="blue">{p.total || 0} 项</Badge>}
            {(plan.category || plan.diffOnly || plan.search) && p && <Badge>当前显示 {shownFiles} 项</Badge>}
          </span>
          <div className="head-actions">
            <Button size="sm" disabled={!p} onClick={exportSyncPlanCsv}><Download size={12} />导出 CSV</Button>
          </div>
        </div>
        {p && (
          <div className="chips-row" style={{ marginBottom: 8 }}>
            {chips.map((c, i) => {
              const on = c.key === plan.category && (c.key !== "" || c.diff === plan.diffOnly);
              return (
                <button key={i} className={"ffs-chip" + (on ? " is-on" : "")} onClick={() => pickChip(c)}>
                  {c.dot && <span className="dot" style={{ background: c.dot }} />}
                  <span>{c.label}</span><span className="cnt">{c.count}</span>
                </button>
              );
            })}
          </div>
        )}
        <div className="ffs-resultbar">
          <div className="row" style={{ position: "relative", width: 210, flex: "none" }}>
            <Search size={13} style={{ position: "absolute", left: 8, color: "var(--text-3)" }} />
            <input className="input input-sm" style={{ paddingLeft: 26 }} placeholder="搜索文件名…" value={plan.search}
              onChange={(e) => patchPlan({ search: e.target.value })} />
          </div>
          <Check checked={plan.diffOnly} onChange={onOnlyDiff} label="只看差异" />
          <Button size="sm" onClick={expandAll}>{plan.collapsed.size ? "展开全部" : "折叠全部"}</Button>
          <div className="grow" />
          <div className="row" style={{ flex: "none" }}>
            <Button size="xs" onClick={() => toggleSort("name")}><ArrowUpDown size={11} />名称{plan.sort.key === "name" ? (plan.sort.dir > 0 ? " ▲" : " ▼") : ""}</Button>
            <Button size="xs" onClick={() => toggleSort("left")}><ArrowUpDown size={11} />左大小{plan.sort.key === "left" ? (plan.sort.dir > 0 ? " ▲" : " ▼") : ""}</Button>
            <Button size="xs" onClick={() => toggleSort("right")}><ArrowUpDown size={11} />右大小{plan.sort.key === "right" ? (plan.sort.dir > 0 ? " ▲" : " ▼") : ""}</Button>
            <Button size="xs" onClick={() => toggleSort("status")}><ArrowUpDown size={11} />状态{plan.sort.key === "status" ? (plan.sort.dir > 0 ? " ▲" : " ▼") : ""}</Button>
          </div>
        </div>
        {bannerText && <div className="ffs-plan-banner">{bannerText}</div>}
        {!p ? (
          <div style={{ padding: "26px 10px", textAlign: "center", color: "var(--text-2)" }}>
            <FolderSync size={26} style={{ opacity: 0.4, marginBottom: 6 }} />
            <div>还没有对比结果：先点「对比」查看要同步的内容。</div>
          </div>
        ) : (
          <React.Suspense fallback={<div className="hint" style={{ padding: 20 }}>正在加载计划表组件…</div>}>
            <PlanTreeTable
              rows={plan.rows} pairs={pairs} sort={plan.sort as any} collapsed={plan.collapsed}
              diffOnly={plan.diffOnly} search={plan.search} running={isRun} currentRel={current}
              canEdit={canEdit}
              onToggle={(k) => {
                const nx = new Set(planRef.current.collapsed);
                if (nx.has(k)) nx.delete(k); else nx.add(k);
                patchPlan({ collapsed: nx });
              }}
              onConflictChoice={conflictChoice}
              onRowContextMenu={openRowMenu}
            />
          </React.Suspense>
        )}
        <div className="row between" style={{ marginTop: 8 }}>
          <span className="hint" style={{ marginTop: 0 }}>
            {p ? `已加载 ${plan.loaded} / ${p.total || 0} 条` : ""}
            {plan.search ? ` · 搜索「${plan.search}」` : ""}
            {plan.diffOnly ? " · 只看差异" : " · 含相同项"}
            {plan.category ? ` · 分类 ${SYNC_CAT_LABELS[plan.category] || plan.category}` : ""}
            {plan.loading ? " · 加载中…" : ""}
          </span>
          {moreCount && (
            <Button size="sm" onClick={() => patchPlan({ maxRows: planRef.current.maxRows + planLoadStep(planRef.current.category, planRef.current.diffOnly) }, true)}>
              加载更多（当前 {plan.loaded} / {expectedTotal(p)}）
            </Button>
          )}
        </div>
      </section>

      {/* 同步日志 */}
      <SyncLogCard lines={s.log || []} />

      {/* 计划行右键菜单 */}
      {menu && (
        <div className="menu" style={{ left: Math.min(menu.x, window.innerWidth - 220), top: Math.min(menu.y, window.innerHeight - 230) }}
          onClick={(e) => e.stopPropagation()}>
          <button className="menu-item" onClick={async () => {
            const row = menu.row; setMenu(null);
            const res = await runSemantic(SEMANTIC.syncExcludeRel, { pair_id: row.pair_id || "", rel: row.rel || "" }, true);
            if (!res || res.ok !== true) { toast((res && res.error) || "排除失败", "err"); return; }
            toast("已排除，请重新对比"); void loadPlan();
          }}><Ban size={13} />排除此文件</button>
          <div className="menu-sep" />
          <button className="menu-item" onClick={async () => {
            const row = menu.row; setMenu(null);
            const res = await fileAction(row, "copy");
            if (res) { const ok = await copyText(res.path || ""); toast(ok ? "已复制完整路径" : "复制失败", ok ? "info" : "err"); }
          }}><Copy size={13} />复制完整路径</button>
          <button className="menu-item" onClick={async () => { const row = menu.row; setMenu(null); await fileAction(row, "reveal"); }}><FolderOpen size={13} />打开所在文件夹</button>
          <button className="menu-item" onClick={async () => { const row = menu.row; setMenu(null); await fileAction(row, "open"); }}><ExternalLink size={13} />用默认程序打开</button>
          <div className="menu-sep" />
          <button className="menu-item" onClick={async () => {
            const row = menu.row; setMenu(null);
            const cmd = await askText("运行外部程序", "命令（可用宏：%file% %dir% %name% %rel% %side% %pair%）：", "");
            if (!cmd || !String(cmd).trim()) return;
            const res = await fileAction(row, "command", String(cmd));
            if (res) toast("已启动外部程序");
          }}><Terminal size={13} />运行外部程序…</button>
        </div>
      )}
    </div>
  );
}

function openSchedFormSync(job: any) {
  import("../overlays").then((m) => m.openSchedForm("sync", job ? job.name : ""));
}

function SyncLogCard({ lines }: { lines: string[] }) {
  const [open, setOpen] = React.useState(true);
  const ref = React.useRef<HTMLPreElement>(null);
  React.useEffect(() => { if (ref.current) ref.current.scrollTop = ref.current.scrollHeight; }, [lines.length, open]);
  return (
    <section className="card">
      <div className="card-head">
        <button className="card-title" style={{ border: 0, background: "transparent", padding: 0 }} onClick={() => setOpen(!open)}>
          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}同步日志
          <span className="muted" style={{ fontWeight: 400 }}>{lines.length ? `（${lines.length} 行）` : ""}</span>
        </button>
      </div>
      {open && <pre ref={ref} className="log-console" style={{ maxHeight: 220, minHeight: 90 }}>{lines.length ? lines.join("\n") : "（暂无同步日志）"}</pre>}
    </section>
  );
}
