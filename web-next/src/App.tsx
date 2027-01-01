import React from "react";
import {
  ArrowLeftRight, Settings as SettingsIcon, CalendarClock, FolderSync, Wifi, WifiOff,
  FolderOpen, Bell, Activity, Info,
} from "lucide-react";
import { useApp, initApp, setVar } from "./store";
import { Badge, NoticeBar, ToastHost, AskHost, BackendDialogHost, Segmented } from "./ui";
import { OverlayHost, openActiveProfileForm } from "./overlays";

const TransferPage = React.lazy(() => import("./features/Transfer"));
const SettingsPage = React.lazy(() => import("./features/Settings"));
const SchedulePage = React.lazy(() => import("./features/Schedule"));
const SyncPage = React.lazy(() => import("./features/Sync"));

type TabKey = "transfer" | "settings" | "schedule" | "sync";

function initialTab(): TabKey {
  try {
    const q = new URLSearchParams(window.location.search).get("tab");
    if (q === "settings" || q === "schedule" || q === "sync") return q;
  } catch { /* ignore */ }
  return "transfer";
}

export default function App() {
  const [tab, setTab] = React.useState<TabKey>(initialTab);
  const snapshot = useApp((s) => s.snapshot);
  const connected = useApp((s) => s.connected);
  const drafts = useApp((s) => s.drafts);
  const notice = useApp((s) => s.notice);
  const vars = snapshot?.vars || {};
  const widgets = snapshot?.widgets || {};
  const rt: any = snapshot?.runtime || {};
  const dirtySettings = Object.keys(drafts).length > 0;

  React.useEffect(() => { initApp(); }, []);
  React.useEffect(() => {
    // 浮层（如运行历史）要跳到别的页签：window.dispatchEvent(new CustomEvent("app-goto-tab", { detail: "sync" }))
    const h = (e: Event) => {
      const t = (e as CustomEvent).detail;
      if (t === "transfer" || t === "settings" || t === "schedule" || t === "sync") setTab(t);
    };
    window.addEventListener("app-goto-tab", h);
    return () => window.removeEventListener("app-goto-tab", h);
  }, []);
  React.useEffect(() => {
    const h = (e: BeforeUnloadEvent) => {
      if (Object.keys(useApp.getState().drafts).length) { e.preventDefault(); e.returnValue = ""; }
    };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, []);

  const mode = String(rt.mode || "").toLowerCase();
  const modeBadge = mode === "c3" ? { label: "WebView2 窗口", color: "green" as const }
    : mode === "c4" ? { label: "系统浏览器", color: "" as const }
      : mode === "portable" ? { label: "便携 Chromium", color: "purple" as const }
        : { label: mode ? mode : "测试装配", color: "" as const };

  const sync: any = snapshot?.sync || {};
  const runningSync = ["running", "stopping", "comparing"].includes(sync.status || "");
  const startDisabled = String(widgets.start_btn?.state || "").includes("disabled");
  const currentTask = runningSync
    ? "同步：" + (sync.text || sync.status || "")
    : startDisabled ? "传输中：" + (widgets.sync_label?.text || widgets.progress?.opts?.value + " / " + (widgets.progress?.opts?.maximum || 0))
      : (snapshot?.last_run_text || "空闲");

  const tabs: { value: TabKey; label: string; icon: React.ReactNode; dot?: boolean }[] = [
    { value: "transfer", label: "传输", icon: <ArrowLeftRight size={13} /> },
    { value: "settings", label: "设置", icon: <SettingsIcon size={13} />, dot: dirtySettings },
    { value: "schedule", label: "定时任务", icon: <CalendarClock size={13} /> },
    { value: "sync", label: "同步", icon: <FolderSync size={13} /> },
  ];

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark"><ArrowLeftRight size={14} strokeWidth={2.6} /></span>
          <span>{snapshot?.title || "文件传输工具"}</span>
        </div>
        <Segmented className="topbar-seg" value={tab} options={tabs} onChange={(v) => setTab(v)} />
        <div className="topbar-right">
          <Badge color={modeBadge.color} dot>{modeBadge.label}</Badge>
          <Badge>{snapshot?.version ? "v" + snapshot.version : "v…"}</Badge>
          <Badge color={connected ? "green" : "red"} dot>{connected ? "已连接" : "已断开"}</Badge>
          <button className="icon-btn" title="打开数据目录" onClick={async () => {
            const { openFolderApi } = await import("./api");
            const j = await openFolderApi("data");
            if (!j || j.ok !== true) useApp.getState().toast("打不开：" + ((j && j.error) || "未知错误"), "err");
          }}><FolderOpen size={15} /></button>
          <button className="icon-btn" title="当前 FTP 配置（设置页）" onClick={() => { setTab("settings"); void openActiveProfileForm(); }}><Bell size={15} /></button>
        </div>
      </header>

      <main className="main">
        <div className="page">
          <NoticeBar />
          <React.Suspense fallback={<div className="card" style={{ textAlign: "center", color: "var(--text-2)", padding: 28 }}>正在加载页面…</div>}>
            {!snapshot ? (
              <div className="card" style={{ textAlign: "center", color: "var(--text-2)", padding: 28 }}>
                <Activity size={22} style={{ opacity: 0.5, marginBottom: 6 }} /><div>正在连接本地服务并读取界面快照…</div>
              </div>
            ) : tab === "transfer" ? <TransferPage />
              : tab === "settings" ? <SettingsPage />
                : tab === "schedule" ? <SchedulePage />
                  : <SyncPage />}
          </React.Suspense>
        </div>
      </main>

      <footer className="statusbar">
        <span className="sb-item" title={currentTask}><span className="dot" style={{ background: runningSync || startDisabled ? "var(--blue)" : "var(--green)" }} />{currentTask.slice(0, 60)}</span>
        <span className="sb-item"><span className="dot" style={{ background: connected ? "var(--green)" : "var(--red)" }} />{connected ? "SSE/轮询 已连接" : "连接断开"}</span>
        <span className="sb-item">并发 {String(vars.thread_count ?? "—")}</span>
        {notice && /err|warn/i.test(notice.kind || "") && <span className="sb-item err" title={notice.text}>最近错误：{notice.text.slice(0, 40)}</span>}
        <span className="grow" />
        <span className="sb-item" title={snapshot?.data_dir || ""}>数据目录：{snapshot?.data_dir || "—"}</span>
        <span className="sb-item"><Info size={11} />v{snapshot?.version || "?"}</span>
      </footer>

      <OverlayHost />
      <ToastHost />
      <AskHost />
      <BackendDialogHost />
    </div>
  );
}
