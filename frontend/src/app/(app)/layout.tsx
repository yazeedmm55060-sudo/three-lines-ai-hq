"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { Shell } from "@/components/shell";
import { Button, Loading } from "@/components/ui";
import { API_URL } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useT } from "@/lib/i18n";

export default function AppLayout({ children }: { children: ReactNode }) {
  const { t } = useT();
  const { state, refresh } = useAuth();
  const router = useRouter();
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    if (state.phase !== "loading") return;
    const t = setTimeout(() => setSlow(true), 10_000);
    return () => clearTimeout(t);
  }, [state.phase]);

  useEffect(() => {
    if (state.phase === "signed-out") router.replace("/login");
  }, [state.phase, router]);

  if (state.phase === "down") {
    return (
      <div className="flex min-h-screen items-center justify-center p-6">
        <div className="card max-w-md p-7 text-center">
          <h1 className="text-lg font-semibold">{t("Backend not reachable")}</h1>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            {t("The interface could not reach the API at")}{" "}<span className="font-mono text-soft">{API_URL}</span>{t(". Start the backend (see the README), then retry. Nothing is shown from a cache.")}
          </p>
          <Button variant="primary" className="mt-5" onClick={() => void refresh()}>
            {t("Retry")}
          </Button>
        </div>
      </div>
    );
  }
  if (state.phase !== "signed-in") {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-4">
        <Loading className="py-0" label={t("Checking session…")} />
        {slow && (
          <div className="text-center text-sm text-muted">
            <p>{t("This is taking longer than expected.")}</p>
            <Button className="mt-3" onClick={() => window.location.reload()}>{t("Reload page")}</Button>
          </div>
        )}
      </div>
    );
  }
  return <Shell>{children}</Shell>;
}
