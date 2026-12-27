import React from "react";
import {
  CalendarClock, Plus, Pencil, Trash2, Power, RefreshCw, ClipboardCopy, Info, ChevronDown, ChevronRight, RotateCcw,
} from "lucide-react";
import { Button, Badge, Check } from "../ui";
import { useApp, runSemantic, setVar, selectList, clickBtn } from "../store";
import { SEMANTIC } from "../api";
import { wtext, profileSelection, openSchedForm, deleteSelectedSched, copySchedCmd } from "../overlays";

export default function SchedulePage() {
  const snap = useApp((s) => s.snapshot);
  const widgets = snap?.widgets || {};
  const vars = snap?.vars || {};
  const box = widgets.sched_listbox;
  const items: string[] = box?.items || [];
  const sel = profileSelection(box);
  const banner = wtext("sched_banner_label") || wtext("sched_banner") || "";
  const detail = wtext("sched_detail");
  const cmd = wtext("sched_cmd_text");
  const hint = wtext("sched_hint");
  const toggleLabel = wtext("sched_toggle_btn") || "启/停";
  const [helpOpen, setHelpOpen] = React.useState(false);
  const bannerBtnDis = String(widgets.sched_banner_btn?.state || "").includes("disabled");

  return (
    <div className="page">
      <div className="sched-layout">
        {/* 左：任务列表 */}
        <section className="card">
          <div className="card-head">
            <span className="card-title"><CalendarClock size={14} className="ico" />计划任务</span>
            <div className="head-actions">
              <Button size="sm" variant="primary" onClick={() => openSchedForm("new")}><Plus size={13} />新建…</Button>
              <Button size="sm" onClick={() => openSchedForm("edit")}><Pencil size={12} />编辑…</Button>
              <Button size="sm" onClick={deleteSelectedSched}><Trash2 size={12} />删除</Button>
            </div>
          </div>
          <div className="row wrap" style={{ marginBottom: 8 }}>
            <Button size="sm" onClick={() => clickBtn("sched_toggle_btn")}><Power size={12} />{toggleLabel === "启/停" ? "启/停" : toggleLabel}</Button>
            <Button size="sm" onClick={() => runSemantic(SEMANTIC.refreshSched)}><RefreshCw size={12} />刷新状态</Button>
            <Button size="sm" disabled={bannerBtnDis} onClick={() => clickBtn("sched_banner_btn")}><Power size={12} />全部重新注册</Button>
          </div>
          {banner && <div className="notice info" style={{ marginBottom: 8 }}><span className="grow">{banner}</span></div>}
          <ul className="inset-list scroll" style={{ maxHeight: 360 }}>
            {items.length === 0 && <li className="empty-row">还没有计划任务：点「新建…」创建一个（到点由 Windows 计划任务无头执行）。</li>}
            {items.map((it, i) => {
              const parts = String(it).trim().split(/\s{2,}/);
              const name = parts[0] || it;
              const rest = parts.slice(1).join(" · ");
              return (
                <li key={i + it} className={sel === i ? "is-sel" : ""} title={it} onClick={() => selectList("sched_listbox", i)}>
                  <CalendarClock size={14} color={sel === i ? "var(--blue)" : "var(--text-2)"} />
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div className="it-text" style={{ fontWeight: 600 }}>{name}</div>
                    {rest && <div className="muted" style={{ fontSize: 11, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{rest}</div>}
                  </div>
                  {sel === i && <Badge color="blue">已选</Badge>}
                </li>
              );
            })}
          </ul>
          <p className="hint">计划任务由 Windows 计划任务在到点时无头运行（`--run-task &lt;任务名&gt;`），退出码即结果。列表里的「配置里有、系统里没有」表示尚未注册到系统。</p>
        </section>

        {/* 右：选中任务详情 + 命令预览 */}
        <section className="card">
          <div className="card-head">
            <span className="card-title"><ClipboardCopy size={14} className="ico" />选中任务详情</span>
            <div className="head-actions">
              <Button size="sm" onClick={copySchedCmd}><ClipboardCopy size={12} />复制命令</Button>
            </div>
          </div>
          <div className="card" style={{ boxShadow: "none", background: "#fafafa", padding: "9px 10px" }}>
            <div className="lbl" style={{ marginBottom: 4 }}>任务说明</div>
            <div style={{ fontSize: 12.5, whiteSpace: "pre-wrap", minHeight: 40 }}>{detail || "（先在左侧选一条任务，这里会显示它的计划与参数摘要。）"}</div>
          </div>
          <div style={{ marginTop: 10 }}>
            <div className="lbl" style={{ marginBottom: 4 }}>将写入系统计划任务的命令</div>
            <pre className="log-console" style={{ minHeight: 84, maxHeight: 200 }}>{cmd || "（上面还没有命令可复制 —— 先在列表里选一条任务。）"}</pre>
          </div>
          {hint && <p className="hint" style={{ whiteSpace: "pre-wrap" }}>{hint}</p>}
          <div style={{ marginTop: 8 }}>
            <button className="btn btn-sm btn-ghost" onClick={() => setHelpOpen(!helpOpen)} style={{ paddingLeft: 0 }}>
              {helpOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}<Info size={13} />关于定时任务与权限的说明
            </button>
            {helpOpen && (
              <div className="hint" style={{ whiteSpace: "pre-wrap", lineHeight: 1.7 }}>
                · 定时任务由 Windows 任务计划程序唤起：{`<安装目录>\\文件传输工具.exe --run-task <任务名>`}。
                {"\n"}· 保存后会立即注册/覆盖系统里的同名任务；删除任务会同时删除系统计划任务（失败时可能留下孤儿计划任务，可点「全部重新注册」修复）。
                {"\n"}· 修改传输页的源/目标/参数只影响**之后保存**的任务；想更新已建任务请「编辑…」重新保存一次。
                {"\n"}· 同步任务可在「同步」页点「定时同步…」创建，类型为 sync，命令为 --run-sync。
              </div>
            )}
          </div>
        </section>
      </div>

      <section className="card" style={{ marginTop: 10 }}>
        <div className="card-head">
          <span className="card-title"><RotateCcw size={14} className="ico" />日期分层增量（可选：源目录按日期分层时，只扫上次之后的部分）</span>
        </div>
        <div className="row wrap">
          <span className="lbl">日期模板</span>
          <input className="input" style={{ maxWidth: 280 }} placeholder="YYYY/MM/DD" spellCheck={false}
            value={String(vars.date_template ?? "")} onChange={(e) => setVar("date_template", e.target.value)} />
          <Button onClick={() => runSemantic(SEMANTIC.resetSyncpoint)}><RotateCcw size={13} />重置同步点</Button>
          <span className="muted" style={{ fontSize: 11.5 }}>{wtext("sync_label")}</span>
        </div>
        <p className="hint">填 YYYY/MM/DD 这样的层（大写、用 / 隔开）；留空 = 关闭。日期分层按目录名切分，只扫描「上次已同步日期之后」的新增/变化目录，能显著减少超大数据集的扫描量。</p>
      </section>
    </div>
  );
}
