"use client";

import { Download, FileText, FileUp, Pencil, Sparkles, Star, Trash2, UserCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { BusyButton, Choice, Confirm, Empty, Failure, Field, Load, Loading, PageHeader, Panel } from "@/components/common";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import { ago, date, label } from "@/lib/format";
import { useAction, useApi, useParams } from "@/lib/hooks";
import type { JobSummary, Letter, Page, Resume, ResumeContent, Version } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Interviews, Practice } from "./interviews";
import { ResumeEditor } from "./resume-editor";

const MAX_MB = 5;

/** Quick checks before the upload. The server checks the real file type. */
export function fileProblem(file: { name: string; size: number }): string | null {
  if (!/\.(pdf|docx)$/i.test(file.name)) return "Choose a PDF or DOCX file.";
  if (file.size > MAX_MB * 1024 * 1024) return `The file is larger than ${MAX_MB} MB.`;
  return file.size === 0 ? "The file is empty." : null;
}

function Upload({ onDone }: { onDone: (v: Version) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const upload = useAction((file: File) => { const body = new FormData(); body.append("file", file); return api.post<Version>("/resumes/upload", body); }, { success: "Resume uploaded and read", onDone });
  const take = (file: File | undefined) => {
    if (!file) return;
    const problem = fileProblem(file);
    if (problem) toast.error(problem);
    else upload.mutate(file);
  };
  return (
    <div className={cn("rounded-xl border-2 border-dashed p-5 text-center", over && "border-primary bg-accent")} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files[0]); }}>
      <input ref={input} type="file" accept=".pdf,.docx" className="sr-only" aria-label="Resume file" onChange={(e) => { take(e.target.files?.[0]); e.target.value = ""; }} />
      <BusyButton variant="outline" busy={upload.isPending} onClick={() => input.current?.click()}><FileUp />{upload.isPending ? "Reading…" : "Upload a resume"}</BusyButton>
      <p className="mt-2 text-xs text-muted-foreground">or drop it here. PDF or DOCX, up to {MAX_MB} MB.</p>
    </div>
  );
}

/** The exported PDF itself, so what you see is what is sent. */
function Preview({ id }: { id: string }) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<Error | null>(null);
  useEffect(() => {
    let made: string | null = null;
    let gone = false;
    api.blob(`/resumes/versions/${id}/export?format=pdf&inline=true`).then((b) => {
      if (gone) return;
      made = URL.createObjectURL(b);
      setUrl(made);
    }, (e: Error) => !gone && setError(e));
    return () => { gone = true; if (made) URL.revokeObjectURL(made); };
  }, [id]);
  if (error) return <Failure error={error} />;
  return url ? <iframe title="Resume preview" src={`${url}#navpanes=0&view=FitH`} className="h-[75dvh] w-full rounded-lg border bg-white" /> : <Loading />;
}

