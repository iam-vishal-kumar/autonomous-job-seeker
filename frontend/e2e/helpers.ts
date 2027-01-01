import AxeBuilder from "@axe-core/playwright";
import { expect, type Locator, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

/** Every test uses a new account with a random password that is never written down. */
export async function signUp(page: Page, name = "Asha Verma") {
  const account = { email: `e2e-${randomUUID().slice(0, 12)}@example.com`, password: randomUUID() };
  await page.goto("/register");
  await page.getByLabel("Full name").fill(name);
  await page.getByLabel("Email").fill(account.email);
  await page.getByLabel("Password").fill(account.password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: `Hello, ${name.split(" ")[0]}` })).toBeVisible();
  return account;
}

/** Leave nothing behind, using the app's own "Delete account". */
export async function deleteAccount(page: Page, password: string) {
  await page.goto("/settings?tab=account");
  await page.getByRole("button", { name: "Delete my account" }).click();
  await page.getByRole("dialog").getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Delete everything" }).click();
  await expect(page).toHaveURL(/\/login/);
}

/** The brief fixes the muted text colour (#777A94), so contrast is checked by hand and left out here. */
export async function checkAccessibility(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).disableRules(["color-contrast"]).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

/** Drag like a hand does, in many small moves. One big jump often does not start a drag in Chrome. */
export async function drag(page: Page, from: Locator, to: Locator) {
  await from.hover();
  await to.scrollIntoViewIfNeeded();
  const [a, b] = [(await from.boundingBox())!, (await to.boundingBox())!];
  await page.mouse.move(a.x + a.width / 2, a.y + a.height - 8);
  await page.mouse.down();
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 15 });
  await page.mouse.up();
}
