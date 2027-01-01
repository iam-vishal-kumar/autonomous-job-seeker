"use client";

import { Award, Bookmark, Briefcase, CalendarClock, Check, CircleX, Send, ShieldQuestion, Target, UserPen } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ChartPanel } from "@/components/charts";
import { Choice, Empty, Failure, Load, PageHeader, Panel, Status } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, dateTime, label } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Charts, Interview, Notification, Profile, Summary, Task } from "@/lib/types";

const TILES = [
  { key: "jobs_discovered", label: "Jobs discovered", icon: Briefcase, href: "/jobs" },
  { key: "relevant_matches", label: "Relevant matches", icon: Target, href: "/jobs?sort=score&min_score=60" },
  { key: "saved_jobs", label: "Saved jobs", icon: Bookmark, href: "/jobs?saved_only=true" },
  { key: "applications_submitted", label: "Applications submitted", icon: Send, href: "/applications" },
  { key: "pending_approvals", label: "Waiting for your approval", icon: ShieldQuestion, href: "/applications?tab=approvals" },
  { key: "interviews_scheduled", label: "Interviews scheduled", icon: CalendarClock, href: "/resumes?tab=interviews" },
  { key: "offers_received", label: "Offers received", icon: Award, href: "/applications?status=offer" },
  { key: "rejected", label: "Rejected", icon: CircleX, href: "/applications?status=rejected" },
] as const;

const day = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function ProfileNudge() {
  const { data } = useApi<Profile>("/profile");
  if (!data || data.completeness.percent >= 100) return null;
  const { percent, missing } = data.completeness;
  return (
    <Panel className="mb-6">
      <div className="flex flex-wrap items-center gap-4">
        <UserPen className="size-6 text-brand" aria-hidden />
        <div className="min-w-48 flex-1">
          <p className="text-sm font-medium">Your profile is {percent}% complete</p>
          <Progress value={percent} className="my-2 h-1.5" aria-label="Profile completeness" />
          <p className="text-xs text-muted-foreground">Still missing: {missing.slice(0, 4).join(", ")}. Better profiles give better matches.</p>
        </div>
        <Button asChild variant="outline"><Link href="/settings">Complete profile</Link></Button>
      </div>
    </Panel>
  );
}

function Upcoming() {
  const reminders = useApi<Notification[]>("/notifications/reminders");
  const interviews = useApi<Interview[]>("/interviews?upcoming_only=true");
  const complete = useAction((id: string) => api.post(`/notifications/${id}/complete`), { success: "Done" });
  return (
    <Panel title="Upcoming">
      <Load query={interviews} rows={2}>{(events) => (
        <Load query={reminders} rows={2}>{(tasks) => events.length + tasks.length === 0 ? (
          <Empty icon={CalendarClock} title="Nothing scheduled">Interviews and reminders appear here.</Empty>
        ) : (
          <ul className="divide-y">
            {events.slice(0, 5).map((e) => (
              <li key={e.id} className="flex items-center justify-between gap-3 py-2.5">
                <Link href="/resumes?tab=interviews" className="min-w-0 hover:underline"><span className="block truncate text-sm font-medium">{e.title}</span><span className="text-xs text-muted-foreground">Interview · {dateTime(e.starts_at)}</span></Link>
              </li>
            ))}
            {tasks.slice(0, 6).map((t) => (
              <li key={t.id} className="flex items-center justify-between gap-3 py-2.5">
                <Link href={t.link ?? "/applications"} className="min-w-0 hover:underline"><span className="block truncate text-sm font-medium">{t.title}</span><span className="text-xs text-muted-foreground">Due {dateTime(t.due_at)}</span></Link>
                <Button size="icon-sm" variant="ghost" aria-label={`Mark “${t.title}” as done`} onClick={() => complete.mutate(t.id)}><Check /></Button>
              </li>
            ))}
          </ul>
        )}</Load>
      )}</Load>
    </Panel>
  );
}

