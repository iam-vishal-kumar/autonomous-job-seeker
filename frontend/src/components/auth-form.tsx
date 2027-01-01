"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { BusyButton, Field } from "@/components/common";
import { Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Session } from "@/lib/types";

const login = z.object({ full_name: z.string(), email: z.email("Enter a valid email address"), password: z.string().min(1, "Enter your password") });
const register = login.extend({
  full_name: z.string().trim().min(1, "Enter your name"),
  password: z.string().min(10, "Use at least 10 characters").max(128, "Use at most 128 characters"),
});
type Values = z.infer<typeof login>;

/** Only follow links inside this app. */
export const safeNext = (next: string | null) => (next && /^\/(?![/\\])/.test(next) ? next : "/dashboard");

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const isNew = mode === "register";
  const { user, start } = useAuth();
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [problem, setProblem] = useState("");
  const form = useForm<Values>({ resolver: zodResolver(isNew ? register : login), defaultValues: { full_name: "", email: "", password: "" } });
  const { errors, isSubmitting } = form.formState;

  useEffect(() => {
    if (user) router.replace(next);
  }, [user, router, next]);

  const submit = form.handleSubmit(async ({ full_name, ...rest }) => {
    setProblem("");
    try {
      start(await api.post<Session>(`/auth/${mode}`, isNew ? { full_name, ...rest } : rest));
    } catch (e) {
      const error = e as ApiError;
      const fields = Object.entries(error.fields ?? {}).filter(([name]) => name in rest || name === "full_name");
      fields.forEach(([name, message]) => form.setError(name as keyof Values, { message }));
      if (!fields.length) setProblem(error.message);
    }
  });

  return (
    <form onSubmit={submit} noValidate className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{isNew ? "Create your account" : "Sign in"}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{isNew ? "Set up your profile next, then find jobs that fit it." : "Welcome back to CareerSync AI."}</p>
      </div>
      {problem && <p role="alert" className="rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">{problem}</p>}
      {isNew && <Field label="Full name" error={errors.full_name?.message}>{(p) => <Input {...p} autoComplete="name" className="bg-card" {...form.register("full_name")} />}</Field>}
      <Field label="Email" error={errors.email?.message}>{(p) => <Input {...p} type="email" autoComplete="email" className="bg-card" {...form.register("email")} />}</Field>
      <Field label="Password" error={errors.password?.message} hint={isNew ? "At least 10 characters" : undefined}>
        {(p) => <Input {...p} type="password" autoComplete={isNew ? "new-password" : "current-password"} className="bg-card" {...form.register("password")} />}
      </Field>
      <BusyButton type="submit" className="w-full" busy={isSubmitting}>{isNew ? "Create account" : "Sign in"}</BusyButton>
      <p className="text-center text-sm text-muted-foreground">
        {isNew ? "Already have an account? " : "New here? "}
        <Link className="font-medium text-brand underline-offset-4 hover:underline" href={isNew ? "/login" : "/register"}>{isNew ? "Sign in" : "Create an account"}</Link>
      </p>
    </form>
  );
}
