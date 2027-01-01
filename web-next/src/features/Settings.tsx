import React from "react";
import {
  Server, ScrollText, SlidersHorizontal, Database, Wrench, Plus, Pencil, Trash2, CheckCircle2,
  Download, FolderOpen, LogOut, Star, RefreshCw, ShieldAlert, PackageOpen, Upload,
} from "lucide-react";
import { Button, Check, Badge } from "../ui";
import { useApp, runSemantic, setVar, selectList, clickBtn, sameValue, tick } from "../store";
import { SEMANTIC, fetchState, openFolderApi, quitApi, DIAGNOSTICS_URL, configExportUrl, importConfigApi } from "../api";
import { openProfileForm, withSelectedProfile, openPicker, profileSelection, wtext } from "../overlays";

type SectionKey = "ftp" | "log" | "defaults" | "db" | "maint";
const NAV: { key: SectionKey; label: string; icon: React.ReactNode }[] = [
  { key: "ftp", label: "FTP 配置", icon: <Server size={15} /> },
  { key: "log", label: "日志", icon: <ScrollText size={15} /> },
  { key: "defaults", label: "默认参数", icon: <SlidersHorizontal size={15} /> },
  { key: "db", label: "状态库维护", icon: <Database size={15} /> },
  { key: "maint", label: "维护与诊断", icon: <Wrench size={15} /> },
];

const SETTING_LABELS: Record<string, string> = {
  thread_count: "并发线程数", ftp_timeout: "连接超时", retry_count: "文件重试次数",
  reconnect_count: "断线重连次数", db_keep_days: "保留天数", log_level: "日志级别", log_export_dir: "日志备份目录",
};

function useDraft(key: string) {
  const vars = useApp((s) => s.snapshot?.vars) || {};
  const drafts = useApp((s) => s.drafts);
  const errors = useApp((s) => s.draftErrors);
  const setDraft = useApp((s) => s.setDraft);
  const has = Object.prototype.hasOwnProperty.call(drafts, key);
  const value = has ? drafts[key] : vars[key];
  return { value, has, error: errors[key], set: (v: any) => setDraft(key, v) };
}

function TextField({ k, label, type = "text", placeholder, suffix }: { k: string; label: string; type?: string; placeholder?: string; suffix?: React.ReactNode }) {
  const d = useDraft(k);
  return (
    <div className="row">
      <span className="lbl lbl-w">{label}</span>
      <input className={"input " + (type === "number" ? "input-num " : "grow ") + (d.error ? "is-invalid" : "")}
        type={type} placeholder={placeholder} value={String(d.value ?? "")}
        onChange={(e) => d.set(type === "number" ? (Number(e.target.value) || e.target.value) : e.target.value)} />
      {suffix}
    </div>
  );
}

function NumField({ k, label }: { k: string; label: string }) {
  const range = useApp((s) => s.snapshot?.ranges?.[k]) || undefined;
  return <TextField k={k} label={label} type="number" suffix={<span className="muted" style={{ fontSize: 11 }}>{range ? `${range[0]}–${range[1]}` : ""}</span>} />;
}

