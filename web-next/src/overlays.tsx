import React from "react";
import { create } from "zustand";
import { X, FolderOpen, HardDrive, ChevronUp, Search, RefreshCw, Download, History, RotateCcw } from "lucide-react";
import { Button, Check, Modal, Badge } from "./ui";
import { useApp, runSemantic, runInvoke, selectList, setVar, sameValue } from "./store";
import {
  SEMANTIC, pickNative, fetchFs, fetchDrives, fetchFtp, fetchFailed, saveSettingsApi,
  fetchState, fetchHistory, type FtpProfile,
} from "./api";
import { fmtBytes, copyText, downloadText, timestampName, syncEndpointTitle, fmtEpoch } from "./utils";

/* ============================ 浮层注册表 ============================ */
type OverlayStore = { kind: string | null; data: any };
export const useOverlay = create<OverlayStore>(() => ({ kind: null, data: null }));
export const openOverlay = (kind: string, data: any = null) => useOverlay.setState({ kind, data });
export const closeOverlay = () => useOverlay.setState({ kind: null, data: null });

const snap = () => useApp.getState().snapshot;
const toast = (t: string, kind: "info" | "err" = "info") => useApp.getState().toast(t, kind);

/* ============================ 常用动作 ============================ */
export function profileSelection(box: any): number | null {
  const raw = box?.selection;
  if (raw === null || raw === undefined || raw === "") return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}
export function selIndices(box: any): number[] {
  const raw = box?.selection;
  if (raw === null || raw === undefined || raw === "") return [];
  if (Array.isArray(raw)) return raw.map(Number).filter(Number.isFinite);
  const n = Number(raw);
  return Number.isFinite(n) ? [n] : [];
}
const wmodel = (name: string) => snap()?.widgets?.[name];
export const wtext = (name: string): string => {
  const m = wmodel(name);
  if (!m) return "";
  if (m.kind === "text") return (m.text as string) || "";
  return (m.opts?.text as string) || "";
};

export function openProfileForm(mode: "new" | "edit", rowIdx?: number) {
  const rows = snap()?.ftp_profiles || [];
  let row: FtpProfile | null = null;
  if (mode === "edit") {
    const idx = rowIdx === undefined ? profileSelection(wmodel("profile_listbox")) : rowIdx;
    if (idx === null || !rows[idx]) { toast("请先在列表里选择一套配置。"); return; }
    row = rows[idx];
  }
  openOverlay("ftp", { mode, row });
}

export async function openActiveProfileForm() {
  const rows = snap()?.ftp_profiles || [];
  if (!rows.length) { openProfileForm("new"); return; }
  const act = snap()?.ftp_active || "";
  const idx0 = rows.findIndex((p) => p.name === act);
  const i = idx0 >= 0 ? idx0 : 0;
  await selectList("profile_listbox", i);
  openProfileForm("edit", i);
}

export async function withSelectedProfile(sem: typeof SEMANTIC.profileDelete | typeof SEMANTIC.profileSetActive) {
  const idx = profileSelection(wmodel("profile_listbox"));
  if (idx === null) { toast("请先在列表里选择一套配置。"); return; }
  await selectList("profile_listbox", idx);
  await runSemantic(sem);
}

/** 语义 add_source 的载荷是 {path}（旧代码顶层 path 也走 payload=req 兜底） */
export async function addSourcePath(path: string, share = false) {
  if (share) return runSemantic(SEMANTIC.addSourceText, { path, share: true });
  return runSemantic(SEMANTIC.addSource, { path });
}

/* ---------------- 目录选择器：原生 /api/pick + 自绘退路 ---------------- */
let pickBusy = false;
const PICKER_TITLES: Record<string, string> = {
  "source-dir": "选择源文件夹", "source-file": "选择源文件",
  dest: "选择目标文件夹", dest2: "选择第二个目标文件夹", logdir: "选择日志导出目录",
};
export async function applyPicked(mode: string, path: string) {
  if (mode === "dest") await setVar("dest_path", path);
  else if (mode === "dest2") { await setVar("dest_path2", path); await setVar("multi_dest", true); }
  else if (mode === "logdir") await setVar("log_export_dir", path);
  else await addSourcePath(path);
}
export async function openPicker(mode: string) {
  if (pickBusy) return;
  pickBusy = true;
  const vars = snap()?.vars || {};
  const initial = mode === "dest" ? (vars.dest_path as string) || ""
    : mode === "dest2" ? (vars.dest_path2 as string) || ""
      : mode === "logdir" ? (vars.log_export_dir as string) || "" : (vars.source_path as string) || "";
  try {
    const j = await pickNative(mode, initial);
    if (!j || j.ok !== true) { openOverlay("picker", { mode }); return; }
    if (j.path) await applyPicked(mode, j.path);
  } catch {
    openOverlay("picker", { mode });
  } finally {
    pickBusy = false;
  }
}
export async function browseSource() {
  const t = (snap()?.vars?.source_type as string) || "local";
  if (t === "ftp") { openOverlay("ftpPicker", { mode: "source" }); return; }
  if (t === "share") {
    const cur = (snap()?.vars?.source_path as string) || "";
    const p = await useApp.getState().askText(
      "添加共享文件夹",
      "输入共享路径，形如：\n\n    \\\\服务器\\共享名\n    \\\\服务器\\共享名\\子目录\n\n（口令由 Windows 管理：请先在资源管理器里连一次该共享，本工具不代填、也不代存凭据。）",
      /^[\\/]{2}/.test(cur) ? cur : "");
    if (p && p.trim()) await addSourcePath(p.trim(), true);
    return;
  }
  openOverlay("srcMenu");
}

/* ---------------- 定时任务表单动作 ---------------- */
export async function openSchedForm(mode: "new" | "edit" | "sync", syncJob?: string) {
  const j = await runSemantic(SEMANTIC.schedForm, { mode, sync_job: syncJob || "" }, true);
  if (!j || j.error || j.initial === undefined) { toast((j && j.error) || "打不开表单"); return; }
  openOverlay("sched", { mode, formData: j });
}
export async function deleteSelectedSched() {
  const i = profileSelection(wmodel("sched_listbox"));
  if (i === null) { toast("请先在列表里选一条任务。"); return; }
  await selectList("sched_listbox", i);
  await runSemantic(SEMANTIC.schedDelete);
}
export async function copySchedCmd() {
  const txt = wtext("sched_cmd_text").trim();
  if (!txt) { toast("上面还没有命令可复制 —— 先在列表里选一条任务。"); return; }
  await copyText(txt);
  await runSemantic(SEMANTIC.schedCopyCmd);
}

/* ---------------- 同步动作 ---------------- */
export function syncProfileNames(): string[] {
  return (snap()?.ftp_profiles || []).map((p) => p.name).filter(Boolean);
}
export function openPairForm(row: any | null) { openOverlay("pair", { row }); }
export function openCleanupForm() {
  const s = snap()?.sync || {};
  const items = s.cleanup_items || [];
  if (!items.length) { toast("对比结果里没有「仅右端」的文件"); return; }
  openOverlay("cleanup");
}
export function openRulesForm() { if (snap()?.sync?.can_edit === false) return; openOverlay("rules"); }
export function openSyncSettings() { if (snap()?.sync?.can_edit === false) return; openOverlay("syncSettings"); }
export function openJobsManager() { openOverlay("syncJobs"); }
export function openFailedDrawer() { openOverlay("failed"); }

export async function exportSyncPlanCsv() {
  const res = await runSemantic(SEMANTIC.syncExportPlan, {}, true);
  if (!res || res.ok !== true) { toast((res && res.error) || "还没有对比结果"); return; }
  downloadText(res.filename || "sync-plan.csv", res.text || "", "text/csv;charset=utf-8");
}

export async function exportTransferLog() {
  const j = await runSemantic(SEMANTIC.exportLogText, {}, true);
  if (!j || j.ok !== true) { if (j && j.empty) toast(j.error || "日志区是空的。"); return; }
  const text = String(j.text || "");
  downloadText(timestampName("transfer_log_", ".txt"), text.endsWith("\n") ? text : text + "\n");
}

