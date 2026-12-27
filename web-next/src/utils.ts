/* 纯函数与小工具（与旧 app.js 的显示口径保持一致） */
export const LOG_ERR_RE = /失败|错误|异常|警告|error|fail|exception/i;

export function fmtBytes(n: any): string {
  if (n === null || n === undefined || n === "") return "";
  const v = Number(n);
  if (!isFinite(v)) return String(n);
  if (v < 1024) return v + " B";
  if (v < 1024 * 1024) return (v / 1024).toFixed(1) + " KB";
  if (v < 1024 * 1024 * 1024) return (v / (1024 * 1024)).toFixed(1) + " MB";
  return (v / (1024 * 1024 * 1024)).toFixed(2) + " GB";
}

export function fmtEpoch(n: any): string {
  if (!n) return "";
  const d = new Date(Number(n) * 1000);
  return isNaN(d.getTime()) ? String(n) : d.toLocaleString();
}

export const SYNC_CAT_LABELS: Record<string, string> = {
  equal: "相同",
  left_only: "仅左端（新）",
  right_only: "仅右端（新）",
  left_after_right_delete: "仅左端（右端曾删除）",
  right_after_left_delete: "仅右端（左端曾删除）",
  left_newer: "左端较新",
  right_newer: "右端较新",
  conflict: "冲突",
  time_unknown: "时间不可用",
  error: "错误",
};

export const SYNC_STATUS_CN: Record<string, string> = {
  pending: "待处理", done: "完成", failed: "失败", skipped: "跳过", running: "进行中",
};

export const SYNC_KIND_CN: Record<string, string> = { local: "本地", ftp: "FTP", sftp: "SFTP" };

export const SYNC_VARIANT_CN: Record<string, string> = {
  backup: "备份", mirror: "镜像", update: "更新", "two-way": "双向", custom: "自定义",
};

export function syncKindName(k: any): string {
  return SYNC_KIND_CN[String(k || "")] || String(k || "");
}

export function syncEndpointTitle(ep: any): string {
  if (!ep) return "—";
  const p = ep.path || "/";
  if (ep.kind === "local") return "本地 · " + p;
  const prof = ep.profile ? "（配置 " + ep.profile + "）" : "";
  return syncKindName(ep.kind) + " · " + p + prof;
}

export function syncPairLabel(pid: string, pairs: any[]): string {
  const idx = pairs.findIndex((p) => p.id === pid);
  const p = pairs[idx];
  if (!p) return "目录对";
  return "目录对 " + (idx + 1) + "：「" + syncEndpointTitle(p.left) + "」 → 「" + syncEndpointTitle(p.right) + "」";
}

export function syncCatColor(cat: string): string {
  if (cat === "equal") return "#8a94a0";
  if (cat === "conflict" || cat === "time_unknown") return "#FF9500";
  if (cat === "error") return "#FF3B30";
  if (cat === "left_newer" || cat === "right_newer") return "#007AFF";
  if (cat === "left_only" || cat === "right_only" ||
      cat === "left_after_right_delete" || cat === "right_after_left_delete") return "#34C759";
  return "#8e8e93";
}

const ACT_META: Record<string, { cls: string; ico: string }> = {
  copy_l2r: { cls: "new", ico: "＋" },
  copy_r2l: { cls: "new", ico: "＋" },
  copy_dated_l2r: { cls: "update", ico: "↻" },
  delete_l: { cls: "delete", ico: "✕" },
  delete_r: { cls: "delete", ico: "✕" },
  manual: { cls: "manual", ico: "!" },
  keep_both: { cls: "conflict", ico: "⇄" },
  rename_r: { cls: "rename", ico: "↪" },
  rename_l: { cls: "rename", ico: "↪" },
  none: { cls: "skip", ico: "·" },
  skip: { cls: "skip", ico: "·" },
  equal: { cls: "equal", ico: "＝" },
};

export function syncActMeta(d: any): { cls: string; ico: string } {
  if (d.category === "equal") return { cls: "equal", ico: "＝" };
  let m = ACT_META[d.action] || { cls: "skip", ico: "·" };
  if ((d.action === "copy_l2r" || d.action === "copy_r2l") &&
      (d.category === "left_newer" || d.category === "right_newer")) {
    m = { cls: "update", ico: "↑" };
  }
  return m;
}

export function dropFileUriToPath(uri: string): string {
  try {
    const u = new URL(uri);
    if (u.protocol !== "file:") return "";
    let p = decodeURIComponent(u.pathname || "");
    if (u.host) return "\\\\" + u.host + p.replace(/\//g, "\\");
    if (/^\/[A-Za-z]:/.test(p)) p = p.slice(1);
    return p.replace(/\//g, "\\");
  } catch {
    return "";
  }
}

export function dropPathsFromEvent(ev: React.DragEvent): string[] {
  const dt = ev.dataTransfer;
  if (!dt) return [];
  let raw = "";
  try { raw = dt.getData("text/uri-list") || dt.getData("text/plain") || ""; } catch { /* ignore */ }
  const out: string[] = [];
  String(raw).split(/\r?\n/).forEach((line) => {
    line = line.trim();
    if (!line || line.startsWith("#")) return;
    const p = /^file:/i.test(line) ? dropFileUriToPath(line) : line;
    if (p && !out.includes(p)) out.push(p);
  });
  return out;
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      return true;
    } catch {
      return false;
    }
  }
}

export function downloadText(filename: string, text: string, mime = "text/plain;charset=utf-8"): void {
  const url = URL.createObjectURL(new Blob([text], { type: mime }));
  const a = document.createElement("a");
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

export function timestampName(prefix: string, ext: string): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return prefix + d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + "_" +
    p(d.getHours()) + p(d.getMinutes()) + p(d.getSeconds()) + ext;
}
