import { create } from "zustand";
import {
  fetchState, invoke, callSemantic, postDialog, clientHello, clientBye,
  type Snapshot, type InvokePayload, type SemanticName,
} from "./api";

export type Toast = { id: number; text: string; kind: "info" | "err" };

type AskTextState = {
  kind: "text"; title: string; message?: string; initial?: string;
  resolve: (v: string | null) => void;
};
type AskConfirmState = {
  kind: "confirm"; title: string; message?: string; confirmText?: string; danger?: boolean;
  resolve: (v: boolean) => void;
};
export type AskState = AskTextState | AskConfirmState;

type AppStore = {
  snapshot: Snapshot | null;
  connected: boolean;
  toasts: Toast[];
  notice: { kind: string; text: string } | null;
  logClearedTo: number;
  drafts: Record<string, any>;
  draftErrors: Record<string, string>;
  ask: AskState | null;
  dialogBusyId: number | null;
  setSnapshot: (s: Snapshot) => void;
  toast: (text: string, kind?: "info" | "err") => void;
  dismissToast: (id: number) => void;
  setNotice: (n: { kind: string; text: string } | null) => void;
  setConnected: (ok: boolean) => void;
  setDraft: (key: string, value: any) => void;
  clearDrafts: () => void;
  setDraftErrors: (errors: Record<string, string>) => void;
  clearDraftErrors: () => void;
  clearLogView: () => void;
  resetLogView: () => void;
  askText: (title: string, message?: string, initial?: string) => Promise<string | null>;
  askConfirm: (title: string, message?: string, opts?: { confirmText?: string; danger?: boolean }) => Promise<boolean>;
  resolveAsk: (v: any) => void;
};

let toastSeq = 1;
const seenNotices = new Set<number>();

export const sameValue = (a: any, b: any): boolean => {
  if (a === b) return true;
  const norm = (x: any) => (x === null || x === undefined ? "" : String(x));
  return norm(a) === norm(b);
};

export const useApp = create<AppStore>((set, get) => ({
  snapshot: null,
  connected: false,
  toasts: [],
  notice: null,
  logClearedTo: 0,
  drafts: {},
  draftErrors: {},
  ask: null,
  dialogBusyId: null,

  setSnapshot: (s) => {
    set({ snapshot: s });
    // 通知类消息：只提示一次（对应旧 renderDialogs 的 seenNotices）
    for (const m of s.messages || []) {
      if (!m.needs_answer && !seenNotices.has(m.id)) {
        seenNotices.add(m.id);
        const text = (m.title ? m.title + "：" : "") + (m.message || "");
        get().toast(text);
        if (/error|warning/i.test(m.kind || "")) get().setNotice({ kind: m.kind || "info", text });
      }
    }
    // 日志被后端清空变短 → 重置前端截断点（旧 app.js 同款）
    const full = (s.widgets?.log_text?.text as string) || "";
    if (full.length < get().logClearedTo) set({ logClearedTo: 0 });
  },

  toast: (text, kind = "info") => {
    const id = toastSeq++;
    set((st) => ({ toasts: [...st.toasts.slice(-3), { id, text: String(text).slice(0, 240), kind }] }));
    // 2.5s 自动消失；连接状态变化任何时候都不清理 toast
    window.setTimeout(() => get().dismissToast(id), 2500);
  },
  dismissToast: (id) => set((st) => ({ toasts: st.toasts.filter((t) => t.id !== id) })),
  setNotice: (notice) => set({ notice }),
  setConnected: (connected) => set({ connected }),

  setDraft: (key, value) => {
    const cur = (get().snapshot?.vars || {})[key];
    set((st) => {
      const drafts = { ...st.drafts };
      if (sameValue(value, cur)) delete drafts[key];
      else drafts[key] = value;
      const draftErrors = { ...st.draftErrors };
      delete draftErrors[key];
      return { drafts, draftErrors };
    });
  },
  clearDrafts: () => set({ drafts: {}, draftErrors: {} }),
  setDraftErrors: (draftErrors) => set({ draftErrors }),
  clearDraftErrors: () => set({ draftErrors: {} }),

  clearLogView: () => {
    const full = (get().snapshot?.widgets?.log_text?.text as string) || "";
    set({ logClearedTo: full.length });
  },
  resetLogView: () => set({ logClearedTo: 0 }),

  askText: (title, message, initial) =>
    new Promise<string | null>((resolve) => set({ ask: { kind: "text", title, message, initial, resolve } })),
  askConfirm: (title, message, opts) =>
    new Promise<boolean>((resolve) =>
      set({ ask: { kind: "confirm", title, message, confirmText: opts?.confirmText, danger: opts?.danger, resolve } })),
  resolveAsk: (v) => {
    const ask = get().ask;
    if (!ask) return;
    set({ ask: null });
    if (ask.kind === "text") ask.resolve(v === undefined ? null : v);
    else ask.resolve(!!v);
  },
}));

