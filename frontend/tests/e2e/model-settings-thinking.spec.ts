import { expect, test, type Page } from "@playwright/test";

import { mockLangGraphAPI } from "./utils/mock-api";

/**
 * The client-side auth guard asks the gateway who the caller is; the local
 * gateway runs with authentication enabled, so the answer has to be mocked
 * for the page to stay on /workspace.
 */
async function mockAuth(page: Page) {
  await page.route("**/api/v1/auth/me", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "e2e-user",
        email: "e2e@test.local",
        system_role: "admin",
        needs_setup: false,
      }),
    }),
  );
  await page.route("**/api/v1/auth/setup-status", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ needs_setup: false }),
    }),
  );
}

/**
 * The workspace shell asks the gateway for skills, connectors and thread
 * state.  Any 401 from those calls sends the browser to the login page, so
 * they are answered here instead of reaching the gateway (which runs with
 * authentication enabled).
 */
async function mockWorkspaceReads(page: Page) {
  await page.route("**/api/skills", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ skills: [] }),
    }),
  );
  await page.route("**/api/connectors", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ connectors: [] }),
    }),
  );
  await page.route("**/api/threads/**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ threads: [], messages: [], values: {} }),
    }),
  );
}

async function mockCustomModels(page: Page, models: unknown[] = []) {
  mockLangGraphAPI(page);
  await mockAuth(page);
  await mockWorkspaceReads(page);
  page.on("response", (response) => {
    if (response.status() === 401) {
      console.log("UNAUTHORIZED REQUEST:", response.url());
    }
  });
  await page.route("**/api/models/custom", (route) => {
    if (route.request().method() === "GET") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ models }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({}),
    });
  });
}

function thinkingSwitch(page: Page) {
  return page
    .getByText("Thinking modes", { exact: true })
    .locator(
      "xpath=ancestor::div[contains(@class,'flex items-center justify-between')][1]",
    )
    .getByRole("switch");
}

test.describe("Model settings thinking switch", () => {
  test("the provider decides whether thinking can be enabled", async ({ page }) => {
    await mockCustomModels(page);

    await page.goto("/workspace");
    await page.locator("#onboarding-settings-button").click();
    await page.locator("#onboarding-models-tab").click();
    await page.getByRole("button", { name: "Add model" }).click();

    const provider = page.getByLabel("Provider protocol");
    const thinking = thinkingSwitch(page);

    // Gaia keeps the thinking switch available.
    await expect(thinking).toHaveAttribute("aria-checked", "true");

    // Anthropic cannot carry a thinking switch: the flag is re-derived.
    await provider.click();
    await page.getByRole("option", { name: "Anthropic" }).click();
    await expect(thinking).toHaveAttribute("aria-checked", "false");

    // OpenAI can.
    await provider.click();
    await page.getByRole("option", { name: "OpenAI" }).click();
    await expect(thinking).toHaveAttribute("aria-checked", "true");
  });

  test("an existing model without the flag opens with thinking off", async ({ page }) => {
    await mockCustomModels(page, [
      {
        id: "model-1",
        name: "local-model",
        provider: "openai",
        model: "gpt-4o-mini",
        enabled: true,
        supports_thinking: false,
        supports_vision: false,
      },
    ]);

    await page.goto("/workspace");
    await page.locator("#onboarding-settings-button").click();
    await page.locator("#onboarding-models-tab").click();
    await page.getByText("local-model").click();
    await page.getByRole("button", { name: /Edit/ }).click();

    await expect(thinkingSwitch(page)).toHaveAttribute("aria-checked", "false");
  });
});
