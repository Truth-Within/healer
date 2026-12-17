import { expect, test, type Page } from "@playwright/test";

const PASSWORD = process.env.E2E_PASSWORD ?? "Synthetic-Pass-2026!";

async function signIn(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("Email or phone number").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("new patient finds a verified professional and sends a request that is clearly not yet confirmed", async ({ page }) => {
  const email = `e2e.${Date.now()}@example.com`;
  await page.goto("/register");
  await page.getByLabel("Full name").fill("Demo E2E Patient");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel(/I agree/).check();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: /Hello, Demo/ })).toBeVisible();

  await page.getByRole("link", { name: "Find care", exact: true }).first().click();
  await page.getByLabel("Specialty").selectOption("paediatrics");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.getByText("Demo Dr. Peter Okello")).toBeVisible();
  await expect(page.getByText("✓ Verified").first()).toBeVisible();
  await page.getByRole("link", { name: "View and request" }).click();

  await page.getByRole("group", { name: "Open times" }).getByRole("button").first().click();
  const send = page.getByRole("button", { name: /Send request/ });
  await expect(send).toBeDisabled(); // acknowledgement required
  await page.getByLabel(/I understand this is a request/).check();
  await send.click();
  await expect(page.getByText("Request sent. It is not confirmed until the professional accepts.")).toBeVisible();
  await expect(page.getByText(/awaiting confirmation/i)).toBeVisible();
});

test("Healer AI escalates emergencies and requires confirmation before booking", async ({ page }) => {
  await signIn(page, "demo.patient@example.com");
  await page.getByRole("link", { name: "Healer AI", exact: true }).click();
  const box = page.getByRole("textbox", { name: "Message" });
  await box.fill("I have severe chest pain and can't breathe");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const chat = page.locator(".chat");
  await expect(chat.getByText(/does not dispatch ambulances/)).toBeVisible();
  await expect(chat.getByText(/112/)).toBeVisible();

  await box.fill("find a dentist");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(chat.getByText(/Demo Dr. Samuel Mugisha/).last()).toBeVisible();
  await box.fill("availability for option 1");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(chat.getByText(/Open times with/).last()).toBeVisible();
  await box.fill("book time 1");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText(/Nothing has been sent yet/)).toBeVisible();
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByText(/not confirmed until the professional accepts/)).toBeVisible();
});

test("professional confirms the request and ops sees the overview", async ({ page }) => {
  await signIn(page, "demo.pro2@example.com");
  await expect(page.getByRole("heading", { name: "Demo Dr. Peter Okello" })).toBeVisible();
  await page.getByRole("button", { name: "Confirm" }).first().click();
  await expect(page.getByText("Appointment confirmed. The patient has been notified.")).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();

  await signIn(page, "demo.ops@example.com");
  await expect(page.getByRole("heading", { name: "Healer Operations" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Verification queue", level: 2 })).toBeVisible();
});
