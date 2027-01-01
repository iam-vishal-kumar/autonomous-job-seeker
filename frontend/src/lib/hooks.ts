"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { api, ApiError } from "./api";

/** Read an endpoint. The path is the cache key. Pass null to wait. */
export function useApi<T>(path: string | null, options: { poll?: number | ((data: T | undefined) => number | false) } = {}) {
  const { poll } = options;
  return useQuery<T, ApiError>({
    queryKey: [path],
    queryFn: () => api.get<T>(path!),
    enabled: path !== null,
    placeholderData: keepPreviousData,
    refetchInterval: typeof poll === "function" ? (q) => poll(q.state.data) : poll,
  });
}

/** For `poll`: a background worker acts on an approval, so look again while something waits for one. */
export const whileWaiting = (rows: { status: string }[] | undefined) => (rows?.some((r) => ["pending_approval", "approved", "sending"].includes(r.status)) ? 4000 : (false as const));

/** Do something, report the outcome, then refresh what is on screen. */
export function useAction<Args = void, Result = unknown>(
  action: (args: Args) => Promise<Result>,
  { success, onDone }: { success?: string | ((result: Result) => string); onDone?: (result: Result, args: Args) => void } = {},
) {
  const client = useQueryClient();
  return useMutation<Result, ApiError, Args>({
    mutationFn: action,
    onSuccess: (result, args) => {
      if (success) toast.success(typeof success === "function" ? success(result) : success);
      onDone?.(result, args);
    },
    onError: (error) => toast.error(error.message),
    onSettled: () => client.invalidateQueries(),
  });
}

/** Filters and tabs live in the address, so links, reload and Back work. */
export function useParams() {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const get = useCallback((name: string) => search.get(name) ?? "", [search]);
  const set = useCallback(
    (values: Record<string, string | null>) => {
      const next = new URLSearchParams(search);
      for (const [name, value] of Object.entries(values)) {
        if (value) next.set(name, value);
        else next.delete(name);
      }
      router.replace(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
    },
    [router, pathname, search],
  );
  return { get, set };
}

export function useDebounced<T>(value: T, delay = 350): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return settled;
}
