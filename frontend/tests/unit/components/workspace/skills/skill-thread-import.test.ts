import { beforeEach, describe, expect, test, vi } from "vitest";

import { createEmptyLocalDraft } from "@/components/workspace/skills/ai-create/skill-local-draft";
import {
  clearArtifactContentCache,
  collectThreadOutputSandboxPaths,
  createImportScheduler,
  createRequestGate,
  importThreadOutputsIntoDraft,
  isExcludedImportPath,
  isImportableSandboxPath,
  MAX_IMPORT_TEXT_BYTES,
  MAX_IMPORT_TEXT_KEEP_BYTES,
  sandboxPathToWorkspacePath,
  scrubPollutedMountPathsFromDraft,
} from "@/components/workspace/skills/ai-create/skill-thread-import";
import { loadArtifactContent } from "@/core/artifacts/loader";
import { fetchSandboxFiles } from "@/core/sandbox/api";

vi.mock("@/core/artifacts/loader", () => ({
  loadArtifactContent: vi.fn(),
}));
vi.mock("@/core/sandbox/api", () => ({
  fetchSandboxFiles: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
  clearArtifactContentCache();
});

describe("sandboxPathToWorkspacePath", () => {
  test("maps user-data workspace and outputs into skills/", () => {
    expect(
      sandboxPathToWorkspacePath("/mnt/user-data/workspace/notes.md"),
    ).toBe("skills/notes.md");
    expect(sandboxPathToWorkspacePath("/mnt/user-data/outputs/report.md")).toBe(
      "skills/report.md",
    );
    expect(
      sandboxPathToWorkspacePath(
        "/mnt/user-data/workspace/skills/demo/SKILL.md",
      ),
    ).toBe("skills/demo/SKILL.md");
  });

  test("skips uploads", () => {
    expect(
      sandboxPathToWorkspacePath("/mnt/user-data/uploads/secret.pdf"),
    ).toBe("");
  });

  test("rejects skills and other non-user-data mounts", () => {
    expect(sandboxPathToWorkspacePath("/mnt/skills/custom/demo/SKILL.md")).toBe(
      "",
    );
    expect(
      sandboxPathToWorkspacePath(
        "/mnt/skills/public/skill-creator/scripts/init_skill.py",
      ),
    ).toBe("");
    expect(sandboxPathToWorkspacePath("/mnt/acp-workspace/README.md")).toBe("");
    expect(sandboxPathToWorkspacePath("mnt/skills/custom/demo/SKILL.md")).toBe(
      "",
    );
  });
});

describe("scrubPollutedMountPathsFromDraft", () => {
  test("removes skills/.../mnt/skills pollution left by bad imports", () => {
    const cleaned = scrubPollutedMountPathsFromDraft({
      skillName: "demo",
      directories: [
        "skills",
        "skills/demo",
        "skills/demo/mnt",
        "skills/demo/mnt/skills",
        "skills/demo/scripts",
      ],
      files: {
        "skills/demo/SKILL.md": "ok",
        "skills/demo/mnt/skills/custom/demo/SKILL.md": "polluted",
        "skills/demo/scripts/run.sh": "run",
      },
    });

    expect(cleaned.files).toEqual({
      "skills/demo/SKILL.md": "ok",
      "skills/demo/scripts/run.sh": "run",
    });
    expect(cleaned.directories).toEqual([
      "skills",
      "skills/demo",
      "skills/demo/scripts",
    ]);
  });
});

describe("collectThreadOutputSandboxPaths", () => {
  test("drops /mnt/skills paths from tool calls and artifacts", () => {
    const paths = collectThreadOutputSandboxPaths({
      messages: [
        {
          type: "ai",
          id: "1",
          content: "",
          tool_calls: [
            {
              id: "c1",
              name: "write_file",
              args: { path: "/mnt/skills/custom/demo/SKILL.md" },
              type: "tool_call",
            },
            {
              id: "c2",
              name: "write_file",
              args: { path: "/mnt/user-data/outputs/notes.md" },
              type: "tool_call",
            },
          ],
        },
      ],
      artifacts: [
        "/mnt/skills/public/skill-creator/SKILL.md",
        "/mnt/user-data/workspace/helpers.py",
      ],
      sandboxFiles: [
        {
          path: "/mnt/user-data/outputs/notes.md",
          name: "notes.md",
          size: 10,
          modified_at: 1,
          source: "outputs",
        },
      ],
    });

    expect(paths).toEqual(
      expect.arrayContaining([
        "/mnt/user-data/outputs/notes.md",
        "/mnt/user-data/workspace/helpers.py",
      ]),
    );
    expect(paths.some((path) => path.includes("/mnt/skills"))).toBe(false);
  });

  test("excludes vendored and tooling directories", () => {
    const paths = collectThreadOutputSandboxPaths({
      messages: [],
      artifacts: [],
      sandboxFiles: [
        {
          path: "/mnt/user-data/workspace/project/_vendor/openpyxl/a.py",
          name: "a.py",
          size: 1,
          modified_at: 1,
          source: "workspace",
        },
        {
          path: "/mnt/user-data/workspace/project/node_modules/pkg/index.js",
          name: "index.js",
          size: 1,
          modified_at: 1,
          source: "workspace",
        },
        {
          path: "/mnt/user-data/workspace/project/.git/config",
          name: "config",
          size: 1,
          modified_at: 1,
          source: "workspace",
        },
        {
          path: "/mnt/user-data/workspace/project/main.py",
          name: "main.py",
          size: 1,
          modified_at: 1,
          source: "workspace",
        },
      ],
    });

    expect(paths).toEqual(["/mnt/user-data/workspace/project/main.py"]);
    expect(
      isImportableSandboxPath(
        "/mnt/user-data/workspace/project/_vendor/openpyxl/a.py",
      ),
    ).toBe(false);
  });

  test("excludes dot files and dot directories", () => {
    const paths = collectThreadOutputSandboxPaths({
      messages: [],
      artifacts: [],
      sandboxFiles: [
        {
          path: "/mnt/user-data/workspace/demo/.security-scan.json",
          name: ".security-scan.json",
          size: 1,
          modified_at: 1,
          source: "workspace",
        },
        {
          path: "/mnt/user-data/workspace/demo/probe/.pytest_cache/v.json",
          name: "v.json",
          size: 1,
          modified_at: 1,
          source: "workspace",
        },
        {
          path: "/mnt/user-data/outputs/demo/probe_programs.py",
          name: "probe_programs.py",
          size: 1,
          modified_at: 1,
          source: "outputs",
        },
      ],
    });

    expect(paths).toEqual(["/mnt/user-data/outputs/demo/probe_programs.py"]);
  });
});

describe("isExcludedImportPath", () => {
  test("rejects dot segments anywhere in the path", () => {
    expect(
      isExcludedImportPath("/mnt/user-data/outputs/demo/.security-scan.json"),
    ).toBe(true);
    expect(isExcludedImportPath("outputs/demo/.venv/lib/site.py")).toBe(true);
    expect(isExcludedImportPath("outputs\\demo\\.git\\config")).toBe(true);
    expect(isExcludedImportPath("outputs/demo/probe/.cache/run.json")).toBe(
      true,
    );
  });

  test("keeps ordinary files and the scripts directory", () => {
    expect(isExcludedImportPath("outputs/demo/SKILL.md")).toBe(false);
    expect(isExcludedImportPath("outputs/demo/scripts/verify_fix.py")).toBe(
      false,
    );
    expect(isExcludedImportPath("outputs/demo/probe_programs.py")).toBe(false);
  });
});

describe("importThreadOutputsIntoDraft", () => {
  test("reuses cached content for unchanged sandbox versions", async () => {
    vi.mocked(fetchSandboxFiles).mockResolvedValue({
      files: [
        {
          path: "/mnt/user-data/workspace/main.py",
          name: "main.py",
          size: 8,
          modified_at: 100,
          source: "workspace",
        },
      ],
      count: 1,
    });
    vi.mocked(loadArtifactContent).mockResolvedValue({
      content: "print(1)",
      url: "http://localhost/artifacts/main.py",
    });

    const base = {
      threadId: "thread-1",
      messages: [],
      artifacts: [],
      binaries: [],
      options: { replaceExisting: true },
    };

    await importThreadOutputsIntoDraft({
      ...base,
      draft: createEmptyLocalDraft(),
    });
    await importThreadOutputsIntoDraft({
      ...base,
      draft: createEmptyLocalDraft(),
    });

    expect(loadArtifactContent).toHaveBeenCalledTimes(1);
  });
});

describe("importThreadOutputsIntoDraft local-edit protection", () => {
  const base = {
    threadId: "thread-guard",
    messages: [],
    artifacts: [],
    binaries: [],
  };

  function mockSandboxFile(size: number, modified_at = 100) {
    vi.mocked(fetchSandboxFiles).mockResolvedValue({
      files: [
        {
          path: "/mnt/user-data/workspace/main.py",
          name: "main.py",
          size,
          modified_at,
          source: "workspace",
        },
      ],
      count: 1,
    });
  }

  test("refetches when the body changed but modified_at did not", async () => {
    mockSandboxFile(8);
    vi.mocked(loadArtifactContent).mockResolvedValueOnce({
      content: "print(1)",
      url: "http://localhost/artifacts/main.py",
    });

    const first = await importThreadOutputsIntoDraft({
      ...base,
      draft: createEmptyLocalDraft(),
      options: { replaceExisting: true },
    });
    expect(first.draft.files["skills/main.py"]).toBe("print(1)");

    // Same mtime, different size => the cached body must not be replayed.
    mockSandboxFile(9);
    vi.mocked(loadArtifactContent).mockResolvedValueOnce({
      content: "print(22)",
      url: "http://localhost/artifacts/main.py",
    });

    const second = await importThreadOutputsIntoDraft({
      ...base,
      draft: first.draft,
      options: { replaceExisting: true },
    });

    expect(loadArtifactContent).toHaveBeenCalledTimes(2);
    expect(second.draft.files["skills/main.py"]).toBe("print(22)");
  });

  test("keeps locally edited files even when replaceExisting is set", async () => {
    mockSandboxFile(14);
    vi.mocked(loadArtifactContent).mockResolvedValue({
      content: "server-version",
      url: "http://localhost/artifacts/main.py",
    });

    const result = await importThreadOutputsIntoDraft({
      ...base,
      draft: {
        ...createEmptyLocalDraft(),
        files: { "skills/main.py": "local-edit" },
        editedPaths: ["skills/main.py"],
      },
      options: {
        replaceExisting: true,
        preservePaths: new Set(["skills/main.py"]),
      },
    });

    expect(result.draft.files["skills/main.py"]).toBe("local-edit");
    expect(result.importedPaths).not.toContain("skills/main.py");
  });

  test("cuts oversized text files and reports them", async () => {
    mockSandboxFile(MAX_IMPORT_TEXT_BYTES + 10);
    vi.mocked(loadArtifactContent).mockResolvedValue({
      content: "a".repeat(MAX_IMPORT_TEXT_BYTES + 10),
      url: "http://localhost/artifacts/main.py",
    });

    const result = await importThreadOutputsIntoDraft({
      ...base,
      draft: createEmptyLocalDraft(),
      options: { replaceExisting: true },
    });

    expect(result.truncatedPaths).toEqual(["skills/main.py"]);
    expect(
      new TextEncoder().encode(result.draft.files["skills/main.py"]).length,
    ).toBeLessThanOrEqual(MAX_IMPORT_TEXT_KEEP_BYTES);
  });
});

describe("createImportScheduler", () => {
  test("coalesces concurrent triggers into a single extra pass", async () => {
    let runs = 0;
    let releaseFirstPass!: () => void;
    const firstPass = new Promise<void>((resolve) => {
      releaseFirstPass = resolve;
    });
    const scheduler = createImportScheduler(async () => {
      runs += 1;
      if (runs === 1) await firstPass;
      return [];
    });

    const first = scheduler({ replaceExisting: true });
    const second = scheduler();
    const third = scheduler({ replaceExisting: false });

    expect(runs).toBe(1);
    releaseFirstPass();
    await Promise.all([first, second, third]);
    expect(runs).toBe(2);
  });
});

describe("createRequestGate", () => {
  test("caps concurrent requests", async () => {
    const gate = createRequestGate({ maxConcurrency: 2 });
    let active = 0;
    let peak = 0;

    await Promise.all(
      Array.from({ length: 6 }, () =>
        gate.run(async () => {
          active += 1;
          peak = Math.max(peak, active);
          await new Promise((resolve) => setTimeout(resolve, 5));
          active -= 1;
        }),
      ),
    );

    expect(peak).toBe(2);
  });
});
