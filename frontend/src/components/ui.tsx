"use client";

// Design-system primitives shared by every page.

import { AnimatePresence, motion } from "framer-motion";
import {
  Bot,
  ChartLine,
  CircleAlert,
  CircleCheck,
  Crown,
  FileText,
  Info,
  Languages,
  LoaderCircle,
  Scale,
  Settings2,
  TriangleAlert,
  User,
  Users,
  X,
  type LucideIcon,
} from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";
import { agentColor, agentLabel, statusTone, type Tone } from "@/lib/agents";
import { titleCase } from "@/lib/format";
import type { Basis } from "@/lib/types";
import { useT } from "@/lib/i18n";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

const TONE_TEXT: Record<Tone, string> = {
  ok: "text-ok",
  warn: "text-warn",
  bad: "text-bad",
  info: "text-cyan",
  muted: "text-muted",
  accent: "text-accent",
};
const TONE_CHIP: Record<Tone, string> = {
  ok: "bg-ok/10 text-ok border-ok/25",
  warn: "bg-warn/10 text-warn border-warn/25",
  bad: "bg-bad/10 text-bad border-bad/25",
  info: "bg-cyan/10 text-cyan border-cyan/25",
  muted: "bg-white/5 text-muted border-line",
  accent: "bg-accent/10 text-accent border-accent/25",
};
const TONE_DOT: Record<Tone, string> = {
  ok: "bg-ok",
  warn: "bg-warn",
  bad: "bg-bad",
  info: "bg-cyan",
  muted: "bg-muted",
  accent: "bg-accent",
};

// ---------------------------------------------------------------- buttons
interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
  loading?: boolean;
  /** When set, the button is disabled and this text explains why (tooltip + aria). */
  unavailable?: string;
  icon?: ReactNode;
}

export function Button({
  variant = "secondary",
  size = "md",
  loading,
  unavailable,
  icon,
  children,
  className,
  disabled,
  ...rest
}: ButtonProps) {
  const { t } = useT();
  const styles = {
    primary:
      "bg-gradient-to-b from-accent to-accent2 text-white shadow-[0_6px_20px_-8px_rgb(124_140_255/0.8)] hover:brightness-110",
    secondary: "bg-white/5 text-fg border border-line hover:bg-white/10 hover:border-line2",
    ghost: "text-soft hover:text-fg hover:bg-white/5",
    danger: "bg-bad/10 text-bad border border-bad/30 hover:bg-bad/20",
  }[variant];
  const off = disabled || loading || Boolean(unavailable);
  return (
    <button
      {...rest}
      disabled={off}
      title={t(unavailable ?? rest.title)}
      aria-disabled={off}
      className={cx(
        "inline-flex items-center justify-center gap-2 rounded-[10px] font-medium transition-all select-none whitespace-nowrap",
        size === "sm" ? "h-8 px-3 text-[12.5px]" : "h-10 px-4 text-sm",
        styles,
        off && "opacity-45 hover:brightness-100 hover:bg-inherit",
        className,
      )}
    >
      {loading ? <LoaderCircle className="size-4 animate-spin" /> : icon}
      {children}
    </button>
  );
}

