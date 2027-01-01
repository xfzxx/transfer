/* 与后端 web_app.py 的唯一通信层：路径 / 方法 / 字段与旧 app.js 逐字一致，不改任何契约。 */

export type VarValue = string | number | boolean | null | undefined;
export type Snapshot = {
  title?: string;
  geometry?: string;
  vars: Record<string, VarValue>;
  widgets: Record<string, any>;
  source_list?: string[];
  ftp_profiles?: FtpProfile[];
  ftp_active?: string;
  ranges?: Record<string, [number, number]>;
  version?: string;
  runtime?: { mode?: string; port?: number };
  recent_paths?: { source?: string[]; dest?: string[] };
  last_run?: any;
  last_run_text?: string;
  data_dir?: string;
  messages?: DialogMessage[];
  sync?: SyncState;
  preflight?: any;
  transfer_presets?: { name: string; source?: string; dest?: string; mode?: string }[];
};

export type FtpProfile = {
  name: string; host: string; port: number | string; user: string;
  password: string; remote_dir: string; tls_mode?: string;
  allow_selfsigned?: boolean; compress?: boolean;
};

export type DialogMessage = {
  id: number; kind?: string; title?: string; message?: string;
  needs_answer?: boolean; answer?: any;
};

export type SyncJobSummary = { id: string; name: string; pairs?: number; variant?: string; active?: boolean };
export type SyncEndpoint = { kind: "local" | "ftp" | "sftp"; path: string; profile?: string };
export type SyncPair = {
  id: string; left: SyncEndpoint; right: SyncEndpoint;
  include_patterns?: string; exclude_patterns?: string;
};
export type SyncState = {
  status?: string; message?: string; text?: string; stale?: boolean;
  plan_valid?: boolean; plan?: any; plan_rev?: number; result?: any;
  progress?: any; pairs?: SyncPair[]; can_compare?: boolean; can_start?: boolean;
  can_stop?: boolean; can_edit?: boolean; can_cleanup?: boolean; realtime?: boolean;
  can_realtime?: boolean; cleanup_items?: any[]; cleanup_total?: number;
  variant?: string; custom_rules?: Record<string, string>;
  jobs?: SyncJobSummary[]; active_job?: string; page?: any; log?: string[];
};

export type InvokeAction = "click" | "invoke" | "set_var" | "select_list" | "semantic";
export const INVOKE_ACTIONS: readonly InvokeAction[] = ["click", "invoke", "set_var", "select_list", "semantic"];

/** 后端 WebBridge._semantic 的全部动作名（TS 常量表；运行时校验，禁止拼错静默失败） */
export const SEMANTIC = {
  addSource: "add_source",
  addSourceText: "add_source_text",
  removeSource: "remove_source",
  sourceMoveUp: "source_move_up",
  sourceMoveDown: "source_move_down",
  sourceDedupe: "source_dedupe",
  clearLog: "clear_log",
  resetSyncpoint: "reset_syncpoint",
  exportLog: "export_log",
  exportLogText: "export_log_text",
  refreshSched: "refresh_sched",
  schedReload: "sched_reload",
  profileNew: "profile_new",
  profileEdit: "profile_edit",
  profileDelete: "profile_delete",
  profileSetActive: "profile_set_active",
  schedForm: "sched_form",
  schedSave: "sched_save",
  schedDelete: "sched_delete",
  schedCopyCmd: "sched_copy_cmd",
  syncPairSave: "sync_pair_save",
  syncPlanPage: "sync_plan_page",
  syncExportPlan: "sync_export_plan",
  syncCleanupPreview: "sync_cleanup_preview",
  syncCleanupConfirm: "sync_cleanup_confirm",
  syncConflictChoice: "sync_conflict_choice",
  syncCustomRulesSave: "sync_custom_rules_save",
  syncJobSelect: "sync_job_select",
  syncJobNew: "sync_job_new",
  syncJobSaveAs: "sync_job_save_as",
  syncJobDelete: "sync_job_delete",
  syncBrowseDirs: "sync_browse_dirs",
  syncSwapPair: "sync_swap_pair",
  syncJobRename: "sync_job_rename",
  syncJobImportFfs: "sync_job_import_ffs",
  syncJobExportFfs: "sync_job_export_ffs",
  syncExcludeRel: "sync_exclude_rel",
  syncFileAction: "sync_file_action",
  syncRetryHistory: "sync_retry_history",
  preflightStart: "preflight_start",
  preflightCancel: "preflight_cancel",
  presetSave: "preset_save",
  presetApply: "preset_apply",
  presetDelete: "preset_delete",
  historyClear: "history_clear",
} as const;
export type SemanticName = (typeof SEMANTIC)[keyof typeof SEMANTIC];
const SEMANTIC_SET = new Set<string>(Object.values(SEMANTIC));

export class ApiContractError extends Error {}

export type InvokePayload = {
  action: InvokeAction;
  target?: string;
  value?: any;
  name?: string;
  payload?: Record<string, any>;
  path?: string;
  index?: number;
  indices?: number[];
  fn?: string;
};

export type InvokeEnvelope = { ok: boolean; result?: any; error?: string };