/* ============================ 1. FTP 配置表单 ============================ */
function FtpProfileModal() {
  const kind = useOverlay((s) => s.kind);
  const data = useOverlay((s) => s.data);
  if (kind !== "ftp") return null;
  return <FtpProfileModalInner key={(data?.row?.name || "new") + data?.mode} mode={data.mode} row={data.row} />;
}

function FtpProfileModalInner({ mode, row }: { mode: "new" | "edit"; row: FtpProfile | null }) {
  const [name, setName] = React.useState(row?.name || "");
  const [host, setHost] = React.useState(row?.host || "");
  const [port, setPort] = React.useState(String(row?.port || 21));
  const [user, setUser] = React.useState(row?.user || "");
  const [pass, setPass] = React.useState(row?.password || "");
  const [dir, setDir] = React.useState(row?.remote_dir || "/");
  const [tls, setTls] = React.useState(row?.tls_mode || "none");
  const [selfSigned, setSelfSigned] = React.useState(!!row?.allow_selfsigned);
  const [compress, setCompress] = React.useState(!!row?.compress);
  const [hint, setHint] = React.useState("");
  const [busy, setBusy] = React.useState(false);

  const close = () => closeOverlay();
  const fields = () => ({
    name, host, port, user, password: pass, remote_dir: dir,
    tls_mode: tls, allow_selfsigned: selfSigned, compress,
  });
  const save = async () => {
    if (busy) return;
    setBusy(true);
    // 与旧 app.js 相同：这里看的是 /api/invoke 的信封 `ok`（该语义动作的 result 可能为 null）
    const env = await runInvoke({ action: "semantic", name: mode === "new" ? SEMANTIC.profileNew : SEMANTIC.profileEdit, payload: fields() }, true);
    setBusy(false);
    if (env && env.ok) { close(); return; }
    setHint((env && env.error) || "保存失败");
  };
  const test = async (which: "ftp" | "sftp") => {
    setHint("正在测试…");
    try {
      const { testFtp, testSftp } = await import("./api");
      const cfg: Record<string, any> = { host, port, user, password: pass, remote_dir: dir };
      if (which === "sftp") cfg.compress = compress;
      const j = which === "ftp" ? await testFtp(cfg) : await testSftp(cfg);
      setHint(j.message || (j.ok ? "连接成功" : "连接失败"));
    } catch (e: any) {
      setHint((which === "ftp" ? "无法连接到 FTP 服务器：" : "无法连接到 SFTP 服务器：") + (e?.message || e));
    }
  };
  const onEnter = (e: React.KeyboardEvent) => { if (e.key === "Enter") { e.preventDefault(); save(); } };

  return (
    <Modal open onOpenChange={(v) => { if (!v) close(); }} size="md"
      title={row ? "编辑 FTP 配置 - " + (row.name || "") : "新建 FTP 配置"}
      footer={<>
        <div className="grow muted" style={{ fontSize: 11.5, whiteSpace: "pre-wrap" }}>{hint}</div>
        <Button onClick={() => test("ftp")}>测试 FTP</Button>
        <Button onClick={() => test("sftp")}>测试 SFTP</Button>
        <Button onClick={close}>取消</Button>
        <Button variant="primary" disabled={busy} onClick={save}>保存</Button>
      </>}>
      <div className="stack" style={{ gap: 8 }}>
        <div className="row"><span className="lbl lbl-w">名称</span>
          <input className="input grow" value={name} readOnly={mode === "edit"} onChange={(e) => setName(e.target.value)} onKeyDown={onEnter} /></div>
        <div className="row"><span className="lbl lbl-w">服务器地址</span>
          <input className="input grow" autoFocus={mode === "edit"} value={host} onChange={(e) => setHost(e.target.value)} onKeyDown={onEnter} /></div>
        <div className="row"><span className="lbl lbl-w">端口</span>
          <input className="input input-num" type="number" min={1} max={65535} value={port} onChange={(e) => setPort(e.target.value)} onKeyDown={onEnter} />
          <span className="lbl">远程目录</span>
          <input className="input grow" value={dir} placeholder="如 /pub/data" onChange={(e) => setDir(e.target.value)} onKeyDown={onEnter} /></div>
        <div className="row"><span className="lbl lbl-w">用户名</span>
          <input className="input grow" value={user} onChange={(e) => setUser(e.target.value)} onKeyDown={onEnter} />
          <span className="lbl">密码</span>
          <input className="input grow" type="password" value={pass} onChange={(e) => setPass(e.target.value)} onKeyDown={onEnter} /></div>
        <div className="row wrap">
          <span className="lbl lbl-w">加密方式</span>
          <select className="select" style={{ width: 210 }} value={tls} onChange={(e) => setTls(e.target.value)}>
            <option value="none">无（明文）</option>
            <option value="explicit">显式 TLS（AUTH TLS）</option>
            <option value="implicit">隐式 TLS（FTPS，通常 990）</option>
          </select>
          <Check checked={selfSigned} onChange={setSelfSigned} label="允许自签名证书（内网自建服务器常见）" />
          <Check checked={compress} onChange={setCompress} label="SFTP 启用压缩（FTP 忽略）" />
        </div>
        <p className="hint">编辑时名称不可改（改名等于另一套配置）。内网 FTPS 建议选「显式 TLS」并勾选允许自签名证书。</p>
      </div>
    </Modal>
  );
}

/* ============================ 2. 定时任务表单 ============================ */
const DAY_CN: Record<string, string> = { MON: "一", TUE: "二", WED: "三", THU: "四", FRI: "五", SAT: "六", SUN: "日" };

function SchedFormModal() {
  const kind = useOverlay((s) => s.kind);
  const data = useOverlay((s) => s.data);
  if (kind !== "sched") return null;
  return <SchedFormModalInner key={data.mode + "|" + (data.formData?.initial?.name || "")} mode={data.mode} formData={data.formData} />;
}

function SchedFormModalInner({ mode, formData }: { mode: "new" | "edit" | "sync"; formData: any }) {
  const initial = formData.initial || {};
  const trig = initial.trigger || {};
  const types: [string, string][] = formData.types || [];
  const dayCodes: string[] = formData.day_codes || [];
  const [name, setName] = React.useState(initial.name || "");
  const [type, setType] = React.useState(trig.type || "daily");
  const [time, setTime] = React.useState(trig.time || "02:30");
  const [hours, setHours] = React.useState(String(trig.every_hours || 4));
  const [date, setDate] = React.useState(trig.date || "");
  const [days, setDays] = React.useState<string[]>(trig.days || []);
  const [hint, setHint] = React.useState("");
  const title = (mode === "sync" && initial.name) ? "定时同步 - " + initial.name
    : (mode === "edit" && initial.name) ? "编辑定时任务 - " + initial.name : "新建定时任务";
  const close = () => closeOverlay();
  const save = async () => {
    const r = await runSemantic(SEMANTIC.schedSave, {
      type, time, days, every_hours: hours, date, name, initial, params: formData.params || {},
    }, true);
    if (r && r.ok) { close(); return; }
    setHint((r && r.error) || (r && r.message) || "保存失败");
  };
  return (
    <Modal open onOpenChange={(v) => { if (!v) close(); }} size="md" title={title}
      footer={<>
        <div className="grow muted" style={{ fontSize: 11.5 }}>{hint}</div>
        <Button onClick={close}>取消</Button>
        <Button variant="primary" onClick={save}>保存</Button>
      </>}>
      <div className="stack" style={{ gap: 8 }}>
        <div className="row"><span className="lbl lbl-w">任务名</span>
          <input className="input grow" autoFocus value={name} onChange={(e) => setName(e.target.value)} /></div>
        <div className="row wrap"><span className="lbl lbl-w">什么时候跑</span>
          <div className="row wrap" style={{ gap: 12 }}>
            {types.map(([code, label]) => (
              <Check key={code} radio checked={type === code} onChange={() => setType(code)} label={label} />
            ))}
          </div></div>
        {type === "weekly" && (
          <div className="row wrap"><span className="lbl lbl-w">星期几</span>
            {dayCodes.map((code) => (
              <Check key={code} checked={days.includes(code)} label={"周" + (DAY_CN[code] || code)}
                onChange={(v) => setDays(v ? [...days, code] : days.filter((d) => d !== code))} />
            ))}
          </div>)}
        {type === "hourly" ? (
          <div className="row"><span className="lbl lbl-w">每隔几小时</span>
            <input className="input input-num" type="number" min={1} max={23} value={hours} onChange={(e) => setHours(e.target.value)} /></div>
        ) : type === "once" ? (
          <div className="row"><span className="lbl lbl-w">日期 (MM/DD/YYYY)</span>
            <input className="input" value={date} placeholder="09/20/2026" onChange={(e) => setDate(e.target.value)} /></div>
        ) : (
          <div className="row"><span className="lbl lbl-w">时间 (HH:MM)</span>
            <input className="input" style={{ width: 110 }} value={time} placeholder="02:30" onChange={(e) => setTime(e.target.value)} /></div>
        )}
        {type !== "daily" && (
          <div className="row"><span className="lbl lbl-w">时间 (HH:MM)</span>
            <input className="input" style={{ width: 110 }} value={time} placeholder="02:30" onChange={(e) => setTime(e.target.value)} /></div>
        )}
        <div className="card" style={{ background: "#fafafa", boxShadow: "none", padding: "8px 10px" }}>
          <div className="lbl" style={{ marginBottom: 3 }}>这个任务会用到的传输设置（保存那一刻的「传输」页）：</div>
          <div style={{ fontSize: 12, whiteSpace: "pre-wrap" }}>{formData.preview || "（未从界面取到任何参数）"}</div>
        </div>
        <p className="hint">保存后立即写入系统计划任务（已存在的同名任务会被覆盖）。</p>
      </div>
    </Modal>
  );
}

