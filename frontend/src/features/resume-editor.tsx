"use client";

import { Plus, Trash2 } from "lucide-react";
import { useFieldArray, useForm, type Control, type UseFormRegister } from "react-hook-form";

import { BusyButton, Field } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import type { ResumeContent } from "@/lib/types";

const lines = (v: string[] | undefined) => (v ?? []).join("\n");
const split = (v: string) => v.split("\n").map((t) => t.replace(/^[-•]\s*/, "").trim()).filter(Boolean);
const orNull = (v: string) => v.trim() || null;

/** The form edits lists as lines of text. These two functions convert both ways. */
export function toForm(c: ResumeContent) {
  const text = (v: string | null | undefined) => v ?? "";
  return {
    name: c.contact.name, email: text(c.contact.email), phone: text(c.contact.phone), location: text(c.contact.location), links: lines(c.contact.links),
    headline: text(c.headline), summary: text(c.summary), skills: (c.skills ?? []).join(", "),
    experience: (c.experience ?? []).map((e) => ({ source_id: e.source_id ?? null, company: e.company, position: e.position, location: text(e.location), start: text(e.start), end: e.current ? "" : text(e.end), bullets: lines(e.bullets) })),
    projects: (c.projects ?? []).map((p) => ({ source_id: p.source_id ?? null, title: p.title, description: text(p.description), technologies: (p.technologies ?? []).join(", "), url: text(p.url) })),
    education: (c.education ?? []).map((e) => ({ degree: e.degree, branch: text(e.branch), university: e.university, start: text(e.start), end: text(e.end), cgpa: text(e.cgpa), achievements: lines(e.achievements) })),
    certifications: (c.certifications ?? []).map((x) => ({ name: x.name, issuer: text(x.issuer), date: text(x.date) })),
  };
}
export type EditorValues = ReturnType<typeof toForm>;

export function fromForm(v: EditorValues): ResumeContent {
  const commas = (t: string) => t.split(",").map((s) => s.trim()).filter(Boolean);
  return {
    contact: { name: v.name.trim(), email: orNull(v.email), phone: orNull(v.phone), location: orNull(v.location), links: split(v.links) },
    headline: orNull(v.headline), summary: orNull(v.summary), skills: commas(v.skills),
    experience: v.experience.map((e) => ({ source_id: e.source_id, company: e.company.trim(), position: e.position.trim(), location: orNull(e.location), start: orNull(e.start), end: orNull(e.end), current: !!e.start && !e.end, bullets: split(e.bullets) })),
    projects: v.projects.map((p) => ({ source_id: p.source_id, title: p.title.trim(), description: orNull(p.description), technologies: commas(p.technologies), url: orNull(p.url) })),
    education: v.education.map((e) => ({ degree: e.degree.trim(), branch: orNull(e.branch), university: e.university.trim(), start: orNull(e.start), end: orNull(e.end), cgpa: orNull(e.cgpa), achievements: split(e.achievements) })),
    certifications: v.certifications.map((x) => ({ name: x.name.trim(), issuer: orNull(x.issuer), date: orNull(x.date) })),
  };
}

type Section = "experience" | "projects" | "education" | "certifications";
type Column = { key: string; label: string; required?: boolean; long?: boolean; month?: boolean };
const SECTIONS: { name: Section; title: string; blank: object; columns: Column[] }[] = [
  { name: "experience", title: "Experience", blank: { source_id: null, company: "", position: "", location: "", start: "", end: "", bullets: "" }, columns: [
    { key: "position", label: "Position", required: true }, { key: "company", label: "Company", required: true }, { key: "start", label: "Start", month: true }, { key: "end", label: "End (empty if current)", month: true }, { key: "location", label: "Location" }, { key: "bullets", label: "Points, one per line", long: true }] },
  { name: "projects", title: "Projects", blank: { source_id: null, title: "", description: "", technologies: "", url: "" }, columns: [
    { key: "title", label: "Title", required: true }, { key: "url", label: "Link" }, { key: "technologies", label: "Technologies, separated by commas", long: false }, { key: "description", label: "Description", long: true }] },
  { name: "education", title: "Education", blank: { degree: "", branch: "", university: "", start: "", end: "", cgpa: "", achievements: "" }, columns: [
    { key: "degree", label: "Degree", required: true }, { key: "university", label: "University", required: true }, { key: "branch", label: "Branch" }, { key: "cgpa", label: "Grade" }, { key: "start", label: "Start", month: true }, { key: "end", label: "End", month: true }, { key: "achievements", label: "Achievements, one per line", long: true }] },
  { name: "certifications", title: "Certifications", blank: { name: "", issuer: "", date: "" }, columns: [
    { key: "name", label: "Name", required: true }, { key: "issuer", label: "Issuer" }, { key: "date", label: "Date", month: true }] },
];

