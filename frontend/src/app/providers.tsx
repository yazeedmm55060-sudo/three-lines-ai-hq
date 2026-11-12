"use client";

import type { ReactNode } from "react";
import { ToastProvider } from "@/components/ui";
import { AuthProvider, useAuth } from "@/lib/auth";
import { LiveProvider } from "@/lib/live";

function Live({ children }: { children: ReactNode }) {
  const { state } = useAuth();
  return <LiveProvider enabled={state.phase === "signed-in"}>{children}</LiveProvider>;
}

export function Providers({ children }: { children: ReactNode }) {
  return (
    <AuthProvider>
      <Live>
        <ToastProvider>{children}</ToastProvider>
      </Live>
    </AuthProvider>
  );
}