/* ============================ 3. 目录对表单 + 远程浏览 ============================ */
function PairFormModal() {
  const kind = useOverlay((s) => s.kind);
  const data = useOverlay((s) => s.data);
  if (kind !== "pair") return null;
  return <PairFormModalInner key={data?.row?.id || "new"} row={data?.row || null} />;
}

function PairFormModalInner({ row }: { row: any | null }) {
  const profiles = syncProfileNames();
  const defRight = { kind: profiles.length ? "ftp" : "local", path: "", profile: "" };
  const [leftKind, setLeftKind] = React.useState((row?.left?.kind || "local") as string);
  const [leftPath, setLeftPath] = React.useState(row?.left?.path || "");
  const [leftProfile, setLeftProfile] = React.useState(row?.left?.profile || profiles[0] || "");
  const [rightKind, setRightKind] = React.useState((row?.right?.kind || defRight.kind) as string);
  const [rightPath, setRightPath] = React.useState(row?.right?.path || "");
  const [rightProfile, setRightProfile] = React.useState(row?.right?.profile || profiles[0] || "");
  const [include, setInclude] = React.useState(row?.include_patterns || "");
  const [exclude, setExclude] = React.useState(row?.exclude_patterns || "");
  const [hint, setHint] = React.useState("");
  const close = () => closeOverlay();

  const pickSide = async (side: "left" | "right") => {
    const k = side === "left" ? leftKind : rightKind;
    const prof = side === "left" ? leftProfile : rightProfile;
    const cur = side === "left" ? leftPath : rightPath;
    if (k !== "local") {
      openOverlay("remote", {
        kind: k, profile: prof, initial: cur || "/",
        onPick: (p: string) => { if (side === "left") setLeftPath(p); else setRightPath(p); },
      });
      return;
    }
    try {
      const j = await pickNative("source-dir", cur || "");
      if (j && j.ok === true && j.path) { if (side === "left") setLeftPath(j.path); else setRightPath(j.path); }
    } catch (e: any) { toast("选择目录失败：" + (e?.message || e), "err"); }
  };

  const dropText = (side: "left" | "right") => (ev: React.DragEvent) => {
    ev.preventDefault();
    const txt = String(ev.dataTransfer?.getData("text/plain") || "").trim();
    if (txt && (/^[A-Za-z]:[\\/]/.test(txt) || txt.startsWith("\\\\") || txt.startsWith("/"))) {
      if (side === "left") { setLeftKind("local"); setLeftPath(txt); } else { setRightKind("local"); setRightPath(txt); }
      return;
    }
    toast("浏览器/WebView 拿不到拖入文件夹的完整路径，请点「浏览…」或复制路径后在输入框粘贴");
  };

  const save = async () => {
    const payload = {
      id: row?.id || "",
      left: { kind: leftKind, path: leftPath.trim(), profile: leftKind !== "local" ? leftProfile : "" },
      right: { kind: rightKind, path: rightPath.trim(), profile: rightKind !== "local" ? rightProfile : "" },
      include_patterns: include.trim(), exclude_patterns: exclude.trim(),
    };
    const res = await runSemantic(SEMANTIC.syncPairSave, payload, true);
    if (!res || res.ok !== true) { setHint((res && res.error) || "保存失败"); return; }
    close(); toast("目录对已保存");
  };

  const KindSelect = ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
    <select className="select" style={{ width: 86 }} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="local">本地</option><option value="ftp">FTP</option><option value="sftp">SFTP</option>
    </select>
  );
  const ProfSelect = ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
    <select className="select" style={{ width: 150 }} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{profiles.length ? "（不使用配置）" : "（设置页还没有 FTP 配置）"}</option>
      {profiles.map((n) => <option key={n} value={n}>{n}</option>)}
    </select>
  );

  return (
    <Modal open onOpenChange={(v) => { if (!v) close(); }} size="md" title={row?.id ? "编辑目录对" : "添加目录对"}
      footer={<>
        <div className="grow muted" style={{ fontSize: 11.5 }}>{hint}</div>
        <Button onClick={close}>取消</Button>
        <Button variant="primary" onClick={save}>保存</Button>
      </>}>
      <div className="stack" style={{ gap: 9 }}>
        <div className="card" style={{ padding: "9px 10px", boxShadow: "none", borderLeft: "3px solid var(--blue)" }}>
          <div className="card-title" style={{ marginBottom: 6 }}>左（源）</div>
          <div className="row">
            <KindSelect value={leftKind} onChange={setLeftKind} />
            <input className="input grow" placeholder="本地目录或 FTP 远程目录" value={leftPath} onChange={(e) => setLeftPath(e.target.value)} onDragOver={(e) => e.preventDefault()} onDrop={dropText("left")} />
            <Button onClick={() => pickSide("left")}>浏览…</Button>
          </div>
          {leftKind !== "local" && <div className="row" style={{ marginTop: 6 }}><span className="lbl">FTP 配置</span><ProfSelect value={leftProfile} onChange={setLeftProfile} /></div>}
        </div>
        <div className="card" style={{ padding: "9px 10px", boxShadow: "none", borderLeft: "3px solid var(--green)" }}>
          <div className="card-title" style={{ marginBottom: 6 }}>右（目标）</div>
          <div className="row">
            <KindSelect value={rightKind} onChange={setRightKind} />
            <input className="input grow" placeholder="本地目录或 FTP 远程目录" value={rightPath} onChange={(e) => setRightPath(e.target.value)} onDragOver={(e) => e.preventDefault()} onDrop={dropText("right")} />
            <Button onClick={() => pickSide("right")}>浏览…</Button>
          </div>
          {rightKind !== "local" && <div className="row" style={{ marginTop: 6 }}><span className="lbl">FTP 配置</span><ProfSelect value={rightProfile} onChange={setRightProfile} /></div>}
        </div>
        <div className="row"><span className="lbl lbl-w">包含通配符</span>
          <input className="input grow" placeholder="如 *.dcm, *.pdf" value={include} onChange={(e) => setInclude(e.target.value)} /></div>
        <div className="row"><span className="lbl lbl-w">排除通配符</span>
          <input className="input grow" placeholder="如 *.tmp, cache/*" value={exclude} onChange={(e) => setExclude(e.target.value)} /></div>
        <p className="hint">通配符用逗号/分号分隔，匹配相对路径、不区分大小写；至少一端须为本地。也可以把路径文本直接拖进输入框。</p>
      </div>
    </Modal>
  );
}

