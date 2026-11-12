"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorMessage } from "./api";

export interface ApiState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
  setData: (value: T | null) => void;
}

/** GET a backend path. `path = null` skips the request. Stale responses are ignored. */
export function useApi<T>(path: string | null): ApiState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(path !== null);
  const ticket = useRef(0);

  const load = useCallback(() => {
    if (path === null) {
      setData(null);
      setLoading(false);
      return;
    }
    const mine = ++ticket.current;
    api
      .get<T>(path)
      .then((value) => {
        if (mine !== ticket.current) return;
        setData(value);
        setError(null);
      })
      .catch((e) => {
        if (mine !== ticket.current) return;
        setError(errorMessage(e));
      })
      .finally(() => {
        if (mine === ticket.current) setLoading(false);
      });
  }, [path]);

  useEffect(() => {
    setLoading(path !== null);
    load();
    return () => {
      ticket.current++;
    };
  }, [load, path]);

  return { data, error, loading, reload: load, setData };
}
