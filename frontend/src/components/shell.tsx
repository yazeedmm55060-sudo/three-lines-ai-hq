"use client";

import {
  Bot,
  ChartLine,
  FileText,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Menu,
  Network,
  Plug,
  Scale,
  Settings,
  ShieldCheck,
  Terminal,
  Users,
  Wifi,
  WifiOff,
  Workflow,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { useAuth, useUser } from "@/lib/auth";
import { useLive, useLiveRefresh } from "@/lib/live";
import { useApi } from "@/lib/useApi";
import { Badge, cx, LanguageToggle } from "./ui";
import { useT } from "@/lib/i18n";

interface Status {
  provider_ready: boolean;
  odoo_mode: string;
  pending_approvals: number;
  running_workflows: number;
}

const NAV: { group: string; items: { href: string; label: string; icon: typeof Bot }[] }[] = [
  {
    group: "Command",
    items: [
      { href: "/", label: "Executive Dashboard", icon: LayoutDashboard },
      { href: "/command", label: "Command Center", icon: Terminal },
    ],
  },
  {
    group: "Agents",
    items: [
      { href: "/agents", label: "Agent Headquarters", icon: Bot },
      { href: "/network", label: "Communication Network", icon: Network },
      { href: "/tasks", label: "Task Manager", icon: ListChecks },
      { href: "/workflows", label: "Workflow Monitor", icon: Workflow },
    ],
  },
  {
    group: "Workspaces",
    items: [
      { href: "/documents", label: "Document Center", icon: FileText },
      { href: "/finance", label: "Financial Intelligence", icon: ChartLine },
      { href: "/hr", label: "HR Workspace", icon: Users },
      { href: "/legal", label: "Legal Workspace", icon: Scale },
    ],
  },
  {
    group: "System",
    items: [
      { href: "/odoo", label: "Odoo Integration", icon: Plug },
      { href: "/approvals", label: "Approval Center", icon: ShieldCheck },
      { href: "/settings", label: "System Settings", icon: Settings },
    ],
  },
];

function Logo() {
  const { t } = useT();
  return (
    <div className="flex items-center gap-3 px-5 py-5">
      <div className="flex size-12 shrink-0 items-center justify-center rounded-2xl bg-white p-1.5 shadow-[0_0_18px_rgba(56,140,220,0.45)] ring-1 ring-sky-400/40">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/logo.png" alt={t("THREE LINES")} className="size-full object-contain" />
      </div>
      <div className="leading-tight">
        <div className="text-[13px] font-semibold tracking-[0.14em] text-fg">{t("THREE LINES")}</div>
        <div className="text-[11px] tracking-[0.2em] text-muted">{t("AI HQ")}</div>
      </div>
    </div>
  );
}

function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(href + "/");
}

export function Shell({ children }: { children: ReactNode }) {
  const { t } = useT();
  const pathname = usePathname();
  const user = useUser();
  const { logout } = useAuth();
  const { status } = useLive();
  const health = useApi<Status>("/api/status");
  const [open, setOpen] = useState(false);
  useLiveRefresh(health.reload, ["workflow.started", "workflow.finished", "approval.created", "approval.decided"], 600);
  useEffect(() => setOpen(false), [pathname]);

  const pending = health.data?.pending_approvals ?? 0;
  const running = health.data?.running_workflows ?? 0;

  const sidebar = (
    <nav className="flex h-full flex-col">
      <Logo />
      <div className="flex-1 overflow-y-auto px-3 pb-4">
        {NAV.map((group) => (
          <div key={group.group} className="mb-4">
            <div className="label px-3 pb-1.5">{t(group.group)}</div>
            {group.items.map((item) => {
              const active = isActive(pathname, item.href);
              const Icon = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={cx(
                    "group relative flex items-center gap-3 rounded-[10px] px-3 py-2 text-[13.5px] transition-colors",
                    active ? "bg-accent/12 text-fg" : "text-muted hover:bg-white/[0.04] hover:text-soft",
                  )}
                >
                  {active && <span className="absolute inset-y-2 start-0 w-[3px] rounded-full bg-accent" />}
                  <Icon className={cx("size-[17px]", active ? "text-accent" : "text-muted group-hover:text-soft")} />
                  <span className="flex-1 truncate">{t(item.label)}</span>
                  {item.href === "/approvals" && pending > 0 && <Badge tone="warn">{pending}</Badge>}
                  {item.href === "/workflows" && running > 0 && <Badge tone="info">{running} {t("live")}</Badge>}
                </Link>
              );
            })}
          </div>
        ))}
      </div>
      <div className="border-t border-line p-3">
        <div className="flex items-center gap-3 rounded-xl px-2 py-2">
          <div className="flex size-9 items-center justify-center rounded-full border border-line2 bg-white/5 text-sm font-semibold uppercase text-soft">
            {user.username.slice(0, 1)}
          </div>
          <div className="min-w-0 flex-1 leading-tight">
            <div className="truncate text-[13px] font-medium text-fg">{user.full_name || user.username}</div>
            <div className="text-[11px] capitalize text-muted">{t(user.role)}</div>
          </div>
          <button onClick={() => void logout()} title={t("Sign out")} aria-label={t("Sign out")} className="rounded-lg p-2 text-muted hover:bg-white/5 hover:text-fg">
            <LogOut className="size-4" />
          </button>
        </div>
      </div>
    </nav>
  );

  return (
    <div className="min-h-screen lg:ps-[264px]">
      <aside className="fixed inset-y-0 start-0 z-30 hidden w-[264px] border-e border-line bg-panel/80 backdrop-blur-xl lg:block">{sidebar}</aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-black/60" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 start-0 w-[264px] border-e border-line bg-panel">{sidebar}</aside>
        </div>
      )}

      <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-line bg-bg/75 px-4 backdrop-blur-xl sm:px-6">
        <button className="rounded-lg p-2 text-muted hover:bg-white/5 lg:hidden" onClick={() => setOpen((v) => !v)} aria-label={t("Toggle navigation")}>
          {open ? <X className="size-5" /> : <Menu className="size-5" />}
        </button>
        <div className="flex-1" />
        <LanguageToggle />
        {health.data && !health.data.provider_ready && (
          <Link href="/settings">
            <Badge tone="warn" title={t("No ANTHROPIC_API_KEY or OPENAI_API_KEY is configured. Agents cannot run until one is added to ai-hq/.env.")}>
              {t("No AI provider key")}
            </Badge>
          </Link>
        )}
        {health.data?.odoo_mode === "mock" && (
          <Link href="/odoo">
            <Badge tone="warn" title={t("Odoo is in demo mode: business data shown is fictional sample data.")}>
              {t("Odoo: demo data")}
            </Badge>
          </Link>
        )}
        <span
          className={cx("inline-flex items-center gap-1.5 text-xs", status === "open" ? "text-ok" : "text-muted")}
          title={t(status === "open" ? "Receiving live events from the backend" : "Live event stream is not connected; reconnecting")}
        >
          {status === "open" ? <Wifi className="size-3.5" /> : <WifiOff className="size-3.5" />}
          {t(status === "open" ? "Live" : status === "connecting" ? "Connecting…" : "Offline")}
        </span>
      </header>

      <main className="mx-auto w-full max-w-[1500px] px-4 py-7 sm:px-6 lg:px-8">{children}</main>
    </div>
  );
}