function VersionView({ id, resume, onVersion, onGone }: { id: string; resume: Resume; onVersion: (id: string) => void; onGone: () => void }) {
  const version = useApi<Version>(`/resumes/versions/${id}`);
  const [editing, setEditing] = useState(false);
  const save = useAction((content: ResumeContent) => api.post<Version>(`/resumes/${resume.id}/versions`, { content }), { success: (v) => `Saved as version ${v.version}`, onDone: (v) => { setEditing(false); onVersion(v.id); } });
  const analyze = useAction(() => api.post(`/resumes/versions/${id}/analyze`), { success: "Gemini read the resume again" });
  const toProfile = useAction(() => api.post<Record<string, number>>(`/resumes/versions/${id}/import`), { success: (added) => { const n = Object.values(added).reduce((a, b) => a + b, 0); return n ? `${n} items added to your profile. Please check them.` : "Your profile already has all of this."; } });
  const primary = useAction(() => api.post(`/resumes/${resume.id}/primary`), { success: "This is now your main resume" });
  const remove = useAction(() => api.delete(`/resumes/${resume.id}`), { success: "Resume deleted", onDone: onGone });
  const get = useAction((path: string) => api.download(path));
  const v = version.data?.id === id ? version.data : undefined;
  if (version.error) return <Panel><Failure error={version.error} retry={() => void version.refetch()} /></Panel>;
  if (!v) return <Panel><Loading /></Panel>;
  const uploaded = v.generator === "upload";
  return (
    <Panel>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="mr-auto min-w-0"><h2 className="truncate font-semibold">{resume.title}</h2><p className="text-xs text-muted-foreground">Version {v.version} · {date(v.created_at)} · {{ upload: "uploaded", user: "edited by you", profile: "built from your profile" }[v.generator] ?? "written with Gemini"}</p></div>
        <Choice aria-label="Version" className="w-36" value={id} onChange={onVersion} options={[...resume.versions].sort((a, b) => b.version - a.version).map((x) => ({ value: x.id, label: `Version ${x.version}` }))} />
        <Button size="sm" variant="outline" onClick={() => setEditing(!editing)}><Pencil />Edit</Button>
        <DropdownMenu>
          <DropdownMenuTrigger asChild><Button size="sm"><Download />Download</Button></DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={() => get.mutate(`/resumes/versions/${id}/export?format=pdf`)}>PDF</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => get.mutate(`/resumes/versions/${id}/export?format=docx`)}>Word (DOCX)</DropdownMenuItem>
            {v.file_name && <DropdownMenuItem onSelect={() => get.mutate(`/resumes/versions/${id}/file`)}>Original file</DropdownMenuItem>}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      <div className="mb-4 flex flex-wrap gap-2">
        {!resume.is_primary && <BusyButton size="xs" variant="secondary" busy={primary.isPending} onClick={() => primary.mutate()}><Star />Make main resume</BusyButton>}
        {uploaded && <BusyButton size="xs" variant="secondary" busy={toProfile.isPending} onClick={() => toProfile.mutate()}><UserCheck />Copy into my profile</BusyButton>}
        {uploaded && <BusyButton size="xs" variant="secondary" busy={analyze.isPending} onClick={() => analyze.mutate()}><Sparkles />Read again with Gemini</BusyButton>}
        <Confirm title="Delete this resume?" description="All its versions are deleted. A resume that is attached to an application is kept." confirm="Delete resume" danger onConfirm={() => remove.mutate()}><Button size="xs" variant="ghost" className="text-destructive"><Trash2 />Delete</Button></Confirm>
      </div>
      {v.note && <p className="mb-4 rounded-lg bg-muted p-3 text-sm">{v.note}</p>}
      {editing ? <ResumeEditor key={id} content={v.content} busy={save.isPending} onSave={(c) => save.mutate(c)} onCancel={() => setEditing(false)} /> : <Preview key={id} id={id} />}
    </Panel>
  );
}

function Resumes() {
  const { get, set } = useParams();
  const resumes = useApi<Resume[]>("/resumes");
  const open = (version: string | null) => set({ version });
  const build = useAction(() => api.post<Version>("/resumes/generate", {}), { success: "Resume built from your profile", onDone: (v) => open(v.id) });
  return (
    <Load query={resumes}>{(list) => {
      const newest = (r: Resume) => r.versions.reduce((a, b) => (b.version > a.version ? b : a));
      const chosen = get("version") || (list[0] ? newest(list.find((r) => r.is_primary) ?? list[0]).id : "");
      const owner = list.find((r) => r.versions.some((v) => v.id === chosen));
      return (
        <div className="grid items-start gap-4 lg:grid-cols-[20rem_1fr]">
          <div className="space-y-4">
            <Upload onDone={(v) => open(v.id)} />
            <BusyButton className="w-full" busy={build.isPending} onClick={() => build.mutate()}><FileText />Build one from my profile</BusyButton>
            {list.length > 0 && <ul className="space-y-2" aria-label="Your resumes">{list.map((r) => (
              <li key={r.id}><button type="button" aria-current={owner?.id === r.id} onClick={() => open(newest(r).id)} className={cn("w-full rounded-xl border bg-card p-3 text-left hover:border-accent-2", owner?.id === r.id && "border-primary")}>
                <span className="block truncate text-sm font-medium">{r.title}</span>
                <span className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">{label(r.kind)} · {r.versions.length} {r.versions.length === 1 ? "version" : "versions"} · {ago(r.updated_at)}{r.is_primary && <Star className="size-3.5 fill-current text-brand" aria-label="Main resume" />}</span>
              </button></li>
            ))}</ul>}
          </div>
          {owner ? <VersionView key={chosen} id={chosen} resume={owner} onVersion={open} onGone={() => open(null)} />
            : <Panel><Empty icon={FileText} title={list.length ? "Choose a resume" : "No resume yet"}>Upload yours, or build one from your profile. Nothing is added that you did not provide.</Empty></Panel>}
        </div>
      );
    }}</Load>
  );
}