// ---------------------------------------------------------------- layout
export function PageHeader({ title, description, actions }: { title: string; description?: string; actions?: ReactNode }) {
  const { t } = useT();
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-[26px] font-semibold tracking-tight text-fg">{t(title)}</h1>
        {description && <p className="mt-1 max-w-3xl text-sm text-muted">{t(description)}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({ children, className, glow }: { children: ReactNode; className?: string; glow?: boolean }) {
  return <section className={cx("card", glow && "shadow-glow", className)}>{children}</section>;
}

export function CardHeader({ title, subtitle, action }: { title: ReactNode; subtitle?: ReactNode; action?: ReactNode }) {
  const { t } = useT();
  return (
    <header className="flex items-start justify-between gap-3 border-b border-line/70 px-5 py-4">
      <div className="min-w-0">
        <h2 className="text-[15px] font-semibold text-fg">{t(title)}</h2>
        {subtitle && <p className="mt-0.5 text-xs text-muted">{t(subtitle)}</p>}
      </div>
      {action}
    </header>
  );
}

export function Stat({
  label,
  value,
  sub,
  icon,
  tone = "accent",
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  tone?: Tone;
}) {
  const { t } = useT();
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between">
        <span className="label">{t(label)}</span>
        {icon && <span className={cx("opacity-80", TONE_TEXT[tone])}>{icon}</span>}
      </div>
      <div className="num mt-3 text-[28px] font-semibold leading-none tracking-tight text-fg">{t(value)}</div>
      {sub && <div className="mt-2 text-xs text-muted">{t(sub)}</div>}
    </Card>
  );
}

// ---------------------------------------------------------------- status
/** Arabic / English switch. The choice is remembered in this browser. */
export function LanguageToggle({ className }: { className?: string }) {
  const { lang, setLang } = useT();
  const next = lang === "ar" ? "en" : "ar";
  return (
    <button
      type="button"
      onClick={() => setLang(next)}
      aria-label={lang === "ar" ? "Switch to English" : "التبديل إلى العربية"}
      title={lang === "ar" ? "Switch to English" : "التبديل إلى العربية"}
      className={cx(
        "inline-flex h-8 items-center gap-1.5 rounded-[10px] border border-line bg-white/5 px-2.5 text-[12.5px] font-medium text-soft hover:border-line2 hover:text-fg",
        className,
      )}
    >
      <Languages className="size-3.5" />
      <span lang={next}>{next === "ar" ? "العربية" : "English"}</span>
    </button>
  );
}

export function Badge({ tone = "muted", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  const { t } = useT();
  return (
    <span
      title={t(title)}
      className={cx(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium leading-4 whitespace-nowrap",
        TONE_CHIP[tone],
      )}
    >
      {t(children)}
    </span>
  );
}

export function StatusPill({ status }: { status: string }) {
  const { t } = useT();
  const tone = statusTone(status);
  const live = status === "running" || status === "processing";
  return (
    <span
      className={cx(
        "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium leading-4 whitespace-nowrap",
        TONE_CHIP[tone],
      )}
    >
      <span className={cx("size-1.5 rounded-full", TONE_DOT[tone], live && "live-dot")} />
      {t(titleCase(status))}
    </span>
  );
}

export function DemoBadge() {
  const { t } = useT();
  return (
    <Badge tone="warn" title={t("Odoo is in demo mode: these records are fictional sample data, not your company's.")}>
      {t("DEMO DATA")}
    </Badge>
  );
}

const BASIS: Record<Basis, { label: string; tone: Tone; hint: string }> = {
  verified_document: { label: "Verified · document", tone: "ok", hint: "Backed by a document passage the agent retrieved." },
  system_data: { label: "System data", tone: "info", hint: "Returned by a company-system tool during the task." },
  assumption: { label: "Assumption", tone: "warn", hint: "The agent's reasoning or estimate; not verified." },
};

export function BasisBadge({ basis }: { basis: Basis }) {
  const { t } = useT();
  const b = BASIS[basis] ?? BASIS.assumption;
  return (
    <Badge tone={b.tone} title={b.hint}>
      {t(b.label)}
    </Badge>
  );
}

// One icon per agent: first letters do not work in Arabic, where most names start with "ال" or "وكيل".
const AGENT_ICONS: Record<string, LucideIcon> = {
  user: User,
  ceo: Crown,
  finance: ChartLine,
  hr: Users,
  legal: Scale,
  documents: FileText,
  operations: Settings2,
  system: Bot,
};

export function AgentIcon({ agent, size }: { agent: string; size: number }) {
  const Icon = AGENT_ICONS[agent] ?? Bot;
  return <Icon size={size} strokeWidth={2} aria-hidden />;
}

export function AgentAvatar({ agent, size = 32, active }: { agent: string; size?: number; active?: boolean }) {
  const color = agentColor(agent);
  return (
    <span
      className={cx("relative inline-flex shrink-0 items-center justify-center rounded-xl font-semibold")}
      style={{
        width: size,
        height: size,
        fontSize: size * 0.4,
        color,
        background: `linear-gradient(140deg, ${color}33, ${color}12)`,
        border: `1px solid ${color}55`,
        boxShadow: active ? `0 0 18px -2px ${color}aa` : undefined,
      }}
      aria-hidden
    >
      <AgentIcon agent={agent} size={Math.round(size * 0.5)} />
      {active && <span className="live-dot absolute -end-0.5 -top-0.5 size-2 rounded-full bg-ok" />}
    </span>
  );
}

export function AgentChip({ agent }: { agent: string }) {
  const { t } = useT();
  const color = agentColor(agent);
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium leading-4 whitespace-nowrap"
      style={{ color, borderColor: `${color}44`, background: `${color}14` }}
    >
      <span className="size-1.5 rounded-full" style={{ background: color }} />
      {t(agentLabel(agent))}
    </span>
  );
}

// ---------------------------------------------------------------- feedback
export function Spinner({ className }: { className?: string }) {
  return <LoaderCircle className={cx("size-4 animate-spin text-muted", className)} />;
}

export function Loading({ label = "Loading…", className }: { label?: string; className?: string }) {
  const { t } = useT();
  return (
    <div className={cx("flex items-center justify-center gap-2 py-12 text-sm text-muted", className)}>
      <Spinner /> {t(label)}
    </div>
  );
}

export function Empty({ icon, title, body, action }: { icon?: ReactNode; title: string; body?: ReactNode; action?: ReactNode }) {
  const { t } = useT();
  return (
    <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
      {icon && <div className="mb-3 text-muted">{icon}</div>}
      <p className="text-sm font-medium text-soft">{t(title)}</p>
      {body && <p className="mt-1 max-w-md text-xs leading-relaxed text-muted">{t(body)}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Notice({
  tone = "info",
  title,
  children,
  action,
}: {
  tone?: "info" | "warn" | "bad" | "ok";
  title?: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  const { t } = useT();
  const Icon = tone === "warn" ? TriangleAlert : tone === "bad" ? CircleAlert : tone === "ok" ? CircleCheck : Info;
  return (
    <div className={cx("flex items-start gap-3 rounded-xl border px-4 py-3 text-[13px]", TONE_CHIP[tone])} role={tone === "bad" ? "alert" : "status"}>
      <Icon className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1 text-soft">
        {title && <p className={cx("font-semibold", TONE_TEXT[tone])}>{title}</p>}
        {children && <div className="leading-relaxed">{t(children)}</div>}
      </div>
      {action}
    </div>
  );
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const { t } = useT();
  return (
    <Notice tone="bad" title={t("Could not load")} action={onRetry && <Button size="sm" onClick={onRetry}>{t("Retry")}</Button>}>
      {t(message)}
    </Notice>
  );
}

// ---------------------------------------------------------------- overlays
function useEscape(onClose: () => void, open: boolean) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
}

export function Modal({
  open,
  onClose,
  title,
  children,
  footer,
  wide,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}) {
  const { t } = useT();
  useEscape(onClose, open);
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 p-4 backdrop-blur-sm"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onMouseDown={(e) => e.target === e.currentTarget && onClose()}
        >
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label={title}
            className={cx("card flex max-h-[88vh] w-full flex-col bg-panel", wide ? "max-w-3xl" : "max-w-lg")}
            initial={{ opacity: 0, y: 14, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.98 }}
            transition={{ duration: 0.18 }}
          >
            <header className="flex items-center justify-between border-b border-line px-5 py-4">
              <h2 className="text-[15px] font-semibold">{title}</h2>
              <button onClick={onClose} aria-label={t("Close")} className="rounded-lg p-1 text-muted hover:bg-white/5 hover:text-fg">
                <X className="size-4" />
              </button>
            </header>
            <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
            {footer && <footer className="flex justify-end gap-2 border-t border-line px-5 py-3">{footer}</footer>}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export function Drawer({
  open,
  onClose,
  title,
  subtitle,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
}) {
  const { t, dir } = useT();
  useEscape(onClose, open);
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-40 bg-black/55 backdrop-blur-[2px]"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onMouseDown={(e) => e.target === e.currentTarget && onClose()}
        >
          <motion.aside
            role="dialog"
            aria-modal="true"
            className="absolute inset-y-0 end-0 flex w-full max-w-[640px] flex-col border-s border-line bg-panel shadow-2xl"
            initial={{ x: dir === "rtl" ? -40 : 40, opacity: 0 }}
            animate={{ x: 0, opacity: 1 }}
            exit={{ x: dir === "rtl" ? -40 : 40, opacity: 0 }}
            transition={{ duration: 0.2 }}
          >
            <header className="flex items-start justify-between gap-3 border-b border-line px-6 py-4">
              <div className="min-w-0">
                <h2 className="text-base font-semibold">{t(title)}</h2>
                {subtitle && <div className="mt-1 text-xs text-muted">{t(subtitle)}</div>}
              </div>
              <button onClick={onClose} aria-label={t("Close")} className="rounded-lg p-1 text-muted hover:bg-white/5 hover:text-fg">
                <X className="size-4" />
              </button>
            </header>
            <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">{children}</div>
          </motion.aside>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export function Tabs<T extends string>({
  value,
  onChange,
  tabs,
}: {
  value: T;
  onChange: (v: T) => void;
  tabs: { id: T; label: string; count?: number }[];
}) {
  const { t } = useT();
  return (
    <div role="tablist" className="inline-flex flex-wrap gap-1 rounded-xl border border-line bg-black/20 p-1">
      {tabs.map((row) => (
        <button
          key={row.id}
          role="tab"
          aria-selected={value === row.id}
          onClick={() => onChange(row.id)}
          className={cx(
            "rounded-lg px-3 py-1.5 text-[12.5px] font-medium transition-colors",
            value === row.id ? "bg-accent/15 text-fg shadow-[inset_0_0_0_1px_rgb(124_140_255/0.35)]" : "text-muted hover:text-fg",
          )}
        >
          {t(row.label)}
          {row.count !== undefined && <span className="num ms-1.5 text-muted">{row.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  const { t } = useT();
  return (
    <label className="block">
      <span className="label mb-1.5 block">{t(label)}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-muted">{t(hint)}</span>}
    </label>
  );
}

export function KV({ k, children }: { k: string; children: ReactNode }) {
  const { t } = useT();
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line/50 py-2 text-[13px] last:border-0">
      <span className="shrink-0 text-muted">{t(k)}</span>
      <span className="min-w-0 text-end text-soft">{t(children)}</span>
    </div>
  );
}

export function Bar({ value, max, color = "var(--color-accent)" }: { value: number; max: number; color?: string }) {
  const pct = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0;
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/5">
      <div className="h-full rounded-full transition-[width] duration-500" style={{ width: `${pct}%`, background: color }} />
    </div>
  );
}

// ---------------------------------------------------------------- toasts
interface Toast {
  id: number;
  tone: "ok" | "bad" | "info";
  text: string;
}
const ToastContext = createContext<(tone: Toast["tone"], text: string) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const { t, dir } = useT();
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((tone: Toast["tone"], text: string) => {
    const id = Date.now() + Math.random();
    setToasts((row) => [...row.slice(-3), { id, tone, text }]);
    setTimeout(() => setToasts((row) => row.filter((x) => x.id !== id)), tone === "bad" ? 7000 : 3500);
  }, []);
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed bottom-5 end-5 z-[60] flex w-[min(380px,90vw)] flex-col gap-2" aria-live="polite">
        <AnimatePresence>
          {toasts.map((row) => (
            <motion.div
              key={row.id}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, x: dir === "rtl" ? -20 : 20 }}
              className={cx("pointer-events-auto rounded-xl border bg-panel px-4 py-3 text-[13px] shadow-2xl", TONE_CHIP[row.tone === "info" ? "info" : row.tone])}
            >
              <span className="text-fg">{row.text}</span>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  return useContext(ToastContext);
}
