import React from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  syncActMeta, syncCatColor, syncPairLabel, fmtBytes, fmtEpoch, SYNC_CAT_LABELS, SYNC_STATUS_CN,
} from "../utils";
import { thumbUrl } from "../api";

export type PlanSort = { key: "name" | "left" | "right" | "status"; dir: 1 | -1 };

type Props = {
  rows: any[];
  pairs: any[];
  sort: PlanSort;
  collapsed: Set<string>;
  diffOnly: boolean;
  search: string;
  running: boolean;
  currentRel: string;
  canEdit: boolean;
  onToggle: (key: string) => void;
  onConflictChoice: (row: any, choice: string) => void;
  onRowContextMenu: (ev: React.MouseEvent, row: any) => void;
};

type DirNode = {
  type: "pair" | "dir"; id: string; name: string; path: string;
  children: Map<string, DirNode>; files: any[];
  stats: { count: number; diff: number; conflict: number; delete: number };
};
type Flat =
  | { type: "pair"; key: string; node: DirNode; depth: number }
  | { type: "dir"; key: string; node: DirNode; depth: number }
  | { type: "file"; row: any; depth: number; key: string };

function finalize(node: DirNode) {
  const st = { count: 0, diff: 0, conflict: 0, delete: 0 };
  node.files.forEach((d) => {
    st.count += 1;
    if (d.category !== "equal") st.diff += 1;
    if (d.category === "conflict" || d.category === "time_unknown") st.conflict += 1;
    if (d.action === "delete_l" || d.action === "delete_r") st.delete += 1;
  });
  node.children.forEach((ch) => {
    const c = finalize(ch);
    st.count += c.count; st.diff += c.diff; st.conflict += c.conflict; st.delete += c.delete;
  });
  node.stats = st;
  return st;
}

function sortFiles(files: any[], key: string, dir: number) {
  files.sort((a, b) => {
    let va: any; let vb: any;
    if (key === "name") {
      va = (a.rel || "").toLowerCase(); vb = (b.rel || "").toLowerCase();
      return (va < vb ? -1 : va > vb ? 1 : 0) * dir;
    }
    if (key === "left" || key === "right") {
      va = key === "left" ? a.l_size : a.r_size;
      vb = key === "left" ? b.l_size : b.r_size;
      va = va === null || va === undefined ? -1 : Number(va);
      vb = vb === null || vb === undefined ? -1 : Number(vb);
      return (va - vb) * dir;
    }
    if (key === "status") {
      va = a.category_label || a.category || ""; vb = b.category_label || b.category || "";
      return String(va).localeCompare(String(vb), "zh") * dir;
    }
    return 0;
  });
}

function dirStatsText(st: DirNode["stats"]): string {
  const parts = [st.diff + " 项不同", st.count + " 项"];
  if (st.conflict) parts.push(st.conflict + " 冲突");
  if (st.delete) parts.push(st.delete + " 删除");
  return parts.join("，");
}

const GRID = "minmax(260px, 2.3fr) minmax(110px, 0.9fr) 150px minmax(110px, 0.9fr) minmax(170px, 1.25fr)";

