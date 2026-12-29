import { afterEach, beforeEach, expect, test, vi } from "vitest";

import {
  collectInvalidServerBinaryPaths,
  collectInvalidServerPaths,
  collectServerSubSkillDirs,
  convertWorkspaceDraftToServerDraft,
  deleteLocalDraft,
  findWorkspaceSkillMdPath,
  getLocallyEditedPaths,
  hasSameDraftContent,
  isReadableSkillServerFile,
  isValidServerSkillPath,
  loadLocalDraft,
  markLocalFileEdited,
  mergeServerEntriesIntoDraft,
  publishLocalDraft,
  saveLocalDraft,
  workspaceDirectoryToServerPath,
  workspacePathToServerPath,
  type SkillLocalDraft,
} from "@/components/workspace/skills/ai-create/skill-local-draft";

const DRAFT_STORAGE_PREFIX = "skill-ai-create-draft:";

function createSessionStorageMock() {
  const data = new Map<string, string>();
  return {
    get length() {
      return data.size;
    },
    key: vi.fn((index: number) => [...data.keys()][index] ?? null),
    getItem: vi.fn((key: string) => data.get(key) ?? null),
    setItem: vi.fn((key: string, value: string) => {
      data.set(key, value);
    }),
    removeItem: vi.fn((key: string) => {
      data.delete(key);
    }),
    data,
  };
}

