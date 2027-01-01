import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { Toaster } from "sonner";
import { vi } from "vitest";

import { AuthProvider } from "@/lib/auth";

type Reply = { status?: number; body?: unknown } | ((init: RequestInit | undefined, url: string) => { status?: number; body?: unknown });

/** Answers fetch by "METHOD /path" (the query string is ignored) and records the calls. */
export function serve(routes: Record<string, Reply>) {
  const calls: { method: string; url: string; body: unknown; headers: Record<string, string> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = url.replace("/api/v1", "").split("?")[0];
    calls.push({ method, url, body: typeof init?.body === "string" ? JSON.parse(init.body) : init?.body, headers: (init?.headers ?? {}) as Record<string, string> });
    const route = routes[`${method} ${path}`];
    const { status = 200, body = null } = typeof route === "function" ? route(init, url) : (route ?? { status: 404, body: { error: { code: "not_found", message: `No route ${method} ${path}` } } });
    return new Response(status === 204 ? null : JSON.stringify(body), { status });
  }));
  return calls;
}

export const user = { id: "u1", email: "asha@example.com", full_name: "Asha Verma", role: "user", is_active: true, created_at: "2026-12-01T00:00:00Z", last_login_at: null };
export const session = { access_token: "token-1", token_type: "bearer", expires_in: 900, user };

export function show(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><AuthProvider>{node}<Toaster /></AuthProvider></QueryClientProvider>);
}
