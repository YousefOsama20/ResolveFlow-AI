import { expect, test } from "@playwright/test";

test("changes the reporting period and navigates to the demo inbox", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Explore demo" }).click();
  await expect(page.getByRole("heading", { name: "Operations overview" })).toBeVisible();
  await page.getByRole("combobox", { name: "Date range" }).selectOption("previous");
  await expect(page.getByRole("img", { name: /AI resolved: 72.8%/ })).toBeVisible();
  await page.getByRole("button", { name: "View inbox" }).click();
  await page.getByRole("button", { name: /Where is my order/ }).click();
  await page.getByLabel("Handoff reason").fill("Customer requested staff");
  await page.getByRole("button", { name: "Take over" }).click();
  await expect(page.getByRole("button", { name: "Resume agent" })).toBeVisible();
  await page.getByRole("button", { name: "Resume agent" }).click();
  await expect(page.getByRole("button", { name: "Take over" })).toBeVisible();
});

test("renders mobile Arabic chat, sends a tracking message, and pauses for handoff", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "Explore demo" }).click();
  await page.getByRole("button", { name: "Use Arabic" }).click();
  await expect(page.locator(".workspace")).toHaveAttribute("dir", "rtl");
  await page.getByRole("button", { name: "Open navigation" }).click();
  await page.getByRole("button", { name: "المحادثة", exact: true }).click();
  await page.getByRole("button", { name: "تتبع طلبي" }).click();
  await page.getByRole("button", { name: "إرسال", exact: true }).click();
  await expect(page.getByText("RF-DEMO-1042")).toBeVisible();
  await page.getByRole("button", { name: "طلب موظف" }).click();
  await expect(page.getByLabel("رسالتك")).toBeDisabled();
  await page.getByRole("button", { name: "Switch to dark mode" }).click();
  await expect(page.locator(".workspace")).toHaveAttribute("data-theme", "dark");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("creates and resolves a demo ticket", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Explore demo" }).click();
  await page.getByRole("button", { name: "Tickets", exact: true }).click();
  await page.getByRole("button", { name: "New ticket" }).click();
  await page.getByLabel("Subject").fill("Check warranty");
  await page.getByLabel("Description").fill("Customer needs warranty details.");
  await page.getByRole("button", { name: "Create ticket" }).click();
  const status = page.getByRole("combobox", { name: "Status for Check warranty" });
  await status.selectOption("resolved");
  await expect(status).toHaveValue("resolved");
});

test("authenticates through the workspace proxy and respects the live viewer role", async ({ page, request }) => {
  expect((await request.get("/api/workspace/conversations")).status()).toBe(401);
  expect((await request.post("/api/workspace/session", { data: {}, headers: { origin: "https://unrelated.test" } })).status()).toBe(403);
  await page.goto("/");
  await page.getByRole("button", { name: "Staff sign in" }).click();
  await page.getByLabel("Email").fill("viewer@example.test");
  await page.getByLabel("Password").fill("fixture-password");
  const signIn = page.waitForResponse((response) => response.url().endsWith("/api/workspace/session"));
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  const response = await signIn;
  expect(response.ok(), await response.text()).toBeTruthy();
  await expect(page.getByText("Live data", { exact: true })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("button", { name: "Agent Playground" })).toHaveCount(0);
  expect(await page.evaluate(() => document.cookie)).not.toContain("fixture-access");
  await page.getByRole("button", { name: "Inbox", exact: true }).click();
  await expect(page.getByText("Live fixture conversation")).toBeVisible();
});

test("starts at sign-in, registers a customer, and restores the customer session", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in to ResolveFlow" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Operations overview" })).toHaveCount(0);
  await page.getByRole("button", { name: "Create an account" }).click();
  await page.getByLabel("Email").fill("buyer@example.com");
  await page.getByLabel("Password").fill("fixture-customer-password");
  const registration = page.waitForResponse((response) => response.url().endsWith("/api/workspace/register"));
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  expect((await registration).status()).toBe(201);
  await expect(page.getByRole("heading", { name: "Customer portal" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Inbox", exact: true })).toHaveCount(0);
  const query = page.getByLabel("Product query");
  await query.fill("labtop");
  await page.getByRole("button", { name: "Search products" }).click();
  await expect(page.getByRole("status")).toContainText("No products found for “labtop”");
  await query.fill("laptop");
  await page.getByRole("button", { name: "Search products" }).click();
  await expect(page.getByRole("heading", { name: "Fixture laptop" })).toBeVisible();
  await expect(page.getByRole("status")).toContainText("Showing 1 result");
  await page.reload();
  await expect(page.getByRole("heading", { name: "Customer portal" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in to ResolveFlow" })).toBeVisible();
});

