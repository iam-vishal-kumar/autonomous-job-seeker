"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { CalendarClock, KanbanSquare, List, Mail, Pencil, Play, Plus, RefreshCw, Send, ShieldCheck, Sparkles, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { BusyButton, Choice, Confirm, Empty, Field, Load, PageHeader, Pager, Panel, Status, TagInput } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { api, query } from "@/lib/api";
import { ago, date, dateTime, label, STATUSES } from "@/lib/format";
import { useAction, useApi, useDebounced, useParams, whileWaiting } from "@/lib/hooks";
import type { ApplicationSummary, Approval, EmailDraft, EmailMessage, Integration, Page, Run, Schedule } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ApplicationSheet, nextStatuses } from "./application-sheet";

const SIZE = 20;

// --- pipeline ------------------------------------------------------------------------------------

const COLUMNS: { key: string; title: string; statuses: string[] }[] = [
  { key: "saved", title: "Saved", statuses: ["discovered", "saved", "matched"] },
  ...["draft", "pending_approval", "applied", "assessment", "shortlisted", "interview", "offer", "rejected", "withdrawn"].map((s) => ({ key: s, title: label(s), statuses: [s] })),
];

function Board({ items, onOpen }: { items: ApplicationSummary[]; onOpen: (id: string) => void }) {
  const [dragged, setDragged] = useState<ApplicationSummary | null>(null);
  const move = useAction(({ id, status }: { id: string; status: string }) => api.post(`/applications/${id}/status`, { status }), { success: "Status updated" });
  const allowed = dragged ? nextStatuses(dragged) : [];
  const drop = (event: React.DragEvent, status: string) => {
    event.preventDefault();
    const card = items.find((a) => a.id === event.dataTransfer.getData("text/plain"));
    if (card && card.status !== status) {
      if (nextStatuses(card).includes(status)) move.mutate({ id: card.id, status });
      else toast.error(status === "pending_approval" ? "Open the application and use “Request approval”." : card.submitted_at ? "This application was already submitted." : "Confirm that you submitted it first. Open the application to do that.");
    }
    setDragged(null);
  };
  return (
    <div className="flex gap-3 overflow-x-auto pb-3" role="list" aria-label="Pipeline" tabIndex={0}>
      {COLUMNS.map((c) => {
        const cards = items.filter((a) => c.statuses.includes(a.status));
        return (
          <section key={c.key} role="listitem" aria-label={`${c.title}, ${cards.length}`} data-column={c.key} onDragOver={(e) => e.preventDefault()} onDrop={(e) => drop(e, c.key)}
            className={cn("w-60 shrink-0 rounded-xl bg-muted p-2.5", dragged && allowed.includes(c.key) && "ring-2 ring-ring")}>
            <h3 className="mb-2 flex justify-between px-1 text-sm font-medium">{c.title}<span className="text-muted-foreground">{cards.length}</span></h3>
            <ul className="min-h-16 space-y-2">
              {cards.map((a) => (
                <li key={a.id} draggable onDragStart={(e) => {
                  e.dataTransfer.setData("text/plain", a.id);
                  setTimeout(() => setDragged(a)); // changing the page during dragstart would cancel the drag
                }} onDragEnd={() => setDragged(null)} className="cursor-grab rounded-lg border bg-card p-3">
                  <button type="button" className="text-left text-sm font-medium hover:underline" onClick={() => onOpen(a.id)}>{a.job_title}</button>
                  <p className="text-xs text-muted-foreground">{a.company}</p>
                  <p className="mt-1.5 text-xs text-muted-foreground">{a.submitted_at ? `Applied ${date(a.submitted_at)}` : `Updated ${ago(a.updated_at)}`}</p>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

function Pipeline({ onOpen }: { onOpen: (id: string) => void }) {
  const { get, set } = useParams();
  const board = get("view") !== "table";
  const page = Number(get("page")) || 1;
  const [text, setText] = useState(get("q"));
  const q = useDebounced(text);
  useEffect(() => {
    if (q !== get("q")) set({ q, page: null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);
  const status = get("status");
  const apps = useApi<Page<ApplicationSummary>>(`/applications${query({ q: get("q"), status, page: board ? 1 : page, page_size: board ? 100 : SIZE })}`, { poll: (d) => whileWaiting(d?.items) });
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Input aria-label="Search applications" placeholder="Search by job or company" className="max-w-xs bg-card" value={text} onChange={(e) => setText(e.target.value)} />
        <Choice aria-label="Status" className="w-48" any="Any status" value={status} onChange={(s) => set({ status: s, page: null })} options={STATUSES} />
        <div className="ml-auto flex gap-1" role="group" aria-label="View">
          <Button size="sm" variant={board ? "default" : "outline"} aria-pressed={board} onClick={() => set({ view: null, page: null })}><KanbanSquare />Board</Button>
          <Button size="sm" variant={board ? "outline" : "default"} aria-pressed={!board} onClick={() => set({ view: "table" })}><List />Table</Button>
        </div>
      </div>
      <Load query={apps}>{(data) => data.total === 0 ? (
        <Panel><Empty icon={KanbanSquare} title={get("q") || status ? "Nothing matches" : "No applications yet"} action={!get("q") && !status && <Button asChild size="sm"><Link href="/jobs">Find jobs</Link></Button>}>Save a job or prepare an application to start tracking it.</Empty></Panel>
      ) : board ? (
        <><Board items={data.items} onOpen={onOpen} />{data.total > 100 && <p className="text-sm text-muted-foreground">Showing the 100 most recent of {data.total}. Use the table for all of them.</p>}</>
      ) : (
        <Panel>
          <Table>
            <TableHeader><TableRow><TableHead>Job</TableHead><TableHead>Status</TableHead><TableHead className="hidden sm:table-cell">Submitted</TableHead><TableHead className="hidden sm:table-cell">Updated</TableHead></TableRow></TableHeader>
            <TableBody>{data.items.map((a) => (
              <TableRow key={a.id}>
                <TableCell><button type="button" className="text-left font-medium hover:underline" onClick={() => onOpen(a.id)}>{a.job_title}</button><p className="text-xs text-muted-foreground">{a.company}</p></TableCell>
                <TableCell><Status value={a.status} /></TableCell><TableCell className="hidden sm:table-cell">{date(a.submitted_at) || "–"}</TableCell><TableCell className="hidden text-muted-foreground sm:table-cell">{ago(a.updated_at)}</TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
          <Pager page={page} size={SIZE} total={data.total} onPage={(p) => set({ page: String(p) })} />
        </Panel>
      )}</Load>
    </>
  );
}

// --- approvals -----------------------------------------------------------------------------------

type ApplicationPayload = { company: string; job_title: string; resume: { version_id: string; title: string; version: number } | null; cover_letter: string | null; fields: Record<string, unknown>; submission_method: string; submission_url: string };
type EmailPayload = { to: string; from: string; subject: string; body: string; provider: string };

const Row = ({ name, children }: { name: string; children: React.ReactNode }) => <div className="grid gap-1 py-2 sm:grid-cols-[9rem_1fr]"><dt className="text-sm text-muted-foreground">{name}</dt><dd className="min-w-0 text-sm break-words">{children}</dd></div>;

function ApprovalCard({ approval }: { approval: Approval }) {
  const decide = useAction((yes: boolean) => api.post(`/approvals/${approval.id}/${yes ? "approve" : "reject"}`), { success: "Your decision is saved" });
  const get = useAction((path: string) => api.download(path));
  const email = approval.kind === "send_email" ? (approval.payload as unknown as EmailPayload) : null;
  const app = email ? null : (approval.payload as unknown as ApplicationPayload);
  const automatic = app?.submission_method === "greenhouse_api";
  const title = email ? `Email to ${email.to}` : `${app!.job_title} at ${app!.company}`;
  const pending = approval.status === "pending";
  return (
    <li><Panel>
      <div className="mb-2 flex flex-wrap items-start justify-between gap-2"><div><p className="text-xs text-muted-foreground">{label(approval.kind)}</p><h3 className="font-semibold">{title}</h3></div><Status value={approval.status} /></div>
      <dl className="divide-y">
        {email ? <><Row name="From">{email.from}</Row><Row name="To">{email.to}</Row><Row name="Subject">{email.subject}</Row><Row name="Message"><p className="whitespace-pre-line">{email.body}</p></Row></> : app && (
          <>
            <Row name="Resume">{app.resume ? <Button size="xs" variant="outline" onClick={() => get.mutate(`/resumes/versions/${app.resume!.version_id}/export?format=pdf`)}>{app.resume.title} · version {app.resume.version}</Button> : "None"}</Row>
            <Row name="Cover letter">{app.cover_letter ? <p className="whitespace-pre-line">{app.cover_letter}</p> : "None"}</Row>
            {Object.entries(app.fields).filter(([k, v]) => k !== "answers" && v).map(([k, v]) => <Row key={k} name={label(k.replace("_url", ""))}>{String(v)}</Row>)}
            {Object.entries((app.fields.answers as Record<string, string>) ?? {}).map(([k, v]) => <Row key={k} name={`Answer: ${label(k)}`}>{v}</Row>)}
            <Row name="How it is sent">{automatic ? "Through Greenhouse, as soon as you approve" : "By you, on the company’s site. Approving sends nothing."}</Row>
            <Row name="Official page"><a className="text-brand underline" href={app.submission_url} target="_blank" rel="noopener noreferrer">{app.submission_url}</a></Row>
          </>
        )}
      </dl>
      {pending ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t pt-4">
          <Confirm title={email ? "Send this email?" : automatic ? "Submit this application?" : "Approve this application?"} confirm={email ? "Approve and send" : automatic ? "Approve and submit" : "Approve"} onConfirm={() => decide.mutate(true)}
            description={email ? `It is sent from ${email.from} to ${email.to}. It cannot be taken back.` : automatic ? `Your resume and the details above go to ${app!.company}. This cannot be taken back.` : "You then submit it on the company’s site and confirm it here."}>
            <BusyButton busy={decide.isPending}><ShieldCheck />Approve</BusyButton>
          </Confirm>
          <Button variant="outline" disabled={decide.isPending} onClick={() => decide.mutate(false)}>Reject</Button>
          <span className="text-xs text-muted-foreground">Expires {dateTime(approval.expires_at)}</span>
        </div>
      ) : <p className="mt-2 text-xs text-muted-foreground">Decided {dateTime(approval.decided_at)}{approval.decision_note && ` · ${approval.decision_note}`}{approval.application_id && <> · <Link className="text-brand underline" href={`/applications?open=${approval.application_id}`}>Open application</Link></>}</p>}
    </Panel></li>
  );
}

function Approvals() {
  const [status, setStatus] = useState("pending");
  const [page, setPage] = useState(1);
  const approvals = useApi<Page<Approval>>(`/approvals${query({ status, page, page_size: 10 })}`, { poll: 15_000 });
  return (
    <>
      <Choice aria-label="Show" className="mb-4 w-52" any="All" value={status} onChange={(s) => { setStatus(s); setPage(1); }} options={[{ value: "pending", label: "Waiting for you" }, "approved", "rejected", "expired"]} />
      <Load query={approvals}>{(data) => data.total === 0 ? <Panel><Empty icon={ShieldCheck} title={status === "pending" ? "Nothing needs your approval" : "Nothing here"}>Applications and emails wait here until you decide.</Empty></Panel> : (
        <><ul className="space-y-4">{data.items.map((a) => <ApprovalCard key={a.id} approval={a} />)}</ul><Pager page={page} size={10} total={data.total} onPage={setPage} /></>
      )}</Load>
    </>
  );
}

// --- email ---------------------------------------------------------------------------------------

const draftSchema = z.object({ to_address: z.union([z.email("Enter a valid email address"), z.literal("")]), subject: z.string().trim().min(1, "Enter a subject"), body: z.string().trim().min(1, "Write a message") });

function DraftDialog({ draft, onClose }: { draft: EmailDraft | null; onClose: () => void }) {
  const form = useForm({ resolver: zodResolver(draftSchema), defaultValues: { to_address: draft?.to_address ?? "", subject: draft?.subject ?? "", body: draft?.body ?? "" } });
  const { errors } = form.formState;
  const save = useAction((v: z.infer<typeof draftSchema>) => (draft ? api.patch(`/email/drafts/${draft.id}`, { ...v, to_address: v.to_address || null }) : api.post("/email/drafts", v)), { success: "Draft saved", onDone: onClose });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader><DialogTitle>{draft ? "Edit draft" : "New email"}</DialogTitle><DialogDescription>Saved here only. It is sent after you approve it.</DialogDescription></DialogHeader>
        <form noValidate className="space-y-4" onSubmit={form.handleSubmit((v) => save.mutate(v))}>
          <Field label="To" error={errors.to_address?.message}>{(p) => <Input {...p} type="email" {...form.register("to_address")} />}</Field>
          <Field label="Subject" error={errors.subject?.message}>{(p) => <Input {...p} {...form.register("subject")} />}</Field>
          <Field label="Message" error={errors.body?.message}>{(p) => <Textarea {...p} rows={9} {...form.register("body")} />}</Field>
          <DialogFooter><BusyButton type="submit" busy={save.isPending}>Save draft</BusyButton></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function FollowUpDialog({ onClose }: { onClose: () => void }) {
  const apps = useApi<Page<ApplicationSummary>>("/applications?page_size=100");
  const [app, setApp] = useState("");
  const write = useAction(() => api.post("/email/drafts/follow-up", { application_id: app }), { success: "Draft written. Please check it.", onDone: onClose });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader><DialogTitle>Draft a follow-up</DialogTitle><DialogDescription>Gemini writes a short email about one application. You edit and approve it.</DialogDescription></DialogHeader>
        <Field label="Application" hint="Only applications you submitted are listed.">{(p) => <Choice {...p} value={app} onChange={setApp} options={(apps.data?.items ?? []).filter((a) => a.submitted_at).map((a) => ({ value: a.id, label: `${a.job_title} – ${a.company}` }))} />}</Field>
        <DialogFooter><BusyButton busy={write.isPending} disabled={!app} onClick={() => write.mutate()}><Sparkles />Write draft</BusyButton></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Email() {
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<EmailDraft | "new" | null>(null);
  const [following, setFollowing] = useState(false);
  const accounts = useApi<Integration[]>("/integrations");
  const messages = useApi<Page<EmailMessage>>(`/email/messages${query({ category, page, page_size: SIZE })}`);
  const drafts = useApi<EmailDraft[]>("/email/drafts", { poll: whileWaiting });
  const connected = accounts.data?.find((a) => a.connected && a.status !== "expired");
  const sync = useAction(() => api.post<{ added: number }>("/email/sync"), { success: (r) => `${r.added} new recruitment emails` });
  const remove = useAction((id: string) => api.delete(`/email/drafts/${id}`), { success: "Draft deleted" });
  const request = useAction((id: string) => api.post(`/email/drafts/${id}/request-approval`), { success: "Ready for your approval" });
  const toMailbox = useAction((id: string) => api.post(`/email/drafts/${id}/save-to-mailbox`), { success: "Saved in your mailbox’s Drafts folder" });
  return (
    <div className="space-y-4">
      {accounts.data && !connected && <p className="rounded-xl border border-warning/40 bg-warning/10 p-4 text-sm">No email account is connected, so nothing can be read or sent. <Link className="font-medium text-brand underline" href="/settings?tab=integrations">Connect Google or Microsoft</Link>.</p>}
      <Panel title="Drafts" action={<div className="flex gap-2"><Button size="sm" variant="outline" onClick={() => setFollowing(true)}><Sparkles />Draft a follow-up</Button><Button size="sm" onClick={() => setEditing("new")}><Plus />New email</Button></div>}>
        <Load query={drafts} rows={2}>{(list) => list.length === 0 ? <Empty icon={Send} title="No drafts" /> : (
          <ul className="divide-y">{list.map((d) => {
            const open = ["draft", "failed"].includes(d.status);
            return (
              <li key={d.id} className="flex flex-wrap items-center gap-2 py-3">
                <div className="min-w-52 flex-1"><p className="text-sm font-medium">{d.subject}</p><p className="text-xs text-muted-foreground">{d.to_address || "No recipient yet"} · {d.sent_at ? `sent ${dateTime(d.sent_at)}` : ago(d.created_at)}</p>{d.last_error && <p className="text-xs text-destructive">{d.last_error}</p>}</div>
                <Status value={d.status} />
                {open && <>
                  <Button size="icon-sm" variant="ghost" aria-label={`Edit “${d.subject}”`} onClick={() => setEditing(d)}><Pencil /></Button>
                  {connected && <BusyButton size="sm" variant="outline" busy={toMailbox.isPending && toMailbox.variables === d.id} onClick={() => toMailbox.mutate(d.id)}>Save to mailbox</BusyButton>}
                  <BusyButton size="sm" disabled={!d.to_address || !connected} busy={request.isPending && request.variables === d.id} onClick={() => request.mutate(d.id)}>Request approval</BusyButton>
                  <Confirm title="Delete this draft?" description="This cannot be undone." confirm="Delete" danger onConfirm={() => remove.mutate(d.id)}><Button size="icon-sm" variant="ghost" aria-label={`Delete “${d.subject}”`}><Trash2 /></Button></Confirm>
                </>}
              </li>
            );
          })}</ul>
        )}</Load>
      </Panel>
      <Panel title="Recruitment email" action={<div className="flex gap-2"><Choice aria-label="Category" className="w-44" any="All categories" value={category} onChange={(c) => { setCategory(c); setPage(1); }} options={["interview", "assessment", "offer", "rejection", "confirmation", "other"]} /><BusyButton variant="outline" disabled={!connected} busy={sync.isPending} onClick={() => sync.mutate()}><RefreshCw />Check now</BusyButton></div>}>
        <Load query={messages}>{(data) => data.total === 0 ? <Empty icon={Mail} title="No recruitment email">{connected ? "Matching emails from your inbox appear here." : "Connect an account to see interview invitations and replies here."}</Empty> : (
          <><ul className="divide-y">{data.items.map((m) => (
            <li key={m.id} className="py-3"><div className="flex flex-wrap items-center gap-2"><p className="mr-auto text-sm font-medium">{m.subject}</p><Status value={m.category} /><span className="text-xs text-muted-foreground">{dateTime(m.received_at)}</span></div>
              <p className="text-xs text-muted-foreground">{m.sender}{m.application_id && <> · <Link className="text-brand underline" href={`/applications?open=${m.application_id}`}>Linked application</Link></>}</p><p className="mt-1 text-sm text-muted-foreground">{m.snippet}</p></li>
          ))}</ul><Pager page={page} size={SIZE} total={data.total} onPage={setPage} /></>
        )}</Load>
      </Panel>
      {editing && <DraftDialog draft={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      {following && <FollowUpDialog onClose={() => setFollowing(false)} />}
    </div>
  );
}

// --- automation ----------------------------------------------------------------------------------

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const scheduleSchema = z.object({
  name: z.string().trim().min(1, "Enter a name"), frequency: z.enum(["manual", "daily", "weekly"]), hour: z.string(), weekday: z.string(), timezone: z.string(),
  keywords: z.array(z.string()), locations: z.array(z.string()), categories: z.array(z.string()),
  min_match_score: z.coerce.number<string>().int().min(0, "From 0 to 100").max(100, "From 0 to 100"),
  max_applications_per_day: z.coerce.number<string>().int().min(0, "From 0 to 25").max(25, "From 0 to 25"), prepare_applications: z.boolean(), enabled: z.boolean(),
});

const toBody = (s: Schedule) => Object.fromEntries(Object.entries(s).filter(([k]) => !["id", "created_at", "next_run_at", "last_run_at"].includes(k)));

function ScheduleDialog({ schedule, onClose }: { schedule: Schedule | null; onClose: () => void }) {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const form = useForm({
    resolver: zodResolver(scheduleSchema),
    defaultValues: {
      name: schedule?.name ?? "", frequency: schedule?.frequency ?? "daily", hour: String(schedule?.hour ?? 9), weekday: String(schedule?.weekday ?? 0), timezone: schedule?.timezone ?? zone,
      keywords: schedule?.keywords ?? [], locations: schedule?.locations ?? [], categories: schedule?.categories ?? [],
      min_match_score: String(schedule?.min_match_score ?? 60), max_applications_per_day: String(schedule?.max_applications_per_day ?? 3), prepare_applications: schedule?.prepare_applications ?? true, enabled: schedule?.enabled ?? true,
    },
  });
  const { errors } = form.formState;
  const frequency = useWatch({ control: form.control, name: "frequency" });
  const save = useAction((v: z.output<typeof scheduleSchema>) => { const body = { ...v, hour: Number(v.hour), weekday: Number(v.weekday) }; return schedule ? api.put(`/automation/${schedule.id}`, body) : api.post("/automation", body); }, { success: "Automation saved", onDone: onClose });
  const tags = (name: "keywords" | "locations" | "categories", text: string, hint: string) => <Field label={text} hint={hint}>{(p) => <Controller control={form.control} name={name} render={({ field }) => <TagInput {...p} value={field.value} onChange={field.onChange} />} />}</Field>;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader><DialogTitle>{schedule ? "Edit automation" : "New automation"}</DialogTitle><DialogDescription>Finds and scores jobs on a schedule. Applications it prepares always wait for your approval.</DialogDescription></DialogHeader>
        <form noValidate className="space-y-4" onSubmit={form.handleSubmit((v) => save.mutate(v))}>
          <Field label="Name" error={errors.name?.message}>{(p) => <Input {...p} {...form.register("name")} />}</Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Runs">{(p) => <Controller control={form.control} name="frequency" render={({ field }) => <Choice {...p} value={field.value} onChange={field.onChange} options={[{ value: "daily", label: "Every day" }, { value: "weekly", label: "Every week" }, { value: "manual", label: "Only when I start it" }]} />} />}</Field>
            {frequency !== "manual" && <Field label="At">{(p) => <Controller control={form.control} name="hour" render={({ field }) => <Choice {...p} value={field.value} onChange={field.onChange} options={Array.from({ length: 24 }, (_, h) => ({ value: String(h), label: `${String(h).padStart(2, "0")}:00` }))} />} />}</Field>}
            {frequency === "weekly" && <Field label="On">{(p) => <Controller control={form.control} name="weekday" render={({ field }) => <Choice {...p} value={field.value} onChange={field.onChange} options={DAYS.map((d, i) => ({ value: String(i), label: d }))} />} />}</Field>}
            {frequency !== "manual" && <Field label="Time zone">{(p) => <Controller control={form.control} name="timezone" render={({ field }) => <Choice {...p} value={field.value} onChange={field.onChange} options={[...new Set([field.value, "UTC", ...Intl.supportedValuesOf("timeZone")])].map((z) => ({ value: z, label: z }))} />} />}</Field>}
            <Field label="Minimum match (%)" error={errors.min_match_score?.message}>{(p) => <Input {...p} type="number" min={0} max={100} {...form.register("min_match_score")} />}</Field>
            <Field label="Most applications per day" error={errors.max_applications_per_day?.message}>{(p) => <Input {...p} type="number" min={0} max={25} {...form.register("max_applications_per_day")} />}</Field>
          </div>
          {tags("keywords", "Keywords", "Leave empty to use your target roles.")}{tags("locations", "Locations", "Leave empty for any location.")}{tags("categories", "Job categories", "Added to the search, e.g. Engineering.")}
          <Controller control={form.control} name="prepare_applications" render={({ field }) => <Label className="font-normal"><Checkbox checked={field.value} onCheckedChange={(v) => field.onChange(v === true)} />Prepare applications for my approval</Label>} />
          <DialogFooter><BusyButton type="submit" busy={save.isPending}>Save</BusyButton></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function Automation() {
  const schedules = useApi<Schedule[]>("/automation");
  const [editing, setEditing] = useState<Schedule | "new" | null>(null);
  const run = useAction((id: string) => api.post<Run>(`/automation/${id}/run`), { success: "Started. Follow it in the Agent Center." });
  const toggle = useAction((s: Schedule) => api.put(`/automation/${s.id}`, { ...toBody(s), enabled: !s.enabled }), { success: "Automation updated" });
  const remove = useAction((id: string) => api.delete(`/automation/${id}`), { success: "Automation deleted" });
  const when = (s: Schedule) => (s.frequency === "manual" ? "Runs only when you start it" : `${s.frequency === "weekly" ? `Every ${DAYS[s.weekday ?? 0]}` : "Every day"} at ${String(s.hour).padStart(2, "0")}:00 (${s.timezone})`);
  return (
    <Panel title="Automated job search" action={<Button size="sm" onClick={() => setEditing("new")}><Plus />New automation</Button>}>
      <Load query={schedules}>{(list) => list.length === 0 ? <Empty icon={CalendarClock} title="No automation yet">Let CareerSync look for jobs every day or week. It never submits anything without you.</Empty> : (
        <ul className="divide-y">{list.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center gap-3 py-4">
            <Switch checked={s.enabled} aria-label={`${s.name} is on`} disabled={toggle.isPending} onCheckedChange={() => toggle.mutate(s)} />
            <div className="min-w-56 flex-1"><p className="font-medium">{s.name}</p><p className="text-sm text-muted-foreground">{when(s)} · {s.min_match_score}% match or better{s.prepare_applications ? ` · up to ${s.max_applications_per_day} a day` : " · only finds jobs"}</p><p className="text-xs text-muted-foreground">{s.next_run_at ? `Next: ${dateTime(s.next_run_at)}` : "Not scheduled"} · Last: {ago(s.last_run_at)}</p></div>
            <BusyButton size="sm" variant="outline" busy={run.isPending && run.variables === s.id} onClick={() => run.mutate(s.id)}><Play />Run now</BusyButton>
            <Button size="icon-sm" variant="ghost" aria-label={`Edit ${s.name}`} onClick={() => setEditing(s)}><Pencil /></Button>
            <Confirm title="Delete this automation?" description="Past runs and applications are kept." confirm="Delete" danger onConfirm={() => remove.mutate(s.id)}><Button size="icon-sm" variant="ghost" aria-label={`Delete ${s.name}`}><Trash2 /></Button></Confirm>
          </li>
        ))}</ul>
      )}</Load>
      {editing && <ScheduleDialog schedule={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
    </Panel>
  );
}

export function ApplicationsPage() {
  const { get, set } = useParams();
  const pending = useApi<Page<Approval>>("/approvals?status=pending&page_size=1", { poll: 15_000 });
  const open = (id: string | null) => set({ open: id });
  return (
    <>
      <PageHeader title="Applications & Automation" description="Every application, from saved to offer. Nothing is sent without your approval." />
      <Tabs value={get("tab") || "pipeline"} onValueChange={(tab) => set({ tab, page: null, status: null, q: null })}>
        <TabsList className="h-auto flex-wrap"><TabsTrigger value="pipeline">Pipeline</TabsTrigger><TabsTrigger value="approvals">Approvals{!!pending.data?.total && ` (${pending.data.total})`}</TabsTrigger><TabsTrigger value="email">Email</TabsTrigger><TabsTrigger value="automation">Automation</TabsTrigger></TabsList>
        <TabsContent value="pipeline"><Pipeline onOpen={open} /></TabsContent>
        <TabsContent value="approvals"><Approvals /></TabsContent>
        <TabsContent value="email"><Email /></TabsContent>
        <TabsContent value="automation"><Automation /></TabsContent>
      </Tabs>
      <ApplicationSheet key={get("open")} id={get("open")} onClose={() => open(null)} />
    </>
  );
}
