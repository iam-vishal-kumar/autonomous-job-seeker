import type { components } from "./api-schema";

type S = components["schemas"];

export type Session = S["SessionOut"];
export type User = S["UserOut"];
export type Profile = S["ProfileOut"];
export type JobSummary = S["JobSummary"];
export type Match = Omit<S["MatchOut"], "components" | "ai_analysis"> & {
  components: { name: string; score: number | null; weight: number; detail: string }[];
  ai_analysis: null | { summary: string; strengths: string[]; concerns: string[]; transferable: string[]; application_focus: string[] };
};
export type Job = Omit<S["JobDetail"], "match" | "alternate_sources"> & { match?: Match | null; alternate_sources: { source: string; url: string }[] };
export type ApplicationSummary = S["ApplicationSummary"];
export type Application = Omit<S["ApplicationDetail"], "form_data"> & { form_data: FormValues };
export type FormValues = Partial<Record<"full_name" | "email" | "phone" | "location" | "linkedin_url" | "github_url" | "portfolio_url", string | null>> & {
  answers?: Record<string, string>;
};
export type Readiness = Omit<S["ReadinessOut"], "questions"> & {
  questions: { name: string; label: string; type: string; options: { label: string; value: string }[] }[];
};
export type Approval = S["ApprovalOut"];
export type Resume = S["ResumeOut"];
export type ResumeContent = S["ResumeContent"];
export type Version = Omit<S["VersionOut"], "content"> & { content: ResumeContent };
export type Letter = S["LetterOut"];
export type Run = S["RunOut"];
export type RunDetail = S["RunDetail"];
export type Task = S["TaskOut"];
export type AgentCenter = Omit<S["AgentCenter"], "workflows"> & { workflows: { key: string; description: string; needs_ai: boolean }[] };
export type McpServer = Omit<S["McpServerOut"], "tools"> & { tools: { name: string; description: string }[] };
export type McpToken = S["McpTokenOut"];
export type AuditEntry = S["AuditOut"];
export type Schedule = S["ScheduleOut"];
export type EmailMessage = S["EmailMessageOut"];
export type EmailDraft = S["EmailDraftOut"];
export type Integration = S["ConnectionOut"];
export type Interview = S["InterviewOut"];
export type Mock = Omit<S["MockOut"], "questions" | "summary"> & {
  questions: {
    question: string;
    category: string;
    why: string;
    answer?: string;
    evaluation?: { score: number; strengths: string[]; improvements: string[]; example_structure: string };
  }[];
  summary: null | { overall: string; strengths: string[]; focus_areas: string[] };
};
export type Summary = Omit<S["SummaryOut"], "pipeline"> & { pipeline: { status: string; count: number }[] };
export type Charts = Omit<S["ChartsOut"], "match_distribution" | "skill_gaps"> & {
  match_distribution: { range: string; count: number }[];
  skill_gaps: { skill: string; job_count: number; share: number }[];
};
export type Notification = S["NotificationOut"];
export type NotificationPage = S["NotificationPage"];
export type Discovery = Omit<S["DiscoverOut"], "sources"> & {
  sources: { source: string; status: string; count: number; detail: string | null }[];
};
export type JobSource = {
  key: string;
  name: string;
  enabled: boolean;
  configured: boolean;
  message: string | null;
  last_status: string | null;
  last_error: string | null;
  last_run_at: string | null;
  last_count: number | null;
};
export type Page<T> = { items: T[]; total: number; page: number; page_size: number };
