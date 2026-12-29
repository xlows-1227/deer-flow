import { expect, test } from "@playwright/test";

import { mockLangGraphAPI } from "./utils/mock-api";

const SKILL_NAME = "demo-skill";

const SKILL_MD = `---
name: ${SKILL_NAME}
description: A demo skill used by the publish directory guard e2e test.
---

# Demo skill
`;

type Captured = {
  created: Array<Record<string, unknown>>;
  written: Array<{ path: string; content: string }>;
  directories: string[];
  skillMdUpdates: Array<{ content: string }>;
  enabled: Array<{ enabled: boolean }>;
};

/**
 * Answer every API call the workspace shell makes with an empty payload.
 *
 * A local gateway answers 401 without a session and the shell then leaves the
 * page, so the calls that the spec does not care about are stubbed first:
 * Playwright checks the most recently registered route first, so the routes
 * registered afterwards still win.
 */
function mockWorkspaceApi(page: Parameters<typeof mockLangGraphAPI>[0]) {
  return page.route("**/api/**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({}),
    }),
  );
}

function mockSkillApi(page: Parameters<typeof mockLangGraphAPI>[0], captured: Captured) {
  // The client asks the gateway who the user is; a local gateway answers 401
  // without a session and the app then redirects to /login.
  void page.route("**/api/v1/auth/me", (route) =>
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

  return page.route("**/api/skills**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();
    const json = (body: unknown) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(body),
      });

    if (path === "/api/skills" && method === "GET") {
      return json({ skills: [] });
    }
    if (path === "/api/skills/custom" && method === "GET") {
      return json({ skills: [] });
    }
    if (path === "/api/skills/custom" && method === "POST") {
      const body = (request.postDataJSON() ?? {}) as Record<string, unknown>;
      captured.created.push(body);
      return json({
        name: body.name,
        description: body.description ?? "",
        content: body.content ?? "",
      });
    }
    if (path.endsWith("/files") && method === "GET") {
      return json({ files: [] });
    }
    if (path.endsWith("/file") && method === "PUT") {
      const body = (request.postDataJSON() ?? {}) as {
        path: string;
        content: string;
      };
      captured.written.push(body);
      return json({ path: body.path, content: body.content });
    }
    if (path.endsWith("/directories") && method === "POST") {
      const body = (request.postDataJSON() ?? {}) as { path: string };
      captured.directories.push(body.path);
      return json({ path: body.path, type: "directory" });
    }
    if (path.endsWith("/upload") && method === "POST") {
      return json({ paths: [] });
    }
    if (
      path === `/api/skills/custom/${SKILL_NAME}` &&
      method === "PUT"
    ) {
      const body = (request.postDataJSON() ?? {}) as { content: string };
      captured.skillMdUpdates.push(body);
      return json({});
    }
    if (method === "PUT" && /^\/api\/skills\/[^/]+$/.test(path)) {
      const body = (request.postDataJSON() ?? {}) as { enabled: boolean };
      captured.enabled.push(body);
      return json({});
    }
    return json({});
  });
}

