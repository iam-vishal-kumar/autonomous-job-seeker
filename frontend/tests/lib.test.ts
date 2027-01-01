import { beforeEach, describe, expect, it, vi } from "vitest";

import { safeNext } from "@/components/auth-form";
import { nextStatuses } from "@/features/application-sheet";
import { toItem, toProfile } from "@/features/profile";
import { fromForm, toForm } from "@/features/resume-editor";
import { fileProblem } from "@/features/resumes";
import { api, ApiError, query, setToken, whenSignedOut } from "@/lib/api";
import { ago, label, salary, toLocalInput } from "@/lib/format";
import { serve, session } from "./helpers";

describe("api client", () => {
  beforeEach(() => setToken("old"));

  it("refreshes once for parallel requests, then repeats them", async () => {
    let fresh = false;
    const calls = serve({
      "POST /auth/refresh": () => { fresh = true; return { body: session }; },
      "GET /profile": () => (fresh ? { body: { ok: 1 } } : { status: 401, body: { error: { code: "unauthorized", message: "Expired" } } }),
      "GET /skills": () => (fresh ? { body: [] } : { status: 401 }),
    });
    await expect(Promise.all([api.get("/profile"), api.get("/skills")])).resolves.toEqual([{ ok: 1 }, []]);
    expect(calls.filter((c) => c.url.endsWith("/auth/refresh"))).toHaveLength(1);
    expect(calls.at(-1)!.headers.Authorization).toBe("Bearer token-1");
  });

  it("reports sign-out when the session is over", async () => {
    const signedOut = vi.fn();
    whenSignedOut(signedOut);
    serve({ "POST /auth/refresh": { status: 401 }, "GET /profile": { status: 401, body: { error: { code: "unauthorized", message: "Sign in" } } } });
    await expect(api.get("/profile")).rejects.toMatchObject({ status: 401 });
    expect(signedOut).toHaveBeenCalledOnce();
  });

  it("keeps the server's message and field errors", async () => {
    serve({ "POST /skills": { status: 422, body: { error: { code: "validation_error", message: "Some fields are not valid", details: { fields: [{ field: "name", message: "Too long" }] } } } } });
    const error = await api.post("/skills", {}).catch((e: ApiError) => e);
    expect(error).toMatchObject({ code: "validation_error", fields: { name: "Too long" } });
  });

  it("explains an unreachable server", async () => {
    vi.stubGlobal("fetch", () => Promise.reject(new TypeError("failed")));
    await expect(api.get("/jobs")).rejects.toMatchObject({ code: "offline" });
  });

  it("leaves empty values out of the address", () => {
    expect(query({ q: "a b", x: "", y: null, z: false, n: 0, s: ["1", "2"] })).toBe("?q=a+b&n=0&s=1&s=2");
    expect(query({})).toBe("");
  });
});

describe("formatting", () => {
  it("labels, ages and salaries", () => {
    expect(label("pending_approval")).toBe("Pending approval");
    expect(label("full_time")).toBe("Full-time");
    const now = Date.parse("2027-01-10T12:00:00Z");
    expect(ago("2027-01-10T11:58:00Z", now)).toBe("2 min ago");
    expect(ago("2027-01-08T12:00:00Z", now)).toBe("2 d ago");
    expect(ago(null)).toBe("never");
    expect(salary({ salary_min: null, salary_max: null, salary_currency: null, salary_text: null })).toBeNull();
    expect(salary({ salary_min: 10, salary_max: 20, salary_currency: "INR", salary_text: null })).toBe("INR 10 – 20");
  });
  it("converts times without shifting them", () => {
    const iso = "2027-03-04T05:06:00.000Z";
    expect(new Date(toLocalInput(iso)).toISOString()).toBe(iso);
  });
});

describe("rules", () => {
  it("only follows links inside the app after sign-in", () => {
    expect(safeNext("/jobs?q=x")).toBe("/jobs?q=x");
    for (const bad of ["//evil.example", "/\\evil.example", "https://evil.example", "javascript:alert(1)", null]) expect(safeNext(bad)).toBe("/dashboard");
  });
  it("offers only moves the server accepts", () => {
    expect(nextStatuses({ status: "draft", submitted_at: null })).toEqual(["saved", "withdrawn"]);
    expect(nextStatuses({ status: "applied", submitted_at: "x" })).not.toContain("draft");
    expect(nextStatuses({ status: "pending_approval", submitted_at: null })).toEqual(["withdrawn"]);
  });
  it("checks files before the upload", () => {
    expect(fileProblem({ name: "cv.pdf", size: 10 })).toBeNull();
    expect(fileProblem({ name: "cv.exe", size: 10 })).toMatch(/PDF or DOCX/);
    expect(fileProblem({ name: "cv.docx", size: 6 * 1024 * 1024 })).toMatch(/larger/);
  });
  it("turns form text into API values", () => {
    const fields = [{ name: "name", label: "" }, { name: "years", label: "", kind: "number" as const }, { name: "points", label: "", kind: "lines" as const }];
    expect(toItem({ fields }, { name: " Python ", years: "", points: "a\n\n b " })).toEqual({ name: "Python", years: null, points: ["a", "b"] });
    expect(toProfile({ full_name: " A ", headline: "", expected_salary_min: "500", expected_salary_currency: "inr", target_roles: [] } as never)).toMatchObject({ full_name: "A", headline: null, expected_salary_min: 500, expected_salary_currency: "INR" });
  });
  it("edits a resume without losing anything", () => {
    const content = {
      contact: { name: "Asha", email: "a@example.com", phone: null, location: null, links: ["https://a.example"] }, headline: "Dev", summary: null, skills: ["Python", "SQL"],
      experience: [{ source_id: "x", company: "Acme", position: "Dev", location: null, start: "2024-01", end: null, current: true, bullets: ["One", "Two"] }],
      education: [{ degree: "BE", branch: null, university: "Pune", start: null, end: "2023-06", cgpa: "8", achievements: [] }],
      projects: [{ source_id: null, title: "App", description: "Text", technologies: ["Go"], url: null }], certifications: [{ name: "AWS", issuer: null, date: null }],
    };
    expect(fromForm(toForm(content))).toEqual(content);
  });
});
