import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { AuthForm } from "@/components/auth-form";
import { Confirm, Pager, Score, TagInput } from "@/components/common";
import { AgentsPage } from "@/features/agents";
import { ApplicationsPage } from "@/features/applications";
import { DashboardPage } from "@/features/dashboard";
import { JobsPage } from "@/features/jobs";
import { ProfileTab } from "@/features/profile";
import { serve, session, show } from "./helpers";
import { address, router } from "./setup";

const signedOut = { "POST /auth/refresh": { status: 401 } };
const signedIn = { "POST /auth/refresh": { body: session } };
const page = (items: unknown[]) => ({ body: { items, total: items.length, page: 1, page_size: 20 } });
const job = { id: "j1", title: "Python Developer", company: "Blue Harbor", location: "Pune", work_mode: "hybrid", employment_type: "full_time", experience_level: "mid", min_years: 2, salary_min: null, salary_max: null, salary_currency: null, salary_text: null, required_skills: ["Python"], apply_url: "https://a.example", source_url: "https://a.example", posted_at: null, expires_at: null, last_verified_at: "2026-12-30T00:00:00Z", is_active: true, source: "x", source_name: "X", match_score: 82, application_id: null, application_status: null };

describe("sign in", () => {
  it("validates before sending", async () => {
    const calls = serve(signedOut);
    show(<AuthForm mode="register" />);
    await userEvent.type(screen.getByLabelText("Email"), "nope");
    await userEvent.type(screen.getByLabelText("Password"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Enter your name")).toBeVisible();
    expect(screen.getByText("Enter a valid email address")).toBeVisible();
    expect(screen.getByLabelText("Password")).toHaveAccessibleDescription("Use at least 10 characters");
    expect(calls.some((c) => c.url.includes("register"))).toBe(false);
  });
  it("shows the server's answer, then signs in and goes on", async () => {
    address.search = "next=%2Fjobs";
    let ok = false;
    serve({ ...signedOut, "POST /auth/login": () => (ok ? { body: session } : { status: 401, body: { error: { code: "invalid_credentials", message: "Wrong email or password" } } }) });
    show(<AuthForm mode="login" />);
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "a-long-password");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Wrong email or password");
    ok = true;
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/jobs"));
    address.search = "";
  });
});

describe("shared controls", () => {
  it("adds and removes tags", async () => {
    const Demo = () => { const [v, set] = useState(["SQL"]); return <TagInput aria-invalid={false} value={v} onChange={set} placeholder="Skill" />; };
    show(<Demo />);
    await userEvent.type(screen.getByPlaceholderText("Skill"), "Python,sql{Enter}Go{Enter}");
    expect(screen.getAllByRole("listitem").map((l) => l.textContent)).toEqual(["SQL", "Python", "Go"]);
    await userEvent.click(screen.getByRole("button", { name: "Remove SQL" }));
    expect(screen.queryByText("SQL")).toBeNull();
  });
  it("asks before a destructive action", async () => {
    const go = vi.fn();
    show(<Confirm title="Delete?" description="Gone for good" confirm="Delete" danger onConfirm={go}><button>Remove</button></Confirm>);
    await userEvent.click(screen.getByText("Remove"));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(go).not.toHaveBeenCalled();
    await userEvent.click(screen.getByText("Remove"));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(go).toHaveBeenCalledOnce();
  });
  it("pages and explains the score", async () => {
    const go = vi.fn();
    show(<><Pager page={2} size={20} total={45} onPage={go} /><Score value={82} /><Score value={null} /></>);
    expect(screen.getByText("21–40 of 45")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(go).toHaveBeenCalledWith(3);
    expect(screen.getByText("82% match")).toHaveAttribute("title", expect.stringContaining("Not a chance of being hired"));
    expect(screen.getByText("Not scored")).toBeVisible();
  });
});

describe("pages use the API", () => {
  it("lists jobs and saves one", async () => {
    const calls = serve({ ...signedIn, "GET /jobs": page([job]), "GET /jobs/sources": { body: [] }, "POST /jobs/j1/save": { body: {} } });
    show(<JobsPage />);
    expect(await screen.findByRole("button", { name: "Python Developer" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Save job: Python Developer" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/jobs/j1/save"))).toBe(true));
    expect(await screen.findByText("Job saved")).toBeInTheDocument();
  });
  it("shows an error with a way to retry, then the empty state", async () => {
    let down = true;
    serve({ ...signedIn, "GET /jobs/sources": { body: [] }, "GET /jobs": () => (down ? { status: 500, body: { error: { code: "internal", message: "Something broke" } } } : page([])) });
    show(<JobsPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Something broke");
    down = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No jobs yet")).toBeVisible();
  });
  it("shows dashboard numbers from the server", async () => {
    serve({
      ...signedIn, "GET /profile": { body: { completeness: { percent: 100, missing: [] } } }, "GET /analytics/activity": { body: [] }, "GET /notifications/reminders": { body: [] }, "GET /interviews": { body: [] },
      "GET /analytics/summary": { body: { jobs_discovered: 299, relevant_matches: 7, saved_jobs: 1, applications_submitted: 2, pending_approvals: 3, interviews_scheduled: 0, offers_received: 0, rejected: 0, pipeline: [] } },
      "GET /analytics/charts": { body: { applications_over_time: [], agent_activity: [], match_distribution: [{ range: "80-100", count: 0 }], skill_gaps: [] } },
    });
    show(<DashboardPage />);
    await waitFor(() => expect(screen.getByTestId("jobs_discovered")).toHaveTextContent("299"));
    expect(await screen.findByText("No jobs scored yet. Find jobs first.")).toBeVisible();
  });
  it("blocks AI workflows and says why when Gemini is not connected", async () => {
    serve({ ...signedIn, "GET /agents": { body: { ai_configured: false, model: "m", agents: [], workflows: [{ key: "job_search", description: "", needs_ai: false }, { key: "career_plan", description: "", needs_ai: true }] } } });
    show(<AgentsPage />);
    expect(await screen.findByText("Gemini is not connected.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Start: Career plan" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Start: Find jobs" })).toBeEnabled();
  });
  it("shows everything before approving and says that nothing is sent", async () => {
    address.search = "tab=approvals";
    const approval = { id: "a1", kind: "submit_application", status: "pending", run_id: null, application_id: "x", email_draft_id: null, expires_at: "2027-02-01T00:00:00Z", decided_at: null, used_at: null, decision_note: null, created_at: "2027-01-01T00:00:00Z",
      payload: { company: "Blue Harbor", job_title: "Python Developer", resume: { version_id: "v1", title: "Asha", version: 2 }, cover_letter: "Dear team", fields: { full_name: "Asha Verma", phone: null, answers: { notice: "30 days" } }, submission_method: "external_portal", submission_url: "https://jobs.example/1" } };
    const calls = serve({ ...signedIn, "GET /approvals": page([approval]), "POST /approvals/a1/approve": { body: approval } });
    show(<ApplicationsPage />);
    const card = (await screen.findByRole("heading", { name: "Python Developer at Blue Harbor" })).closest("section")!;
    for (const text of ["Asha · version 2", "Dear team", "Asha Verma", "30 days", "https://jobs.example/1", /Approving sends nothing/]) expect(within(card).getByText(text)).toBeVisible();
    await userEvent.click(within(card).getByRole("button", { name: "Approve" }));
    expect(calls.some((c) => c.method === "POST" && c.url.includes("approve"))).toBe(false);
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/approvals/a1/approve"))).toBe(true));
    address.search = "";
  });
  it("follows an application that a worker moves after the approval", async () => {
    let status = "pending_approval";
    const row = { id: "x", job_id: "j1", job_title: "Python Developer", company: "Blue Harbor", submitted_at: null, updated_at: "2027-01-01T00:00:00Z", created_at: "2027-01-01T00:00:00Z", match_score: 80 };
    serve({ ...signedIn, "GET /approvals": page([]), "GET /applications": () => page([{ ...row, status }]) });
    show(<ApplicationsPage />);
    const column = (key: string) => document.querySelector<HTMLElement>(`[data-column="${key}"]`)!;
    await waitFor(() => expect(within(column("pending_approval")).getByText("Python Developer")).toBeVisible());
    status = "draft";
    await waitFor(() => expect(within(column("draft")).getByText("Python Developer")).toBeVisible(), { timeout: 6000 });
  }, 10_000);
  it("adds a skill with clean values", async () => {
    const calls = serve({ ...signedIn, "GET /profile": { body: { completeness: { percent: 100, missing: [] } } }, "GET /experience": { body: [] }, "GET /education": { body: [] }, "GET /skills": { body: [] }, "GET /projects": { body: [] }, "GET /certifications": { body: [] }, "POST /skills": { status: 201, body: {} } });
    show(<ProfileTab part="background" />);
    await userEvent.click(await screen.findByRole("button", { name: "Add skill" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Skill is required")).toBeVisible();
    await userEvent.type(screen.getByLabelText("Skill"), " Python ");
    await userEvent.type(screen.getByLabelText("Years"), "3");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST" && c.url.endsWith("/skills"))?.body).toEqual({ name: "Python", category: null, proficiency: null, years: 3 }));
  });
});
