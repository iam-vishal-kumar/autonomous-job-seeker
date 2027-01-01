"use client";

import { Bot, Copy, KeyRound, Play, RotateCcw, Square, Wrench } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { Bullets, BusyButton, Choice, Confirm, Empty, Failure, Field, Load, Loading, PageHeader, Pager, Panel, Prose, Status, TagInput } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, query } from "@/lib/api";
import { ago, dateTime, label } from "@/lib/format";
import { useAction, useApi, useParams } from "@/lib/hooks";
import type { AgentCenter, AuditEntry, JobSummary, McpServer, McpToken, Page, Run, RunDetail } from "@/lib/types";

const ACTIVE = ["queued", "running"];
const SIZE = 20;
const OUTCOMES: Record<string, string> = {
  submitted: "Submitted. The provider confirmed it.",
  already_submitted: "This application had already been submitted.",
  needs_user: "Ready. Submit it on the company’s site, then confirm it in Applications.",
  needs_information: "Some information is missing. Open the application to complete it.",
  not_approved: "Not approved, so nothing was sent.",
  failed: "The provider did not accept it. It is not marked as submitted.",
  unknown: "The provider gave no clear answer. Check with the employer before trying again.",
};

/** One list of jobs to pick from, best matches first. */
function JobPicker({ value, onChange, ...props }: { value: string; onChange: (id: string) => void; id?: string }) {
  const jobs = useApi<Page<JobSummary>>("/jobs?sort=score&page_size=50");
  return <Choice {...props} value={value} onChange={onChange} options={(jobs.data?.items ?? []).map((j) => ({ value: j.id, label: `${j.title} – ${j.company}` }))} />;
}