function RemoteBrowserModal() {
  const kind = useOverlay((s) => s.kind);
  const data = useOverlay((s) => s.data);
  if (kind !== "remote") return null;
  return <RemoteBrowserModalInner {...data} />;
}
function RemoteBrowserModalInner({ kind: epKind, profile, initial, onPick }: any) {
  const [path, setPath] = React.useState(initial || "/");
  const [input, setInput] = React.useState(initial || "/");
  const [dirs, setDirs] = React.useState<string[]>([]);
  const [status, setStatus] = React.useState("");
  const [parent, setParent] = React.useState("/");
  const load = async (p: string) => {
    setStatus("读取中…");
    const res = await runSemantic(SEMANTIC.syncBrowseDirs, { kind: epKind, profile, path: p || "/" }, true);
    if (!res || res.ok !== true) { setStatus("读取失败：" + ((res && res.error) || "未知错误")); setDirs([]); return; }
    setPath(res.path || "/"); setInput(res.path || "/"); setParent(res.parent || "/");
    setDirs(res.dirs || []); setStatus("共 " + (res.dirs || []).length + " 个子目录（点击进入）");
  };
  React.useEffect(() => { load(initial || "/"); }, []);
  return (
    <Modal open onOpenChange={(v) => { if (!v) closeOverlay(); }} size="sm" title={"浏览远程目录（" + String(epKind).toUpperCase() + "）"}
      footer={<>
        <Button onClick={() => load(parent || "/")}><ChevronUp size={13} />上级</Button>
        <div className="grow" />
        <Button onClick={closeOverlay}>取消</Button>
        <Button variant="primary" onClick={() => { onPick?.(input || "/"); closeOverlay(); }}>选择此目录</Button>
      </>}>
      <div className="row" style={{ marginBottom: 8 }}>
        <input className="input grow" value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") load(input); }} />
        <Button onClick={() => load(input)}>转到</Button>
      </div>
      <ul className="inset-list scroll" style={{ maxHeight: 300 }}>
        {dirs.length === 0 && <li className="empty-row">（没有子目录）</li>}
        {dirs.map((d) => (
          <li key={d} onClick={() => load(String(path || "/").replace(/\/+$/, "") + "/" + d)}>
            <FolderOpen size={14} color="var(--blue)" /><span className="it-text">{d}/</span>
          </li>))}
      </ul>
      <p className="hint">{status}</p>
    </Modal>
  );
}

/* ============================ 4. 同步任务管理 ============================ */
function SyncJobsModal() {
  const kind = useOverlay((s) => s.kind);
  const s = useApp((st) => st.snapshot?.sync) || {};
  if (kind !== "syncJobs") return null;
  const jobs: any[] = s.jobs || [];
  const askText = useApp.getState().askText;
  const askConfirm = useApp.getState().askConfirm;
  const newJob = async () => {
    const name = await askText("新建同步任务", "任务名：", "");
    if (!name || !String(name).trim()) return;
    const res = await runSemantic(SEMANTIC.syncJobNew, { name: String(name).trim() }, true);
    if (!res || res.ok !== true) toast((res && res.error) || "新建失败", "err"); else toast("已新建同步任务");
  };
  const importFfs = async () => {
    const path = await askText("导入 FFS 配置", "输入 .ffs_batch / .ffs_gui 文件的完整路径：", "");
    if (!path || !String(path).trim()) return;
    const res = await runSemantic(SEMANTIC.syncJobImportFfs, { path: String(path).trim() }, true);
    if (!res || res.ok !== true) { toast((res && res.error) || "导入 FFS 配置失败", "err"); return; }
    toast("已导入：" + (res.name || ""));
  };
  const exportFfs = async () => {
    const cur = jobs.find((j) => j.id === s.active_job) || ({} as any);
    const path = await askText("导出 FFS 配置", "保存为 .ffs_batch 的完整路径：", (cur.name || "sync") + ".ffs_batch");
    if (!path || !String(path).trim()) return;
    const res = await runSemantic(SEMANTIC.syncJobExportFfs, { path: String(path).trim(), job_id: s.active_job || "" }, true);
    if (!res || res.ok !== true) toast((res && res.error) || "导出 FFS 配置失败", "err"); else toast("已导出：" + (res.path || ""));
  };
  const rename = async (j: any) => {
    const name = await askText("重命名同步任务", "新任务名：", j.name);
    if (!name || !String(name).trim()) return;
    const res = await runSemantic(SEMANTIC.syncJobRename, { job_id: j.id, name: String(name).trim() }, true);
    if (!res || res.ok !== true) { toast((res && res.error) || "重命名失败", "err"); return; }
    toast("已重命名");
  };
  const remove = async (j: any) => {
    const ok = await askConfirm("删除同步任务", "删除同步任务「" + j.name + "」？它的目录对设置和同步记录会被删除（两端文件不受影响）。", { danger: true, confirmText: "删除" });
    if (!ok) return;
    const res = await runSemantic(SEMANTIC.syncJobDelete, { job_id: j.id }, true);
    if (!res || res.ok !== true) { toast((res && res.error) || "删除失败", "err"); return; }
    toast("已删除");
  };
  return (
    <Modal open onOpenChange={(v) => { if (!v) closeOverlay(); }} size="md" title="同步任务管理"
      footer={<>
        <Button onClick={newJob}>新建任务…</Button>
        <Button onClick={importFfs}>导入 FFS XML…</Button>
        <Button onClick={exportFfs}>导出当前 FFS XML…</Button>
        <div className="grow" />
        <Button variant="primary" onClick={closeOverlay}>关闭</Button>
      </>}>
      <div className="stack" style={{ gap: 8 }}>
        {jobs.map((j) => (
          <div key={j.id} className="card" style={{ padding: "9px 11px", boxShadow: "none", borderColor: j.active ? "rgba(0,122,255,.45)" : undefined, background: j.active ? "rgba(0,122,255,.04)" : "#fff" }}>
            <div className="row">
              <div className="grow" style={{ minWidth: 0 }}>
                <div style={{ fontWeight: 650 }}>{j.name}</div>
                <div className="muted" style={{ fontSize: 11.5 }}>
                  {({ backup: "备份", mirror: "镜像", update: "更新", "two-way": "双向", custom: "自定义" } as any)[j.variant || ""] || j.variant || ""} · {j.pairs || 0} 对目录{j.active ? " · 当前" : ""}
                </div>
              </div>
              {!j.active && (
                <Button size="sm" onClick={async () => {
                  const res = await runSemantic(SEMANTIC.syncJobSelect, { job_id: j.id }, true);
                  if (!res || res.ok !== true) { toast((res && res.error) || "切换失败", "err"); return; }
                  closeOverlay(); toast("已切换到「" + j.name + "」");
                }}>切换</Button>)}
              <Button size="sm" onClick={() => rename(j)}>重命名</Button>
              {jobs.length > 1 && <Button size="sm" onClick={() => remove(j)}>删除</Button>}
            </div>
          </div>
        ))}
      </div>
    </Modal>
  );
}

