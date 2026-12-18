import { ReactNode, useEffect, useState, createContext, useContext, useCallback, useRef } from "react";
import { X, Loader2, Check } from "lucide-react";

export const cx = (...a: (string | false | null | undefined)[]) => a.filter(Boolean).join(" ");

export function fmtDur(ms: number) {
  const s = Math.round(ms / 1000);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}` : `${m}:${String(r).padStart(2, "0")}`;
}
export const fmtBytes = (b: number) => (b > 1e9 ? `${(b / 1e9).toFixed(2)} GB` : `${(b / 1e6).toFixed(0)} MB`);
export const fmtWhen = (t: number) => new Date(t * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

type BtnProps = { children: ReactNode; onClick?: () => void; variant?: "primary" | "secondary" | "ghost" | "danger"; size?: "sm" | "md" | "lg"; disabled?: boolean; loading?: boolean; className?: string; title?: string; type?: "button" | "submit" };
export function Button({ children, onClick, variant = "secondary", size = "md", disabled, loading, className, title, type = "button" }: BtnProps) {
  const v = {
    primary: "bg-accent text-ink-950 hover:bg-accent-soft font-semibold",
    secondary: "bg-ink-800 text-ink-200 hover:bg-ink-700 border border-ink-700",
    ghost: "text-ink-300 hover:text-white hover:bg-ink-800",
    danger: "bg-red-500/15 text-red-300 hover:bg-red-500/25 border border-red-500/30",
  }[variant];
  const s = { sm: "h-8 px-3 text-xs", md: "h-10 px-4 text-sm", lg: "h-12 px-6 text-base" }[size];
  return (
    <button type={type} title={title} disabled={disabled || loading} onClick={onClick}
      className={cx("inline-flex items-center justify-center gap-2 rounded-lg transition-colors disabled:opacity-40 disabled:cursor-not-allowed focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent", v, s, className)}>
      {loading && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </button>
  );
}

export function Modal({ open, onClose, title, children, wide, footer }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean; footer?: ReactNode }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    if (open) window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-6" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={cx("flex max-h-[90vh] w-full flex-col rounded-2xl border border-ink-700 bg-ink-900 shadow-2xl", wide ? "max-w-4xl" : "max-w-lg")}>
        <div className="flex items-center justify-between border-b border-ink-800 px-6 py-4">
          <h2 className="text-lg font-semibold text-white">{title}</h2>
          <button onClick={onClose} className="rounded-md p-1 text-ink-400 hover:bg-ink-800 hover:text-white"><X className="h-5 w-5" /></button>
        </div>
        <div className="overflow-y-auto px-6 py-5">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t border-ink-800 px-6 py-4">{footer}</div>}
      </div>
    </div>
  );
}

export function Toggle({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <label className="flex cursor-pointer items-start justify-between gap-4 py-2">
      <span><span className="text-sm text-ink-200">{label}</span>{hint && <span className="block text-xs text-ink-400">{hint}</span>}</span>
      <button type="button" role="switch" aria-checked={checked} onClick={() => onChange(!checked)}
        className={cx("relative mt-0.5 h-6 w-11 shrink-0 rounded-full transition-colors", checked ? "bg-accent" : "bg-ink-600")}>
        <span className={cx("absolute top-0.5 h-5 w-5 rounded-full bg-white transition-all", checked ? "left-[22px]" : "left-0.5")} />
      </button>
    </label>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <div className="block space-y-1.5">
      <span className="block text-xs font-medium uppercase tracking-wide text-ink-400">{label}</span>
      <div>{children}</div>
      {hint && <span className="block text-xs text-ink-500">{hint}</span>}
    </div>
  );
}

export const inputCls = "w-full rounded-lg border border-ink-700 bg-ink-850 px-3 py-2 text-sm text-ink-200 placeholder:text-ink-500 focus:border-accent focus:outline-none";

export function Select({ value, onChange, options }: { value: string; onChange: (v: string) => void; options: (string | [string, string])[] }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} className={inputCls}>
      {options.map((o) => { const [v, l] = Array.isArray(o) ? o : [o, o]; return <option key={v} value={v}>{l}</option>; })}
    </select>
  );
}

export function Segmented({ value, onChange, options }: { value: string; onChange: (v: string) => void; options: [string, string][] }) {
  return (
    <div className="inline-flex rounded-lg border border-ink-700 bg-ink-850 p-0.5">
      {options.map(([v, l]) => (
        <button key={v} type="button" onClick={() => onChange(v)}
          className={cx("rounded-md px-3 py-1.5 text-xs font-medium transition-colors", value === v ? "bg-ink-700 text-white" : "text-ink-400 hover:text-ink-200")}>{l}</button>
      ))}
    </div>
  );
}

export function scoreColor(s: number) {
  return s >= 85 ? "text-emerald-300 bg-emerald-500/15 border-emerald-500/30" : s >= 70 ? "text-accent bg-accent/10 border-accent/30" : "text-ink-300 bg-ink-700/50 border-ink-600";
}
export function ScoreBadge({ score, big }: { score: number; big?: boolean }) {
  return <span className={cx("inline-flex items-center rounded-md border font-bold tabular-nums", scoreColor(score), big ? "px-3 py-1 text-2xl" : "px-1.5 py-0.5 text-xs")}>{score}</span>;
}

export function Bar({ value, className }: { value: number; className?: string }) {
  return <div className={cx("h-1.5 w-full overflow-hidden rounded-full bg-ink-700", className)}><div className="h-full rounded-full bg-accent transition-all" style={{ width: `${Math.max(2, Math.min(100, value * 100))}%` }} /></div>;
}

export function Empty({ icon, title, text, action }: { icon: ReactNode; title: string; text: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-ink-700 px-6 py-16 text-center">
      <div className="mb-4 text-ink-500">{icon}</div>
      <h3 className="text-base font-semibold text-ink-200">{title}</h3>
      <p className="mt-1 max-w-sm text-sm text-ink-400">{text}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function PageHeader({ title, sub, right }: { title: string; sub?: string; right?: ReactNode }) {
  return (
    <div className="mb-6 flex items-end justify-between gap-4">
      <div><h1 className="text-2xl font-bold text-white">{title}</h1>{sub && <p className="mt-1 text-sm text-ink-400">{sub}</p>}</div>
      {right}
    </div>
  );
}

// ---------------------------------------------------------------- toasts
type Toast = { id: number; text: string; kind: "ok" | "err" | "info" };
const ToastCtx = createContext<(text: string, kind?: Toast["kind"]) => void>(() => {});
export const useToast = () => useContext(ToastCtx);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const n = useRef(0);
  const push = useCallback((text: string, kind: Toast["kind"] = "ok") => {
    const id = ++n.current;
    setItems((x) => [...x, { id, text, kind }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), kind === "err" ? 7000 : 3500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="fixed bottom-5 right-5 z-[60] flex w-96 flex-col gap-2">
        {items.map((t) => (
          <div key={t.id} className={cx("flex items-start gap-2 rounded-xl border px-4 py-3 text-sm shadow-xl",
            t.kind === "err" ? "border-red-500/40 bg-red-950/90 text-red-200" : t.kind === "info" ? "border-ink-600 bg-ink-800 text-ink-200" : "border-emerald-500/30 bg-emerald-950/90 text-emerald-200")}>
            {t.kind === "ok" && <Check className="mt-0.5 h-4 w-4 shrink-0" />}<span className="whitespace-pre-wrap break-words">{t.text}</span>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export function usePoll(fn: () => void | Promise<void>, ms: number, deps: unknown[] = []) {
  useEffect(() => {
    let alive = true;
    let t: ReturnType<typeof setTimeout>;
    const tick = async () => { try { await fn(); } catch { /* engine may be restarting */ } if (alive) t = setTimeout(tick, ms); };
    tick();
    return () => { alive = false; clearTimeout(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}

export const PLATFORM_LABEL: Record<string, string> = { youtube: "YouTube Shorts", tiktok: "TikTok", instagram: "Instagram Reels", facebook: "Facebook Reels" };
export const PLATFORM_COLOR: Record<string, string> = { youtube: "bg-red-500", tiktok: "bg-cyan-400", instagram: "bg-pink-500", facebook: "bg-blue-500" };

export function PromptDialog({ open, title, label, initial = "", onSubmit, onClose }: { open: boolean; title: string; label: string; initial?: string; onSubmit: (v: string) => void; onClose: () => void }) {
  const [v, setV] = useState(initial);
  useEffect(() => { if (open) setV(initial); }, [open, initial]);
  return (
    <Modal open={open} onClose={onClose} title={title}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!v.trim()} onClick={() => { onSubmit(v.trim()); onClose(); }}>Save</Button></>}>
      <Field label={label}><input autoFocus value={v} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && v.trim()) { onSubmit(v.trim()); onClose(); } }} className={inputCls} /></Field>
    </Modal>
  );
}