/** 统一出口：语义动作失败时 toast（quiet=true 时由调用方自己显示错误） */
export async function runSemantic(name: SemanticName, payload: Record<string, any> = {}, quiet = false): Promise<any> {
  try {
    const res = await callSemantic(name, payload);
    if (!quiet && res && res.ok === false) useApp.getState().toast(res.error || "操作失败", "err");
    return res;
  } catch (e: any) {
    if (!quiet) useApp.getState().toast("操作失败：" + (e?.message || e), "err");
    return { ok: false, error: String(e?.message || e) };
  }
}

export async function runInvoke(payload: InvokePayload, quiet = false): Promise<any> {
  try {
    const j = await invoke(payload);
    if (!j.ok && !quiet) useApp.getState().toast(j.error || "操作失败", "err");
    return j;
  } catch (e: any) {
    if (!quiet) useApp.getState().toast("操作失败：" + (e?.message || e), "err");
    return { ok: false, error: String(e?.message || e) };
  }
}

/** 传输页/同步页的“即时变量”：立刻 set_var（设置页的 data-draft 才走草稿） */
export function setVar(key: string, value: any, quiet = false): Promise<any> {
  return runInvoke({ action: "set_var", target: key, value }, quiet);
}

export function selectList(target: string, indexOrIndices: number | number[]): Promise<any> {
  if (Array.isArray(indexOrIndices)) return runInvoke({ action: "select_list", target, indices: indexOrIndices });
  return runInvoke({ action: "select_list", target, index: indexOrIndices });
}

export function clickBtn(target: string): Promise<any> {
  return runInvoke({ action: "click", target });
}

export async function answerDialog(id: number, answer: any): Promise<void> {
  useApp.setState({ dialogBusyId: id });
  await postDialog(id, answer);
  useApp.setState({ dialogBusyId: null });
}

/* ---------------- 主循环：SSE + 5s 兜底轮询（单飞） ---------------- */
let inited = false;
let tickInFlight = false;
let eventSource: EventSource | null = null;

export async function tick(): Promise<void> {
  if (tickInFlight) return;
  tickInFlight = true;
  try {
    const s = await fetchState();
    useApp.getState().setSnapshot(s);
    useApp.getState().setConnected(true);
  } catch {
    useApp.getState().setConnected(false);
  } finally {
    tickInFlight = false;
  }
}

export function initApp(): void {
  if (inited) return;
  inited = true;
  clientHello();
  window.addEventListener("pagehide", clientBye);
  tick();
  if (typeof EventSource === "function") {
    try {
      eventSource = new EventSource("/api/events");
      eventSource.onmessage = (ev) => {
        try {
          const s = JSON.parse(ev.data) as Snapshot;
          useApp.getState().setSnapshot(s);
          useApp.getState().setConnected(true);
        } catch {
          /* 坏帧丢掉，下一帧会补完整快照 */
        }
      };
      eventSource.onerror = () => {
        if (eventSource && eventSource.readyState === 2) useApp.getState().setConnected(false);
      };
    } catch {
      eventSource = null;
    }
  }
  // 兜底轮询：仅当 SSE 没有建立 / 断开时才拉（旧 app.js 5s 同款）
  window.setInterval(() => {
    if (!eventSource || eventSource.readyState !== 1) tick();
  }, 5000);
}

/** 测试/调试用 */
export function _resetAppForTests(): void {
  inited = false;
  tickInFlight = false;
  eventSource = null;
  seenNotices.clear();
  useApp.setState({
    snapshot: null, connected: false, toasts: [], notice: null, logClearedTo: 0,
    drafts: {}, draftErrors: {}, ask: null, dialogBusyId: null,
  });
}
