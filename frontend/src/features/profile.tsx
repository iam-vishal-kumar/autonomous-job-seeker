"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Controller, useForm, type Path } from "react-hook-form";
import { z } from "zod";

import { BusyButton, Choice, Confirm, Empty, Field, Load, Panel, TagInput, Toggles } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import { date, label } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Profile } from "@/lib/types";

const link = z.union([z.literal(""), z.url({ protocol: /^https?$/, message: "Paste the full link, starting with https://" })]);
const schema = z.object({
  full_name: z.string().trim().min(1, "Enter your name"), headline: z.string(), summary: z.string(), career_objective: z.string(), phone: z.string(), location: z.string(), country: z.string(),
  linkedin_url: link, github_url: link, portfolio_url: link,
  target_roles: z.array(z.string()), preferred_locations: z.array(z.string()), preferred_industries: z.array(z.string()), work_modes: z.array(z.string()), employment_types: z.array(z.string()),
  experience_level: z.string(), expected_salary_min: z.string().regex(/^\d*$/, "Use numbers only"), expected_salary_currency: z.union([z.literal(""), z.string().regex(/^[A-Za-z]{3}$/, "Use a 3-letter code, e.g. INR")]),
});
type Values = z.infer<typeof schema>;
type ListName = "target_roles" | "preferred_locations" | "preferred_industries" | "work_modes" | "employment_types";

const toValues = (p: Profile): Values => Object.fromEntries(Object.keys(schema.shape).map((k) => { const v = p[k as keyof Profile]; return [k, Array.isArray(v) ? v : v === null || v === undefined ? "" : String(v)]; })) as Values;

export function toProfile(v: Values) {
  const text = Object.fromEntries(Object.entries(v).map(([k, x]) => [k, typeof x === "string" ? x.trim() || null : x]));
  return { ...text, full_name: v.full_name.trim(), expected_salary_min: v.expected_salary_min ? Number(v.expected_salary_min) : null, expected_salary_currency: v.expected_salary_currency.toUpperCase() || null };
}

function Details({ profile, part }: { profile: Profile; part: "personal" | "preferences" }) {
  const form = useForm<Values>({ resolver: zodResolver(schema), values: toValues(profile), resetOptions: { keepDirtyValues: true } });
  const { errors, isDirty } = form.formState;
  const save = useAction((v: Values) => api.patch<Profile>("/profile", toProfile(v)), { success: "Profile saved", onDone: (p) => form.reset(toValues(p)) });
  const text = (name: Path<Values>, name_: string, extra: { hint?: string; type?: string; wide?: boolean; long?: boolean } = {}) => (
    <Field label={name_} hint={extra.hint} error={errors[name as keyof Values]?.message} className={extra.wide || extra.long ? "sm:col-span-2" : ""}>
      {(p) => (extra.long ? <Textarea {...p} rows={4} {...form.register(name)} /> : <Input {...p} type={extra.type} {...form.register(name)} />)}
    </Field>
  );
  const tags = (name: ListName, title: string, hint?: string) => <Field label={title} hint={hint}>{(p) => <Controller control={form.control} name={name} render={({ field }) => <TagInput {...p} value={field.value} onChange={field.onChange} />} />}</Field>;
  const toggles = (name: ListName, title: string, options: string[]) => <Controller control={form.control} name={name} render={({ field }) => <Toggles label={title} value={field.value} onChange={field.onChange} options={options} />} />;
  return (
    <form noValidate onSubmit={form.handleSubmit((v) => save.mutate(v, { onError: (e) => e instanceof ApiError && Object.entries(e.fields).forEach(([k, message]) => form.setError(k as Path<Values>, { message })) }))}>
      <Panel title={part === "personal" ? "Personal information" : "Job preferences"}>
        <div className="grid gap-4 sm:grid-cols-2">
          {part === "personal" ? (
            <>
              {text("full_name", "Full name")}<Field label="Email" hint="Used to sign in. It cannot be changed here.">{(p) => <Input {...p} value={profile.email} readOnly disabled />}</Field>
              {text("headline", "Headline", { hint: "One line, e.g. Python developer with 3 years in fintech", wide: true })}
              {text("phone", "Phone", { type: "tel" })}{text("location", "City")}{text("country", "Country")}{text("linkedin_url", "LinkedIn link")}{text("github_url", "GitHub link")}{text("portfolio_url", "Portfolio link")}
              {text("summary", "Professional summary", { long: true })}{text("career_objective", "Career objective", { long: true })}
            </>
          ) : (
            <>
              {tags("target_roles", "Target roles", "Used to search for jobs")}{tags("preferred_locations", "Preferred locations")}{tags("preferred_industries", "Preferred industries")}
              <Field label="Experience level">{(p) => <Controller control={form.control} name="experience_level" render={({ field }) => <Choice {...p} any="Not set" value={field.value} onChange={field.onChange} options={["intern", "entry", "mid", "senior", "lead"]} />} />}</Field>
              {toggles("work_modes", "Work mode", ["remote", "hybrid", "onsite"])}{toggles("employment_types", "Employment type", ["full_time", "part_time", "contract", "internship"])}
              {text("expected_salary_min", "Lowest yearly salary you accept")}{text("expected_salary_currency", "Currency", { hint: "e.g. INR, USD, EUR" })}
            </>
          )}
        </div>
        <div className="mt-5 flex justify-end"><BusyButton type="submit" busy={save.isPending} disabled={!isDirty}>Save changes</BusyButton></div>
      </Panel>
    </form>
  );
}

