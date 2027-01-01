export const STATUSES = [
  "discovered", "saved", "matched", "draft", "pending_approval", "applied",
  "assessment", "shortlisted", "interview", "offer", "rejected", "withdrawn",
] as const;

const LABELS: Record<string, string> = {
  onsite: "On-site",
  full_time: "Full-time",
  part_time: "Part-time",
  waiting_approval: "Waiting for approval",
  submit_application: "Submit application",
  send_email: "Send email",
  external_portal: "On the company's site",
  greenhouse_api: "Through Greenhouse",
  job_search: "Find jobs",
  application: "Prepare application",
  profile_analysis: "Review my profile",
  career_plan: "Career plan",
  email_follow_up: "Email follow-up",
  interview_prep: "Practice interview",
};

/** "pending_approval" -> "Pending approval" */
export function label(value: string | null | undefined): string {
  if (!value) return "";
  const text = LABELS[value] ?? value.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function date(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
}

export function dateTime(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
}

export function ago(value: string | null | undefined, now = Date.now()): string {
  if (!value) return "never";
  const minutes = Math.round((now - new Date(value).getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 24 * 60) return `${Math.floor(minutes / 60)} h ago`;
  const days = Math.floor(minutes / 1440);
  return days < 30 ? `${days} d ago` : date(value);
}

export function salary(job: { salary_min: number | null; salary_max: number | null; salary_currency: string | null; salary_text: string | null }) {
  if (job.salary_text) return job.salary_text;
  const { salary_min: min, salary_max: max, salary_currency: currency } = job;
  if (!min && !max) return null;
  const show = (n: number) => n.toLocaleString();
  return `${currency ?? ""} ${min && max && min !== max ? `${show(min)} – ${show(max)}` : show((max ?? min)!)}`.trim();
}

/** For <input type="datetime-local">, in the user's own time zone. */
export function toLocalInput(value: string | Date): string {
  const d = new Date(value);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}
