"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Bookmark, BookmarkCheck, Building2, ExternalLink, Filter, MapPin, Plus, RefreshCw, Search, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { z } from "zod";

import { Bullets, BusyButton, Chips, Choice, Empty, Failure, Field, Load, Loading, PageHeader, Pager, Panel, Score, Status, TagInput } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { api, query } from "@/lib/api";
import { ago, date, label, salary } from "@/lib/format";
import { useAction, useApi, useDebounced, useParams } from "@/lib/hooks";
import type { Discovery, Job, JobSource, JobSummary, Letter, Match, Mock, Page, Run, Version } from "@/lib/types";
import { cn } from "@/lib/utils";

const FILTERS = ["q", "location", "company", "work_mode", "employment_type", "experience_level", "salary_min", "source", "posted_within_days", "min_score", "saved_only", "include_expired", "sort"] as const;
const SIZE = 20;

export function DiscoverDialog() {
  const [open, setOpen] = useState(false);
  const [keywords, setKeywords] = useState<string[]>([]);
  const [locations, setLocations] = useState<string[]>([]);
  const [remote, setRemote] = useState(false);
  const run = useAction(() => api.post<Discovery>("/jobs/discover", { keywords, locations, remote_only: remote }), {
    success: (r) => `${r.created} new jobs, ${r.updated} updated`,
  });
  return (
    <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (!o) run.reset(); }}>
      <DialogTrigger asChild><Button><Search />Find new jobs</Button></DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Find new jobs</DialogTitle>
          <DialogDescription>Fetches current listings from every enabled source. Leave the fields empty to use the target roles in your profile.</DialogDescription>
        </DialogHeader>
        <Field label="Keywords">{(p) => <TagInput {...p} value={keywords} onChange={setKeywords} placeholder="e.g. Python developer" />}</Field>
        <Field label="Locations">{(p) => <TagInput {...p} value={locations} onChange={setLocations} placeholder="e.g. Pune" />}</Field>
        <Label className="font-normal"><Checkbox checked={remote} onCheckedChange={(v) => setRemote(v === true)} />Remote jobs only</Label>
        {run.data && (
          <ul className="divide-y rounded-lg border text-sm" aria-label="Result by source">
            {run.data.sources.map((s) => (
              <li key={s.source} className="px-3 py-2">
                <div className="flex items-center justify-between gap-2"><span>{label(s.source)}</span><span className="flex items-center gap-2 text-muted-foreground">{s.count} listings<Status value={s.status} /></span></div>
                {s.detail && <p className="text-xs text-muted-foreground">{s.detail}</p>}
              </li>
            ))}
          </ul>
        )}
        <DialogFooter>
          {run.data && <Button variant="outline" onClick={() => setOpen(false)}>Show jobs</Button>}
          <BusyButton busy={run.isPending} onClick={() => run.mutate()}>{run.isPending ? "Searching…" : run.data ? "Search again" : "Search"}</BusyButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const manual = z.object({
  title: z.string().trim().min(1, "Enter the job title"),
  company: z.string().trim().min(1, "Enter the company"),
  apply_url: z.url({ protocol: /^https?$/, message: "Paste the full link, starting with https://" }),
  location: z.string(),
  work_mode: z.string(),
  description: z.string().trim().min(30, "Paste the job description, so it can be scored"),
});

