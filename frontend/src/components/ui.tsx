import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, Inbox, Loader2, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { cx } from "@/lib/format";

export function Card({ className, children, title, action }: { className?: string; children: ReactNode; title?: ReactNode; action?: ReactNode }) {
  return (
    <section className={cx("rounded-xl border border-border bg-card p-4 shadow-sm", className)}>
      {(title || action) && (
        <div className="mb-3 flex items-center justify-between gap-2">
          {title && <h3 className="text-ui-md font-semibold">{title}</h3>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function PageHeader({ title, subtitle, right }: { title: string; subtitle?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-ui-2xl font-bold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-ui-base text-muted-foreground">{subtitle}</p>}
      </div>
      {right && <div className="flex flex-wrap items-center gap-2">{right}</div>}
    </div>
  );
}

type Variant = "primary" | "secondary" | "ghost" | "danger" | "success";
export function Button({ variant = "secondary", busy, className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean }) {
  const v: Record<Variant, string> = {
    primary: "bg-primary text-primary-foreground hover:brightness-110",
    secondary: "bg-muted text-foreground hover:bg-accent border border-border",
    ghost: "hover:bg-muted text-foreground",
    danger: "bg-destructive text-white hover:brightness-110",
    success: "bg-success text-white hover:brightness-110",
  };
  return (
    <button {...rest} disabled={rest.disabled || busy}
      className={cx("inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-ui-base font-medium transition disabled:cursor-not-allowed disabled:opacity-50", v[variant], className)}>
      {busy && <Loader2 size={14} className="animate-spin" />}
      {children}
    </button>
  );
}

export type Tone = "neutral" | "primary" | "success" | "warning" | "danger" | "info";
export function Badge({ tone = "neutral", children, className, title }: { tone?: Tone; children: ReactNode; className?: string; title?: string }) {
  const t: Record<Tone, string> = {
    neutral: "bg-muted text-muted-foreground border-border",
    primary: "bg-primary/15 text-primary border-primary/30",
    success: "bg-success/15 text-success border-success/30",
    warning: "bg-warning/15 text-warning border-warning/30",
    danger: "bg-destructive/15 text-destructive border-destructive/30",
    info: "bg-info/15 text-info border-info/30",
  };
  return <span title={title} className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-ui-xs font-semibold", t[tone], className)}>{children}</span>;
}

export function Stat({ label, value, hint, tone = "neutral", icon }: { label: string; value: ReactNode; hint?: ReactNode; tone?: Tone; icon?: ReactNode }) {
  const bar: Record<Tone, string> = { neutral: "bg-border", primary: "bg-primary", success: "bg-success", warning: "bg-warning", danger: "bg-destructive", info: "bg-info" };
  return (
    <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, ease: "easeOut" }}
      className="relative overflow-hidden rounded-xl border border-border bg-card p-4">
      <div className={cx("absolute inset-x-0 top-0 h-0.5", bar[tone])} />
      <div className="flex items-center justify-between text-ui-sm text-muted-foreground">{label}{icon}</div>
      <div className="mt-1 text-ui-xl font-bold tabular">{value}</div>
      {hint && <div className="mt-0.5 text-ui-xs text-muted-foreground">{hint}</div>}
    </motion.div>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: ReactNode }) {
  return (
    <label className="block text-ui-sm">
      <span className="mb-1 block font-medium text-muted-foreground">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-ui-xs text-muted-foreground">{hint}</span>}
    </label>
  );
}

export const compactCls = "rounded-lg border border-border bg-background px-2.5 py-1.5 text-ui-base outline-none focus:border-primary";
export const inputCls = `w-full ${compactCls}`;

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-border p-8 text-center text-muted-foreground">
      <Inbox size={22} />
      <div className="text-ui-md font-medium text-foreground">{title}</div>
      {children && <div className="text-ui-sm">{children}</div>}
    </div>
  );
}

export function Skeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-2" aria-busy="true" aria-label="loading">
      {Array.from({ length: rows }).map((_, i) => <div key={i} className="h-9 animate-pulse rounded-lg bg-muted" />)}
    </div>
  );
}

export function ErrorNote({ error, onRetry }: { error: Error | null; onRetry?: () => void }) {
  if (!error) return null;
  return (
    <div role="alert" className="flex items-start gap-2 rounded-xl border border-destructive/40 bg-destructive/10 p-3 text-ui-base">
      <AlertTriangle size={16} className="mt-0.5 shrink-0 text-destructive" />
      <div className="flex-1">{error.message}</div>
      {onRetry && <Button variant="ghost" onClick={onRetry}>Retry</Button>}
    </div>
  );
}

export function Modal({ open, title, onClose, children, wide }: { open: boolean; title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return;
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => { window.removeEventListener("keydown", k); };
  }, [open, onClose]);
  return (
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={onClose}>
          <motion.div role="dialog" aria-label={title} onMouseDown={(e) => e.stopPropagation()}
            initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 8 }}
            transition={{ type: "spring", stiffness: 260, damping: 26 }}
            className={cx("max-h-[88vh] w-full overflow-auto rounded-xl border border-border bg-card p-5 shadow-2xl", wide ? "max-w-3xl" : "max-w-lg")}>
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-ui-lg font-semibold">{title}</h2>
              <button aria-label="Close" onClick={onClose} className="rounded p-1 hover:bg-muted"><X size={16} /></button>
            </div>
            {children}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

// ---------------------------------------------------------------- toasts
interface Toast { id: number; text: string; tone: Tone }
const ToastCtx = createContext<(text: string, tone?: Tone) => void>(() => {});
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((text: string, tone: Tone = "success") => {
    const id = Date.now() + Math.random();
    setItems((xs) => [...xs, { id, text, tone }]);
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-96 max-w-[92vw] flex-col gap-2">
        <AnimatePresence>
          {items.map((t) => (
            <motion.div key={t.id} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}
              className={cx("pointer-events-auto rounded-lg border px-3 py-2 text-ui-base shadow-lg bg-card",
                t.tone === "danger" ? "border-destructive/50" : t.tone === "warning" ? "border-warning/50" : "border-success/50")}>
              {t.text}
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);

export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: { key: T; label: ReactNode }[] }) {
  return (
    <div role="tablist" className="inline-flex rounded-lg border border-border bg-muted p-0.5">
      {items.map((i) => (
        <button key={i.key} role="tab" aria-selected={value === i.key} onClick={() => onChange(i.key)}
          className={cx("rounded-md px-3 py-1 text-ui-sm font-medium transition", value === i.key ? "bg-card text-foreground shadow" : "text-muted-foreground hover:text-foreground")}>
          {i.label}
        </button>
      ))}
    </div>
  );
}
