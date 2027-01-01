"use client";

import { Bell, CheckCircle2, ExternalLink, FileText, MessageSquarePlus, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { BusyButton, Choice, Failure, Field, Loading, Status } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import { date, dateTime, label } from "@/lib/format";
import { useAction, useApi, whileWaiting } from "@/lib/hooks";
import type { Application, FormValues, Letter, Readiness, Resume } from "@/lib/types";

const BEFORE = ["saved", "draft"];
const AFTER = ["applied", "assessment", "shortlisted", "interview", "offer", "rejected"];

/** The moves the server allows from here. */
export function nextStatuses(app: { status: string; submitted_at: string | null }): string[] {
  if (app.status === "pending_approval") return ["withdrawn"];
  return [...(app.submitted_at ? AFTER : BEFORE), "withdrawn"].filter((s) => s !== app.status);
}

const FIELDS = [["full_name", "Full name"], ["email", "Email"], ["phone", "Phone"], ["location", "Location"], ["linkedin_url", "LinkedIn"], ["github_url", "GitHub"], ["portfolio_url", "Portfolio"]] as const;

function DraftForm({ app }: { app: Application }) {
  const [form, setForm] = useState<FormValues>(app.form_data);
  const resumes = useApi<Resume[]>("/resumes");
  const letters = useApi<Letter[]>(`/resumes/cover-letters?job_id=${app.job_id}`);
  const readiness = useApi<Readiness>(`/applications/${app.id}/readiness`);
  const save = useAction((body: object) => api.patch(`/applications/${app.id}`, body), { success: "Application saved" });
  const request = useAction(() => api.post(`/applications/${app.id}/request-approval`), { success: "Ready for your approval" });
  const versions = (resumes.data ?? []).flatMap((r) => r.versions.map((v) => ({ value: v.id, label: `${r.title} · version ${v.version}` })));
  const dirty = JSON.stringify(form) !== JSON.stringify(app.form_data);
  const automatic = app.submission_method === "greenhouse_api";
  return (
    <section className="space-y-4 rounded-xl border p-4">
      <h3 className="font-semibold">Prepare</h3>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Resume">{(p) => <Choice {...p} any="None" value={app.resume_version_id} onChange={(v) => save.mutate({ resume_version_id: v || null })} options={versions} />}</Field>
        <Field label="Cover letter">{(p) => <Choice {...p} any="None" value={app.cover_letter_id} onChange={(v) => save.mutate({ cover_letter_id: v || null })} options={(letters.data ?? []).map((l) => ({ value: l.id, label: `Version ${l.version}` }))} />}</Field>
        {FIELDS.map(([name, text]) => <Field key={name} label={text}>{(p) => <Input {...p} value={form[name] ?? ""} onChange={(e) => setForm({ ...form, [name]: e.target.value || null })} />}</Field>)}
        {readiness.data?.questions.map((q) => (
          <Field key={q.name} label={q.label} className="sm:col-span-2">{(p) => {
            const value = form.answers?.[q.name] ?? "";
            const change = (v: string) => setForm({ ...form, answers: { ...form.answers, [q.name]: v } });
            return q.options.length ? <Choice {...p} value={value} onChange={change} options={q.options} /> : <Textarea {...p} rows={2} value={value} onChange={(e) => change(e.target.value)} />;
          }}</Field>
        ))}
      </div>
      {readiness.data && readiness.data.problems.length > 0 && <ul className="list-disc space-y-1 rounded-lg bg-warning/14 py-3 pr-3 pl-8 text-sm text-warning" aria-label="Before you can continue">{readiness.data.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
      <div className="flex flex-wrap gap-2">
        <BusyButton variant="outline" disabled={!dirty} busy={save.isPending} onClick={() => save.mutate({ form_data: form })}>Save details</BusyButton>
        <BusyButton disabled={dirty || !readiness.data?.ready} busy={request.isPending} onClick={() => request.mutate()}><ShieldCheck />Request approval</BusyButton>
      </div>
      <p className="text-xs text-muted-foreground">{automatic ? "After you approve, it is sent through Greenhouse." : "This employer’s site does not accept applications from other apps. After you approve, submit it there yourself with these documents."}</p>
    </section>
  );
}

function ConfirmSubmitted({ app }: { app: Application }) {
  const [open, setOpen] = useState(false);
  const [reference, setReference] = useState("");
  const confirm = useAction(() => api.post(`/applications/${app.id}/confirm-submitted`, { reference: reference || null }), { success: "Marked as applied. A follow-up reminder is set.", onDone: () => setOpen(false) });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button variant="outline"><CheckCircle2 />I submitted this myself</Button></DialogTrigger>
      <DialogContent>
        <DialogHeader><DialogTitle>Did you submit it on {app.company}’s site?</DialogTitle><DialogDescription>Confirm only after the site accepted your application.</DialogDescription></DialogHeader>
        <Field label="Confirmation number (optional)">{(p) => <Input {...p} value={reference} onChange={(e) => setReference(e.target.value)} />}</Field>
        <DialogFooter><BusyButton busy={confirm.isPending} onClick={() => confirm.mutate()}>Yes, I submitted it</BusyButton></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function AddNote({ id }: { id: string }) {
  const [text, setText] = useState("");
  const add = useAction(() => api.post(`/applications/${id}/notes`, { text }), { success: "Note added", onDone: () => setText("") });
  return (
    <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
      <Field label="Add a note">{(p) => <Textarea {...p} rows={2} value={text} onChange={(e) => setText(e.target.value)} />}</Field>
      <BusyButton size="sm" variant="outline" type="submit" busy={add.isPending} disabled={!text.trim()}><MessageSquarePlus />Add note</BusyButton>
    </form>
  );
}

function AddReminder({ id }: { id: string }) {
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const add = useAction(() => api.post(`/applications/${id}/reminders`, { title, due_at: new Date(due).toISOString() }), { success: "Reminder set", onDone: () => { setTitle(""); setDue(""); } });
  return (
    <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Remind me to">{(p) => <Input {...p} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field>
        <Field label="When">{(p) => <Input {...p} type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} />}</Field>
      </div>
      <BusyButton size="sm" variant="outline" type="submit" busy={add.isPending} disabled={!title.trim() || !due}><Bell />Set reminder</BusyButton>
    </form>
  );
}

export function ApplicationSheet({ id, onClose }: { id: string; onClose: () => void }) {
  const query = useApi<Application>(id ? `/applications/${id}` : null, { poll: (a) => whileWaiting(a && [a]) });
  const move = useAction((status: string) => api.post(`/applications/${id}/status`, { status }), { success: "Status updated" });
  const get = useAction((path: string) => api.download(path));
  const app = query.data?.id === id ? query.data : undefined;
  const editable = app && ["discovered", "saved", "matched", "draft"].includes(app.status);
  const about = Object.entries(app?.company_info ?? {}).filter(([k, v]) => typeof v === "string" && k !== "board_token") as [string, string][];
  return (
    <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-2xl">
        <SheetHeader><SheetTitle className="pr-8 text-xl">{app?.job_title ?? "Application"}</SheetTitle><SheetDescription>{app ? [app.company, app.location].filter(Boolean).join(" · ") : "Loading"}</SheetDescription></SheetHeader>
        <div className="space-y-6 px-4 pb-8">
          {query.error ? <Failure error={query.error} retry={() => void query.refetch()} /> : !app ? <Loading /> : (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <Status value={app.status} />
                <Choice aria-label="Change status" className="w-44" value="" onChange={(s) => move.mutate(s)} placeholder="Change status" options={nextStatuses(app)} />
                <Button asChild variant="outline"><a href={app.apply_url} target="_blank" rel="noopener noreferrer"><ExternalLink />Official page</a></Button>
                <Button asChild variant="ghost"><Link href={`/jobs?job=${app.job_id}`}>Job details</Link></Button>
              </div>
              {app.submitted_at ? <p className="rounded-lg bg-success/12 p-3 text-sm">Submitted {dateTime(app.submitted_at)}, {app.confirmed_by === "provider" ? "confirmed by the provider" : "confirmed by you"}.{app.submission_reference && ` Reference: ${app.submission_reference}`}</p>
                : app.status === "pending_approval" ? <p className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-warning/14 p-3 text-sm">Waiting for your approval.<Button asChild size="sm"><Link href="/applications?tab=approvals">Review</Link></Button></p>
                : app.status !== "withdrawn" && <ConfirmSubmitted app={app} />}
              {editable && <DraftForm key={app.updated_at + app.status} app={app} />}
              {!editable && (app.resume_version_id || app.cover_letter) && (
                <section className="space-y-3"><h3 className="font-semibold">Documents</h3>
                  {app.resume_version_id && <Button size="sm" variant="outline" onClick={() => get.mutate(`/resumes/versions/${app.resume_version_id}/export?format=pdf`)}><FileText />{app.resume_label ?? "Resume"}</Button>}
                  {app.cover_letter && <details className="rounded-lg border p-3 text-sm"><summary className="cursor-pointer font-medium">Cover letter</summary><p className="mt-2 whitespace-pre-line">{app.cover_letter}</p></details>}
                </section>
              )}
              {about.length > 0 && <section><h3 className="mb-2 font-semibold">Company</h3><dl className="grid gap-2 text-sm sm:grid-cols-2">{about.map(([k, v]) => <div key={k}><dt className="text-xs text-muted-foreground">{label(k)}</dt><dd className="break-words">{v}</dd></div>)}</dl></section>}
              <AddNote id={app.id} /><AddReminder id={app.id} />
              <section><h3 className="mb-3 font-semibold">Timeline</h3>
                <ol className="space-y-3 border-l pl-4 text-sm">
                  {app.events.map((e) => <li key={e.id}><p className="font-medium">{e.to_status ? `${e.from_status ? `${label(e.from_status)} → ` : ""}${label(e.to_status)}` : label(e.kind)}</p>{e.detail && <p className="whitespace-pre-line">{e.detail}</p>}<p className="text-xs text-muted-foreground">{dateTime(e.created_at)} · {e.actor === "user" ? "you" : label(e.actor)}</p></li>)}
                  <li className="text-xs text-muted-foreground">Created {date(app.created_at)}</li>
                </ol>
              </section>
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
