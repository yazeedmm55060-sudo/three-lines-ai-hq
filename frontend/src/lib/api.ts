// Thin client for the FastAPI backend. The session lives in an httpOnly cookie, so
// every request is sent with credentials and no token ever touches JavaScript.

import { currentLang } from "./format";
import { toArabic } from "./i18n";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
export const WS_URL = API_URL.replace(/^http/, "ws") + "/ws";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** The backend cannot be reached at all (not started, wrong port). */
export class BackendDown extends ApiError {
  constructor() {
    super(0, `The backend at ${API_URL} is not reachable. Start it, then retry.`);
  }
}

/** The backend accepted the connection but did not answer in time. */
export class BackendTimeout extends ApiError {
  constructor(seconds: number) {
    super(0, `The backend did not answer within ${seconds} seconds. Check that it is running, then retry.`);
  }
}

const TIMEOUT_MS = 30_000;
const UPLOAD_TIMEOUT_MS = 300_000;

async function request<T>(method: string, path: string, body?: unknown, isForm = false): Promise<T> {
  let response: Response;
  const limit = isForm ? UPLOAD_TIMEOUT_MS : TIMEOUT_MS;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), limit);
  try {
    response = await fetch(API_URL + path, {
      method,
      credentials: "include",
      headers: body !== undefined && !isForm ? { "Content-Type": "application/json" } : undefined,
      body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
      cache: "no-store",
      signal: controller.signal,
    });
  } catch {
    throw controller.signal.aborted ? new BackendTimeout(limit / 1000) : new BackendDown();
  } finally {
    clearTimeout(timer);
  }
  if (response.status === 401 && typeof window !== "undefined" && !path.startsWith("/api/auth/")) {
    window.dispatchEvent(new Event("aihq:unauthorized"));
  }
  if (!response.ok) {
    let detail = `Request failed (${response.status}).`;
    try {
      const data = await response.json();
      if (typeof data?.detail === "string") detail = data.detail;
      // FastAPI validation errors (422) are a list of {loc, msg}: show them instead of a bare status code.
      else if (Array.isArray(data?.detail) && data.detail.length)
        detail = data.detail
          .slice(0, 3)
          .map((e: { loc?: unknown[]; msg?: string }) => {
            const field = (e.loc ?? []).filter((p) => p !== "body").join(".");
            return field ? `${field}: ${e.msg ?? "invalid"}` : (e.msg ?? "invalid");
          })
          .join("; ");
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body: unknown = {}) => request<T>("POST", path, body),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  del: <T>(path: string) => request<T>("DELETE", path),
  upload: <T>(path: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<T>("POST", path, form, true);
  },
};

/** The error's message in the interface language (the backend answers in English). */
export function errorMessage(e: unknown): string {
  const message = e instanceof Error ? e.message : "Something went wrong.";
  return currentLang() === "ar" ? toArabic(message) : message;
}