export function DashboardPage() {
  const { user } = useAuth();
  const [days, setDays] = useState("30");
  const summary = useApi<Summary>("/analytics/summary", { poll: 60_000 });
  const charts = useApi<Charts>(`/analytics/charts?days=${days}`);
  const activity = useApi<Task[]>("/analytics/activity?limit=8", { poll: 30_000 });
  return (
    <>
      <PageHeader title={`Hello, ${user?.full_name.split(" ")[0]}`} description="Where your job search stands right now.">
        <Button asChild variant="outline"><Link href="/agents">Run an agent</Link></Button>
        <Button asChild><Link href="/jobs">Find jobs</Link></Button>
      </PageHeader>
      <ProfileNudge />
      {summary.error && !summary.data ? <Failure error={summary.error} retry={() => void summary.refetch()} /> : (
        <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {TILES.map(({ key, label: name, icon: Icon, href }) => (
            <li key={key}>
              <Link href={href} className="block h-full rounded-xl border bg-card p-4 transition-colors hover:border-accent-2">
                <span className="flex items-center justify-between gap-2 text-sm text-muted-foreground">{name}<Icon className="size-4 shrink-0 text-brand" aria-hidden /></span>
                {summary.data ? <span className="mt-2 block text-2xl font-semibold" data-testid={key}>{summary.data[key].toLocaleString()}</span> : <Skeleton className="mt-3 h-7 w-12" />}
              </Link>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-8 mb-3 flex items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">Analytics</h2>
        <Choice aria-label="Period for charts over time" className="w-40" value={days} onChange={setDays} options={[{ value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" }, { value: "90", label: "Last 90 days" }]} />
      </div>
      <Load query={charts} rows={3}>{(c) => (
        <div className="grid gap-4 lg:grid-cols-2">
          <ChartPanel title="Applications over time" unit="Applications" kind="area" data={c.applications_over_time.map((d) => ({ name: day(d.date), value: d.count }))} empty="No applications were submitted in this period." />
          <ChartPanel title="Agent activity" unit="Steps" kind="area" data={c.agent_activity.map((d) => ({ name: day(d.date), value: d.count }))} empty="No agent has run in this period." />
          <ChartPanel title="Match score distribution" unit="Jobs" kind="columns" data={c.match_distribution.map((d) => ({ name: `${d.range}%`, value: d.count }))} empty="No jobs scored yet. Find jobs first." />
          <ChartPanel title="Application pipeline" unit="Applications" kind="bars" data={(summary.data?.pipeline ?? []).filter((p) => p.count > 0).map((p) => ({ name: label(p.status), value: p.count }))} empty="No applications yet." />
          <ChartPanel title="Skills you are missing in jobs that suit you" unit="Jobs asking for it" kind="bars" data={c.skill_gaps.slice(0, 8).map((g) => ({ name: g.skill, value: g.job_count }))} empty="No gaps found yet. Add your skills and score some jobs." />
          <Upcoming />
        </div>
      )}</Load>
      <Panel title="Recent agent activity" className="mt-4" action={<Button asChild size="sm" variant="ghost"><Link href="/agents?tab=runs">All runs</Link></Button>}>
        <Load query={activity}>{(tasks) => tasks.length === 0 ? <Empty title="No agent activity yet" action={<Button asChild size="sm"><Link href="/agents">Open the Agent Center</Link></Button>} /> : (
          <ul className="divide-y">
            {tasks.map((t) => (
              <li key={t.id}><Link href={`/agents?run=${t.run_id}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5 text-sm hover:bg-muted/60">
                <span className="w-40 shrink-0 font-medium">{label(t.agent)}</span>
                <span className="min-w-40 flex-1 truncate text-muted-foreground">{t.error ?? t.summary ?? label(t.node)}</span>
                <Status value={t.status} /><span className="w-24 text-right text-xs text-muted-foreground">{ago(t.created_at)}</span>
              </Link></li>
            ))}
          </ul>
        )}</Load>
      </Panel>
    </>
  );
}