export async function fetchState(): Promise<Snapshot> {
  const r = await fetch("/api/state", { cache: "no-store" });
  if (!r.ok) throw new Error("state " + r.status);
  return r.json();
}

export function validateInvoke(p: InvokePayload): void {
  if (!INVOKE_ACTIONS.includes(p.action)) {
    throw new ApiContractError("未知 /api/invoke action: " + String(p.action));
  }
  if (p.action === "semantic") {
    if (!p.name || !SEMANTIC_SET.has(p.name)) {
      throw new ApiContractError("未知 semantic 动作名: " + String(p.name));
    }
  }
}

export async function invoke(p: InvokePayload): Promise<InvokeEnvelope> {
  validateInvoke(p);
  const r = await fetch("/api/invoke", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(p),
  });
  try {
    return await r.json();
  } catch {
    return { ok: false, error: "后端回执不是 JSON（HTTP " + r.status + "）" };
  }
}

/** 语义动作：取信封里的 result（与旧 app.js 的 semantic() 同口径） */
export async function callSemantic(name: SemanticName, payload: Record<string, any> = {}): Promise<any> {
  const j = await invoke({ action: "semantic", name, payload });
  return j && j.result !== undefined ? j.result : j;
}

export async function postDialog(id: number, answer: any): Promise<void> {
  try {
    await fetch("/api/dialog", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, answer }),
    });
  } catch {
    /* 应答失败下一帧会重试显示 */
  }
}

export async function fetchFailed(limit = 200): Promise<any> {
  const r = await fetch("/api/failed?limit=" + limit, { cache: "no-store" });
  return r.json();
}

export async function fetchFs(path: string, withFiles: boolean): Promise<any> {
  const q = (path ? "?path=" + encodeURIComponent(path) : "") + (withFiles ? (path ? "&files=1" : "?files=1") : "");
  const r = await fetch("/api/fs" + q, { cache: "no-store" });
  return r.json();
}

export async function fetchDrives(): Promise<string[]> {
  try {
    const r = await fetch("/api/fs/drives", { cache: "no-store" });
    const j = await r.json();
    return Array.isArray(j) ? j : [];
  } catch {
    return [];
  }
}

export async function pickNative(kind: string, initial: string): Promise<any> {
  const r = await fetch("/api/pick", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind, initial }),
  });
  return r.json();
}

export async function fetchFtp(path: string): Promise<any> {
  const r = await fetch("/api/ftp" + (path ? "?path=" + encodeURIComponent(path) : ""), { cache: "no-store" });
  return r.json();
}

export async function testFtp(cfg: Record<string, any>): Promise<any> {
  const r = await fetch("/api/ftp/test", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cfg),
  });
  return r.json();
}

export async function testSftp(cfg: Record<string, any>): Promise<any> {
  const r = await fetch("/api/sftp/test", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cfg),
  });
  return r.json();
}

export async function saveSettingsApi(values: Record<string, any>): Promise<any> {
  const r = await fetch("/api/settings/save", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ values }),
  });
  return r.json();
}

export async function openFolderApi(which: "data" | "log"): Promise<any> {
  const r = await fetch("/api/open_folder", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ which }),
  });
  return r.json();
}

export async function quitApi(): Promise<void> {
  await fetch("/api/quit", { method: "POST" });
}

export async function syncPlanApi(params: { offset: number; limit: number; category: string; hideEqual: boolean }): Promise<any> {
  const q = new URLSearchParams({
    offset: String(params.offset),
    limit: String(params.limit),
    category: params.category || "",
    hide_equal: params.hideEqual ? "1" : "",
  });
  const r = await fetch("/api/sync/plan?" + q.toString(), { cache: "no-store" });
  return r.json();
}

export function thumbUrl(pairId: string, side: "left" | "right", rel: string): string {
  return "/api/sync/thumb?" + new URLSearchParams({ pair_id: pairId || "", side, rel: rel || "" }).toString();
}

export const DIAGNOSTICS_URL = "/api/diagnostics.zip";

export const CLIENT_ID = "c" + Math.random().toString(36).slice(2) + Date.now().toString(36);

export function clientHello(): void {
  fetch("/api/hello", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ client: CLIENT_ID }),
  }).catch(() => {});
}

export function clientBye(): void {
  try {
    if (navigator.sendBeacon) {
      navigator.sendBeacon("/api/bye", CLIENT_ID);
      return;
    }
  } catch { /* fallthrough */ }
  try {
    fetch("/api/bye", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ client: CLIENT_ID }), keepalive: true,
    });
  } catch { /* ignore */ }
}


export async function fetchHistory(limit = 200, kind = "", status = ""): Promise<any> {
  const q = new URLSearchParams({ limit: String(limit) });
  if (kind) q.set("kind", kind);
  if (status) q.set("status", status);
  const r = await fetch("/api/history?" + q.toString(), { cache: "no-store" });
  return r.json();
}

export function configExportUrl(secrets: boolean): string {
  return "/api/config/export" + (secrets ? "?secrets=1" : "");
}

export async function importConfigApi(dataB64: string): Promise<any> {
  const r = await fetch("/api/config/import", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ data: dataB64 }),
  });
  return r.json();
}
