"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { CalendarCheck, CalendarPlus, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { Bullets, BusyButton, Choice, Confirm, Empty, Field, Load, Panel, Status } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import { date, dateTime, label, toLocalInput } from "@/lib/format";
import { useAction, useApi, useParams } from "@/lib/hooks";
import type { ApplicationSummary, Integration, Interview, JobSummary, Mock, Page } from "@/lib/types";

const schema = z
  .object({ title: z.string().trim().min(1, "Enter a title"), starts: z.string().min(1, "Choose a start time"), ends: z.string().min(1, "Choose an end time"), location: z.string(), notes: z.string(), application_id: z.string() })
  .refine((v) => new Date(v.ends) > new Date(v.starts), { path: ["ends"], message: "The end must be after the start" });
type Values = z.infer<typeof schema>;

type Busy = { busy: { start: string; end: string }[] };

/** Asks the connected calendar whether the chosen time is free. */
function Availability({ starts, ends }: { starts: string; ends: string }) {
  const accounts = useApi<Integration[]>("/integrations");
  const check = useAction(() => api.get<Busy>(`/interviews/availability?start=${encodeURIComponent(new Date(starts).toISOString())}&end=${encodeURIComponent(new Date(ends).toISOString())}`));
  if (!accounts.data?.some((a) => a.connected) || !starts || !(new Date(ends) > new Date(starts))) return null;
  return (
    <div className="flex items-center gap-3 text-sm">
      <BusyButton type="button" size="sm" variant="outline" busy={check.isPending} onClick={() => check.mutate()}>Check my calendar</BusyButton>
      {check.data && <span role="status">{check.data.busy.length ? `You are busy: ${check.data.busy.map((b) => `${dateTime(b.start)} – ${dateTime(b.end)}`).join(", ")}` : "You are free at this time."}</span>}
    </div>
  );
}