beforeEach(() => {
  vi.stubGlobal("window", {});
  vi.stubGlobal("sessionStorage", createSessionStorageMock());
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("workspacePathToServerPath keeps unsupported top-level folders unchanged", () => {
  expect(
    workspacePathToServerPath(
      "skills/github-repo-analyzer/custom/foo.md",
      "github-repo-analyzer",
    ),
  ).toBe("custom/foo.md");
});

test("workspacePathToServerPath no longer prefixes docs/eval_results with skills/", () => {
  expect(workspacePathToServerPath("skills/demo/docs/x.md", "demo")).toBe(
    "docs/x.md",
  );
  expect(
    workspacePathToServerPath("skills/demo/eval_results/report.html", "demo"),
  ).toBe("eval_results/report.html");
});

test("workspacePathToServerPath keeps support roots and the skill body", () => {
  expect(workspacePathToServerPath("skills/demo/references/x.md", "demo")).toBe(
    "references/x.md",
  );
  expect(workspacePathToServerPath("skills/demo/scripts/run.py", "demo")).toBe(
    "scripts/run.py",
  );
  expect(workspacePathToServerPath("skills/demo/SKILL.md", "demo")).toBe(
    "SKILL.md",
  );
});

test("workspacePathToServerPath keeps sub-skill files under skills/<sub>/", () => {
  // The editor addresses a sub-skill as "run-eval/..."; the gateway maps that
  // bare path onto the registered "<skill>/skills/run-eval/" directory.
  expect(
    workspacePathToServerPath("skills/demo/run-eval/README.md", "demo"),
  ).toBe("run-eval/README.md");
  expect(
    workspacePathToServerPath("skills/demo/skills/run-eval/README.md", "demo"),
  ).toBe("skills/run-eval/README.md");
});

test("workspaceDirectoryToServerPath ignores workspace root folders", () => {
  expect(workspaceDirectoryToServerPath("skills", "github-repo-analyzer")).toBe(
    null,
  );
  expect(
    workspaceDirectoryToServerPath(
      "skills/github-repo-analyzer",
      "github-repo-analyzer",
    ),
  ).toBe(null);
  expect(
    workspaceDirectoryToServerPath(
      "skills/github-repo-analyzer/scripts",
      "github-repo-analyzer",
    ),
  ).toBe("scripts");
});

test("convertWorkspaceDraftToServerDraft skips invalid server directories", () => {
  const serverDraft = convertWorkspaceDraftToServerDraft(
    {
      skillName: "demo",
      directories: ["skills/demo/custom"],
      files: {
        "skills/demo/custom/foo.md": "x",
      },
    },
    "demo",
  );

  expect(serverDraft.directories).toEqual([]);
  // A file outside the allowed support directories would make the whole
  // publish fail with an opaque 400, so it is dropped here and reported by
  // collectInvalidServerPaths.
  expect(serverDraft.files).toEqual({});
});

test("collectInvalidServerPaths reports files that cannot live in a skill", () => {
  const invalid = collectInvalidServerPaths(
    {
      skillName: "demo",
      directories: [],
      files: {
        "skills/SKILL.md": "body",
        "skills/demo/scripts/tool.py": "print(1)",
        "skills/demo/iteration-1/benchmark.json": "{}",
        "skills/demo/docs/notes.md": "notes",
      },
    },
    "demo",
  );

  expect(invalid).toEqual([
    "iteration-1/benchmark.json",
    "docs/notes.md",
  ]);
});

test("collectInvalidServerPaths reports a nested SKILL.md", () => {
  const invalid = collectInvalidServerPaths(
    {
      skillName: "demo",
      directories: [],
      files: {
        "skills/demo/SKILL.md": "body",
        "skills/demo/skills/run-eval/SKILL.md": "name: run-eval",
      },
    },
    "demo",
  );

  // The gateway refuses a nested SKILL.md: it would be a copy of a body.
  expect(invalid).toEqual(["skills/run-eval/SKILL.md"]);
});

test("findWorkspaceSkillMdPath picks the body of the named skill", () => {
  // A sub-skill carries its own SKILL.md; the parent body must still win.
  expect(
    findWorkspaceSkillMdPath({
      skillName: "demo",
      directories: [],
      files: {
        "skills/demo/SKILL.md": "body",
        "skills/demo/skills/run-eval/SKILL.md": "name: run-eval",
      },
    }),
  ).toBe("skills/demo/SKILL.md");

  expect(
    findWorkspaceSkillMdPath({
      skillName: "demo",
      directories: [],
      files: {
        "skills/SKILL.md": "body",
        "skills/demo/skills/run-eval/SKILL.md": "name: run-eval",
      },
    }),
  ).toBe("skills/SKILL.md");
});

test("a sub-skill file stays writable once the sub-skill exists", () => {
  const draft: SkillLocalDraft = {
    skillName: "demo",
    directories: [],
    files: {
      "skills/demo/SKILL.md": "body",
      "skills/demo/run-eval/README.md": "# run eval",
    },
  };

  // Without the server snapshot the folder is unknown, so the path is
  // refused like any other top-level folder.
  expect(collectInvalidServerPaths(draft, "demo")).toEqual([
    "run-eval/README.md",
  ]);

  expect(
    collectInvalidServerPaths(draft, "demo", { subSkillDirs: ["run-eval"] }),
  ).toEqual([]);
});

test("collectServerSubSkillDirs reads the sub-skills from a server snapshot", () => {
  expect(
    collectServerSubSkillDirs(
      {
        skillName: "demo",
        directories: [],
        files: {
          "skills/demo/SKILL.md": "body",
          "skills/demo/scripts/run.py": "print(1)",
          "skills/demo/run-eval/README.md": "# run eval",
          "skills/demo/skills/other/SKILL.md": "name: other",
        },
      },
      "demo",
    ),
  ).toEqual(["run-eval", "other"]);
});

test("publishLocalDraft writes only the root SKILL.md as the skill body", async () => {
  const writeSkillMd = vi.fn(async () => undefined);
  const writeFile = vi.fn(async () => undefined);

  await publishLocalDraft(
    "demo",
    {
      skillName: "demo",
      directories: [],
      files: {
        "SKILL.md": "name: demo",
        "skills/run-eval/SKILL.md": "name: run-eval",
        "references/guide.md": "guide",
      },
    },
    [],
    {
      writeFile,
      writeSkillMd,
      createDirectory: async () => undefined,
      uploadFiles: async () => undefined,
    },
  );

  // The nested SKILL.md must not overwrite the skill body.
  expect(writeSkillMd).toHaveBeenCalledTimes(1);
  expect(writeSkillMd).toHaveBeenCalledWith("name: demo");
  expect(writeFile).toHaveBeenCalledWith("references/guide.md", "guide");
});

test("collectInvalidServerBinaryPaths reports binaries dropped from the publish", () => {
  const invalid = collectInvalidServerBinaryPaths(
    [
      { path: "skills/demo/assets/logo.png", file: new File([], "logo.png") },
      { path: "skills/demo/docs/diagram.png", file: new File([], "diagram.png") },
    ],
    "demo",
  );

  expect(invalid).toEqual(["docs/diagram.png"]);
});

test("isReadableSkillServerFile rejects binary skill archives", () => {
  expect(isReadableSkillServerFile("skills/github-repo-analyzer.skill")).toBe(
    false,
  );
  expect(isReadableSkillServerFile("references/guide.md")).toBe(true);
});

test("forced server merge refreshes existing file content", () => {
  const draft: SkillLocalDraft = {
    skillName: "demo",
    directories: ["skills"],
    files: {
      "skills/SKILL.md": "old",
    },
  };

  const next = mergeServerEntriesIntoDraft(
    draft,
    [{ path: "skills/SKILL.md", type: "file", size: 3 }],
    { "skills/SKILL.md": "new" },
    { replaceExisting: true },
  );

  expect(next.files["skills/SKILL.md"]).toBe("new");
});

test("saveLocalDraft persists and loads a local draft", () => {
  const draft: SkillLocalDraft = {
    skillName: "demo",
    directories: ["skills"],
    files: {
      "skills/SKILL.md": "content",
    },
  };

  expect(saveLocalDraft("thread-1", draft)).toBe(true);

  expect(loadLocalDraft("thread-1")).toEqual({
    ...draft,
    displayName: "",
    descriptionZh: "",
    editedPaths: [],
  });
});

test("saveLocalDraft evicts other skill drafts and retries after storage failure", () => {
  const storage = createSessionStorageMock();
  storage.data.set(`${DRAFT_STORAGE_PREFIX}old-thread`, "{}");
  storage.data.set("unrelated", "keep");
  let shouldThrow = true;
  storage.setItem.mockImplementation((key: string, value: string) => {
    if (shouldThrow) {
      shouldThrow = false;
      throw new Error("quota exceeded");
    }
    storage.data.set(key, value);
  });
  vi.stubGlobal("sessionStorage", storage);

  expect(
    saveLocalDraft("thread-1", {
      skillName: "demo",
      directories: [],
      files: { "skills/SKILL.md": "content" },
    }),
  ).toBe(true);

  expect(storage.data.has(`${DRAFT_STORAGE_PREFIX}old-thread`)).toBe(false);
  expect(storage.data.has("unrelated")).toBe(true);
  expect(storage.data.has(`${DRAFT_STORAGE_PREFIX}thread-1`)).toBe(true);
});

test("saveLocalDraft keeps the previous snapshot when the quota is still exceeded", () => {
  const storage = createSessionStorageMock();
  storage.data.set(`${DRAFT_STORAGE_PREFIX}thread-1`, "previous-snapshot");
  storage.setItem.mockImplementation(() => {
    throw new Error("quota exceeded");
  });
  vi.stubGlobal("sessionStorage", storage);

  expect(() =>
    saveLocalDraft("thread-1", {
      skillName: "demo",
      directories: [],
      files: { "skills/SKILL.md": "very large content" },
    }),
  ).not.toThrow();
  expect(saveLocalDraft("thread-1", createEmptyDraftForTest())).toBe(false);
  // The old body must survive: deleting it loses the draft silently.
  expect(storage.removeItem).not.toHaveBeenCalledWith(
    `${DRAFT_STORAGE_PREFIX}thread-1`,
  );
  expect(storage.data.get(`${DRAFT_STORAGE_PREFIX}thread-1`)).toBe(
    "previous-snapshot",
  );
});

test("deleteLocalDraft ignores storage removal failures", () => {
  const storage = createSessionStorageMock();
  storage.removeItem.mockImplementation(() => {
    throw new Error("storage blocked");
  });
  vi.stubGlobal("sessionStorage", storage);

  expect(() => deleteLocalDraft("thread-1")).not.toThrow();
});

test("markLocalFileEdited keeps a saved file protected from thread imports", () => {
  const draft = markLocalFileEdited(
    {
      skillName: "demo",
      directories: [],
      files: { "skills/SKILL.md": "local" },
    },
    "skills/SKILL.md",
  );

  // Saving clears `dirty`, so the marker is the only thing that survives.
  const afterSave = markLocalFileEdited(draft, "skills/SKILL.md");
  expect(afterSave).toBe(draft);
  expect(getLocallyEditedPaths(afterSave)).toEqual(
    new Set(["skills/SKILL.md"]),
  );
});

function createEmptyDraftForTest(): SkillLocalDraft {
  return {
    skillName: null,
    directories: [],
    files: {},
  };
}

test('hasSameDraftContent compares the locally edited markers', () => {
  const base: SkillLocalDraft = {
    skillName: 'demo',
    directories: ['skills'],
    files: { 'skills/SKILL.md': 'body' },
    editedPaths: ['skills/SKILL.md'],
  };

  expect(hasSameDraftContent(base, { ...base })).toBe(true);

  // The edited markers protect local edits from the next thread import, so a
  // change in them must not be swallowed by the "nothing changed" skip.
  expect(
    hasSameDraftContent(base, { ...base, editedPaths: ['skills/SKILL.md', 'skills/AGENTS.md'] }),
  ).toBe(false);
  expect(hasSameDraftContent(base, { ...base, editedPaths: [] })).toBe(false);
});

test('hasSameDraftContent compares the display metadata', () => {
  const base: SkillLocalDraft = {
    skillName: 'demo',
    directories: [],
    files: {},
    displayName: 'Demo',
    descriptionZh: 'zh',
  };

  expect(hasSameDraftContent(base, { ...base })).toBe(true);
  expect(hasSameDraftContent(base, { ...base, displayName: 'Other' })).toBe(false);
  expect(hasSameDraftContent(base, { ...base, descriptionZh: 'other' })).toBe(false);
});

test("collectServerSubSkillDirs ignores a stray top-level folder", () => {
  // The gateway only accepts a sub-skill that carries its own body, so a
  // leftover folder must not be treated as a writable sub-skill.
  expect(
    collectServerSubSkillDirs(
      {
        skillName: "demo",
        directories: [],
        files: {
          "skills/demo/SKILL.md": "body",
          "skills/demo/logs/run.log": "log line",
          "skills/demo/output/result.json": "{}",
        },
      },
      "demo",
    ),
  ).toEqual([]);
});

test("collectServerSubSkillDirs accepts a sub-skill with a body", () => {
  expect(
    collectServerSubSkillDirs(
      {
        skillName: "demo",
        directories: [],
        files: {
          "skills/demo/SKILL.md": "body",
          "skills/demo/run-eval/README.md": "# run eval",
        },
      },
      "demo",
    ),
  ).toEqual(["run-eval"]);
});

test("isValidServerSkillPath allows the body of a registered sub-skill", () => {
  // The sub-skill body is a legal file: the gateway accepts it for a
  // registered sub-skill.
  expect(
    isValidServerSkillPath("skills/run-eval/SKILL.md", {
      subSkillDirs: ["run-eval"],
    }),
  ).toBe(true);
  expect(
    isValidServerSkillPath("run-eval/SKILL.md", {
      subSkillDirs: ["run-eval"],
    }),
  ).toBe(true);

  // A nested copy of the parent skill is still refused.
  expect(
    isValidServerSkillPath("skills/run-eval/SKILL.md", { subSkillDirs: [] }),
  ).toBe(false);
  expect(
    isValidServerSkillPath("nested/dir/SKILL.md", { subSkillDirs: ["nested"] }),
  ).toBe(false);
});
