"use client";

import { AlertCircle, ChevronLeft, ChevronRight, Inbox, Loader2, type LucideIcon, X } from "lucide-react";
import { useId, useState } from "react";
import Markdown from "react-markdown";

import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { label as toLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

export function PageHeader({ title, description, children }: { title: string; description: string; children?: React.ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{description}</p>
      </div>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </header>
  );
}

export function Panel({ title, action, className, children }: { title?: string; action?: React.ReactNode; className?: string; children: React.ReactNode }) {
  return (
    <section className={cn("rounded-xl border bg-card p-5", className)}>
      {(title || action) && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          {title && <h2 className="font-semibold">{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function Empty({ icon: Icon = Inbox, title, children, action }: { icon?: LucideIcon; title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-10 text-center">
      <Icon className="size-8 text-accent-2" aria-hidden />
      <p className="font-medium">{title}</p>
      {children && <div className="max-w-md text-sm text-muted-foreground">{children}</div>}
      {action && <div className="mt-2 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}

export function Failure({ error, retry }: { error: { message: string }; retry?: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-center gap-3 px-4 py-10 text-center">
      <AlertCircle className="size-8 text-destructive" aria-hidden />
      <p className="text-sm">{error.message}</p>
      {retry && <Button variant="outline" size="sm" onClick={retry}>Try again</Button>}
    </div>
  );
}

export function Loading({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-3" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-14 w-full" />)}
    </div>
  );
}

type QueryLike<T> = { data: T | undefined; error: { message: string } | null; isPending: boolean; refetch: () => unknown };

/** Loading, error and content for one query. Old data stays visible while new data loads. */
export function Load<T>({ query, rows, children }: { query: QueryLike<T>; rows?: number; children: (data: T) => React.ReactNode }) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.error) return <Failure error={query.error} retry={() => void query.refetch()} />;
  return <Loading rows={rows} />;
}

const TONES: Record<string, string> = {
  good: "bg-success/12 text-success",
  bad: "bg-destructive/12 text-destructive",
  wait: "bg-warning/14 text-warning",
  busy: "bg-accent text-accent-foreground",
  plain: "bg-muted text-foreground",
};
const TONE_OF: Record<string, keyof typeof TONES> = {
  offer: "good", completed: "good", approved: "good", sent: "good", ok: "good", connected: "good", shortlisted: "good", scheduled: "busy",
  rejected: "bad", failed: "bad", error: "bad", expired: "bad", denied: "bad",
  pending_approval: "wait", waiting_approval: "wait", pending: "wait", assessment: "wait", not_configured: "wait", retrying: "wait",
  applied: "busy", interview: "busy", running: "busy", queued: "busy",
};

export function Status({ value, className }: { value: string; className?: string }) {
  return <Badge variant="secondary" className={cn("border-0 font-medium", TONES[TONE_OF[value] ?? "plain"], className)}>{toLabel(value)}</Badge>;
}

export function Score({ value }: { value: number | null | undefined }) {
  if (value === null || value === undefined) return <span className="text-xs text-muted-foreground">Not scored</span>;
  const tone = value >= 75 ? TONES.good : value >= 50 ? TONES.busy : TONES.plain;
  return (
    <span className={cn("inline-flex rounded-full px-2.5 py-1 text-xs font-semibold tabular-nums", tone)} title="How well this job fits your profile. Not a chance of being hired.">
      {value}% match
    </span>
  );
}

export function Pager({ page, size, total, onPage }: { page: number; size: number; total: number; onPage: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / size));
  if (total <= size && page === 1) return null;
  return (
    <nav aria-label="Pages" className="mt-4 flex items-center justify-between text-sm text-muted-foreground">
      <span>{Math.min((page - 1) * size + 1, total)}–{Math.min(page * size, total)} of {total}</span>
      <div className="flex items-center gap-2">
        <Button variant="outline" size="icon-sm" aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft /></Button>
        <span>Page {page} of {pages}</span>
        <Button variant="outline" size="icon-sm" aria-label="Next page" disabled={page >= pages} onClick={() => onPage(page + 1)}><ChevronRight /></Button>
      </div>
    </nav>
  );
}

export function Confirm({ title, description, confirm, danger, onConfirm, children }: {
  title: string; description: React.ReactNode; confirm: string; danger?: boolean; onConfirm: () => void; children: React.ReactNode;
}) {
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>{children}</AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription asChild><div>{description}</div></AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction className={danger ? "bg-destructive text-white hover:bg-destructive/90" : ""} onClick={onConfirm}>{confirm}</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/** A labelled control with its error, wired up for screen readers. */
export function Field({ label, error, hint, className, children }: {
  label: string; error?: string; hint?: string; className?: string;
  children: (props: { id: string; "aria-invalid"?: boolean; "aria-describedby"?: string }) => React.ReactNode;
}) {
  const id = useId();
  const note = error ?? hint;
  return (
    <div className={cn("space-y-1.5", className)}>
      <Label htmlFor={id}>{label}</Label>
      {children({ id, ...(error ? { "aria-invalid": true } : {}), ...(note ? { "aria-describedby": `${id}-note` } : {}) })}
      {note && <p id={`${id}-note`} role={error ? "alert" : undefined} className={cn("text-xs", error ? "text-destructive" : "text-muted-foreground")}>{note}</p>}
    </div>
  );
}

const NONE = "__none";

/** One choice. `any` adds an entry for "no choice". */
export function Choice({ value, onChange, options, any, placeholder = "Choose", className, ...props }: {
  value: string | null | undefined; onChange: (value: string) => void; options: readonly (string | { value: string; label: string })[]; any?: string;
  placeholder?: string; className?: string; id?: string; "aria-label"?: string; "aria-invalid"?: boolean; "aria-describedby"?: string;
}) {
  return (
    <Select value={value || (any ? NONE : "")} onValueChange={(v) => onChange(v === NONE ? "" : v)}>
      <SelectTrigger className={cn("w-full bg-card", className)} {...props}><SelectValue placeholder={placeholder} /></SelectTrigger>
      <SelectContent>
        {any && <SelectItem value={NONE}>{any}</SelectItem>}
        {options.map((o) => {
          const { value: v, label: text } = typeof o === "string" ? { value: o, label: toLabel(o) } : o;
          return <SelectItem key={v} value={v}>{text}</SelectItem>;
        })}
      </SelectContent>
    </Select>
  );
}

/** A list of short texts, added with Enter or a comma. */
export function TagInput({ value, onChange, placeholder, ...props }: {
  value: string[]; onChange: (value: string[]) => void; placeholder?: string; id?: string; "aria-invalid"?: boolean; "aria-describedby"?: string;
}) {
  const [text, setText] = useState("");
  const add = (raw: string) => {
    const fresh = raw.split(",").map((t) => t.trim()).filter((t) => t && !value.some((v) => v.toLowerCase() === t.toLowerCase()));
    if (fresh.length) onChange([...value, ...fresh]);
    setText("");
  };
  return (
    <div className="space-y-2">
      <Input
        {...props} value={text} placeholder={placeholder ?? "Type and press Enter"}
        onChange={(e) => (e.target.value.includes(",") ? add(e.target.value) : setText(e.target.value))}
        onBlur={() => add(text)}
        onKeyDown={(e) => {
          if (e.key === "Enter") { e.preventDefault(); add(text); }
          if (e.key === "Backspace" && !text) onChange(value.slice(0, -1));
        }}
      />
      {value.length > 0 && (
        <ul className="flex flex-wrap gap-1.5">
          {value.map((tag) => (
            <li key={tag} className="inline-flex items-center gap-1 rounded-full bg-accent py-1 pr-1.5 pl-2.5 text-xs text-accent-foreground">
              {tag}
              <button type="button" aria-label={`Remove ${tag}`} className="rounded-full p-0.5 hover:bg-foreground/10" onClick={() => onChange(value.filter((v) => v !== tag))}>
                <X className="size-3" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Several choices from a short list. */
export function Toggles({ value, onChange, options, label: name }: { value: string[]; onChange: (value: string[]) => void; options: readonly string[]; label: string }) {
  return (
    <fieldset className="space-y-1.5">
      <legend className="text-sm font-medium">{name}</legend>
      <div className="flex flex-wrap gap-2">
        {options.map((o) => {
          const on = value.includes(o);
          return (
            <Button key={o} type="button" size="sm" variant={on ? "default" : "outline"} aria-pressed={on} onClick={() => onChange(on ? value.filter((v) => v !== o) : [...value, o])}>
              {toLabel(o)}
            </Button>
          );
        })}
      </div>
    </fieldset>
  );
}

export function BusyButton({ busy, children, ...props }: React.ComponentProps<typeof Button> & { busy?: boolean }) {
  return <Button {...props} disabled={busy || props.disabled}>{busy && <Loader2 className="animate-spin" aria-hidden />}{children}</Button>;
}

export function Bullets({ title, items, className }: { title: string; items: string[] | undefined; className?: string }) {
  if (!items?.length) return null;
  return (
    <div className={className}>
      <h4 className="mb-1 text-sm font-medium">{title}</h4>
      <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
    </div>
  );
}

export function Chips({ items, tone = "plain", empty }: { items: string[]; tone?: "plain" | "good" | "wait"; empty?: string }) {
  if (!items.length) return empty ? <p className="text-sm text-muted-foreground">{empty}</p> : null;
  return <div className="flex flex-wrap gap-1.5">{items.map((t) => <span key={t} className={cn("rounded-full px-2.5 py-0.5 text-xs", TONES[tone])}>{t}</span>)}</div>;
}

/** Text written by Claude. react-markdown does not render raw HTML. */
export function Prose({ children }: { children: string }) {
  return <div className="prose-plain"><Markdown>{children}</Markdown></div>;
}
