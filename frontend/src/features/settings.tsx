"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { BusyButton, Confirm, Empty, Field, Load, PageHeader, Pager, Panel, Status } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, query } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, date, label } from "@/lib/format";
import { useAction, useApi, useDebounced, useParams } from "@/lib/hooks";
import type { Integration, JobSource, McpServer, Page, User } from "@/lib/types";
import { ProfileTab } from "./profile";

function Integrations() {
  const { get, set } = useParams();
  const list = useApi<Integration[]>("/integrations");
  const connect = useAction((key: string) => api.post<{ url: string }>(`/integrations/${key}/connect`), { onDone: ({ url }) => window.location.assign(url) });
  const disconnect = useAction((key: string) => api.delete(`/integrations/${key}`), { success: "Disconnected" });
  const [connected, error] = [get("connected"), get("error")];
  useEffect(() => {
    if (connected) toast.success("Account connected");
    if (error) toast.error(error);
    if (connected || error) set({ connected: null, error: null, provider: null });
  }, [connected, error, set]);
  return (
    <Load query={list}>{(items) => (
      <ul className="grid gap-4 md:grid-cols-2">{items.map((i) => (
        <li key={i.key}><Panel className="h-full space-y-3">
          <div className="flex items-start justify-between gap-2"><div><h3 className="font-medium">{i.name}</h3><p className="text-sm text-muted-foreground">{i.account_email ?? (i.key === "google" ? "Gmail and Google Calendar" : "Outlook mail and calendar")}</p></div><Status value={i.connected ? (i.status ?? "connected") : i.configured ? "not_connected" : "not_configured"} /></div>
          {i.last_error && <p className="text-sm text-destructive">{i.last_error}</p>}
          {!i.configured && i.setup && <p className="rounded-lg bg-muted p-3 text-sm whitespace-pre-line">{i.setup}</p>}
          <p className="text-xs text-muted-foreground">CareerSync reads recruitment email and calendar times. It sends an email or adds an event only when you say so.</p>
          <div className="flex gap-2">
            {(!i.connected || i.status === "expired") && <BusyButton size="sm" disabled={!i.configured} busy={connect.isPending} onClick={() => connect.mutate(i.key)}>{i.connected ? "Connect again" : "Connect"}</BusyButton>}
            {i.connected && <Confirm title={`Disconnect ${i.name}?`} description="CareerSync forgets its access to this account. Emails already listed here stay." confirm="Disconnect" danger onConfirm={() => disconnect.mutate(i.key)}><Button size="sm" variant="outline">Disconnect</Button></Confirm>}
          </div>
        </Panel></li>
      ))}</ul>
    )}</Load>
  );
}

const passwords = z.object({ current_password: z.string().min(1, "Enter your current password"), new_password: z.string().min(10, "Use at least 10 characters").max(128, "Use at most 128 characters"), again: z.string() })
  .refine((v) => v.new_password === v.again, { path: ["again"], message: "The passwords are not the same" });

