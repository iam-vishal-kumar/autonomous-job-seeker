"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { api, refreshSession, setToken, whenSignedOut } from "./api";
import type { Session, User } from "./types";

type Auth = {
  /** undefined while we check the cookie, null when signed out */
  user: User | null | undefined;
  error: string | null;
  start: (session: Session) => void;
  signOut: () => Promise<void>;
  setUser: (user: User) => void;
  retry: () => void;
};

const Context = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const client = useQueryClient();
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);

  const check = useCallback(() => {
    refreshSession().then(
      (session) => setUser(session?.user ?? null),
      (e: Error) => setError(e.message),
    );
  }, []);

  useEffect(() => {
    whenSignedOut(() => setUser(null));
    check();
  }, [check]);

  const value = useMemo<Auth>(
    () => ({
      user,
      error,
      start: (session) => {
        client.clear(); // never show the previous account's data
        setToken(session.access_token);
        setUser(session.user);
      },
      signOut: async () => {
        await api.post("/auth/logout").catch(() => {});
        setToken(null);
        client.clear();
        setUser(null);
      },
      setUser,
      retry: () => {
        setError(null);
        check();
      },
    }),
    [user, error, client, check],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useAuth(): Auth {
  const auth = useContext(Context);
  if (!auth) throw new Error("useAuth needs AuthProvider");
  return auth;
}