function Letters() {
  const { get, set } = useParams();
  const job = get("job");
  const jobs = useApi<Page<JobSummary>>("/jobs?sort=score&page_size=100");
  const letters = useApi<Letter[]>("/resumes/cover-letters");
  const latest = letters.data?.filter((l) => l.job_id === job).sort((a, b) => b.version - a.version)[0];
  const [draft, setDraft] = useState<{ from: string; text: string } | null>(null);
  const key = latest?.id ?? job;
  const text = draft?.from === key ? draft.text : (latest?.content ?? "");
  const write = useAction(() => api.post<Letter>("/resumes/cover-letters/generate", { job_id: job }), { success: "Cover letter written. Please read it before using it." });
  const save = useAction(() => api.post<Letter>("/resumes/cover-letters", { job_id: job, content: text }), { success: (l) => `Saved as version ${l.version}` });
  const names = new Map(jobs.data?.items.map((j) => [j.id, `${j.title} – ${j.company}`]));
  const written = [...new Set(letters.data?.map((l) => l.job_id))];
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[20rem_1fr]">
      <Panel title="Letters">
        <Load query={letters}>{() => written.length === 0 ? <p className="text-sm text-muted-foreground">No letters yet. Choose a job to write one.</p> : (
          <ul className="space-y-1">{written.map((id) => <li key={id}><button type="button" aria-current={id === job} className={cn("w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-muted", id === job && "bg-accent text-accent-foreground")} onClick={() => set({ job: id })}>{names.get(id) ?? "A job no longer in the list"}</button></li>)}</ul>
        )}</Load>
      </Panel>
      <Panel>
        <Field label="Job">{(p) => <Choice {...p} value={job} onChange={(id) => set({ job: id })} options={(jobs.data?.items ?? []).map((j) => ({ value: j.id, label: `${j.title} – ${j.company}` }))} />}</Field>
        {job ? (
          <div className="mt-4 space-y-3">
            <Field label="Letter" hint={latest ? `Version ${latest.version} · ${latest.generator === "user" ? "written by you" : "written with Gemini"}` : "Write your own, or let Gemini draft one from your profile."}>{(p) => <Textarea {...p} rows={16} value={text} onChange={(e) => setDraft({ from: key, text: e.target.value })} />}</Field>
            <div className="flex flex-wrap gap-2">
              <BusyButton busy={save.isPending} disabled={!text.trim() || text === latest?.content} onClick={() => save.mutate()}>Save as new version</BusyButton>
              <BusyButton variant="outline" busy={write.isPending} onClick={() => write.mutate()}><Sparkles />{latest ? "Write a new draft with Gemini" : "Draft with Gemini"}</BusyButton>
              <Button variant="ghost" disabled={!text} onClick={() => void navigator.clipboard.writeText(text).then(() => toast.success("Copied"), () => toast.error("Could not copy"))}>Copy</Button>
            </div>
          </div>
        ) : <Empty title="Choose a job">Each letter belongs to one job.</Empty>}
      </Panel>
    </div>
  );
}

export function StudioPage() {
  const { get, set } = useParams();
  return (
    <>
      <PageHeader title="Resume & Interview Studio" description="Resumes, cover letters and interview practice, based only on facts you provided." />
      <Tabs value={get("tab") || "resumes"} onValueChange={(tab) => set({ tab, version: null, job: null, mock: null })}>
        <TabsList className="h-auto flex-wrap"><TabsTrigger value="resumes">Resumes</TabsTrigger><TabsTrigger value="letters">Cover letters</TabsTrigger><TabsTrigger value="practice">Practice</TabsTrigger><TabsTrigger value="interviews">Interviews</TabsTrigger></TabsList>
        <TabsContent value="resumes"><Resumes /></TabsContent>
        <TabsContent value="letters"><Letters /></TabsContent>
        <TabsContent value="practice"><Practice /></TabsContent>
        <TabsContent value="interviews"><Interviews /></TabsContent>
      </Tabs>
    </>
  );
}