// --- lists: experience, education, skills, projects, certifications -----------------------------

type Kind = "text" | "date" | "url" | "lines" | "tags" | "long" | "number" | readonly string[];
type Item = { id: string } & Record<string, unknown>;
type Section = { path: string; title: string; one: string; hint: string; fields: { name: string; label: string; kind?: Kind; required?: boolean; hint?: string }[]; title_: (i: Item) => string; detail: (i: Item) => string };

const period = (a: unknown, b: unknown) => (a ? `${date(a as string)} – ${b ? date(b as string) : "now"}` : b ? date(b as string) : "");
const join = (...parts: unknown[]) => parts.filter(Boolean).join(" · ");

const SECTIONS: Section[] = [
  { path: "experience", title: "Experience", one: "experience", hint: "Jobs and internships. Freshers can leave this empty.", title_: (i) => `${i.position} at ${i.company}`, detail: (i) => join(label(i.employment_type as string), i.location, period(i.start_date, i.end_date)), fields: [
    { name: "position", label: "Position", required: true }, { name: "company", label: "Company", required: true }, { name: "employment_type", label: "Type", kind: ["full_time", "part_time", "contract", "internship"] }, { name: "location", label: "Location" }, { name: "start_date", label: "Start", kind: "date" }, { name: "end_date", label: "End", kind: "date", hint: "Leave empty if you work here now" }, { name: "responsibilities", label: "What you did", kind: "lines", hint: "One point per line" }, { name: "achievements", label: "Achievements", kind: "lines", hint: "One per line, with numbers where you have them" }] },
  { path: "education", title: "Education", one: "education", hint: "Degrees and courses.", title_: (i) => join(i.degree, i.branch), detail: (i) => join(i.university, period(i.start_date, i.graduation_date), i.cgpa && `Grade ${i.cgpa}`), fields: [
    { name: "degree", label: "Degree", required: true }, { name: "branch", label: "Branch or major" }, { name: "university", label: "University", required: true }, { name: "cgpa", label: "CGPA or grade" }, { name: "start_date", label: "Start", kind: "date" }, { name: "graduation_date", label: "Graduation", kind: "date" }, { name: "achievements", label: "Achievements", kind: "lines", hint: "One per line" }] },
  { path: "skills", title: "Skills", one: "skill", hint: "The most important part for matching.", title_: (i) => String(i.name), detail: (i) => join(label(i.proficiency as string), i.years && `${i.years} years`, i.category), fields: [
    { name: "name", label: "Skill", required: true }, { name: "category", label: "Category", hint: "e.g. Programming, Tools, Soft skills" }, { name: "proficiency", label: "Level", kind: ["beginner", "intermediate", "advanced", "expert"] }, { name: "years", label: "Years", kind: "number" }] },
  { path: "projects", title: "Projects", one: "project", hint: "Work you can show, including study projects.", title_: (i) => String(i.title), detail: (i) => join((i.technologies as string[]).join(", ")), fields: [
    { name: "title", label: "Title", required: true }, { name: "technologies", label: "Technologies", kind: "tags" }, { name: "github_url", label: "GitHub link", kind: "url" }, { name: "live_url", label: "Live link", kind: "url" }, { name: "description", label: "Description", kind: "long" }] },
  { path: "certifications", title: "Certifications", one: "certification", hint: "Certificates you hold.", title_: (i) => String(i.name), detail: (i) => join(i.issuer, date(i.issue_date as string)), fields: [
    { name: "name", label: "Name", required: true }, { name: "issuer", label: "Issuer" }, { name: "issue_date", label: "Issued", kind: "date" }, { name: "credential_url", label: "Credential link", kind: "url" }] },
];

/** Turn what was typed into what the API expects. */
export function toItem(section: Pick<Section, "fields">, values: Record<string, unknown>) {
  return Object.fromEntries(section.fields.map(({ name, kind }) => {
    const v = values[name];
    if (kind === "lines") return [name, String(v ?? "").split("\n").map((t) => t.trim()).filter(Boolean)];
    if (kind === "tags") return [name, v ?? []];
    const text = String(v ?? "").trim();
    return [name, text === "" ? null : kind === "number" ? Number(text) : text];
  }));
}