function Account() {
  const { signOut } = useAuth();
  const form = useForm({ resolver: zodResolver(passwords), defaultValues: { current_password: "", new_password: "", again: "" } });
  const { errors } = form.formState;
  const [password, setPassword] = useState("");
  const change = useAction(({ current_password, new_password }: z.infer<typeof passwords>) => api.post("/users/me/password", { current_password, new_password }), { success: "Password changed. Sign in again.", onDone: () => void signOut() });
  const closeAll = useAction(() => api.post("/users/me/sessions/close"), { success: "Signed out everywhere", onDone: () => void signOut() });
  const remove = useAction(() => api.post("/users/me/delete", { password }), { success: "Your account is deleted", onDone: () => void signOut() });
  return (
    <div className="max-w-2xl space-y-4">
      <Panel title="Change password">
        <form noValidate className="space-y-4" onSubmit={form.handleSubmit((v) => change.mutate(v))}>
          <Field label="Current password" error={errors.current_password?.message}>{(p) => <Input {...p} type="password" autoComplete="current-password" {...form.register("current_password")} />}</Field>
          <Field label="New password" hint="At least 10 characters" error={errors.new_password?.message}>{(p) => <Input {...p} type="password" autoComplete="new-password" {...form.register("new_password")} />}</Field>
          <Field label="Repeat new password" error={errors.again?.message}>{(p) => <Input {...p} type="password" autoComplete="new-password" {...form.register("again")} />}</Field>
          <BusyButton type="submit" busy={change.isPending}>Change password</BusyButton>
        </form>
      </Panel>
      <Panel title="Sessions"><p className="mb-3 text-sm text-muted-foreground">Sign out on every device, including this one.</p><BusyButton variant="outline" busy={closeAll.isPending} onClick={() => closeAll.mutate()}>Sign out everywhere</BusyButton></Panel>
      <Panel title="Delete account">
        <p className="mb-3 text-sm text-muted-foreground">Deletes your profile, resumes, applications and history for good. Applications already sent to employers stay with them.</p>
        <Dialog onOpenChange={() => setPassword("")}>
          <DialogTrigger asChild><Button variant="destructive">Delete my account</Button></DialogTrigger>
          <DialogContent>
            <DialogHeader><DialogTitle>Delete your account?</DialogTitle><DialogDescription>This cannot be undone. Enter your password to confirm.</DialogDescription></DialogHeader>
            <Field label="Password">{(p) => <Input {...p} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
            <DialogFooter><BusyButton variant="destructive" disabled={!password} busy={remove.isPending} onClick={() => remove.mutate()}>Delete everything</BusyButton></DialogFooter>
          </DialogContent>
        </Dialog>
      </Panel>
    </div>
  );
}

type DeadLetter = { id: string; task: string; error: string; retries: number; created_at: string; resolved_at: string | null };

function Admin() {
  const { user: me } = useAuth();
  const [text, setText] = useState("");
  const [page, setPage] = useState(1);
  const q = useDebounced(text);
  const users = useApi<Page<User>>(`/users${query({ q, page, page_size: 20 })}`);
  const sources = useApi<JobSource[]>("/jobs/sources");
  const servers = useApi<McpServer[]>("/mcp/servers");
  const dead = useApi<DeadLetter[]>("/agents/dead-letters");
  const activate = useAction((u: User) => api.patch(`/users/${u.id}`, { is_active: !u.is_active }), { success: "User updated" });
  const source = useAction((s: JobSource) => api.patch(`/jobs/sources/${s.key}`, { enabled: !s.enabled }), { success: "Source updated" });
  const server = useAction((s: McpServer) => api.patch(`/mcp/servers/${s.key}`, { enabled: !s.enabled }), { success: "Server updated" });
  const replay = useAction((id: string) => api.post(`/agents/dead-letters/${id}/replay`), { success: "Task queued again" });
  return (
    <div className="space-y-4">
      <Panel title="Users" action={<Input aria-label="Search users" placeholder="Search by name or email" className="w-64" value={text} onChange={(e) => { setText(e.target.value); setPage(1); }} />}>
        <Load query={users}>{(data) => (<>
          <Table><TableHeader><TableRow><TableHead>User</TableHead><TableHead>Role</TableHead><TableHead className="hidden sm:table-cell">Joined</TableHead><TableHead className="hidden sm:table-cell">Last sign-in</TableHead><TableHead>Active</TableHead></TableRow></TableHeader>
            <TableBody>{data.items.map((u) => <TableRow key={u.id}><TableCell><p className="font-medium">{u.full_name}</p><p className="text-xs text-muted-foreground">{u.email}</p></TableCell><TableCell>{label(u.role)}</TableCell><TableCell className="hidden sm:table-cell">{date(u.created_at)}</TableCell><TableCell className="hidden sm:table-cell">{ago(u.last_login_at)}</TableCell><TableCell><Switch aria-label={`${u.email} is active`} checked={u.is_active} disabled={u.id === me?.id || activate.isPending} onCheckedChange={() => activate.mutate(u)} /></TableCell></TableRow>)}</TableBody></Table>
          <Pager page={page} size={20} total={data.total} onPage={setPage} />
        </>)}</Load>
      </Panel>
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Job sources"><Load query={sources}>{(list) => <ul className="divide-y">{list.filter((s) => s.key !== "manual").map((s) => <li key={s.key} className="flex items-center justify-between gap-3 py-2.5 text-sm"><span>{s.name}{!s.configured && <span className="block text-xs text-muted-foreground">{s.message}</span>}</span><Switch aria-label={`${s.name} is on`} checked={s.enabled} disabled={source.isPending} onCheckedChange={() => source.mutate(s)} /></li>)}</ul>}</Load></Panel>
        <Panel title="MCP servers"><Load query={servers}>{(list) => <ul className="divide-y">{list.map((s) => <li key={s.key} className="flex items-center justify-between gap-3 py-2.5 text-sm">{s.name}<Switch aria-label={`${s.name} is on`} checked={s.enabled} disabled={server.isPending} onCheckedChange={() => server.mutate(s)} /></li>)}</ul>}</Load></Panel>
      </div>
      <Panel title="Failed background tasks"><Load query={dead}>{(list) => list.length === 0 ? <Empty title="No failed tasks" /> : <ul className="divide-y">{list.map((d) => <li key={d.id} className="flex items-center gap-3 py-2.5 text-sm"><div className="min-w-0 flex-1"><p className="font-medium">{d.task}</p><p className="truncate text-xs text-muted-foreground">{ago(d.created_at)} · {d.retries} retries · {d.error}</p></div>{d.resolved_at ? <Status value="resolved" /> : <Button size="sm" variant="outline" disabled={replay.isPending} onClick={() => replay.mutate(d.id)}>Run again</Button>}</li>)}</ul>}</Load></Panel>
    </div>
  );
}

export function SettingsPage() {
  const { get, set } = useParams();
  const { user } = useAuth();
  const tabs = [["profile", "Profile"], ["background", "Experience & skills"], ["preferences", "Job preferences"], ["integrations", "Integrations"], ["account", "Account"], ...(user?.role === "admin" ? [["admin", "Administration"]] : [])] as [string, string][];
  return (
    <>
      <PageHeader title="Profile & Settings" description="Agents use only what you write here. Keep it accurate." />
      <Tabs value={get("tab") || "profile"} onValueChange={(tab) => set({ tab })}>
        <TabsList className="h-auto flex-wrap">{tabs.map(([key, name]) => <TabsTrigger key={key} value={key}>{name}</TabsTrigger>)}</TabsList>
        <TabsContent value="profile"><ProfileTab part="personal" /></TabsContent>
        <TabsContent value="background"><ProfileTab part="background" /></TabsContent>
        <TabsContent value="preferences"><ProfileTab part="preferences" /></TabsContent>
        <TabsContent value="integrations"><Integrations /></TabsContent>
        <TabsContent value="account"><Account /></TabsContent>
        {user?.role === "admin" && <TabsContent value="admin"><Admin /></TabsContent>}
      </Tabs>
    </>
  );
}