/** 同步计划树形表：独立 chunk + 虚拟滚动（5000+ 行不卡）。 */
export default function PlanTreeTable(props: Props) {
  const { rows, pairs, sort, collapsed, diffOnly, search, running, currentRel, canEdit } = props;
  const parentRef = React.useRef<HTMLDivElement>(null);

  const flat = React.useMemo<Flat[]>(() => {
    const q = search.trim().toLowerCase();
    let src = rows;
    if (diffOnly) src = src.filter((d) => d.category !== "equal");
    if (q) src = src.filter((d) => String(d.rel || "").toLowerCase().includes(q));

    const roots = new Map<string, DirNode>();
    src.forEach((d) => {
      const pid = d.pair_id || "";
      if (!roots.has(pid)) {
        roots.set(pid, { type: "pair", id: pid, name: "", path: "", children: new Map(), files: [], stats: { count: 0, diff: 0, conflict: 0, delete: 0 } });
      }
      let node = roots.get(pid)!;
      const parts = String(d.rel || "").split("/");
      for (let i = 0; i < parts.length - 1; i += 1) {
        const nm = parts[i];
        if (!node.children.has(nm)) {
          node.children.set(nm, {
            type: "dir", id: pid, name: nm, path: parts.slice(0, i + 1).join("/"),
            children: new Map(), files: [], stats: { count: 0, diff: 0, conflict: 0, delete: 0 },
          });
        }
        node = node.children.get(nm)!;
      }
      node.files.push(d);
    });

    const out: Flat[] = [];
    const flatten = (node: DirNode, depth: number, pid: string) => {
      const dirs = Array.from(node.children.values()).sort((a, b) => a.name.localeCompare(b.name, "zh"));
      const files = node.files.slice();
      sortFiles(files, sort.key, sort.dir);
      dirs.forEach((d) => {
        const key = pid + ":" + d.path;
        out.push({ type: "dir", key, node: d, depth });
        if (!collapsed.has(key)) flatten(d, depth + 1, pid);
      });
      files.forEach((f, idx) => out.push({ type: "file", row: f, depth, key: pid + ":" + (f.rel || "") + ":" + idx }));
    };

    Array.from(roots.values())
      .sort((a, b) => pairs.findIndex((p) => p.id === a.id) - pairs.findIndex((p) => p.id === b.id))
      .forEach((root) => {
        finalize(root);
        const pid = root.id;
        const showPairRow = pairs.length > 1 || roots.size > 1;
        if (showPairRow) {
          const key = "pair:" + pid;
          out.push({ type: "pair", key, node: root, depth: 0 });
          if (!collapsed.has(key)) flatten(root, 1, pid);
        } else {
          flatten(root, 0, pid);
        }
      });
    return out;
  }, [rows, pairs, sort, collapsed, diffOnly, search]);

  const virtualizer = useVirtualizer({
    count: flat.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 36,
    overscan: 14,
  });

  const dirRow = (key: string, label: string, stats: DirNode["stats"], depth: number, cls: string) => {
    const collapsedNow = collapsed.has(key);
    return (
      <div className={"ffs-grid-row ffs-dir-row " + cls} style={{ gridTemplateColumns: "1fr", cursor: "pointer" }}
        onClick={() => props.onToggle(key)} title={label}>
        <div className="ffs-dir-cell" style={{ paddingLeft: depth * 16 + 8 }}>
          <span className="ffs-dir-arrow">{collapsedNow ? "▸" : "▾"}</span>
          <span className="ffs-dir-name">{label}</span>
          <span className="ffs-dir-count">{dirStatsText(stats)}</span>
          {stats.conflict > 0 && <span className="ffs-action-badge conflict">冲突 {stats.conflict}</span>}
          {stats.delete > 0 && <span className="ffs-action-badge delete">删除 {stats.delete}</span>}
        </div>
      </div>
    );
  };

  const sideCell = (size: any, mtime: any) => {
    if (size === null || size === undefined) return <span className="muted">—</span>;
    return (
      <div>
        <div style={{ fontVariantNumeric: "tabular-nums" }}>{fmtBytes(size)}</div>
        <div className="date">{fmtEpoch(mtime)}</div>
      </div>
    );
  };

  return (
    <div>
      <div className="ffs-plan-head" style={{ display: "grid", gridTemplateColumns: GRID, gap: 0 }}>
        <div>名称</div><div>左侧</div><div>动作</div><div>右侧</div><div>状态 / 说明</div>
      </div>
      <div ref={parentRef} className="ffs-table-wrap" style={{ height: 430, overflow: "auto", position: "relative" }}>
        {flat.length === 0 && (
          <div style={{ padding: 22, textAlign: "center", color: "var(--text-2)" }}>当前筛选条件下没有条目。</div>
        )}
        <div style={{ height: virtualizer.getTotalSize(), position: "relative", width: "100%" }}>
          {virtualizer.getVirtualItems().map((vi) => {
            const item = flat[vi.index];
            let inner: React.ReactNode;
            if (item.type === "pair") {
              inner = dirRow(item.key, syncPairLabel(item.node.id, pairs), item.node.stats, item.depth, "ffs-pair-row");
            } else if (item.type === "dir") {
              inner = dirRow(item.key, item.node.name, item.node.stats, item.depth, "");
            } else {
              const d = item.row;
              const meta = syncActMeta(d);
              const isCur = running && d.status !== "done" && d.status !== "failed" && currentRel && currentRel === d.rel;
              let stText = "";
              if (d.status && d.status !== "pending") {
                stText = running && currentRel === d.rel && !["done", "failed", "skipped"].includes(d.status) ? "running" : d.status;
              } else if (running && currentRel === d.rel) stText = "running";
              const side: "left" | "right" = (d.l_size !== null && d.l_size !== undefined) ? "left" : "right";
              const isImg = /\.(jpe?g|png|bmp|gif|webp|tiff?)$/i.test(d.rel || "");
              const badge = !d.can_resolve && (d.action_label || d.action || "");
              inner = (
                <>
                  <div className="ffs-name-cell" style={{ paddingLeft: item.depth * 16 + 8 }}>
                    {isImg && (
                      <img className="ffs-thumb" alt="" loading="lazy" src={thumbUrl(d.pair_id || "", side, d.rel || "")}
                        onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = "none"; }} />
                    )}
                    <span className={"ffs-file-icon ffs-ico-" + meta.cls}>{meta.ico}</span>
                    <span className="ffs-rel" title={d.rel || ""}>{String(d.rel || "").split("/").pop()}</span>
                  </div>
                  <div className="ffs-side-cell">{sideCell(d.l_size, d.l_mtime)}</div>
                  <div>
                    {d.can_resolve ? (
                      <select className="select" style={{ height: 26, fontSize: 11.5, padding: "0 22px 0 6px" }} value={d.choice || ""} disabled={!canEdit}
                        onChange={(e) => { const v = e.target.value; if (v) props.onConflictChoice(d, v); }}>
                        <option value="">选择处理…</option>
                        <option value="l2r">左→右</option>
                        <option value="r2l">右→左</option>
                        {d.l_exists && d.r_exists && <option value="both">保留两份</option>}
                        <option value="skip">跳过</option>
                      </select>
                    ) : <span className={"ffs-action-badge ffs-act-" + meta.cls}>{badge}</span>}
                  </div>
                  <div className="ffs-side-cell">{sideCell(d.r_size, d.r_mtime)}</div>
                  <div className="ffs-status-cell">
                    {stText && <span className={"ffs-row-status st-" + stText} style={{ marginRight: 5 }}>{SYNC_STATUS_CN[stText] || stText}</span>}
                    <span>{d.category_label || SYNC_CAT_LABELS[d.category] || d.category || ""}</span>
                    {(d.error || d.reason) && <div style={{ fontSize: 10.5, color: "var(--text-3)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{d.error || d.reason}</div>}
                  </div>
                </>
              );
              const rowEl = (
                <div className={"ffs-grid-row ffs-file-row sync-row-" + (d.category || "") + (isCur ? " is-current" : "")}
                  key={item.key} data-rel={d.rel}
                  style={{ gridTemplateColumns: GRID }} title={d.error || undefined}
                  onContextMenu={(ev) => props.onRowContextMenu(ev, d)}>
                  {inner}
                </div>
              );
              return (
                <div key={item.key} style={{ position: "absolute", top: 0, left: 0, right: 0, height: vi.size, transform: `translateY(${vi.start}px)` }}>
                  {rowEl}
                </div>
              );
            }
            return (
              <div key={item.key} style={{ position: "absolute", top: 0, left: 0, right: 0, height: vi.size, transform: `translateY(${vi.start}px)` }}>
                {inner}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
