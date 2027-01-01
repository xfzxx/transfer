import React from "react";
import {
  FolderOpen, FolderInput, Plus, Trash2, ArrowUp, ArrowDown, ListX, ClipboardCheck,
  Play, Square, Pause, RotateCcw, Download, Eraser, Settings2, HardDrive,
  ChevronDown, ChevronRight, FileWarning, Gauge, Clock, Activity,
  History, Save, Timer,
} from "lucide-react";
import { Button, Check, Badge, ProgressBar, Switch } from "../ui";
import { useApp, runSemantic, runInvoke, setVar, selectList, clickBtn, sameValue, tick } from "../store";
import { SEMANTIC, fetchFailed } from "../api";
import { wtext, selIndices, profileSelection, openActiveProfileForm, openPicker, browseSource, openFailedDrawer, exportTransferLog, addSourcePath, openOverlay } from "../overlays";
import { LOG_ERR_RE, parseSpeedText, parseTransferSummary, fmtBytes } from "../utils";

function useSnap() {
  const snap = useApp((s) => s.snapshot);
  const vars = snap?.vars || {};
  const widgets = snap?.widgets || {};
  return { snap, vars, widgets };
}
const wmodel = (widgets: any, name: string) => widgets?.[name];
const wdis = (widgets: any, name: string) => String(wmodel(widgets, name)?.state || "").includes("disabled");
/** 与旧 app.js 的 wtext 同口径：Text 控件读 text，Label/Button 等读 opts.text。 */
const wtextIn = (widgets: any, name: string) => {
  const m = wmodel(widgets, name);
  if (!m) return "";
  if (m.kind === "text") return String(m.text || "");
  return String(m.opts?.text || "");
};

/** 右键最近路径菜单（源列表 / 目标输入框共用） */
function RecentMenu({ kind, x, y, onClose }: { kind: "source" | "dest"; x: number; y: number; onClose: () => void }) {
  const rp = useApp((s) => s.snapshot?.recent_paths) || {};
  const items = (rp as any)[kind] || [];
  React.useEffect(() => {
    const h = () => onClose();
    setTimeout(() => document.addEventListener("click", h, { once: true }), 0);
    return () => document.removeEventListener("click", h);
  }, [onClose]);
  if (!items.length) return null;
  return (
    <div className="menu" style={{ left: Math.min(x, window.innerWidth - 320), top: Math.min(y, window.innerHeight - 260) }}>
      <div className="lbl" style={{ padding: "3px 9px" }}>最近用过的{kind === "source" ? "源" : "目标"}路径</div>
      {items.map((p: string) => (
        <button key={p} className="menu-item" title={p} onClick={async () => {
          onClose();
          await runInvoke({ action: "set_var", name: kind === "source" ? "source_path" : "dest_path", value: p });
        }}><span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{p}</span></button>
      ))}
    </div>
  );
}

