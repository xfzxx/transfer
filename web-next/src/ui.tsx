import React from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Check as CheckIcon, X } from "lucide-react";
import { clsx } from "clsx";
import { useApp } from "./store";

export function Badge({ color = "", dot, children, title }: {
  color?: "" | "blue" | "green" | "orange" | "red" | "purple"; dot?: boolean; children: React.ReactNode; title?: string;
}) {
  return <span title={title} className={clsx("badge", color && `badge-${color}`, dot && "badge-dot")}>{children}</span>;
}

export function Button({ variant = "outline", size = "md", className, children, ...rest }: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "outline" | "primary" | "danger" | "soft" | "danger-soft" | "ghost";
  size?: "md" | "sm" | "xs";
}) {
  return (
    <button
      type="button"
      className={clsx("btn", variant !== "outline" && `btn-${variant}`, size !== "md" && `btn-${size}`, className)}
      {...rest}
    >{children}</button>
  );
}

export function Check({ checked, onChange, label, disabled, radio, className, title }: {
  checked: boolean; onChange: (v: boolean) => void; label?: React.ReactNode; disabled?: boolean;
  radio?: boolean; className?: string; title?: string;
}) {
  return (
    <label className={clsx("chk", radio && "radio", className)} title={title} onClick={(e) => {
      if (disabled) { e.preventDefault(); }
    }}>
      <input type={radio ? "radio" : "checkbox"} checked={checked} disabled={disabled}
        onChange={(e) => onChange(e.target.checked)} />
      {radio ? <span className="box" /> : <span className="box"><CheckIcon size={11} strokeWidth={3.2} /></span>}
      {label !== undefined && <span>{label}</span>}
    </label>
  );
}

export function Switch({ checked, onChange, label, disabled }: {
  checked: boolean; onChange: (v: boolean) => void; label?: React.ReactNode; disabled?: boolean;
}) {
  return (
    <label className="switch" title={typeof label === "string" ? label : undefined}>
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="track" />
      {label !== undefined && <span>{label}</span>}
    </label>
  );
}

export function Segmented<T extends string>({ value, options, onChange, className }: {
  value: T; options: { value: T; label: React.ReactNode; dot?: boolean; icon?: React.ReactNode }[];
  onChange: (v: T) => void; className?: string;
}) {
  return (
    <div className={clsx("seg", className)} role="tablist">
      {options.map((o) => (
        <button key={o.value} type="button" role="tab" aria-selected={value === o.value}
          className={clsx(value === o.value && "is-on")} onClick={() => onChange(o.value)}>
          {o.icon}{o.label}{o.dot && <span className="dirty-dot" />}
        </button>
      ))}
    </div>
  );
}

export function Modal({ open, onOpenChange, title, children, footer, size = "md", contentClassName }: {
  open: boolean; onOpenChange: (v: boolean) => void; title: React.ReactNode;
  children: React.ReactNode; footer?: React.ReactNode; size?: "sm" | "md" | "lg"; contentClassName?: string;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="dlg-overlay" />
        <Dialog.Content className={clsx("dlg-content", size !== "md" && size, contentClassName)}
          onOpenAutoFocus={(e) => e.preventDefault()} aria-describedby={undefined}>
          <div className="dlg-head">
            <Dialog.Title className="dlg-title" style={{ margin: 0 }}>{title}</Dialog.Title>
            <Dialog.Close asChild>
              <button className="icon-btn" aria-label="关闭"><X size={15} /></button>
            </Dialog.Close>
          </div>
          <div className="dlg-body">{children}</div>
          {footer && <div className="dlg-foot">{footer}</div>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function NoticeBar() {
  const notice = useApp((s) => s.notice);
  const setNotice = useApp((s) => s.setNotice);
  if (!notice) return null;
  const kind = /warn/i.test(notice.kind) ? "warning" : /err/i.test(notice.kind) ? "error" : "info";
  return (
    <div className={clsx("notice", kind)}>
      <span className="grow">{notice.text}</span>
      <button className="btn btn-xs btn-ghost" onClick={() => setNotice(null)}>知道了</button>
    </div>
  );
}

export function ToastHost() {
  const toasts = useApp((s) => s.toasts);
  return (
    <div className="toast-host" aria-live="polite">
      {toasts.map((t) => <div key={t.id} className={clsx("toast", t.kind === "err" && "err")}>{t.text}</div>)}
    </div>
  );
}

export function AskHost() {
  const ask = useApp((s) => s.ask);
  const resolveAsk = useApp((s) => s.resolveAsk);
  const [text, setText] = React.useState("");
  React.useEffect(() => {
    if (ask?.kind === "text") setText(ask.initial || "");
  }, [ask]);
  if (!ask) return null;
  const isText = ask.kind === "text";
  const submit = () => resolveAsk(isText ? text : true);
  return (
    <Modal open onOpenChange={(v) => { if (!v) resolveAsk(isText ? null : false); }}
      title={ask.title} size="sm"
      footer={isText ? (
        <>
          <Button onClick={() => resolveAsk(null)}>取消</Button>
          <Button variant="primary" onClick={submit}>确定</Button>
        </>
      ) : (
        <>
          <Button onClick={() => resolveAsk(false)}>取消</Button>
          <Button variant={ask.danger ? "danger" : "primary"} onClick={() => resolveAsk(true)}>
            {ask.confirmText || "确定"}
          </Button>
        </>
      )}>
      {ask.message && <p style={{ whiteSpace: "pre-wrap", margin: "0 0 10px", color: "var(--text-1)", lineHeight: 1.6 }}>{ask.message}</p>}
      {isText && (
        <input autoFocus className="input" value={text} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") { e.preventDefault(); submit(); }
            if (e.key === "Escape") { e.preventDefault(); resolveAsk(null); }
          }} />
      )}
    </Modal>
  );
}

/** 后端 messages 里 needs_answer 的弹框（askyesno / askokcancel / askretrycancel…） */
export function BackendDialogHost() {
  const messages = useApp((s) => s.snapshot?.messages) || [];
  const busy = useApp((s) => s.dialogBusyId);
  const pending = messages.find((m) => m.needs_answer && m.answer === null);
  const labels: Record<string, [string, string]> = {
    askyesno: ["是", "否"], askquestion: ["是", "否"], askokcancel: ["确定", "取消"], askretrycancel: ["重试", "取消"],
  };
  if (!pending) return null;
  const [yes, no] = labels[pending.kind || ""] || ["确定", "取消"];
  const answer = (v: boolean) => {
    if (busy === pending.id) return;
    import("./store").then((m) => m.answerDialog(pending.id, v));
  };
  return (
    <Modal open onOpenChange={() => { /* 不允许 Esc/遮罩静默关闭：后端正在等答复 */ }}
      title={pending.title || "请确认"} size="sm"
      footer={<>
        <Button disabled={busy === pending.id} onClick={() => answer(false)}>{no}</Button>
        <Button variant="primary" disabled={busy === pending.id} onClick={() => answer(true)}>{yes}</Button>
      </>}>
      <p style={{ whiteSpace: "pre-wrap", margin: 0, lineHeight: 1.6 }}>{pending.message || ""}</p>
    </Modal>
  );
}

export function ProgressBar({ pct, indet, ok }: { pct: number; indet?: boolean; ok?: boolean }) {
  return (
    <div className={clsx("progress", ok && "ok", indet && "indet")}>
      <i style={{ width: `${Math.max(0, Math.min(100, pct))}%` }} />
    </div>
  );
}