function AddJobDialog({ onAdded }: { onAdded: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const form = useForm({ resolver: zodResolver(manual), defaultValues: { title: "", company: "", apply_url: "", location: "", work_mode: "", description: "" } });
  const { errors } = form.formState;
  const add = useAction((v: z.infer<typeof manual>) => api.post<Job>("/jobs", { ...v, location: v.location || null, work_mode: v.work_mode || null }), {
    success: "Job added and scored",
    onDone: (job) => { setOpen(false); form.reset(); onAdded(job.id); },
  });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button variant="outline"><Plus />Add a job</Button></DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader><DialogTitle>Add a job you found</DialogTitle><DialogDescription>Only you can see it.</DialogDescription></DialogHeader>
        <form noValidate className="space-y-4" onSubmit={form.handleSubmit((v) => add.mutate(v))}>
          <Field label="Job title" error={errors.title?.message}>{(p) => <Input {...p} {...form.register("title")} />}</Field>
          <Field label="Company" error={errors.company?.message}>{(p) => <Input {...p} {...form.register("company")} />}</Field>
          <Field label="Link to the listing" error={errors.apply_url?.message}>{(p) => <Input {...p} type="url" {...form.register("apply_url")} />}</Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Location">{(p) => <Input {...p} {...form.register("location")} />}</Field>
            <Field label="Work mode">{(p) => <Controller control={form.control} name="work_mode" render={({ field }) => <Choice {...p} any="Not stated" value={field.value} onChange={field.onChange} options={["remote", "hybrid", "onsite"]} />} />}</Field>
          </div>
          <Field label="Description" error={errors.description?.message}>{(p) => <Textarea {...p} rows={6} {...form.register("description")} />}</Field>
          <DialogFooter><BusyButton type="submit" busy={add.isPending}>Add job</BusyButton></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function SaveButton({ job, compact }: { job: Pick<JobSummary, "id" | "title" | "application_status">; compact?: boolean }) {
  const saved = job.application_status === "saved";
  const toggle = useAction(() => (saved ? api.delete(`/jobs/${job.id}/save`) : api.post(`/jobs/${job.id}/save`)), { success: saved ? "Removed from saved jobs" : "Job saved" });
  if (job.application_status && !["saved", "discovered", "matched"].includes(job.application_status)) return compact ? null : <Status value={job.application_status} />;
  const text = saved ? "Remove from saved" : "Save job";
  return (
    <Button variant={compact ? "ghost" : "outline"} size={compact ? "icon-sm" : "default"} aria-label={`${text}: ${job.title}`} aria-pressed={saved} disabled={toggle.isPending} onClick={() => toggle.mutate()}>
      {saved ? <BookmarkCheck className="text-brand" /> : <Bookmark />}{!compact && (saved ? "Saved" : "Save")}
    </Button>
  );
}

function MatchSection({ job, match }: { job: Job; match: Match }) {
  const analyze = useAction(() => api.post(`/matches/${job.id}/analyze`), { success: "Analysis ready" });
  const ai = match.ai_analysis;
  return (
    <section className="space-y-4 rounded-xl border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">How it fits your profile</h3><Score value={match.score} /></div>
      <p className="text-sm">{match.explanation}</p>
      <dl className="space-y-2.5">
        {match.components.map((c) => (
          <div key={c.name}>
            <div className="flex justify-between text-sm"><dt className="font-medium">{label(c.name)} <span className="font-normal text-muted-foreground">(weight {c.weight})</span></dt><dd className="tabular-nums">{c.score === null ? "–" : `${c.score}%`}</dd></div>
            {c.score !== null && <Progress value={c.score} className="my-1 h-1.5" aria-label={`${label(c.name)} score`} />}
            <p className="text-xs text-muted-foreground">{c.detail}</p>
          </div>
        ))}
      </dl>
      <div><h4 className="mb-1.5 text-sm font-medium">Skills you have</h4><Chips items={match.matching_skills} tone="good" empty="None of the listed skills are in your profile." /></div>
      <div><h4 className="mb-1.5 text-sm font-medium">Skills to check</h4><Chips items={match.missing_skills} tone="wait" empty="No missing skills found." /></div>
      <Bullets title="Suggestions" items={match.recommendations} />
      {ai ? (
        <div className="space-y-3 rounded-lg bg-accent/60 p-3">
          <p className="flex items-center gap-1.5 text-sm font-medium"><Sparkles className="size-4 text-brand" />Gemini’s reading</p>
          <p className="text-sm">{ai.summary}</p>
          <Bullets title="Strengths" items={ai.strengths} /><Bullets title="Concerns" items={ai.concerns} />
          <Bullets title="Transferable experience" items={ai.transferable} /><Bullets title="Lead with" items={ai.application_focus} />
        </div>
      ) : <BusyButton size="sm" variant="outline" busy={analyze.isPending} onClick={() => analyze.mutate()}><Sparkles />Deeper analysis with Gemini</BusyButton>}
      <p className="text-xs text-muted-foreground">The score compares the listing with your profile. It does not predict whether you will be hired.</p>
    </section>
  );
}

function JobSheet({ id, onClose }: { id: string; onClose: () => void }) {
  const router = useRouter();
  const job = useApi<Job>(id ? `/jobs/${id}` : null);
  const apply = useAction(() => api.post<Run>("/agents/runs", { workflow: "application", params: { job_id: id } }), { success: "The Application agent has started. You approve before anything is sent.", onDone: (run) => router.push(`/agents?run=${run.id}`) });
  const resume = useAction(() => api.post<Version>("/resumes/generate", { job_id: id }), { success: "Tailored resume created", onDone: (v) => router.push(`/resumes?version=${v.id}`) });
  const letter = useAction(() => api.post<Letter>("/resumes/cover-letters/generate", { job_id: id }), { success: "Cover letter created", onDone: () => router.push(`/resumes?tab=letters&job=${id}`) });
  const mock = useAction(() => api.post<Mock>("/interviews/mock", { job_id: id }), { success: "Practice interview ready", onDone: (m) => router.push(`/resumes?tab=practice&mock=${m.id}`) });
  const j = job.data?.id === id ? job.data : undefined;
  const track = j?.application_id && !["saved", "discovered", "matched"].includes(j.application_status ?? "");
  return (
    <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-2xl">
        <SheetHeader>
          <SheetTitle className="pr-8 text-xl">{j?.title ?? "Job"}</SheetTitle>
          <SheetDescription>{j ? [j.company, j.location, label(j.work_mode)].filter(Boolean).join(" · ") : "Loading"}</SheetDescription>
        </SheetHeader>
        <div className="space-y-5 px-4 pb-8">
          {job.error ? <Failure error={job.error} retry={() => void job.refetch()} /> : !j ? <Loading /> : (
            <>
              <div className="flex flex-wrap gap-2">
                {track ? <Button onClick={() => router.push(`/applications?open=${j.application_id}`)}>Open application</Button>
                  : <BusyButton busy={apply.isPending} disabled={!j.is_active} onClick={() => apply.mutate()}>Prepare application</BusyButton>}
                <SaveButton job={j} />
                <Button asChild variant="outline"><a href={j.apply_url} target="_blank" rel="noopener noreferrer"><ExternalLink />Official listing</a></Button>
              </div>
              <div className="flex flex-wrap gap-2">
                <BusyButton size="sm" variant="secondary" busy={resume.isPending} onClick={() => resume.mutate()}>Tailor my resume</BusyButton>
                <BusyButton size="sm" variant="secondary" busy={letter.isPending} onClick={() => letter.mutate()}>Write a cover letter</BusyButton>
                <BusyButton size="sm" variant="secondary" busy={mock.isPending} onClick={() => mock.mutate()}>Practice interview</BusyButton>
              </div>
              {!j.is_active && <p className="rounded-lg bg-warning/14 p-3 text-sm text-warning">This listing has expired or was removed by its source.</p>}
              <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
                {[["Salary", salary(j) ?? "Not stated"], ["Type", label(j.employment_type) || "Not stated"], ["Level", label(j.experience_level) || "Not stated"], ["Posted", date(j.posted_at) || "Not stated"], ["Source", j.source_name], ["Last checked", ago(j.last_verified_at)]].map(([k, v]) => (
                  <div key={k}><dt className="text-xs text-muted-foreground">{k}</dt><dd>{v}</dd></div>
                ))}
              </dl>
              {j.match && <MatchSection job={j} match={j.match} />}
              <Bullets title="Requirements" items={j.requirements} /><Bullets title="Responsibilities" items={j.responsibilities} />
              <section><h3 className="mb-2 font-semibold">Full description</h3><p className="text-sm break-words whitespace-pre-line text-muted-foreground">{j.description}</p></section>
              {j.alternate_sources.length > 0 && <p className="text-sm text-muted-foreground">Also listed on: {j.alternate_sources.map((a) => <a key={a.url} className="mr-2 text-brand underline" href={a.url} target="_blank" rel="noopener noreferrer">{a.source}</a>)}</p>}
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

function Filters({ sources }: { sources: JobSource[] }) {
  const { get, set } = useParams();
  const [text, setText] = useState({ q: get("q"), location: get("location"), company: get("company"), salary_min: get("salary_min") });
  const settled = useDebounced(text);
  const [more, setMore] = useState(false);
  const change = (values: Record<string, string>) => set({ ...values, page: null });
  const active = FILTERS.filter((f) => f !== "sort" && f !== "q" && get(f)).length;

  useEffect(() => {
    if (Object.entries(settled).some(([k, v]) => v !== get(k))) change(settled);
    // Only when typing stops. Address changes are handled below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [settled]);
  const q = get("q");
  // The search box in the header changes the address while this form is open.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => setText((t) => (t.q === q ? t : { ...t, q })), [q]);

  return (
    <Panel className="mb-4 p-4">
      <div className="grid gap-3 sm:grid-cols-[1fr_12rem_auto]">
        <Input aria-label="Search title, company or description" placeholder="Title, company or keyword" value={text.q} onChange={(e) => setText({ ...text, q: e.target.value })} />
        <Choice aria-label="Sort by" value={get("sort") || "newest"} onChange={(sort) => change({ sort })} options={[{ value: "newest", label: "Newest first" }, { value: "score", label: "Best match first" }, { value: "salary", label: "Highest salary" }, { value: "company", label: "Company A–Z" }]} />
        <Button variant="outline" aria-expanded={more} onClick={() => setMore(!more)}><Filter />Filters{active > 0 && <Badge>{active}</Badge>}</Button>
      </div>
      {more && (
        <div className="mt-4 grid gap-4 border-t pt-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Location">{(p) => <Input {...p} value={text.location} onChange={(e) => setText({ ...text, location: e.target.value })} />}</Field>
          <Field label="Company">{(p) => <Input {...p} value={text.company} onChange={(e) => setText({ ...text, company: e.target.value })} />}</Field>
          <Field label="Work mode">{(p) => <Choice {...p} any="Any" value={get("work_mode")} onChange={(work_mode) => change({ work_mode })} options={["remote", "hybrid", "onsite"]} />}</Field>
          <Field label="Employment type">{(p) => <Choice {...p} any="Any" value={get("employment_type")} onChange={(employment_type) => change({ employment_type })} options={["full_time", "part_time", "contract", "internship"]} />}</Field>
          <Field label="Experience level">{(p) => <Choice {...p} any="Any" value={get("experience_level")} onChange={(experience_level) => change({ experience_level })} options={["intern", "entry", "mid", "senior", "lead"]} />}</Field>
          <Field label="Minimum salary">{(p) => <Input {...p} inputMode="numeric" value={text.salary_min} onChange={(e) => setText({ ...text, salary_min: e.target.value.replace(/\D/g, "").slice(0, 9) })} />}</Field>
          <Field label="Posted">{(p) => <Choice {...p} any="Any time" value={get("posted_within_days")} onChange={(posted_within_days) => change({ posted_within_days })} options={[{ value: "1", label: "Last 24 hours" }, { value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" }]} />}</Field>
          <Field label="Match score">{(p) => <Choice {...p} any="Any" value={get("min_score")} onChange={(min_score) => change({ min_score })} options={["40", "60", "80"].map((v) => ({ value: v, label: `${v}% or higher` }))} />}</Field>
          <Field label="Source">{(p) => <Choice {...p} any="All sources" value={get("source")} onChange={(source) => change({ source })} options={sources.map((s) => ({ value: s.key, label: s.name }))} />}</Field>
          <div className="space-y-2.5 self-end pb-2">
            {[["saved_only", "Saved jobs only"], ["include_expired", "Include expired"]].map(([key, name]) => (
              <Label key={key} className="font-normal"><Checkbox checked={get(key!) === "true"} onCheckedChange={(v) => change({ [key!]: v === true ? "true" : "" })} />{name}</Label>
            ))}
          </div>
          <Button variant="ghost" className="self-end" onClick={() => { setText({ q: "", location: "", company: "", salary_min: "" }); set({ ...Object.fromEntries(FILTERS.map((f) => [f, null])), page: null }); }}>Clear all</Button>
        </div>
      )}
    </Panel>
  );
}

function JobCard({ job, onOpen }: { job: JobSummary; onOpen: () => void }) {
  const pay = salary(job);
  return (
    <article className="relative flex gap-4 rounded-xl border bg-card p-4 transition-colors hover:border-accent-2">
      <span aria-hidden className="hidden size-10 shrink-0 place-items-center rounded-lg bg-accent text-accent-foreground sm:grid"><Building2 className="size-5" /></span>
      <div className="min-w-0 flex-1">
        <h3 className="font-medium"><button type="button" className="text-left after:absolute after:inset-0 hover:underline focus-visible:outline-2" onClick={onOpen}>{job.title}</button></h3>
        <p className="flex flex-wrap items-center gap-x-3 text-sm text-muted-foreground"><span>{job.company}</span>{job.location && <span className="flex items-center gap-1"><MapPin className="size-3.5" aria-hidden />{job.location}</span>}</p>
        <div className="mt-2 flex flex-wrap gap-1.5 text-xs">
          {[label(job.work_mode), label(job.employment_type), pay].filter(Boolean).map((t) => <span key={t} className="rounded-full bg-muted px-2.5 py-0.5">{t}</span>)}
          {job.required_skills.slice(0, 5).map((s) => <span key={s} className="rounded-full border px-2.5 py-0.5 text-muted-foreground">{s}</span>)}
        </div>
      </div>
      <div className="relative z-10 flex shrink-0 flex-col items-end gap-2">
        <Score value={job.match_score} />
        {job.application_status && job.application_status !== "saved" && <Status value={job.application_status} />}
        <SaveButton job={job} compact />
        <span className="mt-auto text-xs text-muted-foreground">{job.is_active ? ago(job.posted_at ?? job.last_verified_at) : "Expired"}</span>
      </div>
    </article>
  );
}

function Sources({ sources }: { sources: JobSource[] }) {
  return (
    <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {sources.filter((s) => s.key !== "manual").map((s) => (
        <li key={s.key}><Panel className="h-full">
          <div className="flex items-start justify-between gap-2"><h3 className="font-medium">{s.name}</h3><Status value={!s.enabled ? "disabled" : !s.configured ? "not_configured" : (s.last_status ?? "ready")} /></div>
          {s.message && <p className="mt-2 text-sm text-muted-foreground">{s.message}</p>}
          <p className="mt-2 text-xs text-muted-foreground">Last used {ago(s.last_run_at)}{s.last_count !== null && s.last_run_at ? ` · ${s.last_count} listings` : ""}</p>
          {s.last_error && <p className="mt-1 text-xs break-words text-destructive">{s.last_error}</p>}
        </Panel></li>
      ))}
    </ul>
  );
}

export function JobsPage() {
  const { get, set } = useParams();
  const page = Number(get("page")) || 1;
  const jobs = useApi<Page<JobSummary>>(`/jobs${query({ ...Object.fromEntries(FILTERS.map((f) => [f, get(f)])), page, page_size: SIZE })}`);
  const sources = useApi<JobSource[]>("/jobs/sources");
  const rescore = useAction(() => api.post<{ scored: number }>("/matches/refresh"), { success: (r) => `${r.scored} jobs scored` });
  const open = (job: string | null) => set({ job });
  const filtered = FILTERS.some((f) => f !== "sort" && get(f));
  return (
    <>
      <PageHeader title="Jobs & Opportunities" description="Current listings from public job boards, scored against your profile.">
        <BusyButton variant="outline" busy={rescore.isPending} onClick={() => rescore.mutate()}><RefreshCw />Update scores</BusyButton>
        <AddJobDialog onAdded={open} /><DiscoverDialog />
      </PageHeader>
      <Tabs value={get("tab") || "jobs"} onValueChange={(tab) => set({ tab })}>
        <TabsList><TabsTrigger value="jobs">Jobs</TabsTrigger><TabsTrigger value="sources">Sources</TabsTrigger></TabsList>
        <TabsContent value="jobs">
          <Filters sources={sources.data ?? []} />
          <Load query={jobs} rows={6}>{(data) => data.total === 0 ? (
            <Panel><Empty icon={Search} title={filtered ? "No jobs match these filters" : "No jobs yet"}>{filtered ? "Remove a filter, or fetch new listings." : "Use “Find new jobs” to fetch current listings."}</Empty></Panel>
          ) : (
            <div className={cn(jobs.isPlaceholderData && "opacity-60")}>
              <p className="mb-2 text-sm text-muted-foreground" aria-live="polite">{data.total.toLocaleString()} jobs</p>
              <div className="space-y-3">{data.items.map((j) => <JobCard key={j.id} job={j} onOpen={() => open(j.id)} />)}</div>
              <Pager page={page} size={SIZE} total={data.total} onPage={(p) => { set({ page: String(p) }); window.scrollTo({ top: 0 }); }} />
            </div>
          )}</Load>
        </TabsContent>
        <TabsContent value="sources"><Load query={sources}>{(s) => <Sources sources={s} />}</Load></TabsContent>
      </Tabs>
      <JobSheet id={get("job")} onClose={() => open(null)} />
    </>
  );
}
