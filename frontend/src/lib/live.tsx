"use client";

// One shared WebSocket to the backend's /ws event stream. Components subscribe to it;
// nothing polls. The buffer is capped so a long session cannot grow memory.

import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { WS_URL } from "./api";
import type { LiveEvent } from "./types";

export type LiveStatus = "off" | "connecting" | "open" | "closed";
type Listener = (event: LiveEvent) => void;

interface LiveContextValue {
  status: LiveStatus;
  subscribe: (fn: Listener) => () => void;
  recent: () => LiveEvent[];
}

const MAX_EVENTS = 300;
const LiveContext = createContext<LiveContextValue>({
  status: "off",
  subscribe: () => () => {},
  recent: () => [],
});

export function LiveProvider({ enabled, children }: { enabled: boolean; children: ReactNode }) {
  const [status, setStatus] = useState<LiveStatus>("off");
  const listeners = useRef(new Set<Listener>());
  const buffer = useRef<LiveEvent[]>([]);

  useEffect(() => {
    if (!enabled) {
      setStatus("off");
      return;
    }
    let socket: WebSocket | null = null;
    let retry = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let ping: ReturnType<typeof setInterval> | undefined;
    let stopped = false;

    const emit = (event: LiveEvent) => listeners.current.forEach((fn) => fn(event));

    const connect = () => {
      if (stopped) return;
      setStatus("connecting");
      socket = new WebSocket(WS_URL);
      socket.onopen = () => {
        retry = 0;
        setStatus("open");
        ping = setInterval(() => socket?.readyState === WebSocket.OPEN && socket.send("ping"), 25_000);
      };
      socket.onmessage = (message) => {
        let event: LiveEvent & { recent?: LiveEvent[] };
        try {
          event = JSON.parse(message.data);
        } catch {
          return;
        }
        if (event.type === "pong") return;
        if (event.type === "hello") {
          buffer.current = (event.recent ?? []).slice(-MAX_EVENTS);
          emit({ seq: 0, type: "hello", ts: new Date().toISOString(), recent: buffer.current });
          return;
        }
        buffer.current.push(event);
        if (buffer.current.length > MAX_EVENTS) buffer.current.splice(0, buffer.current.length - MAX_EVENTS);
        emit(event);
      };
      socket.onclose = (e) => {
        clearInterval(ping);
        if (stopped) return;
        setStatus("closed");
        if (e.code === 4401) return; // not signed in: the auth gate handles it
        retry += 1;
        timer = setTimeout(connect, Math.min(1000 * 2 ** (retry - 1), 10_000));
      };
      socket.onerror = () => socket?.close();
    };
    connect();

    return () => {
      stopped = true;
      clearTimeout(timer);
      clearInterval(ping);
      socket?.close();
    };
  }, [enabled]);

  const value = useMemo<LiveContextValue>(
    () => ({
      status,
      subscribe: (fn) => {
        listeners.current.add(fn);
        return () => listeners.current.delete(fn);
      },
      recent: () => buffer.current,
    }),
    [status],
  );
  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>;
}

export function useLive(): LiveContextValue {
  return useContext(LiveContext);
}

/** Run `handler` for every live event whose type is in `types` (all types when omitted). */
export function useLiveEvent(handler: Listener, types?: string[]): void {
  const { subscribe } = useLive();
  const ref = useRef(handler);
  ref.current = handler;
  const key = types?.join("|") ?? "";
  useEffect(() => {
    const wanted = key ? new Set(key.split("|")) : null;
    return subscribe((event) => {
      if (!wanted || wanted.has(event.type)) ref.current(event);
    });
  }, [subscribe, key]);
}

/** Re-fetch (debounced) when matching events arrive. On (re)connect, re-fetch only when
 *  the backend's recent history shows a matching event since the last load, or when the
 *  history may have overflowed while disconnected. An empty `types` matches any event. */
export function useLiveRefresh(reload: () => void, types: string[], delay = 350): void {
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const ref = useRef(reload);
  ref.current = reload;
  const since = useRef(Date.now());
  const key = types.join("|");
  useLiveEvent(
    (event) => {
      if (event.type === "hello" && !missedSince((event.recent as LiveEvent[] | undefined) ?? [], key, since.current)) return;
      clearTimeout(timer.current);
      timer.current = setTimeout(() => {
        since.current = Date.now();
        ref.current();
      }, delay);
    },
    [...types, "hello"],
  );
  useEffect(() => () => clearTimeout(timer.current), []);
}

/** True when `recent` holds an event of interest at or after `since` (2 s margin for clock skew). */
export function missedSince(recent: Pick<LiveEvent, "type" | "ts">[], typesKey: string, since: number): boolean {
  if (recent.length === 0) return false;
  const wanted = typesKey ? new Set(typesKey.split("|")) : null;
  const threshold = since - 2000;
  const oldest = Date.parse(recent[0].ts);
  if (recent.length >= 140 && oldest > threshold) return true; // history window may not reach back far enough
  return recent.some((e) => (!wanted || wanted.has(e.type)) && Date.parse(e.ts) >= threshold);
}

/** A capped, newest-first log of live events matching `match`. */
export function useEventLog(match: (e: LiveEvent) => boolean, max = 60): LiveEvent[] {
  const { recent } = useLive();
  const matchRef = useRef(match);
  matchRef.current = match;
  const [log, setLog] = useState<LiveEvent[]>(() => recent().filter(match).slice(-max).reverse());
  useLiveEvent((event) => {
    if (event.type === "hello") {
      setLog(recent().filter(matchRef.current).slice(-max).reverse());
    } else if (matchRef.current(event)) {
      setLog((prev) => [event, ...prev].slice(0, max));
    }
  });
  return log;
}

/** Ticks once a second while `active`, for elapsed-time displays. */
export function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [active]);
  return now;
}

/** Wraps `fn` so a burst of calls runs it once, `ms` after the last call (trailing).
 *  A workflow can emit dozens of events a second; one fetch per burst is enough. */
export function useDebounced(fn: () => void, ms = 250): () => void {
  const ref = useRef(fn);
  ref.current = fn;
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  return useMemo(
    () => () => {
      clearTimeout(timer.current);
      timer.current = setTimeout(() => ref.current(), ms);
    },
    [ms],
  );
}