export default function SettingsPage() {
  const [section, setSection] = React.useState<SectionKey>("ftp");
  const snap = useApp((s) => s.snapshot);
  const vars = snap?.vars || {};
  const widgets = snap?.widgets || {};
  const drafts = useApp((s) => s.drafts);
  const draftErrors = useApp((s) => s.draftErrors);
  const setDraftErrors = useApp((s) => s.setDraftErrors);
  const clearDrafts = useApp((s) => s.clearDrafts);
  const toast = useApp((s) => s.toast);
  const setNotice = useApp((s) => s.setNotice);
  const dirty = Object.keys(drafts).length > 0;
  const fileRef = React.useRef<HTMLInputElement>(null);

  const exportPack = async (secrets: boolean) => {
    if (secrets) {
      const ok = await useApp.getState().askConfirm("导出含口令的配置包",
        "导出包里的 FTP/SFTP 口令是明文，请仅在可信环境保存和传递。确定继续吗？",
        { danger: true, confirmText: "继续导出" });
      if (!ok) return;
    }
    window.location.href = configExportUrl(secrets);
  };

  const importPack = async (file: File) => {
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      let bin = "";
      const chunk = 0x8000;
      for (let i = 0; i < bytes.length; i += chunk) {
        bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
      }
      const j = await importConfigApi(btoa(bin));
      if (j && j.ok) {
        const msg = "配置包已导入，请关闭并重新打开程序后生效。" + (j.backup ? "原配置已备份到：" + j.backup : "");
        toast(msg);
        setNotice({ kind: "showinfo", text: msg });
      } else {
        toast((j && j.error) || "导入失败", "err");
      }
    } catch (e: any) {
      toast("导入失败：" + (e?.message || e), "err");
    }
  };

  const saveSettings = React.useCallback(async () => {
    const values: Record<string, any> = { ...useApp.getState().drafts };
    if (!Object.keys(values).length) return;
    let j: any = null;
    try {
      const { saveSettingsApi } = await import("../api");
      j = await saveSettingsApi(values);
    } catch (e: any) {
      setDraftErrors({ _: "保存请求失败：" + (e?.message || e) });
      return;
    }
    if (!j || j.ok !== true) {
      setDraftErrors((j && j.errors) || { _: "保存失败" });
      setNotice({ kind: "showerror", text: "设置没有保存，改动仍留在页面上。" });
      return;
    }
    // 先刷新快照再清草稿，避免输入框闪回旧值（后端可能规整了数字）
    try {
      const s = await fetchState();
      useApp.getState().setSnapshot(s);
    } catch { /* 下一拍还会再拉 */ }
    clearDrafts();
    if (j.persisted) toast("设置已保存。");
    else {
      const msg = "设置已在本次运行中生效，但写入配置文件失败 —— 下次启动会回到旧值。";
      toast(msg, "err"); setNotice({ kind: "showwarning", text: msg });
    }
  }, [clearDrafts, setDraftErrors, setNotice, toast]);

  // Ctrl+S：仅在设置页生效（旧 app.js 同款）
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === "s" || e.key === "S")) {
        e.preventDefault();
        saveSettings();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [saveSettings]);

  const revert = () => {
    clearDrafts();
    toast("已放弃未保存的改动。");
  };

  const errMsgs = Object.keys(draftErrors).filter((k) => draftErrors[k])
    .map((k) => (SETTING_LABELS[k] ? SETTING_LABELS[k] + "：" : "") + draftErrors[k]);

  const rt: any = snap?.runtime || {};
  const modeText = rt.mode === "c3" ? "WebView2 窗口" : rt.mode === "c4" ? "系统浏览器" : rt.mode === "portable" ? "自带便携 Chromium" : "测试装配";
  const aboutLine = "版本 v" + (snap?.version || "?") + "　运行方式：" + modeText + (rt.port ? "　端口：" + rt.port : "") + "　数据目录：" + (snap?.data_dir || "（见诊断包）");

  const profiles: any[] = snap?.ftp_profiles || [];
  const pbox = widgets.profile_listbox;
  const psel = profileSelection(pbox);
  const activeName = snap?.ftp_active || "";

  return (
    <div className="page settings-layout">
      <nav className="side-nav">
        {NAV.map((n) => (
          <button key={n.key} className={section === n.key ? "is-on" : ""} onClick={() => setSection(n.key)}>
            <span className="ico">{n.icon}</span>{n.label}
            {n.key === "ftp" && profiles.length > 0 && <Badge color="blue" >{profiles.length}</Badge>}
          </button>
        ))}
        <div style={{ padding: "8px 10px 4px", fontSize: 11, color: "var(--text-3)", lineHeight: 1.5 }}>
          {rt.mode === "portable" ? "兼容档：自带便携 Chromium" : rt.mode === "c3" ? "C3：WebView2 内嵌窗口" : rt.mode === "c4" ? "C4：系统浏览器" : ""}
        </div>
      </nav>

      <div style={{ minWidth: 0 }}>
        {section === "ftp" && (
          <div className="card">
            <div className="card-head">
              <span className="card-title"><Server size={14} className="ico" />FTP 配置</span>
              <div className="head-actions">
                <Button size="sm" variant="primary" onClick={() => openProfileForm("new")}><Plus size={13} />新建…</Button>
                <Button size="sm" onClick={() => openProfileForm("edit")}><Pencil size={12} />编辑…</Button>
                <Button size="sm" onClick={() => withSelectedProfile(SEMANTIC.profileDelete)}><Trash2 size={12} />删除</Button>
                <Button size="sm" onClick={() => withSelectedProfile(SEMANTIC.profileSetActive)}><Star size={12} />设为当前</Button>
              </div>
            </div>
            <div className="profile-layout">
              <div>
                <ul className="inset-list scroll" style={{ maxHeight: 300 }}>
                  {profiles.length === 0 && <li className="empty-row">还没有配置。点「新建…」添加一套 FTP 连接信息。</li>}
                  {profiles.map((p, i) => (
                    <li key={i} className={psel === i ? "is-sel" : ""} onClick={() => selectList("profile_listbox", i)}
                      onDoubleClick={async () => { await selectList("profile_listbox", i); openProfileForm("edit", i); }}>
                      <span className={"profile-dot" + (p.name === activeName ? " on" : "")} />
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div className="it-text" style={{ fontWeight: p.name === activeName ? 650 : 500 }}>{p.name}{p.name === activeName && <span className="muted" style={{ fontWeight: 400, marginLeft: 6, fontSize: 11 }}>当前</span>}</div>
                        <div className="muted" style={{ fontSize: 11 }}>{p.host || "—"}:{p.port || 21} · {p.user || "—"} · {p.remote_dir || "/"}</div>
                      </div>
                      {p.tls_mode && p.tls_mode !== "none" && <Badge color="green">{p.tls_mode === "explicit" ? "FTPS 显式" : "FTPS 隐式"}</Badge>}
                    </li>
                  ))}
                </ul>
                <p className="hint">{wtext("profile_summary") || (profiles.length ? "蓝点 = 当前使用中的配置；单击选中，双击编辑。" : "")}</p>
              </div>
              <div className="card" style={{ boxShadow: "none", background: "#fafafa" }}>
                {psel !== null && profiles[psel] ? (
                  <>
                    <div className="card-head"><span className="card-title"><Badge color={profiles[psel].name === activeName ? "blue" : ""} dot>{profiles[psel].name === activeName ? "当前使用" : "已选中"}</Badge><span>{profiles[psel].name}</span></span>
                      <Button size="sm" onClick={() => openProfileForm("edit", psel)}><Pencil size={12} />编辑 / 测试…</Button></div>
                    <table className="mini-table">
                      <tbody>
                        <tr><th style={{ width: 90 }}>服务器</th><td>{profiles[psel].host || "—"}:{profiles[psel].port || 21}</td></tr>
                        <tr><th>用户名</th><td>{profiles[psel].user || "—"}</td></tr>
                        <tr><th>密码</th><td>{"•".repeat(Math.min(10, String(profiles[psel].password || "").length || 6))}（保存在本机 data 目录）</td></tr>
                        <tr><th>远程目录</th><td className="mono">{profiles[psel].remote_dir || "/"}</td></tr>
                        <tr><th>加密</th><td>{profiles[psel].tls_mode === "explicit" ? "显式 TLS（AUTH TLS）" : profiles[psel].tls_mode === "implicit" ? "隐式 TLS" : "明文"}{profiles[psel].allow_selfsigned ? " · 允许自签名证书" : ""}{profiles[psel].compress ? " · SFTP 压缩" : ""}</td></tr>
                      </tbody>
                    </table>
                  </>
                ) : <p className="hint" style={{ marginTop: 0 }}>选中左侧一套配置查看详情；连接测试在「编辑…」弹窗内（测试 FTP / 测试 SFTP，纯网络请求不占主循环）。</p>}
              </div>
            </div>
          </div>
        )}

        {section === "log" && (
          <div className="card">
            <div className="card-head"><span className="card-title"><ScrollText size={14} className="ico" />日志</span></div>
            <div className="grid-2">
              <div>
                <div className="row wrap"><span className="lbl lbl-w">日志级别</span>
                  <Check radio checked={String(vars.log_level) === "verbose"} onChange={() => useApp.getState().setDraft("log_level", "verbose")} label="详细" />
                  <Check radio checked={String(vars.log_level) === "normal"} onChange={() => useApp.getState().setDraft("log_level", "normal")} label="常规" />
                  <span className="muted" style={{ fontSize: 11.5 }}>（常规：不显示扫描进度 / 回收 / 库维护三类）</span>
                </div>
                <div className="row" style={{ marginTop: 10 }}>
                  <span className="lbl lbl-w">日志备份目录</span>
                  <input className={"input grow " + (draftErrors.log_export_dir ? "is-invalid" : "")} value={String(drafts.log_export_dir ?? vars.log_export_dir ?? "")}
                    onChange={(e) => useApp.getState().setDraft("log_export_dir", e.target.value)} />
                  <Button onClick={() => openPicker("logdir")}><FolderOpen size={13} />浏览…</Button>
                </div>
                <p className="hint">留空 = 每次导出时用系统默认位置。日志级别只影响界面日志区写入量，不影响传输正确性。</p>
              </div>
              <div className="card" style={{ boxShadow: "none", background: "#fafafa" }}>
                <div className="card-title" style={{ marginBottom: 6 }}><CheckCircle2 size={14} />当前草稿状态</div>
                <p className="hint" style={{ marginTop: 0 }}>{dirty ? `有 ${Object.keys(drafts).length} 项改动还没保存。` : "改动会先留在这里，点「保存默认参数」才生效并写入配置文件。"}</p>
                <p className="hint">保存会写入整份界面状态（也包括「传输」页的路径与模式）；传输途中改的参数只影响下一次任务。</p>
              </div>
            </div>
          </div>
        )}

        {section === "defaults" && (
          <div className="card">
            <div className="card-head"><span className="card-title"><SlidersHorizontal size={14} className="ico" />默认参数</span></div>
            <div className="grid-2">
              <div>
                <NumField k="thread_count" label="并发线程数" />
                <NumField k="ftp_timeout" label="连接超时(秒)" />
                <NumField k="retry_count" label="文件重试次数" />
                <NumField k="reconnect_count" label="断线重连次数" />
              </div>
              <div className="card" style={{ boxShadow: "none", background: "#fafafa" }}>
                <p className="hint" style={{ marginTop: 0 }}>· 移动盘 / 机械盘建议并发 1；多线程仅本地传输有效。</p>
                <p className="hint">· 超时：FTP 连接与等待响应的上限（秒）。</p>
                <p className="hint">· 文件重试：每个文件失败后重试几次，退避 1/3/9 秒。</p>
                <p className="hint">· 断线重连：FTP 连接断开后的重连次数（仅连接池生效）。</p>
                <p className="hint">合法区间由后端快照的 ranges 下发，不在此写死。</p>
              </div>
            </div>
          </div>
        )}

        {section === "db" && (
          <div className="card">
            <div className="card-head"><span className="card-title"><Database size={14} className="ico" />状态库维护</span></div>
            <div className="grid-2">
              <div>
                <NumField k="db_keep_days" label="保留天数" />
                <div className="row" style={{ marginTop: 10 }}>
                  <Check checked={drafts.purge_overwrites !== undefined ? !!drafts.purge_overwrites : !!vars.purge_overwrites}
                    onChange={(v) => useApp.getState().setDraft("purge_overwrites", v)} label="同时清空覆盖记录（overwrites）" />
                </div>
                <div className="row" style={{ marginTop: 12 }}>
                  <Button variant="danger" onClick={() => clickBtn("purge_btn")}><Trash2 size={13} />清空状态库…</Button>
                </div>
                <p className="hint">清空后：已传记录丢失，下次会重新传输；导出/日志不受影响。会先弹确认框（由后端发起，经前端模态应答）。</p>
              </div>
              <div className="card" style={{ boxShadow: "none", background: "rgba(255,149,0,.06)", borderColor: "rgba(255,149,0,.25)" }}>
                <div className="card-title" style={{ marginBottom: 6 }}><ShieldAlert size={14} color="#b26200" />注意</div>
                <p className="hint" style={{ marginTop: 0 }}>保留天数只清理旧的传输记录，不会删除磁盘上任何已传输文件；保留天数到期的记录在下次维护时自动清理。</p>
              </div>
            </div>
          </div>
        )}

        {section === "maint" && (
          <div className="card">
            <div className="card-head"><span className="card-title"><Wrench size={14} className="ico" />维护与诊断</span></div>
            <div className="grid-2">
              <div className="stack" style={{ gap: 8 }}>
                <div className="row wrap">
                  <Button onClick={async () => { const j = await openFolderApi("data"); if (!j || j.ok !== true) useApp.getState().toast("打不开：" + ((j && j.error) || "未知错误"), "err"); }}><FolderOpen size={13} />打开数据目录</Button>
                  <Button onClick={async () => { const j = await openFolderApi("log"); if (!j || j.ok !== true) useApp.getState().toast("打不开：" + ((j && j.error) || "未知错误"), "err"); }}><FolderOpen size={13} />打开日志目录</Button>
                  <Button onClick={() => { window.location.href = DIAGNOSTICS_URL; }}><Download size={13} />下载诊断包</Button>
                  <Button variant="danger-soft" onClick={async () => {
                    if (Object.keys(useApp.getState().drafts).length) {
                      const ok = await useApp.getState().askConfirm("退出程序", "有未保存的设置改动，确定退出吗？", { danger: true, confirmText: "退出" });
                      if (!ok) return;
                    }
                    try { await quitApi(); } catch { /* 服务端可能先退出 */ }
                    useApp.getState().toast("正在退出…");
                  }}><LogOut size={13} />退出程序</Button>
                </div>
                <p className="hint">诊断包含版本 / 环境 / 日志 / 配置（FTP 口令已隐去），出问题时直接发回即可。</p>
                <div className="row wrap">
                  <Button size="sm" onClick={() => exportPack(false)}><PackageOpen size={12} />导出配置包</Button>
                  <Button size="sm" onClick={() => exportPack(true)}><PackageOpen size={12} />导出（含口令）</Button>
                  <Button size="sm" onClick={() => fileRef.current?.click()}><Upload size={12} />导入配置包…</Button>
                  <input ref={fileRef} type="file" accept=".zip" style={{ display: "none" }}
                    onChange={(e) => { const f = e.target.files?.[0]; e.currentTarget.value = ""; if (f) void importPack(f); }} />
                </div>
                <p className="hint">配置包含 FTP 配置、默认参数、定时任务、同步任务与传输方案（不含状态库/日志/同步基线）。导出默认不含口令；导入前会自动备份当前配置到 data\backups\，导入后需重启程序生效。</p>
                <div className="row"><Button size="sm" onClick={() => tick()}><RefreshCw size={12} />立即刷新状态</Button></div>
              </div>
              <div className="card" style={{ boxShadow: "none", background: "#fafafa" }}>
                <div className="card-title" style={{ marginBottom: 6 }}>关于</div>
                <p className="hint" style={{ marginTop: 0, wordBreak: "break-all" }}>{aboutLine}</p>
                <p className="hint">快捷键：设置页 Ctrl+S 保存默认参数；Esc 关闭最上层弹窗（后端提问模态不可用 Esc 静默关闭）。</p>
              </div>
            </div>
          </div>
        )}

        {/* 粘性保存栏（旧版草稿保护语义不变） */}
        <div className={"savebar" + (dirty ? " is-dirty" : "")}>
          <div className="grow" style={{ minWidth: 0 }}>
            <div style={{ fontSize: 12.5 }}>{dirty ? `有 ${Object.keys(drafts).length} 项改动还没保存。` : "改动会先留在这里，点「保存」才生效并写入配置文件。"}</div>
            <div className="hint" style={{ color: "#c22d25", marginTop: 2 }}>
              {errMsgs.join("；")}
              {draftErrors._ ? (errMsgs.includes(draftErrors._) ? "" : draftErrors._) : ""}
            </div>
          </div>
          <Button disabled={!dirty} onClick={revert}>放弃改动</Button>
          <Button variant="primary" disabled={!dirty} onClick={saveSettings}>保存默认参数</Button>
        </div>
      </div>
    </div>
  );
}