/* ============================ 5. 同步设置三页签 ============================ */
function SyncSettingsModal() {
  const kind = useOverlay((s) => s.kind);
  if (kind !== "syncSettings") return null;
  return <SyncSettingsModalInner />;
}
function SyncSettingsModalInner() {
  const vars = useApp((st) => st.snapshot?.vars) || {};
  const [tab, setTab] = React.useState<"basic" | "filter" | "advanced">("basic");
  const txt = (k: string) => String(vars[k] ?? "");
  const bool = (k: string) => !!vars[k];
  const SetCheck = ({ k, label }: { k: string; label: string }) => (
    <Check checked={bool(k)} onChange={(v) => setVar(k, v)} label={label} />
  );
  return (
    <Modal open onOpenChange={(v) => { if (!v) closeOverlay(); }} size="lg" title="同步设置"
      footer={<><span className="grow hint" style={{ marginTop: 0 }}>改完直接关闭即可，下一次「对比」生效。</span>
        <Button variant="primary" onClick={closeOverlay}>知道了</Button></>}>
      <div className="seg" style={{ marginBottom: 12, background: "transparent", padding: 0, borderBottom: "1px solid var(--border)", borderRadius: 0, width: "100%", gap: 2 }}>
        {([["basic", "同步"], ["filter", "过滤"], ["advanced", "高级"]] as const).map(([k, label]) => (
          <button key={k} onClick={() => setTab(k)} style={{
            borderRadius: "8px 8px 0 0", height: 30, padding: "0 14px", border: 0, background: "transparent",
            fontWeight: tab === k ? 650 : 500, color: tab === k ? "var(--blue)" : "var(--text-2)",
            boxShadow: tab === k ? "inset 0 -2px 0 var(--blue)" : "none",
          }}>{label}</button>
        ))}
      </div>
      {tab === "basic" && (
        <div className="grid-2" style={{ gap: "8px 18px" }}>
          <div>
            <div className="row"><span className="lbl lbl-w">时间容差(秒)</span>
              <input className="input input-num" type="number" min={0} max={3600} value={txt("sync_tolerance")} onChange={(e) => setVar("sync_tolerance", e.target.value)} /></div>
            <div className="row"><span className="lbl lbl-w">并发(扫描/复制)</span>
              <input className="input input-num" type="number" min={1} max={8} value={txt("sync_threads")} onChange={(e) => setVar("sync_threads", e.target.value)} /></div>
            <div className="row"><span className="lbl lbl-w">旧文件去向</span>
              <select className="select grow" value={txt("sync_delete_mode")} onChange={(e) => setVar("sync_delete_mode", e.target.value)}>
                <option value="版本目录（默认）">版本目录（默认）</option>
                <option value="Windows 回收站（仅本地盘）">Windows 回收站（仅本地盘）</option>
                <option value="永久删除（不可恢复）">永久删除（不可恢复）</option>
              </select></div>
            <div className="row"><span className="lbl lbl-w">版本保留(天)</span>
              <input className="input input-num" type="number" min={0} max={3650} value={txt("sync_version_keep_days")} onChange={(e) => setVar("sync_version_keep_days", e.target.value)} /></div>
            <div className="row"><span className="lbl lbl-w">版本保留(份)</span>
              <input className="input input-num" type="number" min={0} max={100000} value={txt("sync_version_keep_max")} onChange={(e) => setVar("sync_version_keep_max", e.target.value)} /></div>
            <div className="row"><span className="lbl lbl-w">至少保留(份)</span>
              <input className="input input-num" type="number" min={0} max={100000} value={txt("sync_version_keep_min")} onChange={(e) => setVar("sync_version_keep_min", e.target.value)} /></div>
            <div className="row"><span className="lbl lbl-w">版本命名</span>
              <select className="select grow" value={txt("sync_version_naming")} onChange={(e) => setVar("sync_version_naming", e.target.value)}>
                <option value="按时间分文件夹（当前）">按时间分文件夹（当前）</option>
                <option value="文件名后加时间">文件名后加时间</option>
                <option value="覆盖同一个版本（只留最新）">覆盖同一个版本（只留最新）</option>
              </select></div>
            <div className="row"><span className="lbl lbl-w">版本目录名</span>
              <input className="input grow" value={txt("sync_version_dir")} onChange={(e) => setVar("sync_version_dir", e.target.value)} /></div>
            <div className="row"><span className="lbl lbl-w">符号链接</span>
              <select className="select grow" value={txt("sync_symlink_mode")} onChange={(e) => setVar("sync_symlink_mode", e.target.value)}>
                <option value="跳过符号链接/目录联接（默认）">跳过符号链接/目录联接（默认）</option>
                <option value="跟随链接目标">跟随链接目标</option>
                <option value="保留链接对象（As link，仅本地）">保留链接对象（As link，仅本地）</option>
              </select></div>
          </div>
          <div>
            <div className="stack" style={{ gap: 7 }}>
              <SetCheck k="sync_allow_delete" label="允许删除（镜像/双向；被删/覆盖的旧文件按「旧文件去向」处理）" />
              <SetCheck k="sync_empty_dirs" label="同步空目录（镜像/双向且允许删除时，右端多余空目录会被删除）" />
              <SetCheck k="sync_verify_copied_files" label="复制后二进制校验（VerifyCopiedFiles，耗时翻倍）" />
              <SetCheck k="sync_detect_moves" label="检测移动文件（保存 file ID 到基线，需下次对比才生效）" />
              <SetCheck k="sync_background_priority" label="后台低优先级运行（RunWithBackgroundPriority）" />
              <SetCheck k="sync_cancel_on_error" label="遇到第一个错误就停止（Cancel；默认忽略继续）" />
              <SetCheck k="sync_lock_directories" label="同步时锁住目录（仅本地/UNC 根）" />
              <SetCheck k="sync_custom_use_changes" label="自定义规则按数据库检测到的变化（需先有基线）" />
              <SetCheck k="sync_vss" label="使用卷影复制读取被占用的源文件（VSS，需管理员；仅本地磁盘）" />
              <SetCheck k="sync_copy_permissions" label="复制本地文件权限/ACL（默认不复制）" />
              <SetCheck k="sync_long_paths" label="使用扩展长路径（\\?\，支持超过 260 字符路径）" />
            </div>
          </div>
          <p className="hint" style={{ gridColumn: "1 / -1" }}>容差用于「时间+大小」比较（FTP 只到分钟时会自动放大到 60 秒）。并发只影响复制动作；版本保留 0 = 不自动清理 / 不限份数。</p>
        </div>
      )}
      {tab === "filter" && (
        <div className="stack" style={{ gap: 8 }}>
          <div className="row"><span className="lbl lbl-w">文件类型过滤</span>
            <input className="input grow" placeholder="如 .dcm,.txt" value={txt("sync_file_filter")} onChange={(e) => setVar("sync_file_filter", e.target.value)} /></div>
          <div className="row"><span className="lbl lbl-w">包含通配符</span>
            <input className="input grow" placeholder="如 *.dcm, sub/*" value={txt("sync_include_patterns")} onChange={(e) => setVar("sync_include_patterns", e.target.value)} /></div>
          <div className="row"><span className="lbl lbl-w">排除通配符</span>
            <input className="input grow" placeholder="如 *.tmp, cache/*" value={txt("sync_exclude_patterns")} onChange={(e) => setVar("sync_exclude_patterns", e.target.value)} /></div>
          <p className="hint">通配符用逗号/分号分隔，匹配相对路径、不区分大小写。条件对两端同时生效；扩展名过滤与通配符叠加。</p>
        </div>
      )}
      {tab === "advanced" && (
        <div className="stack" style={{ gap: 8 }}>
          <div className="row">
            <span className="lbl">最小大小(KB)</span>
            <input className="input input-num" type="number" min={0} value={txt("sync_min_size_kb")} onChange={(e) => setVar("sync_min_size_kb", e.target.value)} />
            <span className="lbl">最大大小(KB)</span>
            <input className="input input-num" type="number" min={0} value={txt("sync_max_size_kb")} onChange={(e) => setVar("sync_max_size_kb", e.target.value)} />
          </div>
          <div className="row">
            <span className="lbl">最小年龄(天)</span>
            <input className="input input-num" type="number" min={0} value={txt("sync_min_age_days")} onChange={(e) => setVar("sync_min_age_days", e.target.value)} />
            <span className="lbl">最大年龄(天)</span>
            <input className="input input-num" type="number" min={0} value={txt("sync_max_age_days")} onChange={(e) => setVar("sync_max_age_days", e.target.value)} />
          </div>
          <p className="hint">大小/年龄填 0 = 不限。年龄过滤遇到读不到修改时间的文件会跳过。版本保留天数在「同步」页签。</p>
        </div>
      )}
    </Modal>
  );
}

