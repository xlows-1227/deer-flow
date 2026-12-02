import { expect, test, type Page } from "@playwright/test";

import { mockLangGraphAPI } from "../e2e/utils/mock-api";

async function readBodyLock(page: Page) {
  return page.evaluate(() => ({
    pointerEvents: getComputedStyle(document.body).pointerEvents,
    overflow: getComputedStyle(document.body).overflow,
    scrollLocked: document.body.hasAttribute("data-scroll-locked"),
  }));
}

async function expectBodyUnlocked(page: Page, label: string) {
  const state = await readBodyLock(page);
  expect(state.pointerEvents, `${label}: body pointer-events`).not.toBe("none");
  expect(state.overflow, `${label}: body overflow`).not.toBe("hidden");
  expect(state.scrollLocked, `${label}: body data-scroll-locked`).toBe(false);
}

async function openSettingsModels(page: Page) {
  const dialogContent = page.locator('[data-slot="dialog-content"]');
  await page.locator("#onboarding-settings-button").click();
  // The workspace may still be settling its initial client redirect right
  // after load, which remounts the sidebar and drops the first click. Retry
  // once if the dialog did not appear.
  try {
    await expect(dialogContent).toBeVisible({ timeout: 5_000 });
  } catch {
    await page.locator("#onboarding-settings-button").click();
    await expect(dialogContent).toBeVisible();
  }
  await page.locator("#onboarding-models-tab").click();
  await expect(page.locator("#onboarding-add-model-button")).toBeVisible();
}

async function openAddModel(page: Page) {
  await page.locator("#onboarding-add-model-button").click();
  await expect(page.locator("#onboarding-add-model-form")).toBeVisible();
}

async function closeAddModel(page: Page) {
  const formDialog = page.locator(
    '[role="dialog"]:has(#onboarding-add-model-form)',
  );
  await formDialog.getByRole("button", { name: "Cancel" }).click();
  await expect(page.locator("#onboarding-add-model-form")).toHaveCount(0);
}

async function closeSettings(page: Page) {
  await page.keyboard.press("Escape");
  await expect(page.locator('[data-slot="dialog-content"]')).toHaveCount(0);
}

// The fallback guard fires 250ms/700ms after close; wait past it before
// asserting so we observe the final, post-cleanup body state.
async function settle(page: Page) {
  await page.waitForTimeout(900);
}

test("nested model dialog does not leak the body pointer lock", async ({
  page,
}) => {
  // The gateway on :8010 rejects unauthenticated requests with 401, and the
  // app's fetcher then hard-redirects to /login — an endless bounce loop that
  // detaches the UI. Abort any API call that has no explicit mock below so
  // those unrelated 401s never fire. Specific mocks registered afterwards take
  // precedence (Playwright matches the most recently added route first).
  await page.route("**/api/**", (route) => route.abort());

  mockLangGraphAPI(page);

  // Auth/user + model list are the endpoints the settings flow touches; stub
  // them so the workspace and the Models pane render deterministically.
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
  await page.route("**/api/models/custom**", (route) => {
    const method = route.request().method();
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: method === "GET" ? "[]" : "{}",
    });
  });

  await page.goto("/workspace/chats/new");
  await expect(page.locator("#onboarding-settings-button")).toBeVisible();
  // Let the initial client-side redirect/hydration settle before interacting.
  await page.waitForTimeout(2_000);

  const rounds = 4;
  for (let round = 1; round <= rounds; round += 1) {
    await openSettingsModels(page);
    await openAddModel(page);
    await page
      .locator("#onboarding-add-model-form input:not([type='hidden'])")
      .first()
      .fill(`lock-check-${round}`);
    await closeAddModel(page);
    await closeSettings(page);
    await settle(page);
    await expectBodyUnlocked(page, `round ${round}`);

    if (round === 2) {
      // Client-side route switch (no reload) — the sidebar stays mounted.
      await page
        .locator("[data-sidebar='sidebar'] a[href='/workspace/agents']")
        .first()
        .click();
      await page.waitForURL("**/workspace/agents");
      await page
        .locator("[data-sidebar='sidebar'] a[href='/workspace/chats']")
        .first()
        .click();
      await page.waitForURL(/\/workspace\/chats$/);
      await settle(page);
      await expectBodyUnlocked(page, "after route switch");
    }
  }

  // Sidebar must be clickable after all the open/close cycles.
  await page
    .locator("[data-sidebar='sidebar'] a[href='/workspace/agents']")
    .first()
    .click();
  await page.waitForURL("**/workspace/agents");

  // The secondary dialog itself still opens, accepts input and cancels.
  await openSettingsModels(page);
  await openAddModel(page);
  await page
    .locator("#onboarding-add-model-form input:not([type='hidden'])")
    .first()
    .fill("final-check");
  await closeAddModel(page);
  await closeSettings(page);
  await settle(page);
  await expectBodyUnlocked(page, "final");
});