async function createFolder(page: Parameters<typeof mockLangGraphAPI>[0], name: string) {
  await page.getByRole("button", { name: "新建文件夹" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByPlaceholder("例如 docs").fill(name);
  await dialog.getByRole("button", { name: "创建" }).click();
  await expect(dialog).toBeHidden();
}

async function createFile(
  page: Parameters<typeof mockLangGraphAPI>[0],
  name: string,
  content: string,
) {
  await page.getByRole("button", { name: "新建文件" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByPlaceholder("例如 notes.md").fill(name);
  await dialog.getByRole("button", { name: "创建" }).click();
  await expect(dialog).toBeHidden();

  // Markdown files open in preview mode — switch the viewer to the editor
  // before typing, and target the viewer textarea (not the chat prompt).
  const editButton = page.getByRole("button", { name: "编辑" });
  if (await editButton.isVisible().catch(() => false)) {
    await editButton.click();
  }
  const editor = page.locator("textarea.font-mono").first();
  await expect(editor).toBeVisible();
  await editor.fill(content);

  // The publish button refuses to run while a tab still holds unsaved edits.
  const saveButton = page.getByRole("button", { name: "保存", exact: true });
  if (await saveButton.isVisible().catch(() => false)) {
    await saveButton.click();
  }
}

test.describe("AI 创建技能：发布时的目录守卫", () => {
  test("忽略技能目录规范之外的文件并给出提示", async ({ page }) => {
    mockWorkspaceApi(page);
    mockLangGraphAPI(page, { threads: [] });
    const captured: Captured = {
      created: [],
      written: [],
      directories: [],
      skillMdUpdates: [],
      enabled: [],
    };
    await mockSkillApi(page, captured);

    await page.goto("/workspace/skills/ai-create/new");
    await page.waitForLoadState("domcontentloaded");

    // Build a draft that mirrors what the agent leaves in the thread output:
    // skills/<name>/SKILL.md plus a stray docs/ folder outside the contract.
    await createFolder(page, "skills");
    await page.getByText("skills", { exact: true }).first().click();
    await createFolder(page, SKILL_NAME);
    await page.getByText(SKILL_NAME, { exact: true }).first().click();
    await createFile(page, "SKILL.md", SKILL_MD);
    await createFolder(page, "docs");
    await page.getByText("docs", { exact: true }).first().click();
    await createFile(page, "notes.md", "stray notes\n");

    await page.getByRole("button", { name: "发布" }).click();

    await expect(
      page.getByText(/发布时已忽略/).first(),
    ).toBeVisible({ timeout: 10_000 });

    const warning = await page.getByText(/发布时已忽略/).first().textContent();
    expect(warning).toContain("docs");

    // The stray file must never reach the backend.
    const publishedPaths = [
      ...captured.written.map((entry) => entry.path),
      ...captured.directories,
    ];
    expect(publishedPaths).not.toContain("docs/notes.md");
    expect(publishedPaths.some((entry) => entry.includes("notes.md"))).toBe(
      false,
    );

    expect(captured.created).toHaveLength(1);
    expect(captured.created[0]?.name).toBe(SKILL_NAME);
    expect(captured.created[0]?.content).toContain(SKILL_MD);
  });

  test("子技能的 SKILL.md 不会覆盖技能正文", async ({ page }) => {
    mockWorkspaceApi(page);
    mockLangGraphAPI(page, { threads: [] });
    const captured: Captured = {
      created: [],
      written: [],
      directories: [],
      skillMdUpdates: [],
      enabled: [],
    };
    await mockSkillApi(page, captured);

    await page.goto("/workspace/skills/ai-create/new");
    await page.waitForLoadState("domcontentloaded");

    // The agent writes the skill body to skills/SKILL.md and puts a
    // sub-skill body into skills/<sub>/SKILL.md.
    await createFolder(page, "skills");
    await page.getByText("skills", { exact: true }).first().click();
    await createFile(page, "SKILL.md", SKILL_MD);
    // A sub-skill body: the gateway refuses a nested SKILL.md, and the
    // frontend must not write it over the parent skill.
    await createFolder(page, "run-eval");
    await page.getByText("run-eval", { exact: true }).first().click();
    await createFile(page, "SKILL.md", "name: run-eval\n");

    await page.getByRole("button", { name: "发布" }).click();

    await expect(
      page.getByText(/Skill 已发布并启用/).first(),
    ).toBeVisible({ timeout: 15_000 });

    // The body is written once, with the parent skill content.
    expect(captured.skillMdUpdates).toHaveLength(1);
    expect(captured.skillMdUpdates[0]?.content).toContain(SKILL_MD);

    // The nested SKILL.md is not published as a file either.
    const publishedPaths = [
      ...captured.written.map((entry) => entry.path),
      ...captured.directories,
    ];
    expect(
      publishedPaths.some((entry) => entry.toLowerCase().endsWith("skill.md")),
    ).toBe(false);
  });

  test("规范内的支持目录照常发布", async ({ page }) => {
    mockWorkspaceApi(page);
    mockLangGraphAPI(page, { threads: [] });
    const captured: Captured = {
      created: [],
      written: [],
      directories: [],
      skillMdUpdates: [],
      enabled: [],
    };
    await mockSkillApi(page, captured);

    await page.goto("/workspace/skills/ai-create/new");
    await page.waitForLoadState("domcontentloaded");

    await createFolder(page, "skills");
    await page.getByText("skills", { exact: true }).first().click();
    await createFolder(page, SKILL_NAME);
    await page.getByText(SKILL_NAME, { exact: true }).first().click();
    await createFile(page, "SKILL.md", SKILL_MD);
    await createFolder(page, "scripts");
    await page.getByText("scripts", { exact: true }).first().click();
    await createFile(page, "run.py", "print('hi')\n");

    await page.getByRole("button", { name: "发布" }).click();

    await expect(
      page.getByText(/发布时已忽略/).first(),
    ).toHaveCount(0, { timeout: 10_000 });

    await expect(
      page.getByText(/Skill 已发布并启用/).first(),
    ).toBeVisible({ timeout: 15_000 });

    const publishedPaths = [
      ...captured.written.map((entry) => entry.path),
      ...captured.directories,
    ];
    expect(publishedPaths).toContain("scripts/run.py");
  });
});
