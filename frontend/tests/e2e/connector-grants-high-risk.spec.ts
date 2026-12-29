import { expect, test, type Page } from "@playwright/test";

import { mockLangGraphAPI } from "./utils/mock-api";

const HIGH_RISK = "connector.action.generic";
const QUERY = "database.query";

const detail = {
  id: "pa_grants",
  slug: "grants-desk",
  display_name: "Grants Desk",
  description: "Exercises the connector grant panel.",
  avatar_ref: null,
  status: "published",
  current_release_id: "rel_1",
  created_at: "2026-07-01T00:00:00Z",
  updated_at: "2026-07-20T00:00:00Z",
  draft: {
    agent_id: "pa_grants",
    agent_markdown: "# Grants desk",
    soul_markdown: "",
    model_name: "deepseek",
    tool_groups: [],
    quota_overrides: {},
    revision: 1,
    skills: [],
    connector_grants: [
      { connector_instance_id: "conn_1", capability: QUERY },
      { connector_instance_id: "conn_1", capability: HIGH_RISK },
    ],
  },
};

async function mockStudio(page: Page) {
  mockLangGraphAPI(page);

  await page.route("**/api/published-agents/pa_grants", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(detail),
    }),
  );
  await page.route("**/api/published-agents/pa_grants/draft/options", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ skills: [] }),
    }),
  );
  await page.route("**/api/published-agents/pa_grants/releases", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([]),
    }),
  );
  await page.route("**/api/connectors", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        connectors: [
          {
            id: "conn_1",
            name: "warehouse",
            display_name: "Warehouse",
            type: "mysql",
            status: "active",
            config: {},
            default_policy: {},
            health: {},
          },
        ],
      }),
    }),
  );
  await page.route("**/api/connector-types", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        connector_types: [
          {
            type: "mysql",
            category: "database",
            display_name: "MySQL",
            auth_modes: [],
            capabilities: [QUERY, HIGH_RISK],
            capability_definitions: [
              {
                name: QUERY,
                display_name: { "en-US": "Query", "zh-CN": "查询" },
                description: { "en-US": "Read business rows", "zh-CN": "读取业务数据" },
                category: "query",
                default_granted: false,
                risk: "low",
              },
              {
                name: HIGH_RISK,
                display_name: { "en-US": "Generic action", "zh-CN": "通用操作" },
                description: { "en-US": "Run any action", "zh-CN": "执行任意操作" },
                category: "action",
                default_granted: false,
                risk: "high",
              },
            ],
            config_schema: {},
            credential_schema: {},
            default_policy: {},
          },
        ],
      }),
    }),
  );
  await page.route("**/api/models", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        models: [{ id: "deepseek", name: "deepseek", model: "deepseek-chat", display_name: "DeepSeek" }],
        token_usage: { enabled: true },
      }),
    }),
  );
}

/**
 * The grant rows are matched by attribute instead of by role: an open dialog
 * marks the page behind it as `aria-hidden`, and a role query would then no
 * longer see the rows.
 */
function capabilityRow(page: Page, label: string) {
  return page.locator(`button[role="checkbox"][aria-label*="${label}"]`).first();
}

test.describe("Connector grant high-risk confirmation", () => {
  test("asks before a preset revokes a granted high-risk capability", async ({ page }) => {
    await mockStudio(page);

    await page.goto("/workspace/agents/pa_grants");
    await page.getByRole("tab", { name: "Connectors" }).click();

    // The high-risk capability is granted in the draft.
    const highRiskRow = capabilityRow(page, "Generic action");
    await expect(highRiskRow).toHaveAttribute("aria-checked", "true");

    // A preset that only keeps the safe capabilities would revoke it.
    await page.getByRole("button", { name: "Read-only query" }).click();

    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText("Revoke high-risk capabilities?")).toBeVisible();
    await expect(page.getByTestId("confirm-high-risk-revoke")).toBeVisible();

    // Nothing changed yet: the grant survives until the operator confirms.
    await expect(highRiskRow).toHaveAttribute("aria-checked", "true");

    await page.getByTestId("confirm-high-risk-revoke").click();

    await expect(dialog).toBeHidden();
    await expect(highRiskRow).toHaveAttribute("aria-checked", "false");
    await expect(capabilityRow(page, "Query")).toHaveAttribute("aria-checked", "true");
  });

  test("does not ask when the preset keeps every granted high-risk capability", async ({ page }) => {
    await mockStudio(page);

    await page.goto("/workspace/agents/pa_grants");
    await page.getByRole("tab", { name: "Connectors" }).click();

    const highRiskRow = capabilityRow(page, "Generic action");
    await expect(highRiskRow).toHaveAttribute("aria-checked", "true");

    // "Full read" keeps every non-high-risk capability; the high-risk grant
    // is dropped, so the confirmation must appear as well.
    await page.getByRole("button", { name: "Full read" }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByTestId("confirm-high-risk-revoke").click();
    await expect(highRiskRow).toHaveAttribute("aria-checked", "false");
  });

  test("asks before a high-risk capability is granted", async ({ page }) => {
    await mockStudio(page);

    await page.goto("/workspace/agents/pa_grants");
    await page.getByRole("tab", { name: "Connectors" }).click();

    const highRiskRow = capabilityRow(page, "Generic action");
    await expect(highRiskRow).toHaveAttribute("aria-checked", "true");

    // Revoke it first (no confirmation for a direct toggle), then grant it
    // again: granting a high-risk capability must ask.
    await highRiskRow.click();
    await expect(highRiskRow).toHaveAttribute("aria-checked", "false");

    await highRiskRow.click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText("Grant a high-risk capability?")).toBeVisible();
    await expect(highRiskRow).toHaveAttribute("aria-checked", "false");

    await dialog.getByRole("button", { name: "Grant anyway" }).click();
    await expect(dialog).toBeHidden();
    await expect(highRiskRow).toHaveAttribute("aria-checked", "true");
  });
});
