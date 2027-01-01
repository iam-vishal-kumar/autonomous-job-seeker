import { expect, test } from "@playwright/test";

import { deleteAccount, drag, signUp } from "./helpers";

const DESCRIPTION = `We build payment tools for small shops.
Requirements:
- 2+ years of experience with Python
- FastAPI or Django
- PostgreSQL
Responsibilities:
- Build REST APIs`;

test("from sign-up to a tracked application", async ({ page }) => {
  test.setTimeout(240_000);
  const { password } = await signUp(page);

  // Profile
  await page.goto("/settings");
  await page.getByLabel("Headline").fill("Python developer");
  await page.getByLabel("Phone").fill("+91 90000 00000");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Profile saved")).toBeVisible();
  await page.getByRole("tab", { name: "Job preferences" }).click();
  await page.getByLabel("Target roles").fill("Python Developer");
  await page.getByLabel("Target roles").press("Enter");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("button", { name: "Save changes" })).toBeDisabled();
  await page.getByRole("tab", { name: "Experience & skills" }).click();
  for (const skill of ["Python", "FastAPI", "PostgreSQL"]) {
    await page.getByRole("button", { name: "Add skill" }).click();
    await page.getByRole("dialog").getByLabel("Skill").fill(skill);
    await page.getByRole("dialog").getByRole("button", { name: "Save" }).click();
    await expect(page.getByRole("dialog")).toBeHidden();
    await expect(page.getByRole("button", { name: `Edit ${skill}` })).toBeVisible();
  }

  // A job of the user's own, scored on the spot
  await page.goto("/jobs");
  await page.getByRole("button", { name: "Add a job" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Add job" }).click();
  await expect(dialog.getByText("Enter the job title")).toBeVisible();
  await dialog.getByLabel("Job title").fill("Python Developer (E2E)");
  await dialog.getByLabel("Company").fill("Blue Harbor");
  await dialog.getByLabel("Link to the listing").fill("https://jobs.example.com/e2e");
  await dialog.getByLabel("Description").fill(DESCRIPTION);
  await dialog.getByRole("button", { name: "Add job" }).click();
  await expect(page.getByRole("heading", { name: "How it fits your profile" })).toBeVisible();
  await expect(page.getByText(/^\d+% match$/).last()).toBeVisible();

  // The agent prepares it, then waits
  await page.getByRole("button", { name: "Prepare application" }).click();
  await expect(page).toHaveURL(/\/agents\?run=/);
  await expect(page.getByRole("link", { name: "Review and approve" })).toBeVisible({ timeout: 90_000 });
  await page.getByRole("link", { name: "Review and approve" }).click();
  await expect(page.getByRole("heading", { name: "Python Developer (E2E) at Blue Harbor" })).toBeVisible();
  await expect(page.getByText("+91 90000 00000")).toBeVisible();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Nothing needs your approval")).toBeVisible();

  // Nothing is claimed until the user confirms it
  await page.getByRole("tab", { name: "Pipeline" }).click();
  await expect(page.locator('[data-column="draft"]').getByText("Python Developer (E2E)")).toBeVisible();
  await page.getByRole("button", { name: "Python Developer (E2E)" }).click();
  await page.getByRole("button", { name: "I submitted this myself" }).click();
  await page.getByLabel("Confirmation number (optional)").fill("REF-7");
  await page.getByRole("button", { name: "Yes, I submitted it" }).click();
  await expect(page.getByText(/confirmed by you\. Reference: REF-7/)).toBeVisible();
  await page.getByLabel("Add a note").fill("Asked about the team");
  await page.getByRole("button", { name: "Add note" }).click();
  await expect(page.getByRole("listitem").getByText("Asked about the team")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);

  // Drag the card to the next stage
  const card = page.locator('[data-column="applied"] li').filter({ hasText: "Python Developer (E2E)" });
  await expect(card).toBeVisible();
  await drag(page, card, page.locator('[data-column="assessment"]'));
  await expect(page.locator('[data-column="assessment"]').getByText("Python Developer (E2E)")).toBeVisible();

  // The dashboard counts it
  await page.goto("/dashboard");
  await expect(page.getByTestId("applications_submitted")).toHaveText("1");
  await expect(page.getByText(/Follow up/).first()).toBeVisible();
  await deleteAccount(page, password);
});

test("resume: upload, preview, edit, download", async ({ page }) => {
  test.setTimeout(150_000);
  const { password } = await signUp(page, "Ravi Iyer");
  await page.goto("/settings?tab=background");
  await page.getByRole("button", { name: "Add education" }).click();
  await page.getByLabel("Degree").fill("BSc Computer Science");
  await page.getByLabel("University").fill("Pune University");
  await page.getByRole("dialog").getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("dialog")).toBeHidden();

  await page.goto("/resumes");
  await page.getByLabel("Resume file").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
  await expect(page.getByText("Choose a PDF or DOCX file.")).toBeVisible();
  await page.getByLabel("Resume file").setInputFiles({ name: "fake.pdf", mimeType: "application/pdf", buffer: Buffer.from("not a pdf") });
  await expect(page.getByText(/not a valid|not a PDF|could not be read|not readable/i).first()).toBeVisible();

  await page.getByRole("button", { name: "Build one from my profile" }).click();
  await expect(page.getByTitle("Resume preview")).toBeVisible();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await page.getByLabel("Headline").fill("Computer science graduate");
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByText(/^Version 2 ·/)).toBeVisible();

  for (const [format, ending] of [["PDF", ".pdf"], ["Word (DOCX)", ".docx"]] as const) {
    await page.getByRole("button", { name: "Download" }).click();
    const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("menuitem", { name: format }).click()]);
    expect(file.suggestedFilename()).toContain(ending);
    if (format === "PDF") await file.saveAs("test-results/resume.pdf");
  }
  await page.getByLabel("Resume file").setInputFiles("test-results/resume.pdf");
  await expect(page.getByText("Resume uploaded and read")).toBeVisible();
  await expect(page.getByLabel("Your resumes").getByRole("listitem")).toHaveCount(2);
  await deleteAccount(page, password);
});
