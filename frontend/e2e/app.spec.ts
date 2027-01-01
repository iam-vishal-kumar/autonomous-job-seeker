import { expect, test } from "@playwright/test";

import { checkAccessibility, deleteAccount, signUp } from "./helpers";

const PAGES = [["/dashboard", "Hello, Mina"], ["/agents", "AI Agent Center"], ["/jobs", "Jobs & Opportunities"], ["/resumes", "Resume & Interview Studio"], ["/applications", "Applications & Automation"], ["/settings", "Profile & Settings"]] as const;

test("every page works in light and dark, at every size @mobile", async ({ page, isMobile }) => {
  test.setTimeout(180_000);
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(e.message));
  page.on("console", (m) => m.type() === "error" && !m.text().includes("401") && problems.push(m.text()));
  const { password } = await signUp(page, "Mina Rao");
  for (const [path, title] of PAGES) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
    await expect(page.locator('[aria-busy="true"]')).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${path} is wider than the screen`).toBeLessThanOrEqual(0);
    await checkAccessibility(page);
  }
  await page.getByRole("button", { name: "Switch between light and dark" }).click();
  await checkAccessibility(page);
  if (isMobile) {
    await page.getByRole("button", { name: "Open menu" }).click();
    await page.getByRole("link", { name: "AI Agent Center" }).click();
    await expect(page).toHaveURL(/\/agents/);
  } else {
    await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link")).toHaveCount(6);
  }
  await deleteAccount(page, password);
  expect(problems).toEqual([]);
});

test("sign-in protects pages and survives a reload", async ({ page, context }) => {
  await page.goto("/applications?tab=email");
  await expect(page).toHaveURL(/\/login\?next=/);
  const { email, password } = await signUp(page);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Hello, Asha" })).toBeVisible();
  const cookie = (await context.cookies()).find((c) => c.name === "careersync_refresh");
  expect(cookie).toMatchObject({ httpOnly: true, sameSite: "Strict" });
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).not.toContain("eyJ");
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/login?next=%2Fapplications%3Ftab%3Demail");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("wrong-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert").first()).toBeVisible();
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/applications\?tab=email/);
  await expect(page.getByText("No email account is connected")).toBeVisible();
  await deleteAccount(page, password);
});

test("automation, interviews, drafts and tools", async ({ page }) => {
  test.setTimeout(180_000);
  const { password } = await signUp(page);
  await page.goto("/applications?tab=automation");
  await page.getByRole("button", { name: "New automation" }).click();
  await page.getByLabel("Name").fill("Morning search");
  await page.getByLabel("Minimum match (%)").fill("150");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("From 0 to 100")).toBeVisible();
  await page.getByLabel("Minimum match (%)").fill("70");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText(/Every day at 09:00/)).toBeVisible();
  await page.getByRole("switch", { name: "Morning search is on" }).click();
  await expect(page.getByText(/Not scheduled/)).toBeVisible();
  await page.getByRole("button", { name: "Delete Morning search" }).click();
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByText("No automation yet")).toBeVisible();

  await page.getByRole("tab", { name: "Email" }).click();
  await page.getByRole("button", { name: "New email" }).click();
  await page.getByLabel("To", { exact: true }).fill("hr@example.com");
  await page.getByLabel("Subject").fill("Thank you");
  await page.getByLabel("Message").fill("Thanks for your time.");
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByRole("button", { name: "Request approval" })).toBeDisabled(); // no mailbox connected

  await page.goto("/resumes?tab=interviews");
  await page.getByRole("button", { name: "Add interview" }).first().click();
  await page.getByLabel("Title").fill("Technical round");
  await page.getByLabel("Starts").fill("2030-05-01T10:00");
  await expect(page.getByLabel("Ends")).toHaveValue("2030-05-01T11:00");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Technical round")).toBeVisible();
  await page.getByRole("button", { name: "Add to calendar" }).click();
  await expect(page.getByText(/Connect|connected/).first()).toBeVisible();
  await expect(page.getByText(/In your .* calendar/)).toBeHidden();

  await page.goto("/agents?tab=mcp");
  await page.getByRole("button", { name: "Check connection" }).first().click();
  await expect(page.getByText(/answered with \d+ tools/)).toBeVisible();
  await deleteAccount(page, password);
});