function ItemDialog({ section, item, onClose }: { section: Section; item: Item | null; onClose: () => void }) {
  const form = useForm<Record<string, unknown>>({
    defaultValues: Object.fromEntries(section.fields.map(({ name, kind }) => { const v = item?.[name]; return [name, kind === "tags" ? (v ?? []) : kind === "lines" ? ((v as string[]) ?? []).join("\n") : v === null || v === undefined ? "" : String(v)]; })),
  });
  const { errors } = form.formState;
  const save = useAction((values: Record<string, unknown>) => { const body = toItem(section, values); return item ? api.put(`/${section.path}/${item.id}`, body) : api.post(`/${section.path}`, body); }, { success: "Saved", onDone: onClose });
  const rules = (f: Section["fields"][number]) => ({
    ...(f.required ? { required: `${f.label} is required` } : {}),
    ...(f.kind === "url" ? { pattern: { value: /^https?:\/\/\S+\.\S+/, message: "Paste the full link, starting with https://" } } : {}),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
        <DialogHeader><DialogTitle>{item ? "Edit" : "Add"} {section.one}</DialogTitle><DialogDescription>{section.hint}</DialogDescription></DialogHeader>
        <form noValidate className="grid gap-4 sm:grid-cols-2" onSubmit={form.handleSubmit((v) => save.mutate(v, { onError: (e) => Object.entries(e.fields).forEach(([k, message]) => form.setError(k, { message })) }))}>
          {section.fields.map((f) => (
            <Field key={f.name} label={f.label} hint={f.hint} error={errors[f.name]?.message as string | undefined} className={f.kind === "lines" || f.kind === "long" ? "sm:col-span-2" : ""}>
              {(p) => Array.isArray(f.kind) ? <Controller control={form.control} name={f.name} render={({ field }) => <Choice {...p} any="Not set" value={field.value as string} onChange={field.onChange} options={f.kind as readonly string[]} />} />
                : f.kind === "tags" ? <Controller control={form.control} name={f.name} render={({ field }) => <TagInput {...p} value={field.value as string[]} onChange={field.onChange} />} />
                : f.kind === "lines" || f.kind === "long" ? <Textarea {...p} rows={4} {...form.register(f.name)} />
                : <Input {...p} type={f.kind === "date" ? "date" : f.kind === "number" ? "number" : f.kind === "url" ? "url" : "text"} {...(f.kind === "number" ? { min: 0, max: 60, step: 0.5 } : {})} {...form.register(f.name, rules(f))} />}
            </Field>
          ))}
          <DialogFooter className="sm:col-span-2"><BusyButton type="submit" busy={save.isPending}>Save</BusyButton></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ListSection({ section }: { section: Section }) {
  const items = useApi<Item[]>(`/${section.path}`);
  const [editing, setEditing] = useState<Item | "new" | null>(null);
  const remove = useAction((id: string) => api.delete(`/${section.path}/${id}`), { success: "Deleted" });
  return (
    <Panel title={section.title} action={<Button size="sm" variant="outline" aria-label={`Add ${section.one}`} onClick={() => setEditing("new")}><Plus />Add</Button>}>
      <Load query={items} rows={2}>{(list) => list.length === 0 ? <Empty title="Nothing added yet">{section.hint}</Empty> : (
        <ul className={section.path === "skills" ? "grid gap-x-6 sm:grid-cols-2" : "divide-y"}>{list.map((i) => (
          <li key={i.id} className="flex items-center gap-2 py-2.5">
            <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{section.title_(i)}</p><p className="truncate text-xs text-muted-foreground">{section.detail(i)}</p></div>
            <Button size="icon-sm" variant="ghost" aria-label={`Edit ${section.title_(i)}`} onClick={() => setEditing(i)}><Pencil /></Button>
            <Confirm title={`Delete ${section.title_(i)}?`} description="It is removed from your profile. Resumes already made keep it." confirm="Delete" danger onConfirm={() => remove.mutate(i.id)}><Button size="icon-sm" variant="ghost" aria-label={`Delete ${section.title_(i)}`}><Trash2 /></Button></Confirm>
          </li>
        ))}</ul>
      )}</Load>
      {editing && <ItemDialog section={section} item={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
    </Panel>
  );
}

export function ProfileTab({ part }: { part: "personal" | "preferences" | "background" }) {
  const profile = useApi<Profile>("/profile");
  return (
    <div className="space-y-4">
      <Load query={profile}>{(p) => (
        <>
          {p.completeness.percent < 100 && <Panel><p className="text-sm font-medium">{p.completeness.percent}% complete</p><Progress value={p.completeness.percent} className="my-2 h-1.5" aria-label="Profile completeness" /><p className="text-xs text-muted-foreground">Still missing: {p.completeness.missing.join(", ")}</p></Panel>}
          {part !== "background" && <Details key={part} profile={p} part={part} />}
        </>
      )}</Load>
      {part === "background" && SECTIONS.map((s) => <ListSection key={s.path} section={s} />)}
    </div>
  );
}
