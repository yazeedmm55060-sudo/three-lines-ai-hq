"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, BackendDown } from "./api";
import type { Role, User } from "./types";

type AuthState =
  | { phase: "loading" }
  | { phase: "down" }
  | { phase: "signed-out"; needsSetup: boolean }
  | { phase: "signed-in"; user: User };

interface AuthContextValue {
  state: AuthState;
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue>({
  state: { phase: "loading" },
  refresh: async () => {},
  logout: async () => {},
});

const RANK: Record<Role, number> = { viewer: 0, operator: 1, admin: 2 };

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ phase: "loading" });

  const refresh = useCallback(async () => {
    try {
      const user = await api.get<User>("/api/auth/me");
      setState({ phase: "signed-in", user });
    } catch (e) {
      if (e instanceof BackendDown) {
        setState({ phase: "down" });
      } else if (e instanceof ApiError && e.status === 401) {
        try {
          const s = await api.get<{ needs_setup: boolean }>("/api/auth/setup-status");
          setState({ phase: "signed-out", needsSetup: s.needs_setup });
        } catch {
          setState({ phase: "down" });
        }
      } else {
        setState({ phase: "down" });
      }
    }
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.post("/api/auth/logout");
    } finally {
      setState({ phase: "signed-out", needsSetup: false });
    }
  }, []);

  useEffect(() => {
    void refresh();
    const onUnauthorized = () => void refresh();
    window.addEventListener("aihq:unauthorized", onUnauthorized);
    return () => window.removeEventListener("aihq:unauthorized", onUnauthorized);
  }, [refresh]);

  return <AuthContext.Provider value={{ state, refresh, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  return useContext(AuthContext);
}

/** The signed-in user. Only call inside the authenticated shell. */
export function useUser(): User {
  const { state } = useAuth();
  if (state.phase !== "signed-in") throw new Error("useUser outside the signed-in shell");
  return state.user;
}

export function can(user: User, minimum: Role): boolean {
  return RANK[user.role] >= RANK[minimum];
}

/** Why a control is disabled for this user, or undefined when it is allowed. */
export function denied(user: User, minimum: Role): string | undefined {
  return can(user, minimum) ? undefined : `Needs the ${minimum} role (you are ${user.role}).`;
}
