/**
 * The only way the app talks to the backend.
 * The access token lives in memory. The refresh token is an HttpOnly cookie that scripts cannot read.
 */
import type { Session } from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
  }

  /** Validation messages by field name. */
  get fields(): Record<string, string> {
    const list = (this.details.fields ?? []) as { field: string; message: string }[];
    return Object.fromEntries(list.map((f) => [f.field, f.message]));
  }
}

let token: string | null = null;
let refreshing: Promise<Session | null> | null = null;
let onSignedOut: () => void = () => {};

export const setToken = (value: string | null) => void (token = value);
export const whenSignedOut = (callback: () => void) => void (onSignedOut = callback);

async function toError(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => null);
  const error = body?.error;
  if (error) return new ApiError(response.status, error.code, error.message, error.details ?? {});
  const message = response.status >= 500 ? "The server is not reachable right now. Try again in a moment." : "The request failed.";
  return new ApiError(response.status, "http_error", message);
}

/** Exchange the cookie for a new access token. Parallel callers share one request. */
export function refreshSession(): Promise<Session | null> {
  refreshing ??= fetch("/api/v1/auth/refresh", { method: "POST" })
    .then(async (response) => {
      if (response.status === 401) return null;
      if (!response.ok) throw await toError(response);
      const session = (await response.json()) as Session;
      token = session.access_token;
      return session;
    })
    .finally(() => (refreshing = null));
  return refreshing;
}

async function send(method: string, path: string, body?: unknown): Promise<Response> {
  const isForm = body instanceof FormData;
  const request = () =>
    fetch(`/api/v1${path}`, {
      method,
      headers: {
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(body !== undefined && !isForm ? { "Content-Type": "application/json" } : {}),
      },
      body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
    }).catch(() => {
      throw new ApiError(0, "offline", "Could not reach the server. Check your connection.");
    });

  let response = await request();
  if (response.status === 401 && !path.startsWith("/auth/")) {
    if (await refreshSession()) response = await request();
    else {
      token = null;
      onSignedOut();
    }
  }
  if (!response.ok) throw await toError(response);
  return response;
}

async function json<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await send(method, path, body);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export const api = {
  get: <T>(path: string) => json<T>("GET", path),
  post: <T>(path: string, body?: unknown) => json<T>("POST", path, body),
  put: <T>(path: string, body?: unknown) => json<T>("PUT", path, body),
  patch: <T>(path: string, body?: unknown) => json<T>("PATCH", path, body),
  delete: (path: string) => json<void>("DELETE", path),
  blob: async (path: string) => (await send("GET", path)).blob(),
  download: async (path: string) => {
    const response = await send("GET", path);
    const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? "download";
    const url = URL.createObjectURL(await response.blob());
    const link = Object.assign(document.createElement("a"), { href: url, download: name });
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
};

/** Build a query string, leaving out empty values. */
export function query(params: Record<string, string | number | boolean | string[] | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (Array.isArray(value)) value.forEach((v) => search.append(key, v));
    else if (value !== null && value !== undefined && value !== "" && value !== false) search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}