/* ============================ 6. 自定义规则 / 清理 ============================ */
const RULE_CATS: [string, string][] = [
  ["left_only", "仅左端（含右端曾删除）"], ["right_only", "仅右端（含左端曾删除）"],
  ["left_newer", "左端较新"], ["right_newer", "右端较新"], ["conflict", "冲突 / 时间不可用"],
];
const RULE_ACTS: [string, string][] = [
  ["none", "无动作"], ["copy_l2r", "复制 左→右"], ["copy_r2l", "复制 右→左"],
  ["delete_l", "删除左端（进版本目录）"], ["delete_r", "删除右端（进版本目录）"], ["skip", "跳过"],
];
function RulesModal() {
  const kind = useOverlay((s) => s.kind);
  if (kind !== "rules") return null;
  return <RulesModalInner />;
}
function RulesModalInner() {
  const cur = (useApp((st) => st.snapshot?.sync?.custom_rules) || {}) as Record<string, string>;
  const [rules, setRules] = React.useState<Record<string, string>>(() => {
    const r: Record<string, string> = {};
    RULE_CATS.forEach(([k]) => { r[k] = cur[k] || "skip"; });
    return r;
  });
  const save = async () => {
    const res = await runSemantic(SEMANTIC.syncCustomRulesSave, { rules }, true);
    if (!res || res.ok !== true) { toast((res && res.error) || "保存失败", "err"); return; }
    closeOverlay(); toast("自定义规则已保存");
  };
  return (
    <Modal open onOpenChange={(v) => { if (!v) closeOverlay(); }} size="md" title="自定义规则（仅「自定义」模式生效）"
      footer={<><Button onClick={closeOverlay}>取消</Button><Button variant="primary" onClick={save}>保存</Button></>}>
      <div className="stack" style={{ gap: 8 }}>
        {RULE_CATS.map(([k, label]) => (
          <div className="row" key={k}>
            <span className="lbl" style={{ width: 210 }}>{label}</span>
            <select className="select grow" value={rules[k]} onChange={(e) => setRules({ ...rules, [k]: e.target.value })}>
              {RULE_ACTS.map(([code, text]) => <option key={code} value={code}>{text}</option>)}
            </select>
          </div>
        ))}
        <p className="hint">动作对应 FreeFileSync 的同步规则；「删除」会把旧文件放入版本目录。</p>
      </div>
    </Modal>
  );
}

function CleanupModal() {
  const kind = useOverlay((s) => s.kind);
  if (kind !== "cleanup") return null;
  return <CleanupModalInner />;
}
function CleanupModalInner() {
  const s = useApp((st) => st.snapshot?.sync) || {};
  const items: any[] = s.cleanup_items || [];
  const [checked, setChecked] = React.useState<Set<number>>(() => new Set(items.map((_, i) => i)));
  const total = Number(s.cleanup_total || items.length);
  const anyUnchecked = items.some((_, i) => !checked.has(i));
  const confirm = async () => {
    const targets = items.filter((_, i) => checked.has(i)).map((it) => ({ pair_id: it.pair_id, rel: it.rel }));
    if (!targets.length) { toast("没有选中任何项"); return; }
    const res = await runSemantic(SEMANTIC.syncCleanupConfirm, { targets }, true);
    if (!res || res.ok !== true) { toast((res && res.error) || "清理没有开始", "err"); return; }
    closeOverlay(); toast("已开始清理 " + targets.length + " 项…");
  };
  return (
    <Modal open onOpenChange={(v) => { if (!v) closeOverlay(); }} size="md" title="清理备份独有文件"
      footer={<>
        <Button onClick={() => setChecked(anyUnchecked ? new Set(items.map((_, i) => i)) : new Set())}>全选 / 全不选</Button>
        <div className="grow" />
        <Button onClick={closeOverlay}>取消</Button>
        <Button variant="danger" onClick={confirm}>清理选中</Button>
      </>}>
      <p className="hint" style={{ marginTop: 0, marginBottom: 8 }}>
        备份端独有文件共 {total} 项{total > items.length ? "（这里只列出前 " + items.length + " 项，可分批清理）" : ""}。清理会把备份端这份文件删除（不影响左端）。
      </p>
      <ul className="inset-list scroll" style={{ maxHeight: 340 }}>
        {items.length === 0 && <li className="empty-row">没有可清理项</li>}
        {items.map((c, i) => (
          <li key={i}>
            <Check checked={checked.has(i)} onChange={(v) => {
              const nx = new Set(checked); if (v) nx.add(i); else nx.delete(i); setChecked(nx);
            }} label={<span>{c.rel}{c.size !== null && c.size !== undefined ? "  (" + fmtBytes(c.size) + ")" : ""}</span>} />
          </li>))}
      </ul>
    </Modal>
  );
}