function Entries({ section, control, register, errors }: { section: (typeof SECTIONS)[number]; control: Control<EditorValues>; register: UseFormRegister<EditorValues>; errors: Record<string, { message?: string }>[] | undefined }) {
  const { fields, append, remove } = useFieldArray({ control, name: section.name });
  return (
    <fieldset className="space-y-3 border-t pt-4">
      <div className="flex items-center justify-between"><legend className="font-semibold">{section.title}</legend><Button type="button" size="sm" variant="outline" onClick={() => append(section.blank as never)}><Plus />Add</Button></div>
      {fields.map((f, i) => (
        <div key={f.id} className="grid gap-3 rounded-lg border p-3 sm:grid-cols-2">
          {section.columns.map((c) => {
            const field = register(`${section.name}.${i}.${c.key}` as never, c.required ? { required: `${c.label} is required` } : undefined);
            return <Field key={c.key} label={c.label} error={errors?.[i]?.[c.key]?.message} className={c.long ? "sm:col-span-2" : ""}>{(p) => (c.long ? <Textarea {...p} rows={4} {...field} /> : <Input {...p} placeholder={c.month ? "e.g. 2024-01" : undefined} {...field} />)}</Field>;
          })}
          <Button type="button" size="sm" variant="ghost" className="justify-self-start text-destructive" onClick={() => remove(i)}><Trash2 />Remove</Button>
        </div>
      ))}
    </fieldset>
  );
}

export function ResumeEditor({ content, busy, onSave, onCancel }: { content: ResumeContent; busy: boolean; onSave: (content: ResumeContent) => void; onCancel: () => void }) {
  const form = useForm<EditorValues>({ defaultValues: toForm(content) });
  const { errors } = form.formState;
  return (
    <form className="space-y-4" noValidate onSubmit={form.handleSubmit((v) => onSave(fromForm(v)))}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name" error={errors.name?.message}>{(p) => <Input {...p} {...form.register("name", { required: "Name is required" })} />}</Field>
        <Field label="Headline">{(p) => <Input {...p} {...form.register("headline")} />}</Field>
        <Field label="Email">{(p) => <Input {...p} {...form.register("email")} />}</Field>
        <Field label="Phone">{(p) => <Input {...p} {...form.register("phone")} />}</Field>
        <Field label="Location">{(p) => <Input {...p} {...form.register("location")} />}</Field>
        <Field label="Links, one per line">{(p) => <Textarea {...p} rows={2} {...form.register("links")} />}</Field>
        <Field label="Summary" className="sm:col-span-2">{(p) => <Textarea {...p} rows={4} {...form.register("summary")} />}</Field>
        <Field label="Skills, separated by commas" className="sm:col-span-2">{(p) => <Textarea {...p} rows={2} {...form.register("skills")} />}</Field>
      </div>
      {SECTIONS.map((s) => <Entries key={s.name} section={s} control={form.control} register={form.register} errors={errors[s.name] as never} />)}
      <div className="sticky bottom-0 flex justify-end gap-2 border-t bg-card py-3">
        <Button type="button" variant="outline" onClick={onCancel}>Cancel</Button>
        <BusyButton type="submit" busy={busy}>Save as new version</BusyButton>
      </div>
    </form>
  );
}