function StartDialog({ workflow, onClose, onStarted }: { workflow: string; onClose: () => void; onStarted: (run: Run) => void }) {
  const [job, setJob] = useState("");
  const [keywords, setKeywords] = useState<string[]>([]);
  const [score, setScore] = useState("60");
  const [limit, setLimit] = useState("3");
  const [prepare, setPrepare] = useState(true);
  const needsJob = workflow === "application" || workflow === "interview_prep";
  const isSearch = workflow === "job_search";
  const start = useAction(
    () => api.post<Run>("/agents/runs", { workflow, params: needsJob ? { job_id: job } : isSearch ? { keywords, min_match_score: Number(score), max_applications: Number(limit), prepare_applications: prepare } : {} }),
    { success: "Started", onDone: (run) => { onClose(); onStarted(run); } },
  );
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{label(workflow)}</DialogTitle>
          <DialogDescription>{isSearch ? "Finds and scores jobs. It can also prepare applications, which wait for your approval." : needsJob ? "Choose the job to work on." : "Uses the information already in your profile."}</DialogDescription>
        </DialogHeader>
        {needsJob && <Field label="Job" hint="Add or find jobs first if this list is empty.">{(p) => <JobPicker {...p} value={job} onChange={setJob} />}</Field>}
        {isSearch && (
          <>
            <Field label="Keywords" hint="Leave empty to use your target roles.">{(p) => <TagInput {...p} value={keywords} onChange={setKeywords} />}</Field>
            <div className="grid grid-cols-2 gap-4">
              <Field label="Minimum match (%)">{(p) => <Input {...p} type="number" min={0} max={100} value={score} onChange={(e) => setScore(e.target.value)} />}</Field>
              <Field label="Applications today">{(p) => <Input {...p} type="number" min={0} max={25} value={limit} onChange={(e) => setLimit(e.target.value)} />}</Field>
            </div>
            <Label className="font-normal"><Checkbox checked={prepare} onCheckedChange={(v) => setPrepare(v === true)} />Prepare applications for my approval</Label>
          </>
        )}
        <DialogFooter><BusyButton busy={start.isPending} disabled={needsJob && !job} onClick={() => start.mutate()}><Play />Start</BusyButton></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Result({ run }: { run: RunDetail }) {
  const r = (run.result ?? {}) as Record<string, unknown>;
  const review = r.review as Record<string, string & string[]> | undefined;
  const gaps = r.gaps as { skill: string; job_count: number }[] | undefined;
  const text = (key: string) => (typeof r[key] === "string" ? (r[key] as string) : undefined);
  const numbers = (["new_jobs", "scored", "relevant", "prepared", "emails"] as const).filter((k) => typeof r[k] === "number");
  return (
    <div className="space-y-4">
      {numbers.length > 0 && <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">{numbers.map((k) => <div key={k} className="rounded-lg bg-muted p-3"><dt className="text-xs text-muted-foreground">{label(k)}</dt><dd className="text-xl font-semibold">{String(r[k])}</dd></div>)}</dl>}
      {text("outcome") && <p className="text-sm"><span className="font-medium">Outcome:</span> {OUTCOMES[text("outcome")!] ?? label(text("outcome"))}</p>}
      {text("message") && <p className="text-sm text-muted-foreground">{text("message")}</p>}
      <div className="flex flex-wrap gap-2">
        {text("application_id") && <Button asChild size="sm" variant="outline"><Link href={`/applications?open=${text("application_id")}`}>Open application</Link></Button>}
        {text("mock_interview_id") && <Button asChild size="sm" variant="outline"><Link href={`/resumes?tab=practice&mock=${text("mock_interview_id")}`}>Start practising</Link></Button>}
        {numbers.includes("relevant") && <Button asChild size="sm" variant="outline"><Link href="/jobs?sort=score">See matches</Link></Button>}
        {numbers.includes("emails") && <Button asChild size="sm" variant="outline"><Link href="/applications?tab=email">Open email</Link></Button>}
      </div>
      {review && (
        <div className="space-y-3">
          <p className="text-sm">{review.overview}</p>
          <Bullets title="Strengths" items={review.strengths} /><Bullets title="Gaps in your profile" items={review.gaps} />
          <div className="rounded-lg bg-muted p-3 text-sm"><p className="font-medium">Suggested headline</p><p>{review.suggested_headline}</p><p className="mt-2 font-medium">Suggested summary</p><p>{review.suggested_summary}</p></div>
          <Bullets title="Roles that fit" items={review.suitable_roles} /><Bullets title="Next steps" items={review.next_steps} />
        </div>
      )}
      {gaps && <Bullets title="Skill gaps" items={gaps.map((g) => `${g.skill}: asked for in ${g.job_count} jobs`)} />}
      {text("plan") && <Prose>{text("plan")!}</Prose>}
      <Bullets title="Still needed" items={r.problems as string[] | undefined} />
      <Bullets title="Please note" items={r.warnings as string[] | undefined} />
    </div>
  );
}

function RunSheet({ id, onClose }: { id: string; onClose: () => void }) {
  const run = useApi<RunDetail>(id ? `/agents/runs/${id}` : null, { poll: (r) => (!r || ACTIVE.includes(r.status) ? 2000 : r.status === "waiting_approval" ? 10_000 : false) });
  const cancel = useAction(() => api.post(`/agents/runs/${id}/cancel`), { success: "Run cancelled" });
  const retry = useAction(() => api.post(`/agents/runs/${id}/retry`), { success: "Trying again from the failed step" });
  const r = run.data?.id === id ? run.data : undefined;
  return (
    <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader><SheetTitle>{r ? label(r.workflow) : "Run"}</SheetTitle><SheetDescription>{r ? `Started ${dateTime(r.created_at)} · ${label(r.trigger)}` : "Loading"}</SheetDescription></SheetHeader>
        <div className="space-y-5 px-4 pb-8">
          {run.error ? <Failure error={run.error} retry={() => void run.refetch()} /> : !r ? <Loading /> : (
            <>
              <div className="flex flex-wrap items-center gap-2" aria-live="polite">
                <Status value={r.status} />
                {r.status === "waiting_approval" && <Button asChild size="sm"><Link href="/applications?tab=approvals">Review and approve</Link></Button>}
                {[...ACTIVE, "waiting_approval"].includes(r.status) && <Confirm title="Cancel this run?" description="It stops after the current step. Finished work, such as a resume, is kept." confirm="Cancel run" danger onConfirm={() => cancel.mutate()}><Button size="sm" variant="outline"><Square />Cancel</Button></Confirm>}
                {r.status === "failed" && <BusyButton size="sm" variant="outline" busy={retry.isPending} onClick={() => retry.mutate()}><RotateCcw />Try again</BusyButton>}
              </div>
              {r.error && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm text-destructive">{r.error}</p>}
              {r.result && <Result run={r} />}
              <section>
                <h3 className="mb-2 font-semibold">Steps</h3>
                {r.tasks.length === 0 && <p className="text-sm text-muted-foreground">Waiting for a worker to pick this up.</p>}
                <ol className="space-y-3 border-l pl-4">
                  {r.tasks.map((t) => (
                    <li key={t.id} className="text-sm">
                      <div className="flex flex-wrap items-center gap-2"><span className="font-medium">{label(t.node)}</span><Status value={t.status} /><span className="text-xs text-muted-foreground">{label(t.agent)}{t.duration_ms !== null && ` · ${(t.duration_ms / 1000).toFixed(1)} s`}{t.input_tokens + t.output_tokens > 0 && ` · ${(t.input_tokens + t.output_tokens).toLocaleString()} tokens`}</span></div>
                      {(t.error ?? t.summary) && <p className={t.error ? "text-destructive" : "text-muted-foreground"}>{t.error ?? t.summary}</p>}
                    </li>
                  ))}
                </ol>
              </section>
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

function Agents({ data, onStart }: { data: AgentCenter; onStart: (workflow: string) => void }) {
  return (
    <div className="space-y-6">
      {!data.ai_configured && <p className="rounded-xl border border-warning/40 bg-warning/10 p-4 text-sm"><strong>Claude is not connected.</strong> Set ANTHROPIC_API_KEY on the server to use the workflows marked “Needs Claude”. Finding jobs, scoring and preparing applications work without it.</p>}
      <section>
        <h2 className="mb-3 text-lg font-semibold">Start a workflow</h2>
        <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data.workflows.map((w) => (
            <li key={w.key}><Panel className="flex h-full flex-col gap-3">
              <div><h3 className="font-medium">{label(w.key)}</h3><p className="mt-1 text-sm text-muted-foreground">{w.description}</p></div>
              <div className="mt-auto flex items-center justify-between gap-2">
                <span className="text-xs text-muted-foreground">{w.needs_ai && !data.ai_configured ? "Needs Claude" : ""}</span>
                <Button size="sm" disabled={w.needs_ai && !data.ai_configured} aria-label={`Start: ${label(w.key)}`} onClick={() => onStart(w.key)}><Play />Start</Button>
              </div>
            </Panel></li>
          ))}
        </ul>
      </section>
      <section>
        <h2 className="mb-3 text-lg font-semibold">Agents</h2>
        <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data.agents.map((a) => (
            <li key={a.key}><Panel className="h-full space-y-2">
              <div className="flex items-start justify-between gap-2"><h3 className="flex items-center gap-2 font-medium"><Bot className="size-4 text-brand" aria-hidden />{a.name}</h3><Status value={a.last_status ?? "idle"} /></div>
              <p className="text-sm text-muted-foreground">{a.description}</p>
              <p className="text-xs text-muted-foreground">{a.completed} {a.completed === 1 ? "step" : "steps"} done · {a.failed} failed · last used {ago(a.last_used_at)}</p>
              {a.tools.length > 0 && <details className="text-xs"><summary className="cursor-pointer text-brand">{a.tools.length} permitted {a.tools.length === 1 ? "tool" : "tools"}</summary><ul className="mt-1 space-y-0.5 text-muted-foreground">{a.tools.map((t) => <li key={t}>{t}</li>)}</ul></details>}
            </Panel></li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function Runs({ onOpen }: { onOpen: (id: string) => void }) {
  const { get, set } = useParams();
  const page = Number(get("page")) || 1;
  const runs = useApi<Page<Run>>(`/agents/runs${query({ status: get("status"), workflow: get("workflow"), page, page_size: SIZE })}`, { poll: 5000 });
  return (
    <Panel>
      <div className="mb-4 flex flex-wrap gap-3">
        <Choice aria-label="Workflow" className="w-52" any="All workflows" value={get("workflow")} onChange={(workflow) => set({ workflow, page: null })} options={["job_search", "application", "profile_analysis", "career_plan", "email_follow_up", "interview_prep"]} />
        <Choice aria-label="Status" className="w-52" any="Any status" value={get("status")} onChange={(status) => set({ status, page: null })} options={["queued", "running", "waiting_approval", "completed", "failed", "cancelled"]} />
      </div>
      <Load query={runs}>{(data) => data.total === 0 ? <Empty icon={Bot} title="No runs">Start a workflow to see it here.</Empty> : (
        <>
          <Table>
            <TableHeader><TableRow><TableHead>Workflow</TableHead><TableHead>Status</TableHead><TableHead className="hidden sm:table-cell">Started by</TableHead><TableHead>Started</TableHead></TableRow></TableHeader>
            <TableBody>{data.items.map((r) => (
              <TableRow key={r.id}>
                <TableCell><button type="button" className="font-medium hover:underline" onClick={() => onOpen(r.id)}>{label(r.workflow)}</button></TableCell>
                <TableCell><Status value={r.status} /></TableCell><TableCell className="hidden sm:table-cell">{label(r.trigger)}</TableCell><TableCell className="text-muted-foreground">{ago(r.created_at)}</TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
          <Pager page={page} size={SIZE} total={data.total} onPage={(p) => set({ page: String(p) })} />
        </>
      )}</Load>
    </Panel>
  );
}

function TokenDialog({ server, onClose }: { server: McpServer; onClose: () => void }) {
  const [scopes, setScopes] = useState(server.scopes.filter((s) => s.endsWith(":read")));
  const create = useAction(() => api.post<McpToken>("/mcp/tokens", { server: server.key, scopes }));
  const copy = (text: string) => navigator.clipboard.writeText(text).then(() => toast.success("Copied"), () => toast.error("Could not copy. Select the text instead."));
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader><DialogTitle>Connect another MCP client</DialogTitle><DialogDescription>Creates a token for the {server.name} server. It acts as you, lasts 24 hours and is shown once.</DialogDescription></DialogHeader>
        {create.data ? (
          <div className="space-y-3">
            {[["Address", create.data.url], ["Token", create.data.token]].map(([name, value]) => (
              <Field key={name} label={name!}>{(p) => <div className="flex gap-2"><Input {...p} readOnly value={value} onFocus={(e) => e.target.select()} /><Button variant="outline" size="icon" aria-label={`Copy ${name}`} onClick={() => void copy(value!)}><Copy /></Button></div>}</Field>
            ))}
            <p className="text-xs text-muted-foreground">Send it as “Authorization: Bearer …”. Expires {dateTime(create.data.expires_at)}.</p>
          </div>
        ) : (
          <>
            <fieldset className="space-y-2"><legend className="mb-1 text-sm font-medium">Permissions</legend>
              {server.scopes.map((s) => <Label key={s} className="font-normal"><Checkbox checked={scopes.includes(s)} onCheckedChange={(v) => setScopes(v === true ? [...scopes, s] : scopes.filter((x) => x !== s))} />{s}</Label>)}
            </fieldset>
            <DialogFooter><BusyButton busy={create.isPending} disabled={!scopes.length} onClick={() => create.mutate()}>Create token</BusyButton></DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function Servers() {
  const servers = useApi<McpServer[]>("/mcp/servers");
  const check = useAction((key: string) => api.post<McpServer>(`/mcp/servers/${key}/check`), { success: (s) => (s.last_status === "ok" ? `${s.name} answered with ${s.tools.length} tools` : `${s.name} did not answer`) });
  const [connect, setConnect] = useState<McpServer | null>(null);
  return (
    <Load query={servers}>{(list) => (
      <>
        <ul className="grid gap-3 lg:grid-cols-2">
          {list.map((s) => (
            <li key={s.key}><Panel className="h-full space-y-3">
              <div className="flex items-start justify-between gap-2"><div><h3 className="font-medium">{s.name}</h3><p className="text-sm text-muted-foreground">{s.description}</p></div><Status value={s.enabled ? (s.last_status ?? "not_checked") : "disabled"} /></div>
              {s.last_error && <p className="text-xs text-destructive">{s.last_error}</p>}
              <details className="text-sm"><summary className="cursor-pointer text-brand">{s.tools.length} tools</summary><dl className="mt-2 space-y-2">{s.tools.map((t) => <div key={t.name}><dt className="font-mono text-xs">{t.name}</dt><dd className="text-xs text-muted-foreground">{t.description}</dd></div>)}</dl></details>
              <div className="flex flex-wrap items-center gap-2">
                <BusyButton size="sm" variant="outline" busy={check.isPending && check.variables === s.key} onClick={() => check.mutate(s.key)}><Wrench />Check connection</BusyButton>
                <Button size="sm" variant="ghost" onClick={() => setConnect(s)}><KeyRound />Connect a client</Button>
                <span className="ml-auto text-xs text-muted-foreground">{s.transport.toUpperCase()} · checked {ago(s.last_checked_at)}</span>
              </div>
            </Panel></li>
          ))}
        </ul>
        {connect && <TokenDialog server={connect} onClose={() => setConnect(null)} />}
      </>
    )}</Load>
  );
}

function ToolLog() {
  const { get, set } = useParams();
  const page = Number(get("page")) || 1;
  const log = useApi<Page<AuditEntry>>(`/mcp/audit${query({ server: get("server"), status: get("status"), page, page_size: SIZE })}`);
  return (
    <Panel>
      <div className="mb-4 flex flex-wrap gap-3">
        <Choice aria-label="Server" className="w-48" any="All servers" value={get("server")} onChange={(server) => set({ server, page: null })} options={["job-search", "profile", "resume", "application", "email", "calendar", "database"].map((v) => ({ value: v, label: label(v.replace("-", " ")) }))} />
        <Choice aria-label="Result" className="w-40" any="Any result" value={get("status")} onChange={(status) => set({ status, page: null })} options={["ok", "error", "denied"]} />
      </div>
      <Load query={log}>{(data) => data.total === 0 ? <Empty icon={Wrench} title="No tool calls">Every tool an agent uses on your behalf is recorded here.</Empty> : (
        <>
          <Table>
            <TableHeader><TableRow><TableHead>Tool</TableHead><TableHead>Result</TableHead><TableHead className="hidden md:table-cell">Arguments</TableHead><TableHead className="hidden sm:table-cell">Time</TableHead><TableHead>When</TableHead></TableRow></TableHeader>
            <TableBody>{data.items.map((a) => (
              <TableRow key={a.id}>
                <TableCell><span className="block font-mono text-xs">{a.tool}</span><span className="text-xs text-muted-foreground">{a.server}</span></TableCell>
                <TableCell><Status value={a.status} />{a.error && <p className="mt-1 max-w-60 text-xs whitespace-normal text-destructive">{a.error}</p>}</TableCell>
                <TableCell className="hidden max-w-72 truncate font-mono text-xs text-muted-foreground md:table-cell" title={JSON.stringify(a.arguments)}>{JSON.stringify(a.arguments)}</TableCell>
                <TableCell className="hidden tabular-nums sm:table-cell">{a.duration_ms} ms</TableCell><TableCell className="text-muted-foreground">{ago(a.created_at)}</TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
          <Pager page={page} size={SIZE} total={data.total} onPage={(p) => set({ page: String(p) })} />
        </>
      )}</Load>
    </Panel>
  );
}

export function AgentsPage() {
  const { get, set } = useParams();
  const center = useApi<AgentCenter>("/agents", { poll: 15_000 });
  const [workflow, setWorkflow] = useState("");
  const open = (run: string | null) => set({ run });
  const none = { page: null, status: null, server: null, workflow: null };
  return (
    <>
      <PageHeader title="AI Agent Center" description="Start agents, follow what they do, and see every tool they use." />
      <Tabs value={get("tab") || "agents"} onValueChange={(tab) => set({ ...none, tab })}>
        <TabsList className="h-auto flex-wrap"><TabsTrigger value="agents">Agents</TabsTrigger><TabsTrigger value="runs">Runs</TabsTrigger><TabsTrigger value="mcp">MCP servers</TabsTrigger><TabsTrigger value="log">Tool log</TabsTrigger></TabsList>
        <TabsContent value="agents"><Load query={center}>{(data) => <Agents data={data} onStart={setWorkflow} />}</Load></TabsContent>
        <TabsContent value="runs"><Runs onOpen={open} /></TabsContent>
        <TabsContent value="mcp"><Servers /></TabsContent>
        <TabsContent value="log"><ToolLog /></TabsContent>
      </Tabs>
      {workflow && <StartDialog workflow={workflow} onClose={() => setWorkflow("")} onStarted={(r) => open(r.id)} />}
      <RunSheet id={get("run")} onClose={() => open(null)} />
    </>
  );
}