/* ============================ 7. 失败清单抽屉 ============================ */
function FailedDrawer() {
  const kind = useOverlay((s) => s.kind);
  const [state, setState] = React.useState<{ loading: boolean; items: any[]; error: string }>({ loading: true, items: [], error: "" });
  const [cat, setCat] = React.useState("all");
  React.useEffect(() => {
    if (kind !== "failed") return;
    let alive = true;
    setState({ loading: true, items: [], error: "" });
    fetchFailed(500).then((j) => {
      if (!alive) return;
      if (!j.ok) setState({ loading: false, items: [], error: "读取失败：" + (j.error || "未知错误") });
      else setState({ loading: false, items: j.items || [], error: "" });
    }).catch((e) => { if (alive) setState({ loading: false, items: [], error: "读取失败：" + e }); });
    return () => { alive = false; };
  }, [kind]);
  if (kind !== "failed") return null;
  const allItems = state.items;
  const cats = Array.from(new Map(allItems.map((it) => [it.category || "other", it.category_label || "其他"])).entries());
  const items = cat === "all" ? allItems : allItems.filter((it) => (it.category || "other") === cat);
  const exportCsv = () => {
    const esc = (v: any) => '"' + String(v ?? "").replace(/"/g, '""') + '"';
    const lines = ["时间,文件名,源路径,类别,错误"];
    for (const it of items) {
      lines.push([it.at, it.name, it.src, it.category_label || "其他", it.error].map(esc).join(","));
    }
    downloadText(timestampName("failed_list_", ".csv"), "\ufeff" + lines.join("\r\n") + "\r\n", "text/csv;charset=utf-8");
  };
  return (
    <>
      <div className="drawer-overlay" onClick={closeOverlay} />
      <aside className="drawer" role="dialog" aria-label="失败清单">
        <div className="dlg-head">
          <span className="dlg-title">最近失败的条目（{items.length}/{allItems.length}）</span>
          <button className="icon-btn" onClick={closeOverlay} aria-label="关闭"><X size={15} /></button>
        </div>
        <div className="dlg-body" style={{ flex: 1, overflow: "auto" }}>
          <div className="row wrap" style={{ marginBottom: 8 }}>
            <select className="select" style={{ width: 150, height: 28 }} value={cat} onChange={(e) => setCat(e.target.value)}>
              <option value="all">全部类别（{allItems.length}）</option>
              {cats.map(([k, label]) => (
                <option key={k} value={k}>{label}（{allItems.filter((x) => (x.category || "other") === k).length}）</option>
              ))}
            </select>
            <Button size="sm" disabled={!items.length} onClick={exportCsv}><Download size={12} />导出 CSV</Button>
          </div>
          {state.loading && <p className="hint">读取中…</p>}
          {state.error && <div className="notice error">{state.error}</div>}
          {!state.loading && !state.error && allItems.length === 0 && <p className="hint">最近没有失败的记录。</p>}
          {!state.loading && !state.error && allItems.length > 0 && items.length === 0 && <p className="hint">该类别下没有失败记录。</p>}
          <div className="stack" style={{ gap: 8 }}>
            {items.map((it, i) => (
              <div className="card" key={i} style={{ boxShadow: "none", padding: "9px 10px" }}>
                <div className="row between">
                  <strong style={{ fontSize: 12.5 }}>{it.name}</strong>
                  <span className="row" style={{ gap: 6 }}>
                    <Badge color="red">{it.category_label || "其他"}</Badge>
                    <span className="muted" style={{ fontSize: 11 }}>{it.at || ""}</span>
                  </span>
                </div>
                <div className="mono" style={{ fontSize: 11.5, color: "var(--text-2)", marginTop: 3 }}>{it.src}</div>
                <div style={{ fontSize: 12, color: "#c22d25", marginTop: 4, whiteSpace: "pre-wrap" }}>{it.error || "（无错误信息）"}</div>
              </div>))}
          </div>
        </div>
      </aside>
    </>
  );
}

/* ============================ 运行历史 ============================ */
const HISTORY_STATUS: Record<string, string> = { ok: "成功", partial: "部分失败", failed: "失败", stopped: "已停止" };
function HistoryModal() {
  const kind = useOverlay((s) => s.kind);
  const [status, setStatus] = React.useState("");
  const [knd, setKnd] = React.useState("");
  const [busy, setBusy] = React.useState("");
  const [state, setState] = React.useState<{ loading: boolean; items: any[]; error: string }>({ loading: false, items: [], error: "" });
  const load = React.useCallback(async () => {
    setState((st) => ({ ...st, loading: true, error: "" }));
    try {
      const j = await fetchHistory(300, knd, status);
      if (!j || j.ok === false) setState({ loading: false, items: [], error: (j && j.error) || "读取失败" });
      else setState({ loading: false, items: j.items || [], error: "" });
    } catch (e: any) {
      setState({ loading: false, items: [], error: "读取失败：" + (e?.message || e) });
    }
  }, [knd, status]);
  React.useEffect(() => { if (kind === "history") void load(); }, [kind, load]);
  if (kind !== "history") return null;
  const exportCsv = () => {
    const esc = (v: any) => '"' + String(v ?? "").replace(/"/g, '""') + '"';
    const lines = ["时间,类型,触发,任务名,结果,源数量,复制,跳过,失败,耗时秒,源,目标,说明"];
    for (const r of state.items) {
      lines.push([r.ts, r.kind, r.trigger, r.task, HISTORY_STATUS[r.status] || r.status, r.sources,
        r.copied, r.skipped, r.failed, r.elapsed_s, r.source, r.dest, r.summary].map(esc).join(","));
    }
    downloadText(timestampName("run_history_", ".csv"), "\ufeff" + lines.join("\r\n") + "\r\n", "text/csv;charset=utf-8");
  };
  const retryFromHistory = async (r: any) => {
    const n = (r.failed_items || []).length;
    const ok = await useApp.getState().askConfirm(
      "按历史重传失败项",
      `将按同步任务「${r.task || "当前任务"}」重新扫描对比，只重传这条记录里失败的 ${n} 项。\n继续吗？`,
      { confirmText: "重传" });
    if (!ok) return;
    setBusy(r.id);
    const res = await runSemantic(SEMANTIC.syncRetryHistory, { id: r.id }, true);
    setBusy("");
    if (!res || res.ok !== true) { toast((res && res.error) || "重传启动失败", "err"); return; }
    toast(res.message || "已开始按历史重传");
    closeOverlay();
    try { window.dispatchEvent(new CustomEvent("app-goto-tab", { detail: "sync" })); } catch { /* ignore */ }
  };
  return (
    <Modal open onOpenChange={(v) => { if (!v) closeOverlay(); }} size="lg" title="运行历史"
      footer={<>
        <span className="muted" style={{ fontSize: 12 }}>保留最近 1000 条 / 90 天（放在 data 目录）；同步失败可按历史只重传失败项</span>
        <div className="grow" />
        <Button onClick={() => load()}><RefreshCw size={13} />刷新</Button>
        <Button disabled={!state.items.length} onClick={exportCsv}><Download size={13} />导出 CSV</Button>
        <Button onClick={closeOverlay}>关闭</Button>
      </>}>
      <div className="row wrap" style={{ marginBottom: 8 }}>
        <span className="lbl">类型</span>
        <select className="select" style={{ width: 110 }} value={knd} onChange={(e) => setKnd(e.target.value)}>
          <option value="">全部</option><option value="transfer">传输</option>
          <option value="retry">重传</option><option value="sync">同步</option>
        </select>
        <span className="lbl" style={{ marginLeft: 8 }}>结果</span>
        <select className="select" style={{ width: 120 }} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">全部</option>
          {Object.entries(HISTORY_STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <span className="muted" style={{ fontSize: 11.5 }}>共 {state.items.length} 条</span>
      </div>
      {state.loading && <p className="hint">读取中…</p>}
      {state.error && <div className="notice error">{state.error}</div>}
      {!state.loading && !state.error && state.items.length === 0 && <p className="hint">还没有运行记录。完成一次传输/重传/同步后会出现在这里。</p>}
      <div style={{ maxHeight: 420, overflow: "auto" }}>
        <table className="tbl" style={{ width: "100%", fontSize: 12 }}>
          <thead><tr>
            <th>时间</th><th>类型</th><th>结果</th><th>文件（复制/跳过/失败）</th><th>耗时</th><th>源 / 目标</th><th>操作</th>
          </tr></thead>
          <tbody>
            {state.items.map((r, i) => (
              <tr key={r.id || i}>
                <td className="mono" style={{ whiteSpace: "nowrap" }}>{r.ts}</td>
                <td>{({ transfer: "传输", retry: "重传", sync: "同步" } as any)[r.kind] || r.kind}{r.trigger === "headless" ? "·定时" : r.trigger === "retry" ? "·重传" : ""}</td>
                <td><Badge color={r.status === "ok" ? "green" : r.status === "partial" ? "orange" : "red"}>{HISTORY_STATUS[r.status] || r.status}</Badge></td>
                <td style={{ whiteSpace: "nowrap" }}>{r.copied} / {r.skipped} / {r.failed}</td>
                <td style={{ whiteSpace: "nowrap" }}>{Number(r.elapsed_s || 0).toFixed(1)}s</td>
                <td style={{ maxWidth: 320, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                  title={(r.source || "") + (r.dest ? " → " + r.dest : "")}>
                  {r.task ? r.task + "：" : ""}{r.source || "—"}{r.dest ? " → " + r.dest : ""}
                </td>
                <td style={{ whiteSpace: "nowrap" }}>
                  {r.kind === "sync" && r.id && (r.failed_items || []).length > 0 ? (
                    <Button size="sm" disabled={busy === r.id} onClick={() => void retryFromHistory(r)}
                      title={(r.failed_items || []).slice(0, 6).map((x: any) => (x.rel || "") + "：" + (x.error || "")).join("\n")}>
                      <RotateCcw size={12} />{busy === r.id ? "启动中…" : `重传失败项 (${(r.failed_items || []).length})`}
                    </Button>
                  ) : r.kind === "sync" && r.failed > 0 ? <span className="muted" style={{ fontSize: 11 }}>无明细</span> : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Modal>
  );
}

/* ============================ 8. 自绘目录选择器（原生 /api/pick 失败时的退路） ============================ */
function FallbackPickerModal() {
  const kind = useOverlay((s) => s.kind);
  const data = useOverlay((s) => s.data);
  if (kind !== "picker") return null;
  return <FallbackPickerInner key={data?.mode} mode={data.mode} />;
}
function FallbackPickerInner({ mode }: { mode: string }) {
  const [path, setPath] = React.useState("");
  const [input, setInput] = React.useState("");
  const [drives, setDrives] = React.useState<string[]>([]);
  const [dirs, setDirs] = React.useState<string[]>([]);
  const [files, setFiles] = React.useState<string[]>([]);
  const [parent, setParent] = React.useState<string | null>(null);
  const [err, setErr] = React.useState("");
  const load = async (p: string) => {
    setErr("");
    try {
      const j = await fetchFs(p, mode === "source-file");
      if (j.ok === false) { setErr(j.error || "打不开"); return; }
      setPath(j.path || ""); setInput(j.path || ""); setDirs(j.dirs || []); setFiles(j.files || []); setParent(j.parent || null);
    } catch (e: any) { setErr("列举失败：" + (e?.message || e)); }
  };
  React.useEffect(() => {
    fetchDrives().then((d) => setDrives(d));
    const vars = snap()?.vars || {};
    const start = mode === "dest" ? (vars.dest_path as string) : mode === "dest2" ? (vars.dest_path2 as string)
      : mode === "logdir" ? (vars.log_export_dir as string) : (vars.source_path as string);
    load(start || "");
  }, []);
  const join = (base: string, name: string) => base.replace(/[\\/]+$/, "") + "\\" + name;
  const pick = async () => {
    if (!path) return;
    await applyPicked(mode, path);
    closeOverlay();
  };
  return (
    <Modal open onOpenChange={(v) => { if (!v) closeOverlay(); }} size="md" title={PICKER_TITLES[mode] || "选择文件夹"}
      footer={<>
        <Button disabled={!parent} onClick={() => parent && load(parent)}><ChevronUp size={13} />上级</Button>
        <div className="grow" />
        <Button onClick={closeOverlay}>取消</Button>
        <Button variant="primary" onClick={pick}>选择当前目录</Button>
      </>}>
      <div className="row" style={{ marginBottom: 8 }}>
        <select className="select" style={{ width: 96 }} value={drives.includes(input.slice(0, 3)) ? input.slice(0, 3) : ""} onChange={(e) => e.target.value && load(e.target.value)}>
          <option value="">盘符…</option>
          {drives.map((d) => <option key={d} value={d}>{d}</option>)}
        </select>
        <input className="input grow" value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") load(input); }} />
        <Button onClick={() => load(input)}><Search size={13} />转到</Button>
      </div>
      {err && <div className="notice error">{err}</div>}
      <ul className="inset-list scroll" style={{ maxHeight: 300 }}>
        {dirs.length === 0 && files.length === 0 && <li className="empty-row">（空目录）</li>}
        {dirs.map((name) => <li key={"d" + name} onClick={() => load(join(path, name))}><FolderOpen size={14} color="var(--blue)" /><span className="it-text">{name}</span></li>)}
        {files.map((name) => (
          <li key={"f" + name} onClick={async () => {
            if (mode !== "source-file") return;
            await addSourcePath(join(path, name)); closeOverlay();
          }}><HardDrive size={14} color="var(--text-2)" /><span className="it-text">{name}</span></li>))}
      </ul>
    </Modal>
  );
}

/* ============================ 9. FTP 远程目录浏览器 ============================ */
function FtpPickerModal() {
  const kind = useOverlay((s) => s.kind);
  const data = useOverlay((s) => s.data);
  if (kind !== "ftpPicker") return null;
  return <FtpPickerInner key={data.mode} mode={data.mode} />;
}
function FtpPickerInner({ mode }: { mode: "source" | "dest" }) {
  const st = useApp.getState().snapshot;
  const rows = st?.ftp_profiles || [];
  const act = st?.ftp_active || "";
  const row = rows.find((p) => p.name === act) || rows[0];
  const cfgHost = row?.host || "";
  const cur = mode === "source" ? String(st?.vars?.source_path || "") : String(st?.vars?.dest_path || "");
  const start = cur.startsWith("ftp://") ? (cur.slice(6).indexOf("/") < 0 ? "/" : cur.slice(6).slice(cur.slice(6).indexOf("/"))) : "/";
  const [path, setPath] = React.useState("/");
  const [input, setInput] = React.useState(start);
  const [dirs, setDirs] = React.useState<string[]>([]);
  const [files, setFiles] = React.useState<any[]>([]);
  const [parent, setParent] = React.useState<string | null>(null);
  const [selFile, setSelFile] = React.useState<string | null>(null);
  const [err, setErr] = React.useState("");
  const load = async (p: string) => {
    setErr("");
    try {
      const j = await fetchFtp(p);
      if (j.ok === false) { setErr(j.error || "打不开"); return; }
      setPath(j.path || "/"); setInput(j.path || "/"); setSelFile(null);
      setDirs(j.dirs || []); setFiles(j.files || []); setParent(j.parent || null);
    } catch (e: any) { setErr("列举失败：" + (e?.message || e)); }
  };
  React.useEffect(() => { load(start); }, []);
  const pick = async (kind: "dir" | "file") => {
    if (kind === "file" && !selFile) { setErr("请先在下面的列表里点一个文件。"); return; }
    const base = path.replace(/\/+$/, "");
    const full = (base + (kind === "file" ? "/" + selFile : "")) || "/";
    const url = "ftp://" + cfgHost + full;
    if (mode === "source") { await setVar("source_path", url); await addSourcePath(url); }
    else await setVar("dest_path", url);
    closeOverlay();
  };
  return (
    <Modal open onOpenChange={(v) => { if (!v) closeOverlay(); }} size="md" title={mode === "source" ? "选择 FTP 源目录" : "选择 FTP 目标目录"}
      footer={<>
        <Button onClick={() => { closeOverlay(); openActiveProfileForm(); }}>FTP 设置</Button>
        <div className="grow" />
        <Button onClick={() => pick("dir")}>选择当前目录</Button>
        <Button variant="primary" onClick={() => pick("file")}>选择当前文件</Button>
        <Button onClick={closeOverlay}>取消</Button>
      </>}>
      <div className="row" style={{ marginBottom: 8 }}>
        <input className="input grow" value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") load(input); }} />
        <Button onClick={() => load(input)}>转到</Button>
        <Button disabled={!parent} onClick={() => parent && load(parent)}><ChevronUp size={13} /></Button>
      </div>
      {err && <div className="notice error">{err}</div>}
      <ul className="inset-list scroll" style={{ maxHeight: 300 }}>
        {dirs.length === 0 && files.length === 0 && <li className="empty-row">（空目录）</li>}
        {dirs.map((name) => (
          <li key={"d" + name} onClick={() => load((path.replace(/\/+$/, "") || "") + "/" + name)}>
            <FolderOpen size={14} color="var(--blue)" /><span className="it-text">[目录] {name}</span></li>))}
        {files.map((f: any) => (
          <li key={"f" + f.name} className={selFile === f.name ? "is-sel" : ""} onClick={() => setSelFile(f.name)}
            onDoubleClick={() => { setSelFile(f.name); pick("file"); }}>
            <HardDrive size={14} color="var(--text-2)" /><span className="it-text">{f.name}{f.size ? "  (" + f.size + " B)" : ""}</span></li>))}
      </ul>
      <p className="hint">目录由后端真连远端服务器列出；双击文件 = 选中并确认。</p>
    </Modal>
  );
}

/* ============================ 10. 源「浏览」三项菜单 ============================ */
function SrcMenu() {
  const kind = useOverlay((s) => s.kind);
  if (kind !== "srcMenu") return null;
  const closeThen = (fn: () => void) => () => { closeOverlay(); fn(); };
  return (
    <>
      <div style={{ position: "fixed", inset: 0, zIndex: 70 }} onClick={closeOverlay} onContextMenu={(e) => { e.preventDefault(); closeOverlay(); }} />
      <div className="menu" style={{ left: "min(260px, 20vw)", top: 86 }}>
        <button className="menu-item" onClick={closeThen(() => openPicker("source-file"))}>选择文件…</button>
        <button className="menu-item" onClick={closeThen(() => openPicker("source-dir"))}>选择文件夹…</button>
        <button className="menu-item" onClick={closeThen(async () => {
          const cur = String(snap()?.vars?.source_path || "");
          const p = await useApp.getState().askText("手工添加来源", "输入文件或文件夹的完整路径：", cur);
          if (p && p.trim()) await addSourcePath(p.trim());
        })}>手动输入路径…</button>
      </div>
    </>
  );
}

/* ============================ 浮层总装 ============================ */
export function OverlayHost() {
  return (
    <>
      <FtpProfileModal />
      <SchedFormModal />
      <PairFormModal />
      <RemoteBrowserModal />
      <SyncJobsModal />
      <SyncSettingsModal />
      <RulesModal />
      <CleanupModal />
      <FailedDrawer />
      <HistoryModal />
      <FallbackPickerModal />
      <FtpPickerModal />
      <SrcMenu />
    </>
  );
}