function InterviewDialog({ interview, onClose }: { interview: Interview | null; onClose: () => void }) {
  const apps = useApi<Page<ApplicationSummary>>("/applications?page_size=100");
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: interview
      ? { title: interview.title, starts: toLocalInput(interview.starts_at), ends: toLocalInput(interview.ends_at), location: interview.location ?? "", notes: interview.notes ?? "", application_id: interview.application_id ?? "" }
      : { title: "", starts: "", ends: "", location: "", notes: "", application_id: "" },
  });
  const { errors } = form.formState;
  const [starts, ends] = useWatch({ control: form.control, name: ["starts", "ends"] });
  const save = useAction(
    ({ starts, ends, application_id, ...v }: Values) => {
      const body = { ...v, location: v.location || null, notes: v.notes || null, starts_at: new Date(starts).toISOString(), ends_at: new Date(ends).toISOString() };
      return interview ? api.patch(`/interviews/${interview.id}`, body) : api.post("/interviews", { ...body, application_id: application_id || null });
    },
    { success: "Interview saved", onDone: onClose },
  );
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader><DialogTitle>{interview ? "Edit interview" : "Add interview"}</DialogTitle><DialogDescription>You get a reminder before it starts.</DialogDescription></DialogHeader>
        <form noValidate className="space-y-4" onSubmit={form.handleSubmit((v) => save.mutate(v))}>
          <Field label="Title" error={errors.title?.message}>{(p) => <Input {...p} {...form.register("title")} />}</Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Starts" error={errors.starts?.message}>{(p) => <Input {...p} type="datetime-local" {...form.register("starts", { onChange: (e) => { if (!form.getValues("ends") && e.target.value) form.setValue("ends", toLocalInput(new Date(new Date(e.target.value).getTime() + 3_600_000))); } })} />}</Field>
            <Field label="Ends" error={errors.ends?.message}>{(p) => <Input {...p} type="datetime-local" {...form.register("ends")} />}</Field>
          </div>
          <Availability starts={starts} ends={ends} />
          {!interview && <Field label="Application">{(p) => <Controller control={form.control} name="application_id" render={({ field }) => <Choice {...p} any="None" value={field.value} onChange={field.onChange} options={(apps.data?.items ?? []).map((a) => ({ value: a.id, label: `${a.job_title} – ${a.company}` }))} />} />}</Field>}
          <Field label="Place or video link">{(p) => <Input {...p} {...form.register("location")} />}</Field>
          <Field label="Notes">{(p) => <Textarea {...p} rows={3} {...form.register("notes")} />}</Field>
          <DialogFooter><BusyButton type="submit" busy={save.isPending}>Save</BusyButton></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function Interviews() {
  const interviews = useApi<Interview[]>("/interviews");
  const [editing, setEditing] = useState<Interview | "new" | null>(null);
  const remove = useAction((id: string) => api.delete(`/interviews/${id}`), { success: "Interview deleted" });
  const sync = useAction((id: string) => api.post(`/interviews/${id}/calendar`), { success: "Your calendar confirmed the event" });
  const status = useAction(({ id, status }: { id: string; status: string }) => api.patch(`/interviews/${id}`, { status }), { success: "Interview updated" });
  return (
    <Panel title="Scheduled interviews" action={<Button size="sm" onClick={() => setEditing("new")}><Plus />Add interview</Button>}>
      <Load query={interviews}>{(list) => list.length === 0 ? <Empty icon={CalendarPlus} title="No interviews yet">Add one to get a reminder, and copy it to Google or Microsoft Calendar if you connected one.</Empty> : (
        <ul className="divide-y">
          {list.map((i) => (
            <li key={i.id} className="flex flex-wrap items-center gap-3 py-3">
              <div className="min-w-52 flex-1"><p className="font-medium">{i.title}</p><p className="text-sm text-muted-foreground">{dateTime(i.starts_at)} – {dateTime(i.ends_at)}{i.location && ` · ${i.location}`}</p>
                {i.calendar_synced_at && <p className="flex items-center gap-1 text-xs text-success"><CalendarCheck className="size-3.5" />In your {label(i.calendar_provider)} calendar</p>}</div>
              <Choice aria-label={`Status of ${i.title}`} className="w-36" value={i.status} onChange={(v) => status.mutate({ id: i.id, status: v })} options={["scheduled", "completed", "cancelled"]} />
              <BusyButton size="sm" variant="outline" busy={sync.isPending && sync.variables === i.id} onClick={() => sync.mutate(i.id)}><CalendarPlus />{i.calendar_synced_at ? "Update calendar" : "Add to calendar"}</BusyButton>
              <Button size="icon-sm" variant="ghost" aria-label={`Edit ${i.title}`} onClick={() => setEditing(i)}><Pencil /></Button>
              <Confirm title="Delete this interview?" description={i.calendar_synced_at ? "It is also removed from your calendar." : "This cannot be undone."} confirm="Delete" danger onConfirm={() => remove.mutate(i.id)}><Button size="icon-sm" variant="ghost" aria-label={`Delete ${i.title}`}><Trash2 /></Button></Confirm>
            </li>
          ))}
        </ul>
      )}</Load>
      {editing && <InterviewDialog interview={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
    </Panel>
  );
}

function MockView({ id, onBack }: { id: string; onBack: () => void }) {
  const mock = useApi<Mock>(`/interviews/mock/${id}`);
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState<Record<number, string>>({});
  const answer = useAction(() => api.post(`/interviews/mock/${id}/answer`, { question: index, answer: answers[index] }), { success: "Feedback ready" });
  const finish = useAction(() => api.post(`/interviews/mock/${id}/finish`), { success: "Summary ready" });
  return (
    <Load query={mock}>{(m) => {
      const q = m.questions[index]!;
      const answered = m.questions.filter((x) => x.answer).length;
      const text = answers[index] ?? q.answer ?? "";
      return (
        <Panel title={m.title} action={<Button size="sm" variant="outline" onClick={onBack}>All practice interviews</Button>}>
          {m.summary && <div className="mb-5 space-y-3 rounded-lg bg-accent/60 p-4"><h3 className="font-semibold">Summary</h3><p className="text-sm">{m.summary.overall}</p><Bullets title="Strengths" items={m.summary.strengths} /><Bullets title="Work on" items={m.summary.focus_areas} /></div>}
          <p className="text-sm text-muted-foreground">Question {index + 1} of {m.questions.length} · {label(q.category)} · {answered} answered</p>
          <h3 className="mt-1 text-lg font-medium">{q.question}</h3>
          <p className="mb-3 text-sm text-muted-foreground">{q.why}</p>
          <Field label="Your answer">{(p) => <Textarea {...p} rows={7} value={text} readOnly={m.status === "completed"} onChange={(e) => setAnswers({ ...answers, [index]: e.target.value })} />}</Field>
          {q.evaluation && (
            <div className="mt-4 space-y-3 rounded-lg border p-4">
              <p className="font-medium">Score: {q.evaluation.score} out of 10</p>
              <Bullets title="Good" items={q.evaluation.strengths} /><Bullets title="Improve" items={q.evaluation.improvements} />
              <p className="text-sm"><span className="font-medium">A better structure:</span> {q.evaluation.example_structure}</p>
            </div>
          )}
          <div className="mt-4 flex flex-wrap gap-2">
            {m.status !== "completed" && <BusyButton busy={answer.isPending} disabled={!text.trim()} onClick={() => { setAnswers({ ...answers, [index]: text }); answer.mutate(); }}>{q.answer ? "Answer again" : "Get feedback"}</BusyButton>}
            <Button variant="outline" disabled={index === 0} onClick={() => setIndex(index - 1)}>Previous</Button>
            <Button variant="outline" disabled={index === m.questions.length - 1} onClick={() => setIndex(index + 1)}>Next</Button>
            {m.status !== "completed" && answered > 0 && <BusyButton className="ml-auto" variant="secondary" busy={finish.isPending} onClick={() => finish.mutate()}>Finish and summarise</BusyButton>}
          </div>
        </Panel>
      );
    }}</Load>
  );
}

export function Practice() {
  const { get, set } = useParams();
  const mocks = useApi<Mock[]>("/interviews/mock");
  const jobs = useApi<Page<JobSummary>>("/jobs?sort=score&page_size=50");
  const [job, setJob] = useState("");
  const [role, setRole] = useState("");
  const [count, setCount] = useState("6");
  const create = useAction(() => api.post<Mock>("/interviews/mock", { ...(job ? { job_id: job } : { role }), questions: Number(count) }), { success: "Practice interview ready", onDone: (m) => set({ mock: m.id }) });
  if (get("mock")) return <MockView key={get("mock")} id={get("mock")} onBack={() => set({ mock: null })} />;
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_1.4fr]">
      <Panel title="New practice interview">
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
          <Field label="For a job">{(p) => <Choice {...p} any="No specific job" value={job} onChange={setJob} options={(jobs.data?.items ?? []).map((j) => ({ value: j.id, label: `${j.title} – ${j.company}` }))} />}</Field>
          {!job && <Field label="Or for a role">{(p) => <Input {...p} value={role} onChange={(e) => setRole(e.target.value)} placeholder="e.g. Data analyst" />}</Field>}
          <Field label="Questions">{(p) => <Choice {...p} value={count} onChange={setCount} options={["3", "6", "10"]} />}</Field>
          <BusyButton type="submit" busy={create.isPending} disabled={!job && !role.trim()}>Create questions</BusyButton>
          <p className="text-xs text-muted-foreground">Claude writes the questions and gives feedback on your answers.</p>
        </form>
      </Panel>
      <Panel title="Your practice interviews">
        <Load query={mocks}>{(list) => list.length === 0 ? <Empty title="None yet">Create one to rehearse before the real interview.</Empty> : (
          <ul className="divide-y">{list.map((m) => (
            <li key={m.id} className="flex items-center justify-between gap-3 py-3"><button type="button" className="text-left font-medium hover:underline" onClick={() => set({ mock: m.id })}>{m.title}</button><span className="flex items-center gap-2 text-xs text-muted-foreground">{date(m.created_at)}<Status value={m.status} /></span></li>
          ))}</ul>
        )}</Load>
      </Panel>
    </div>
  );
}
