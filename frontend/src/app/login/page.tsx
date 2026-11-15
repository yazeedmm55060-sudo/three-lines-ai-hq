"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { Button, Field, LanguageToggle, Loading, Notice } from "@/components/ui";
import { api, API_URL, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useT } from "@/lib/i18n";

export default function LoginPage() {
  const { t } = useT();
  const { state, refresh } = useAuth();
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (state.phase === "signed-in") router.replace("/");
  }, [state.phase, router]);

  if (state.phase === "loading" || state.phase === "signed-in") return <Loading className="min-h-screen" />;

  const setup = state.phase === "signed-out" && state.needsSetup;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (setup) await api.post("/api/auth/setup", { username, full_name: fullName, password });
      else await api.post("/api/auth/login", { username, password });
      await refresh();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="relative flex min-h-screen items-center justify-center p-6">
      <LanguageToggle className="absolute end-5 top-5" />
      <div className="w-full max-w-[420px]">
        <div className="mb-7 flex flex-col items-center text-center">
          <div className="mb-4 flex size-14 flex-col items-center justify-center gap-1 rounded-2xl border border-accent/40 bg-accent/10 shadow-glow" aria-hidden>
            <span className="h-[3px] w-6 rounded bg-accent" />
            <span className="h-[3px] w-6 rounded bg-cyan" />
            <span className="h-[3px] w-6 rounded bg-violet" />
          </div>
          <h1 className="text-xl font-semibold tracking-[0.12em]">{t("THREE LINES AI HQ")}</h1>
          <p className="mt-1 text-sm text-muted">{t(setup ? "Create the first administrator account" : "Sign in to the command center")}</p>
        </div>

        {state.phase === "down" ? (
          <Notice tone="bad" title={t("Backend not reachable")} action={<Button size="sm" onClick={() => void refresh()}>{t("Retry")}</Button>}>
            {t("Could not reach")}{" "}<span className="font-mono">{API_URL}</span>{t(". Start the backend first.")}
          </Notice>
        ) : (
          <form onSubmit={submit} className="card space-y-4 p-6">
            {setup && (
              <Notice tone="info">
                {t("This computer has no accounts yet. The account you create here becomes the administrator.")}
              </Notice>
            )}
            <Field label={t("Username")}>
              <input className="input" autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required minLength={3} maxLength={64} />
            </Field>
            {setup && (
              <Field label={t("Full name (optional)")}>
                <input className="input" autoComplete="name" value={fullName} onChange={(e) => setFullName(e.target.value)} maxLength={128} />
              </Field>
            )}
            <Field label={t("Password")} hint={t(setup ? "At least 10 characters, mixing letters with digits or symbols." : undefined)}>
              <input
                className="input"
                type={show ? "text" : "password"}
                autoComplete={setup ? "new-password" : "current-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </Field>
            <label className="flex items-center gap-2 text-xs text-muted">
              <input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} className="accent-[var(--color-accent)]" />
              {t("Show password")}
            </label>
            {error && <Notice tone="bad">{error}</Notice>}
            <Button type="submit" variant="primary" className="w-full" loading={busy}>
              {t(setup ? "Create administrator" : "Sign in")}
            </Button>
          </form>
        )}
        <p className="mt-5 text-center text-[11px] text-muted">{t("Runs entirely on this computer. Sessions use an httpOnly cookie.")}</p>
      </div>
    </div>
  );
}