export default function TransferPage() {
  const { vars, widgets } = useSnap();
  const [srcMenu, setSrcMenu] = React.useState<{ x: number; y: number } | null>(null);
  const [dstMenu, setDstMenu] = React.useState<{ x: number; y: number } | null>(null);
  const [logOpen, setLogOpen] = React.useState(true);
  const [logFilter, setLogFilter] = React.useState("");
  const [logErrOnly, setLogErrOnly] = React.useState(false);
  const [dragOver, setDragOver] = React.useState(false);
  const [failedCount, setFailedCount] = React.useState<number | null>(null);
  const [presetName, setPresetName] = React.useState("");
  const logRef = React.useRef<HTMLPreElement>(null);
  const autoScroll = React.useRef(true);
  const snap = useApp((st) => st.snapshot);
  const presets = snap?.transfer_presets || [];
  const pre: any = snap?.preflight || {};
  const preRunning = !!pre.running;
  const preFinished = !preRunning && Object.prototype.hasOwnProperty.call(pre, "ok");
  const startPreflight = () => void runSemantic(SEMANTIC.preflightStart);
  const cancelPreflight = () => void runSemantic(SEMANTIC.preflightCancel);
  const applyPreset = async () => {
    if (!presetName) return;
    const r = await runSemantic(SEMANTIC.presetApply, { name: presetName });
    if (r && r.ok) { useApp.getState().toast("已套用方案：" + presetName); await tick(); }
  };
  const savePreset = async () => {
    const name = await useApp.getState().askText("保存传输方案", "给当前传输设置起个名字（最多 60 字）：", presetName);
    if (!name || !name.trim()) return;
    const r = await runSemantic(SEMANTIC.presetSave, { name: name.trim() }, true);
    if (r && r.ok) {
      useApp.getState().toast("已保存方案：" + name.trim());
      setPresetName(name.trim());
      await tick();
    } else {
      useApp.getState().toast((r && r.error) || "保存失败", "err");
    }
  };
  const deletePreset = async () => {
    if (!presetName) return;
    const ok = await useApp.getState().askConfirm("删除传输方案", "确定删除方案「" + presetName + "」？", { danger: true, confirmText: "删除" });
    if (!ok) return;
    const r = await runSemantic(SEMANTIC.presetDelete, { name: presetName });
    if (r && r.ok) { useApp.getState().toast("已删除方案"); setPresetName(""); await tick(); }
  };

  // 失败数：复用已有只读端点 /api/failed（状态库最近失败记录，跨任务；最多取 1000 条）
  React.useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const j = await fetchFailed(1000);
        if (alive && j && j.ok !== false) setFailedCount((j.items || []).length);
      } catch { /* 忽略：失败数显示保持上一次值 */ }
    };
    void load();
    const timer = window.setInterval(load, 5000);
    return () => { alive = false; window.clearInterval(timer); };
  }, []);

  const srcBox = wmodel(widgets, "source_listbox");
  const items: string[] = (srcBox && srcBox.items) || useApp.getState().snapshot?.source_list || [];
  const sel = new Set(selIndices(srcBox));

  const onSourceClick = async (ev: React.MouseEvent, i: number) => {
    const cur = selIndices(srcBox);
    let next: number[];
    if (ev.shiftKey && cur.length) {
      const lo = Math.min(Math.min(...cur), i);
      const hi = Math.max(Math.max(...cur), i);
      next = []; for (let k = lo; k <= hi; k += 1) next.push(k);
    } else if (ev.ctrlKey || ev.metaKey) {
      next = cur.includes(i) ? cur.filter((k) => k !== i) : cur.concat([i]).sort((a, b) => a - b);
    } else next = [i];
    await runInvoke({ action: "select_list", target: "source_listbox", indices: next });
  };

  const onDropPaths = async (ev: React.DragEvent) => {
    ev.preventDefault(); setDragOver(false);
    const { dropPathsFromEvent } = await import("../utils");
    const paths = dropPathsFromEvent(ev);
    if (!paths.length) { useApp.getState().toast("浏览器拿不到文件夹完整路径；请拖路径文本，或用「浏览…」选择文件夹"); return; }
    for (const p of paths) {
      const res = await runSemantic(SEMANTIC.addSourceText, { path: p }, true);
      if (!res || res.ok !== true) useApp.getState().toast((res && res.error) || "添加来源失败", "err");
    }
  };

  const prog = wmodel(widgets, "progress") || {};
  const po = prog.opts || {};
  const value = Number(po.value || 0);
  const maximum = Number(po.maximum || 0);
  const indet = po.mode === "indeterminate";
  const pct = indet ? 0 : (maximum ? Math.max(0, Math.min(100, (value / maximum) * 100)) : 0);

  // 日志：logClearedTo 增量渲染（hooks 在 P1 已实现）
  const fullLog = wtextIn(widgets, "log_text");
  const clearedTo = useApp((s) => s.logClearedTo);
  const resetLogView = useApp((s) => s.resetLogView);
  React.useEffect(() => { if (fullLog.length < clearedTo) resetLogView(); }, [fullLog.length, clearedTo, resetLogView]);
  let body = fullLog.slice(Math.min(clearedTo, fullLog.length));
  if (logFilter.trim() || logErrOnly) {
    const ql = logFilter.trim().toLowerCase();
    body = body.split("\n")
      .filter((line) => !ql || line.toLowerCase().includes(ql))
      .filter((line) => !logErrOnly || LOG_ERR_RE.test(line)).join("\n");
  }
  React.useEffect(() => {
    const el = logRef.current;
    if (el && autoScroll.current) el.scrollTop = el.scrollHeight;
  }, [body]);

  const pauseLabel = wtextIn(widgets, "pause_btn") || "暂停";
  const syncText = wtextIn(widgets, "sync_label");
  const speedText = wtextIn(widgets, "speed_label");
  const sp = parseSpeedText(speedText);
  const isActive = wdis(widgets, "start_btn");       // 任务进行中时后端把「开始」置灰
  const summary = parseTransferSummary(fullLog);     // 最近一次「全部完成」汇总
  // 总文件数优先级：进行中且扫描结束（确定态）取进度上限；扫描中取已发现数；结束后取日志汇总
  const totalFiles = (isActive && !indet && maximum > 0 ? maximum : 0)
    || sp.foundFiles
    || (summary ? summary.total : 0);
  const copiedShown = isActive ? value : (summary ? summary.copied : value);
  const failedShown = summary && summary.failed !== null ? summary.failed : failedCount;
  const failedText = failedShown === null || failedShown === undefined
    ? "—" : (failedShown >= 1000 ? "1000+" : String(failedShown));
  const etaText = sp.eta || (sp.paused ? "已暂停" : sp.scanning ? "扫描中" : "");
  const modeCopy = String(vars.transfer_mode || "copy") === "copy";

  return (
    <div className="page transfer-grid">
      {/* 左列 */}
      <div className="transfer-main">
        <section className="card">
          <div className="card-head">
            <span className="card-title"><FolderOpen size={14} className="ico" />源文件 / 文件夹（可多个）</span>
            <div className="head-actions">
              <select className="select" style={{ width: 82, height: 28, fontSize: 12 }} value={String(vars.source_type || "local")}
                onChange={(e) => setVar("source_type", e.target.value)}>
                <option value="local">本地</option><option value="ftp">FTP</option><option value="share">共享</option>
              </select>
              <Button size="sm" onClick={browseSource}>浏览…</Button>
              <Button size="sm" onClick={() => runSemantic(SEMANTIC.removeSource)} title="移除选中源"><Trash2 size={12} />移除</Button>
              <Button size="sm" onClick={() => runSemantic(SEMANTIC.sourceMoveUp)} title="上移"><ArrowUp size={12} /></Button>
              <Button size="sm" onClick={() => runSemantic(SEMANTIC.sourceMoveDown)} title="下移"><ArrowDown size={12} /></Button>
              <Button size="sm" onClick={() => runSemantic(SEMANTIC.sourceDedupe)} title="去掉重复项"><ListX size={12} />去重</Button>
              <Button size="sm" onClick={openFailedDrawer}><FileWarning size={12} />失败清单</Button>
              <Button size="sm" onClick={() => openOverlay("history")}><History size={12} />运行历史</Button>
              <button className="icon-btn" title="FTP 设置（当前激活配置）" onClick={openActiveProfileForm}><Settings2 size={15} /></button>
            </div>
          </div>
          <ul
            className="inset-list scroll"
            style={{ maxHeight: 190, outline: dragOver ? "2px dashed var(--blue)" : "none", outlineOffset: 2 }}
            onClick={() => setSrcMenu(null)}
            onContextMenu={(e) => { e.preventDefault(); setSrcMenu({ x: e.clientX, y: e.clientY }); }}
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={onDropPaths}
          >
            {items.length === 0 && <li className="empty-row">还没有源：点「浏览…」添加文件或文件夹，或把路径拖到这里</li>}
            {items.map((it, i) => (
              <li key={i + it} className={sel.has(i) ? "is-sel" : ""} title={it} onClick={(e) => onSourceClick(e, i)}>
                <FolderOpen size={14} color={it.startsWith("ftp://") ? "#5856d6" : it.startsWith("\\\\") ? "#FF9500" : "#007AFF"} />
                <span className="it-text">{it}</span>
                {sel.has(i) && <Badge color="blue">已选</Badge>}
              </li>
            ))}
          </ul>
          <p className="hint">单击选中；Ctrl 点加/减；Shift 点选一片（多源按列表顺序串行执行）。支持把路径文本拖入列表。</p>
        </section>

        <section className="card">
          <div className="card-head"><span className="card-title"><FolderInput size={14} className="ico" />目标文件夹</span></div>
          <div className="row">
            <input className="input grow" list="recent-dest" value={String(vars.dest_path ?? "")}
              onChange={(e) => setVar("dest_path", e.target.value)} onContextMenu={(e) => { e.preventDefault(); setDstMenu({ x: e.clientX, y: e.clientY }); }} />
            <datalist id="recent-dest">{(useApp.getState().snapshot?.recent_paths?.dest || []).map((p) => <option key={p} value={p} />)}</datalist>
            <select className="select" style={{ width: 84 }} value={String(vars.dest_type || "local")} onChange={(e) => setVar("dest_type", e.target.value)}>
              <option value="local">本地</option><option value="ftp">FTP</option>
            </select>
            <Button onClick={() => { const t = String(vars.dest_type || "local"); if (t === "ftp") { import("../overlays").then((m) => m.openOverlay("ftpPicker", { mode: "dest" })); } else openPicker("dest"); }}>浏览…</Button>
            <button className="icon-btn" title="FTP 设置" onClick={openActiveProfileForm}><Settings2 size={15} /></button>
          </div>
          <div className="row" style={{ marginTop: 10 }}>
            <Switch checked={!!vars.multi_dest} onChange={(v) => setVar("multi_dest", v)} label="同时复制到第二个目标" />
            <input className="input grow" placeholder="第二个目标文件夹（仅本地，且仅「复制」模式）" value={String(vars.dest_path2 ?? "")}
              onChange={(e) => setVar("dest_path2", e.target.value)} />
            <Button onClick={() => openPicker("dest2")}>浏览…</Button>
          </div>
        </section>

        <section className="card">
          <div className="card-head">
            <span className="card-title"><Gauge size={14} className="ico" />进度</span>
            <span className="muted" style={{ fontSize: 12 }}>{syncText}</span>
          </div>
          <div className="row">
            <div className="grow"><ProgressBar pct={pct} indet={indet} ok={pct >= 100} /></div>
            <span className="mono" style={{ fontSize: 12, color: "var(--text-2)", minWidth: 96, textAlign: "right" }}>
              {indet ? "扫描中…" : `${value} / ${maximum || 0}`}
            </span>
          </div>
          <div className="row between" style={{ marginTop: 4 }}>
            <span className="muted" style={{ fontSize: 11.5 }}>{speedText || "—"}</span>
            <span className="muted" style={{ fontSize: 11.5 }}>{pct >= 100 ? "100%" : pct.toFixed(pct > 0 ? 1 : 0) + "%"}</span>
          </div>
          <div className="row wrap" style={{ marginTop: 10 }}>
            <Button variant="primary" disabled={wdis(widgets, "start_btn")} onClick={() => clickBtn("start_btn")}
              title={wdis(widgets, "start_btn") ? "任务进行中：要恢复请点「继续」，开始只用于新任务" : undefined}>
              <Play size={13} />{wtextIn(widgets, "start_btn") || "开始传输"}</Button>
            <Button disabled={wdis(widgets, "pause_btn")} onClick={() => clickBtn("pause_btn")}><Pause size={13} />{pauseLabel}</Button>
            <Button disabled={wdis(widgets, "stop_btn")} onClick={() => clickBtn("stop_btn")}><Square size={12} />{wtextIn(widgets, "stop_btn") || "停止"}</Button>
            <Button disabled={wdis(widgets, "retry_btn")} onClick={() => clickBtn("retry_btn")}><RotateCcw size={13} />{wtextIn(widgets, "retry_btn") || "重传失败"}</Button>
            <Button onClick={() => runSemantic(SEMANTIC.resetSyncpoint)} title="清空本源的断点/已传记录"><RotateCcw size={13} />重置同步点</Button>
            <Button disabled={!preRunning && wdis(widgets, "start_btn")} onClick={preRunning ? cancelPreflight : startPreflight}
              title="只扫描并统计待传/可跳过/将覆盖/空间，不实际复制"><Timer size={13} />{preRunning ? "停止预检" : "预检（试运行）"}</Button>
          </div>
          {preRunning && (
            <div className="notice" style={{ marginTop: 8 }}>
              正在预检（只扫描不传输）……已发现 {Number(pre.progress?.files || 0)} 个文件 / {fmtBytes(Number(pre.progress?.bytes || 0))}
            </div>
          )}
          {preFinished && pre.ok && (
            <div className="card" style={{ boxShadow: "none", background: "#fafafa", marginTop: 8 }}>
              <div className="row between">
                <strong style={{ fontSize: 12.5 }}>预检结果{pre.canceled ? "（已取消，结果不完整）" : ""}</strong>
                <span className="muted" style={{ fontSize: 11 }}>耗时 {Number(pre.elapsed_s || 0).toFixed(1)}s</span>
              </div>
              <div className="grid-2" style={{ marginTop: 6, fontSize: 12.5 }}>
                <div>扫描文件：{pre.scanned_files} 个 / {fmtBytes(Number(pre.scanned_bytes || 0))}</div>
                <div>待传输：<b>{pre.transfer_files}</b> 个 / {fmtBytes(Number(pre.transfer_bytes || 0))}</div>
                <div>可跳过（已传过）：{pre.skip_files} 个 / {fmtBytes(Number(pre.skip_bytes || 0))}</div>
                <div>未稳定（跳过）：{pre.unstable_files} 个 / {fmtBytes(Number(pre.unstable_bytes || 0))}</div>
                <div>将覆盖目标已有：{pre.overwrite_files} 个</div>
                <div>读取失败：{pre.error_files} 个</div>
                {pre.dest_type === "local" && (
                  <div>目标剩余空间：{pre.free_bytes != null ? fmtBytes(Number(pre.free_bytes)) : "—"}{pre.insufficient_space ? "（不足！）" : ""}</div>
                )}
              </div>
              {pre.insufficient_space && <div className="notice error" style={{ marginTop: 6 }}>目标剩余空间小于待传输体积，请先清理空间或更换目标。</div>}
              {pre.note && <p className="hint">{pre.note}</p>}
            </div>
          )}
          {preFinished && !pre.ok && <div className="notice error" style={{ marginTop: 8 }}>预检失败：{pre.error || "未知错误"}</div>}
        </section>

        <section className="card">
          <div className="card-head">
            <button className="card-title" style={{ border: 0, background: "transparent", padding: 0 }} onClick={() => setLogOpen(!logOpen)}>
              {logOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}日志
            </button>
            <div className="log-tools">
              <input className="input input-sm" style={{ width: 150, height: 26 }} placeholder="筛选关键字" value={logFilter} onChange={(e) => setLogFilter(e.target.value)} />
              <Check checked={logErrOnly} onChange={setLogErrOnly} label="只看错误" className="small" />
              <Button size="sm" disabled={wdis(widgets, "export_log_btn")} onClick={exportTransferLog}><Download size={12} />导出日志</Button>
              <Button size="sm" onClick={async () => { await runSemantic(SEMANTIC.clearLog); resetLogView(); }}><Eraser size={12} />清屏</Button>
            </div>
          </div>
          {logOpen && (
            <>
              <pre ref={logRef} className="log-console drag" onScroll={(e) => {
                const el = e.currentTarget;
                autoScroll.current = el.scrollTop + el.clientHeight >= el.scrollHeight - 24;
              }}>{body || "（暂无日志）"}</pre>
              <p className="hint">可拖右下角调整高度；筛选只影响显示，导出仍是完整日志。清屏会清空后端日志区。</p>
            </>
          )}
        </section>
      </div>

      {/* 右列 */}
      <div className="transfer-side">
        <section className="card">
          <div className="card-head"><span className="card-title"><Activity size={14} className="ico" />本次任务概览</span>
            <Badge color={indet ? "purple" : wdis(widgets, "start_btn") ? "blue" : ""} dot>{indet ? "扫描中" : wdis(widgets, "start_btn") ? "进行中" : "就绪"}</Badge>
          </div>
          <div className="kpi-grid">
            <div className="kpi"><div className="k">总文件数</div><div className="v blue">{totalFiles || "—"}</div></div>
            <div className="kpi"><div className="k">总大小</div><div className="v" style={{ fontSize: 12.5 }}>{sp.foundSize || "—"}</div></div>
            <div className="kpi"><div className="k">已复制</div><div className="v green">{copiedShown}</div></div>
            <div className="kpi"><div className="k">失败</div><div className="v" style={{ color: failedShown ? "var(--red)" : undefined }}>{failedText}</div></div>
            <div className="kpi"><div className="k">速度</div><div className="v" style={{ fontSize: 12.5 }}>{sp.speed || "—"}</div></div>
            <div className="kpi"><div className="k">剩余时间</div><div className="v" style={{ fontSize: 12.5 }}>{etaText || "—"}</div></div>
            <div className="kpi"><div className="k">进度</div><div className="v">{indet ? "…" : pct.toFixed(pct >= 100 || pct === 0 ? 0 : 1) + "%"}</div></div>
            <div className="kpi"><div className="k">并发线程</div><div className="v">{String(vars.thread_count ?? "—")}</div></div>
            <div className="kpi"><div className="k">模式</div><div className="v" style={{ fontSize: 12.5 }}>{modeCopy ? "复制" : "移动"}</div></div>
          </div>
          <p className="hint">速度 / 剩余时间 / 扫描体积取自 `speed_label`；运行中文件数取进度上限，结束后取日志「全部完成」汇总；失败数优先取最近一次汇总，还没跑过时取 `/api/failed` 最近失败记录。引擎未上报的字段显示「—」，不做估算。</p>
        </section>

        <section className="card">
          <div className="card-head"><span className="card-title"><Clock size={14} className="ico" />传输选项</span></div>
          <div className="row wrap" style={{ marginBottom: 8 }}>
            <span className="lbl">传输方案</span>
            <select className="select" style={{ width: 150 }} value={presetName} onChange={(e) => setPresetName(e.target.value)}>
              <option value="">（未选择）</option>
              {presets.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
            </select>
            <Button size="sm" disabled={!presetName} onClick={applyPreset}>套用</Button>
            <Button size="sm" onClick={savePreset}><Save size={12} />保存为方案…</Button>
            <Button size="sm" disabled={!presetName} onClick={deletePreset}>删除</Button>
          </div>
          <div className="row wrap">
            <span className="lbl">传输模式</span>
            <Check radio checked={modeCopy} onChange={() => setVar("transfer_mode", "copy")} label="复制" />
            <Check radio checked={!modeCopy} onChange={() => setVar("transfer_mode", "move")} label="移动" />
            <span className="lbl" style={{ marginLeft: 8 }}>并发线程数</span>
            <input className="input input-num" type="number" min={1} max={16} value={Number(vars.thread_count ?? 1)}
              onChange={(e) => setVar("thread_count", e.target.value)} />
          </div>
          <div className="row">
            <span className="lbl">文件类型过滤</span>
            <input className="input grow" placeholder="如 .txt,.jpg" value={String(vars.file_filter ?? "")} onChange={(e) => setVar("file_filter", e.target.value)} />
          </div>
          <div className="row wrap">
            <Check checked={!!vars.flatten} onChange={(v) => setVar("flatten", v)} label="扁平化传输（不保留目录结构）" />
          </div>
          <div className="row wrap">
            <span className="lbl">稳定检测</span>
            <input className="input input-num" type="number" min={0} max={10080} value={Number(vars.min_file_age_min ?? 0)}
              onChange={(e) => setVar("min_file_age_min", Number(e.target.value) || 0)} />
            <span className="muted" style={{ fontSize: 11.5 }}>分钟内不改动的文件才传（0=关闭）</span>
          </div>
          <div className="row wrap">
            <span className="lbl">限速</span>
            <input className="input input-num" type="number" min={0} max={1000000} value={Number(vars.speed_limit_kbps ?? 0)}
              onChange={(e) => setVar("speed_limit_kbps", Number(e.target.value) || 0)} />
            <span className="muted" style={{ fontSize: 11.5 }}>KB/s（0=不限；FTP 上传/下载共用）</span>
          </div>
          <div className="row wrap">
            <span className="lbl">允许传输时段</span>
            <input className="input" type="time" style={{ width: 104 }} value={String(vars.window_start ?? "")}
              onChange={(e) => setVar("window_start", e.target.value)} />
            <span className="muted">至</span>
            <input className="input" type="time" style={{ width: 104 }} value={String(vars.window_end ?? "")}
              onChange={(e) => setVar("window_end", e.target.value)} />
            <span className="muted" style={{ fontSize: 11.5 }}>留空=不限；支持跨午夜（如 22:00-06:00）</span>
          </div>
          <div className="row wrap">
            <span className="lbl">重试退避(秒)</span>
            <input className="input" style={{ width: 120 }} placeholder="1,3,9" value={String(vars.retry_backoff ?? "")}
              onChange={(e) => setVar("retry_backoff", e.target.value)} />
            <span className="muted" style={{ fontSize: 11.5 }}>逗号分隔，按次递增、末段复用</span>
          </div>
          <p className="hint">移动盘 / 机械盘建议 1 线程；多线程仅本地传输有效。第二目标只支持本地目录且仅「复制」模式。限速/稳定检测/时间窗/重试退避写进「传输方案」并可被定时任务记住。</p>
        </section>

        <section className="card">
          <div className="card-head"><span className="card-title"><Plus size={14} className="ico" />第二目标与提示</span></div>
          <div className="row"><Badge color={vars.multi_dest ? "green" : ""} dot>{vars.multi_dest ? "第二目标：开启" : "第二目标：关闭"}</Badge>
            <span className="muted" style={{ fontSize: 11.5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{String(vars.dest_path2 || "未填写第二目标路径")}</span></div>
          <p className="hint">源类型：本地 / FTP / 共享（UNC）。共享口令由 Windows 管理，本工具不代填、不代存。所有路径记忆与右侧路径输入均支持右键选择最近路径。</p>
        </section>
      </div>

      {srcMenu && <RecentMenu kind="source" x={srcMenu.x} y={srcMenu.y} onClose={() => setSrcMenu(null)} />}
      {dstMenu && <RecentMenu kind="dest" x={dstMenu.x} y={dstMenu.y} onClose={() => setDstMenu(null)} />}
    </div>
  );
}
