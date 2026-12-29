import type { SkillFileEntry } from "@/core/skills/type";

import { buildSkillFileTree, joinSkillRelativePath } from "./utils";
import type { SkillFileNode } from "./utils";

export interface SkillLocalDraft {
  skillName: string | null;
  directories: string[];
  files: Record<string, string>;
  displayName?: string;
  descriptionZh?: string;
  /**
   * Workspace paths the user edited or saved locally. Thread imports must not
   * overwrite them, so the marker has to survive `dirty` being cleared on save.
   */
  editedPaths?: string[];
}

export interface SkillLocalBinaryFile {
  path: string;
  file: File;
}

const DRAFT_STORAGE_PREFIX = "skill-ai-create-draft:";

export const SKILL_WORKSPACE_DIR = "skills";
export const SKILL_MD_WORKSPACE_PATH = "skills/SKILL.md";

const SERVER_SUPPORT_ROOTS = new Set([
  "skills",
  "references",
  "templates",
  "scripts",
  "assets",
]);

/**
 * Root-level files the gateway accepts next to SKILL.md: a skill may document
 * itself with README.md and state its working rules in AGENTS.md.
 */
const SERVER_ROOT_FILES = new Set(["readme.md", "agents.md"]);

const BINARY_SKILL_FILE_PATTERN =
  /\.(skill|zip|png|jpe?g|gif|webp|svg|pdf|docx?|xlsx?|pptx?)$/i;

export function isReadableSkillServerFile(path: string) {
  const fileName = path.replace(/\\/g, "/").split("/").pop() ?? path;
  return !BINARY_SKILL_FILE_PATTERN.test(fileName);
}

/**
 * Cheap structural equality for two drafts (skill folder, file set, file
 * contents, directories, and the metadata that marks locally edited paths).
 *
 * The editor skips replacing the draft when a server refresh returns the same
 * snapshot, so every field that influences the editor has to be part of the
 * comparison: the locally edited markers in particular protect local edits
 * from the next thread import.
 */
export function hasSameDraftContent(a: SkillLocalDraft, b: SkillLocalDraft) {
  if (a.skillName !== b.skillName) return false;
  if (a.displayName !== b.displayName) return false;
  if (a.descriptionZh !== b.descriptionZh) return false;
  const aPaths = Object.keys(a.files);
  if (aPaths.length !== Object.keys(b.files).length) return false;
  for (const path of aPaths) {
    if (a.files[path] !== b.files[path]) return false;
  }
  if (a.directories.length !== b.directories.length) return false;
  for (let index = 0; index < a.directories.length; index += 1) {
    if (a.directories[index] !== b.directories[index]) return false;
  }
  const aEdited = a.editedPaths ?? [];
  const bEdited = b.editedPaths ?? [];
  if (aEdited.length !== bEdited.length) return false;
  for (let index = 0; index < aEdited.length; index += 1) {
    if (aEdited[index] !== bEdited[index]) return false;
  }
  return true;
}

export function createEmptyLocalDraft(): SkillLocalDraft {
  return {
    skillName: null,
    directories: [],
    files: {},
    editedPaths: [],
  };
}

export function loadLocalDraft(threadId: string): SkillLocalDraft | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = sessionStorage.getItem(getDraftStorageKey(threadId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as SkillLocalDraft;
    return {
      skillName: parsed.skillName ?? null,
      directories: Array.isArray(parsed.directories) ? parsed.directories : [],
      files: parsed.files ?? {},
      displayName: parsed.displayName ?? "",
      descriptionZh: parsed.descriptionZh ?? "",
      editedPaths: Array.isArray(parsed.editedPaths) ? parsed.editedPaths : [],
    };
  } catch {
    return null;
  }
}

function getDraftStorageKey(threadId: string) {
  return `${DRAFT_STORAGE_PREFIX}${threadId}`;
}

function removeDraftStorageKey(key: string) {
  try {
    sessionStorage.removeItem(key);
  } catch {
    // Storage can be unavailable in locked-down browser contexts.
  }
}

function removeOtherLocalDrafts(currentKey: string) {
  try {
    const keys: string[] = [];
    for (let index = 0; index < sessionStorage.length; index += 1) {
      const key = sessionStorage.key(index);
      if (key && key !== currentKey && key.startsWith(DRAFT_STORAGE_PREFIX)) {
        keys.push(key);
      }
    }
    keys.forEach(removeDraftStorageKey);
  } catch {
    // Best-effort quota recovery only.
  }
}

function isQuotaExceededError(error: unknown) {
  if (!(error instanceof Error)) return false;
  const name = error.name.toLowerCase();
  const message = error.message.toLowerCase();
  return (
    name === "quotaexceedederror" ||
    name === "ns_error_dom_quota_reached" ||
    message.includes("quota")
  );
}

export function saveLocalDraft(
  threadId: string,
  draft: SkillLocalDraft,
): boolean {
  if (typeof window === "undefined") return false;
  const key = getDraftStorageKey(threadId);
  const serialized = JSON.stringify(draft);
  try {
    sessionStorage.setItem(key, serialized);
    return true;
  } catch (error) {
    if (!isQuotaExceededError(error)) return false;
    // Reclaim space held by other drafts, then retry. Never delete the current
    // key on failure: the previous snapshot is the most recent state we can
    // still restore, and dropping it loses the draft silently.
    removeOtherLocalDrafts(key);
    try {
      sessionStorage.setItem(key, serialized);
      return true;
    } catch {
      return false;
    }
  }
}

export function deleteLocalDraft(threadId: string) {
  if (typeof window === "undefined") return;
  removeDraftStorageKey(getDraftStorageKey(threadId));
}

export function isLocalDraftEmpty(draft: SkillLocalDraft) {
  return (
    draft.directories.length === 0 && Object.keys(draft.files).length === 0
  );
}

function normalizeDraftPath(path: string) {
  return path.replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
}

/** Workspace paths whose local content wins over anything a thread imports. */
export function getLocallyEditedPaths(draft: SkillLocalDraft): Set<string> {
  return new Set((draft.editedPaths ?? []).map(normalizeDraftPath));
}

export function markLocalFileEdited(
  draft: SkillLocalDraft,
  path: string,
): SkillLocalDraft {
  const normalized = normalizeDraftPath(path);
  if (!normalized) return draft;
  const current = draft.editedPaths ?? [];
  if (current.includes(normalized)) return draft;
  return { ...draft, editedPaths: [...current, normalized] };
}

export function clearLocalFileEdited(
  draft: SkillLocalDraft,
  path: string,
): SkillLocalDraft {
  const normalized = normalizeDraftPath(path);
  const current = draft.editedPaths ?? [];
  if (!current.includes(normalized)) return draft;
  return {
    ...draft,
    editedPaths: current.filter((item) => item !== normalized),
  };
}

function isPathUnderPrefix(path: string, prefix: string) {
  const normalized = normalizeDraftPath(path);
  const normalizedPrefix = normalizeDraftPath(prefix);
  if (!normalizedPrefix) return false;
  return (
    normalized === normalizedPrefix ||
    normalized.startsWith(`${normalizedPrefix}/`)
  );
}

export function collectPathsUnderPrefix(
  draft: SkillLocalDraft,
  directoryPath: string,
  binaryPaths: string[] = [],
) {
  const prefix = normalizeDraftPath(directoryPath);
  const files = Object.keys(draft.files).filter((path) =>
    isPathUnderPrefix(path, prefix),
  );
  const directories = draft.directories.filter(
    (path) => path !== prefix && isPathUnderPrefix(path, prefix),
  );
  const binaries = binaryPaths.filter((path) =>
    isPathUnderPrefix(path, prefix),
  );
  return { files, directories, binaries };
}

export function countDirectoryEntries(
  draft: SkillLocalDraft,
  directoryPath: string,
  binaryPaths: string[] = [],
) {
  const { files, directories, binaries } = collectPathsUnderPrefix(
    draft,
    directoryPath,
    binaryPaths,
  );
  return files.length + directories.length + binaries.length;
}

export function removeLocalFile(
  draft: SkillLocalDraft,
  path: string,
): SkillLocalDraft {
  const normalized = normalizeDraftPath(path);
  if (!(normalized in draft.files)) {
    return draft;
  }
  const files = { ...draft.files };
  delete files[normalized];
  return {
    ...draft,
    files,
    editedPaths: (draft.editedPaths ?? []).filter(
      (item) => item !== normalized,
    ),
  };
}

export function removeLocalDirectory(
  draft: SkillLocalDraft,
  directoryPath: string,
): SkillLocalDraft {
  const prefix = normalizeDraftPath(directoryPath);
  const files = Object.fromEntries(
    Object.entries(draft.files).filter(
      ([path]) => !isPathUnderPrefix(path, prefix),
    ),
  );
  const directories = draft.directories.filter(
    (path) => !isPathUnderPrefix(path, prefix),
  );
  return {
    ...draft,
    files,
    directories,
    editedPaths: (draft.editedPaths ?? []).filter(
      (path) => !isPathUnderPrefix(path, prefix),
    ),
  };
}

export function buildRenamedChildPath(currentPath: string, nextName: string) {
  const trimmed = nextName.trim().replace(/\\/g, "").replace(/\//g, "");
  if (!trimmed) return null;
  const normalized = normalizeDraftPath(currentPath);
  if (!normalized) return null;
  const parts = normalized.split("/");
  parts[parts.length - 1] = trimmed;
  return parts.join("/");
}

export function remapPathUnderPrefix(
  path: string,
  oldPrefix: string,
  newPrefix: string,
) {
  const normalized = normalizeDraftPath(path);
  const oldPath = normalizeDraftPath(oldPrefix);
  const newPath = normalizeDraftPath(newPrefix);
  if (normalized === oldPath) return newPath;
  if (isPathUnderPrefix(normalized, oldPath) && normalized !== oldPath) {
    return `${newPath}${normalized.slice(oldPath.length)}`;
  }
  return normalized;
}

export function draftPathExists(
  draft: SkillLocalDraft,
  path: string,
  binaryPaths: string[] = [],
) {
  const normalized = normalizeDraftPath(path);
  if (normalized in draft.files) return true;
  if (draft.directories.includes(normalized)) return true;
  return binaryPaths.includes(normalized);
}

export function renameLocalFilePath(
  draft: SkillLocalDraft,
  oldPath: string,
  newPath: string,
): SkillLocalDraft | null {
  const oldNormalized = normalizeDraftPath(oldPath);
  const newNormalized = normalizeDraftPath(newPath);
  if (oldNormalized === newNormalized) return draft;
  if (!(oldNormalized in draft.files) || newNormalized in draft.files) {
    return null;
  }

  const files = { ...draft.files };
  files[newNormalized] = files[oldNormalized] ?? "";
  delete files[oldNormalized];

  const next: SkillLocalDraft = {
    ...draft,
    files,
    editedPaths: (draft.editedPaths ?? []).map((path) =>
      path === oldNormalized ? newNormalized : path,
    ),
  };
  ensureAncestorDirectories(next, newNormalized);
  return next;
}

export function renameLocalDirectoryPath(
  draft: SkillLocalDraft,
  oldPath: string,
  newPath: string,
): SkillLocalDraft | null {
  const oldNormalized = normalizeDraftPath(oldPath);
  const newNormalized = normalizeDraftPath(newPath);
  if (oldNormalized === newNormalized) return draft;
  if (!draft.directories.includes(oldNormalized)) return null;
  if (
    draft.directories.includes(newNormalized) ||
    newNormalized in draft.files
  ) {
    return null;
  }

  const files = Object.fromEntries(
    Object.entries(draft.files).map(([path, content]) => [
      remapPathUnderPrefix(path, oldNormalized, newNormalized),
      content,
    ]),
  );
  const directories = [
    ...new Set(
      draft.directories.map((path) =>
        remapPathUnderPrefix(path, oldNormalized, newNormalized),
      ),
    ),
  ];

  return {
    ...draft,
    files,
    directories,
    editedPaths: (draft.editedPaths ?? []).map((path) =>
      remapPathUnderPrefix(path, oldNormalized, newNormalized),
    ),
  };
}

function ensureAncestorDirectories(draft: SkillLocalDraft, path: string) {
  const parts = path.split("/");
  if (parts.length <= 1) return;
  for (let index = 1; index < parts.length; index += 1) {
    const dirPath = parts.slice(0, index).join("/");
    if (!draft.directories.includes(dirPath)) {
      draft.directories.push(dirPath);
    }
  }
}

export function addLocalFile(
  draft: SkillLocalDraft,
  path: string,
  content = "",
): SkillLocalDraft {
  const normalized = path.replace(/\\/g, "/").replace(/^\/+/, "");
  if (!normalized) return draft;
  ensureAncestorDirectories(draft, normalized);
  return {
    ...draft,
    files: { ...draft.files, [normalized]: content },
  };
}

export function addLocalDirectory(
  draft: SkillLocalDraft,
  path: string,
): SkillLocalDraft {
  const normalized = path.replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
  if (!normalized) return draft;
  ensureAncestorDirectories(draft, normalized);
  const directories = draft.directories.includes(normalized)
    ? draft.directories
    : [...draft.directories, normalized];
  return { ...draft, directories };
}

export function updateLocalFileContent(
  draft: SkillLocalDraft,
  path: string,
  content: string,
): SkillLocalDraft {
  const normalized = path.replace(/\\/g, "/").replace(/^\/+/, "");
  return {
    ...draft,
    files: { ...draft.files, [normalized]: content },
  };
}

export function readLocalFileContent(draft: SkillLocalDraft, path: string) {
  const normalized = path.replace(/\\/g, "/").replace(/^\/+/, "");
  return draft.files[normalized] ?? "";
}

export function draftToFileEntries(
  draft: SkillLocalDraft,
  binaries: SkillLocalBinaryFile[] = [],
): SkillFileEntry[] {
  const entries: SkillFileEntry[] = [];
  const seen = new Set<string>();

  for (const directory of [...draft.directories].sort()) {
    if (seen.has(directory)) continue;
    seen.add(directory);
    entries.push({ path: directory, type: "directory", size: null });
  }

  for (const [path, content] of Object.entries(draft.files).sort(([a], [b]) =>
    a.localeCompare(b),
  )) {
    if (seen.has(path)) continue;
    seen.add(path);
    entries.push({ path, type: "file", size: content.length });
  }

  for (const binary of binaries) {
    if (seen.has(binary.path)) continue;
    seen.add(binary.path);
    entries.push({
      path: binary.path,
      type: "file",
      size: binary.file.size,
    });
  }

  return entries;
}

export function buildTreeFromLocalDraft(
  draft: SkillLocalDraft,
  binaries: SkillLocalBinaryFile[] = [],
): SkillFileNode[] {
  return buildSkillFileTree(draftToFileEntries(draft, binaries));
}

export function getCurrentDirectory(
  selectedPath: string | null,
  selectedType: "file" | "directory" | null,
) {
  if (!selectedPath) {
    return "skills";
  }
  if (selectedType === "directory") {
    return selectedPath;
  }
  if (!selectedPath.includes("/")) {
    return "skills";
  }
  return selectedPath.split("/").slice(0, -1).join("/");
}

export function createFileInDirectory(directory: string, fileName: string) {
  return joinSkillRelativePath(directory, fileName);
}

export function findWorkspaceSkillMdPath(
  draft: SkillLocalDraft,
): string | null {
  const skillName = draft.skillName?.trim();
  const namedSkillMdPath = skillName
    ? `${SKILL_WORKSPACE_DIR}/${skillName}/SKILL.md`
    : null;
  let nestedSkillMdPath: string | null = null;
  for (const path of Object.keys(draft.files)) {
    const normalized = path.replace(/\\/g, "/").toLowerCase();
    if (normalized === SKILL_MD_WORKSPACE_PATH.toLowerCase()) {
      return path;
    }
    if (
      namedSkillMdPath &&
      normalized === namedSkillMdPath.toLowerCase()
    ) {
      return path;
    }
    if (
      normalized.startsWith(`${SKILL_WORKSPACE_DIR}/`) &&
      normalized.endsWith("/skill.md")
    ) {
      nestedSkillMdPath = path;
    }
  }
  if ("SKILL.md" in draft.files) {
    return "SKILL.md";
  }
  return nestedSkillMdPath;
}

export function serverPathToWorkspacePath(serverPath: string): string {
  const normalized = serverPath.replace(/\\/g, "/").replace(/^\/+/, "");
  if (normalized === "SKILL.md") {
    return SKILL_MD_WORKSPACE_PATH;
  }
  if (normalized.startsWith(`${SKILL_WORKSPACE_DIR}/`)) {
    return normalized;
  }
  return `${SKILL_WORKSPACE_DIR}/${normalized}`;
}

function resolveServerSupportRest(rest: string): string {
  if (!rest || rest.toLowerCase() === "skill.md") {
    return "SKILL.md";
  }
  // Pass unknown top-level entries through unchanged. Prefixing them with
  // "skills/" silently relocated user files into <skill>/skills/<dir>/...;
  // the gateway now rejects unsupported paths with an actionable 400 instead.
  return rest;
}

export function isValidServerSupportDirectory(path: string) {
  const normalized = path.replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
  if (!normalized) return false;
  const topLevel = normalized.split("/")[0] ?? "";
  return SERVER_SUPPORT_ROOTS.has(topLevel);
}

/**
 * What the frontend knows about the skill on the server.
 *
 * `subSkillDirs` lists the sub-skill directories that already exist on disk
 * (`<skill>/skills/<sub>/`). The gateway only writes inside a registered
 * sub-skill, so the frontend needs the same list to tell a legal sub-skill
 * path from an illegal top-level folder.
 */
export interface ServerSkillPathOptions {
  subSkillDirs?: string[];
}

function isKnownSubSkill(name: string, options: ServerSkillPathOptions) {
  const key = name.trim().replace(/\\/g, "/").replace(/^\/+|\/+$/g, "").toLowerCase();
  if (!key) return false;
  return (options.subSkillDirs ?? []).some(
    (candidate) =>
      candidate.trim().replace(/\\/g, "/").replace(/^\/+|\/+$/g, "").toLowerCase() ===
      key,
  );
}

/**
 * Whether a server-relative path may live inside a skill directory.
 *
 * The gateway accepts the support directories plus the two root-level
 * instruction files; everything else (evaluation harnesses, logs, scratch
 * output) has no place in a published skill. `skills/` holds the sub-skills,
 * so `skills/<sub>/<file>` is writable only for a sub-skill that already
 * exists on the server, and the editor addresses such a file as
 * `<sub>/<file>`.
 */
export function isValidServerSkillPath(
  path: string,
  options: ServerSkillPathOptions = {},
) {
  const normalized = path.replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
  if (!normalized) return false;
  const segments = normalized.split("/");
  const fileName = (segments[segments.length - 1] ?? "").toLowerCase();
  if (fileName === "skill.md") {
    // SKILL.md is the skill body and only exists at the skill root — except
    // inside a registered sub-skill, which has its own body.
    if (segments.length === 1) return true;
    if (segments.length === 3 && (segments[0] ?? "").toLowerCase() === "skills") {
      return isKnownSubSkill(segments[1] ?? "", options);
    }
    if (segments.length === 2) {
      return isKnownSubSkill(segments[0] ?? "", options);
    }
    return false;
  }
  if (segments.length === 1) {
    // Root-level instruction files (README.md / AGENTS.md).
    return SERVER_ROOT_FILES.has(fileName);
  }
  const topLevel = (segments[0] ?? "").toLowerCase();
  if (topLevel === "skills") {
    // `skills/` holds the sub-skills: only `skills/<sub>/<file>` is writable.
    if (segments.length < 3) return false;
    return isKnownSubSkill(segments[1] ?? "", options);
  }
  if (SERVER_SUPPORT_ROOTS.has(topLevel)) {
    // references/ templates/ scripts/ assets/
    return true;
  }
  // Bare sub-skill form: `<sub>/<file>` addresses `skills/<sub>/<file>`.
  return isKnownSubSkill(segments[0] ?? "", options);
}

/**
 * Sub-skill directories the server snapshot already holds.
 *
 * A directory is a registered sub-skill only when it carries its own body
 * (`SKILL.md` / `README.md`); the gateway applies the same rule.  A stray
 * folder (`logs/`, `output/`) left in the tree is not a sub-skill, and
 * treating it as one would let the editor plan a write the gateway refuses.
 */
export function collectServerSubSkillDirs(
  draft: SkillLocalDraft,
  skillName: string,
): string[] {
  const dirs = new Map<string, string>();
  for (const path of Object.keys(draft.files)) {
    const serverPath = workspacePathToServerPath(path, skillName);
    const segments = serverPath.split("/");
    if (segments.length < 2) continue;
    const topLevel = (segments[0] ?? "").toLowerCase();
    let candidate: string | undefined;
    let rest: string[];
    if (topLevel === "skills") {
      candidate = segments[1];
      rest = segments.slice(2);
    } else if (!SERVER_SUPPORT_ROOTS.has(topLevel)) {
      candidate = segments[0];
      rest = segments.slice(1);
    } else {
      continue;
    }
    if (!candidate) continue;
    const fileName = (rest[rest.length - 1] ?? "").toLowerCase();
    if (rest.length !== 1 || (fileName !== "skill.md" && fileName !== "readme.md")) {
      continue;
    }
    dirs.set(candidate.toLowerCase(), candidate);
  }
  return [...dirs.values()];
}

/**
 * Whether the editor may create a directory inside the skill.
 *
 * The gateway creates the `skills/` container and the support directories,
 * but a `skills/<sub>/` folder belongs to a sub-skill that already exists on
 * the server.
 */
export function isCreatableServerDirectory(path: string) {
  const normalized = path.replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
  if (!normalized) return false;
  if (normalized.toLowerCase() === "skills") return true;
  if (!isValidServerSupportDirectory(normalized)) return false;
  return !normalized.toLowerCase().startsWith("skills/");
}

export function workspaceDirectoryToServerPath(
  workspacePath: string,
  skillName: string,
): string | null {
  const normalized = workspacePath
    .replace(/\\/g, "/")
    .replace(/^\/+|\/+$/g, "");
  if (
    !normalized ||
    normalized === SKILL_WORKSPACE_DIR ||
    normalized === `${SKILL_WORKSPACE_DIR}/${skillName}`
  ) {
    return null;
  }
  const serverPath = workspacePathToServerPath(normalized, skillName);
  if (serverPath === "SKILL.md" || !isCreatableServerDirectory(serverPath)) {
    return null;
  }
  return serverPath;
}

export function workspacePathToServerPath(
  workspacePath: string,
  skillName: string,
): string {
  const normalized = workspacePath.replace(/\\/g, "/");
  if (normalized === "SKILL.md") {
    return "SKILL.md";
  }

  const namedPrefix = `${SKILL_WORKSPACE_DIR}/${skillName}/`;
  let rest = normalized;
  if (rest.startsWith(namedPrefix)) {
    rest = rest.slice(namedPrefix.length);
    return resolveServerSupportRest(rest);
  }
  if (rest.startsWith(`${SKILL_WORKSPACE_DIR}/`)) {
    rest = rest.slice(`${SKILL_WORKSPACE_DIR}/`.length);
    if (rest === skillName) {
      rest = "";
    } else if (rest.startsWith(`${skillName}/`)) {
      rest = rest.slice(skillName.length + 1);
    }
  } else {
    return normalized;
  }

  return resolveServerSupportRest(rest);
}

export function reorganizeSkillsIntoNamedFolder(
  draft: SkillLocalDraft,
  skillName: string,
): SkillLocalDraft {
  const prefix = `${SKILL_WORKSPACE_DIR}/`;
  const targetPrefix = `${SKILL_WORKSPACE_DIR}/${skillName}/`;
  const previousSkillName = draft.skillName?.trim();
  const previousPrefix =
    previousSkillName && previousSkillName !== skillName
      ? `${SKILL_WORKSPACE_DIR}/${previousSkillName}/`
      : null;

  const movePath = (path: string) => {
    const normalized = path.replace(/\\/g, "/");
    if (!normalized.startsWith(prefix)) {
      return normalized;
    }
    if (normalized.startsWith(targetPrefix)) {
      return normalized;
    }
    if (previousPrefix && normalized.startsWith(previousPrefix)) {
      return targetPrefix + normalized.slice(previousPrefix.length);
    }
    const rest = normalized.slice(prefix.length);
    if (rest === skillName || rest.startsWith(`${skillName}/`)) {
      return normalized;
    }
    return targetPrefix + rest;
  };

  let next: SkillLocalDraft = {
    ...draft,
    skillName,
    directories: [],
    files: {},
    editedPaths: [],
  };

  for (const directory of draft.directories) {
    next = addLocalDirectory(next, movePath(directory));
  }
  next = addLocalDirectory(next, SKILL_WORKSPACE_DIR);
  next = addLocalDirectory(next, `${SKILL_WORKSPACE_DIR}/${skillName}`);

  for (const [path, content] of Object.entries(draft.files)) {
    next = addLocalFile(next, movePath(path), content);
  }

  for (const path of draft.editedPaths ?? []) {
    next = markLocalFileEdited(next, movePath(path));
  }

  return next;
}

/**
 * Workspace paths that cannot live inside a skill directory.
 *
 * A skill body may only hold `SKILL.md` plus the support directories
 * (`skills/`, `references/`, `templates/`, `scripts/`, `assets/`).  Anything
 * else the agent left in the thread output (evaluation harnesses, logs,
 * scratch scripts) has no place in the published skill and would otherwise
 * make the whole publish fail with an opaque 400.
 */
export function collectInvalidServerPaths(
  draft: SkillLocalDraft,
  skillName: string,
  options: ServerSkillPathOptions = {},
): string[] {
  const invalid: string[] = [];
  for (const path of Object.keys(draft.files)) {
    const normalized = path.replace(/\\/g, "/");
    if (
      !normalized.startsWith(`${SKILL_WORKSPACE_DIR}/`) &&
      normalized !== "SKILL.md"
    ) {
      continue;
    }
    const serverPath = workspacePathToServerPath(normalized, skillName);
    if (serverPath === "SKILL.md") {
      continue;
    }
    if (!isValidServerSkillPath(serverPath, options)) {
      invalid.push(serverPath);
    }
  }
  return invalid;
}

export function convertWorkspaceDraftToServerDraft(
  draft: SkillLocalDraft,
  skillName: string,
  options: ServerSkillPathOptions = {},
): SkillLocalDraft {
  const files: Record<string, string> = {};
  const directories = new Set<string>();

  const trackDirectory = (serverPath: string) => {
    const parts = serverPath.split("/");
    if (parts.length <= 1) {
      return;
    }
    for (let index = 1; index < parts.length; index += 1) {
      const directory = parts.slice(0, index).join("/");
      if (isCreatableServerDirectory(directory)) {
        directories.add(directory);
      }
    }
  };

  for (const directory of draft.directories) {
    const serverDirectory = workspaceDirectoryToServerPath(
      directory,
      skillName,
    );
    if (serverDirectory) {
      directories.add(serverDirectory);
    }
  }

  for (const [path, content] of Object.entries(draft.files)) {
    const normalized = path.replace(/\\/g, "/");
    if (
      !normalized.startsWith(`${SKILL_WORKSPACE_DIR}/`) &&
      normalized !== "SKILL.md"
    ) {
      continue;
    }
    const serverPath = workspacePathToServerPath(normalized, skillName);
    if (!isValidServerSkillPath(serverPath, options)) {
      // Not a legal location inside a skill directory: skip it here and let
      // the caller report it instead of failing the whole publish.
      continue;
    }
    files[serverPath] = content;
    trackDirectory(serverPath);
  }

  return {
    skillName,
    directories: [...directories].sort(
      (a, b) => a.split("/").length - b.split("/").length,
    ),
    files,
    displayName: draft.displayName,
    descriptionZh: draft.descriptionZh,
  };
}

export function convertWorkspaceBinariesToServer(
  binaries: SkillLocalBinaryFile[],
  skillName: string,
  options: ServerSkillPathOptions = {},
): SkillLocalBinaryFile[] {
  return binaries
    .map((entry) => ({
      ...entry,
      path: workspacePathToServerPath(entry.path, skillName),
    }))
    .filter((entry) => entry.path !== "SKILL.md")
    .filter((entry) => isValidServerSkillPath(entry.path, options));
}

/**
 * Server paths of binary attachments that cannot be uploaded into the skill.
 *
 * `convertWorkspaceBinariesToServer` drops them, so callers use this to report
 * the loss instead of letting the files disappear silently.
 */
export function collectInvalidServerBinaryPaths(
  binaries: SkillLocalBinaryFile[],
  skillName: string,
  options: ServerSkillPathOptions = {},
): string[] {
  return binaries
    .map((entry) => workspacePathToServerPath(entry.path, skillName))
    .filter(
      (path) => path !== "SKILL.md" && !isValidServerSkillPath(path, options),
    );
}

export async function publishLocalDraft(
  skillName: string,
  draft: SkillLocalDraft,
  binaries: SkillLocalBinaryFile[],
  writers: {
    writeFile: (path: string, content: string) => Promise<void>;
    writeSkillMd: (content: string) => Promise<void>;
    createDirectory: (path: string) => Promise<void>;
    uploadFiles: (entries: { path: string; file: File }[]) => Promise<void>;
  },
) {
  const directories = [...draft.directories].sort(
    (a, b) => a.split("/").length - b.split("/").length,
  );
  for (const directory of directories) {
    try {
      await writers.createDirectory(directory);
    } catch {
      // Directory may already exist after agent creation.
    }
  }

  for (const [path, content] of Object.entries(draft.files)) {
    const normalized = path.replace(/\\/g, "/");
    // Only the skill root holds the body. A nested `SKILL.md` belongs to a
    // sub-skill and would overwrite the parent skill if it were written as
    // the body.
    if (normalized.toLowerCase() === "skill.md") {
      await writers.writeSkillMd(content);
      continue;
    }
    await writers.writeFile(path, content);
  }

  if (binaries.length > 0) {
    await writers.uploadFiles(
      binaries.map((entry) => ({ path: entry.path, file: entry.file })),
    );
  }
}

export function mergeServerEntriesIntoDraft(
  draft: SkillLocalDraft,
  entries: SkillFileEntry[],
  contents: Record<string, string>,
  options: { replaceExisting?: boolean } = {},
): SkillLocalDraft {
  let next = {
    ...draft,
    directories: [...draft.directories],
    files: { ...draft.files },
  };

  for (const entry of entries) {
    const workspacePath = serverPathToWorkspacePath(entry.path);
    if (entry.type === "directory") {
      next = addLocalDirectory(next, workspacePath);
      continue;
    }
    if (!options.replaceExisting && workspacePath in next.files) continue;
    const content = contents[entry.path];
    if (content !== undefined) {
      next = addLocalFile(next, workspacePath, content);
    }
  }

  return next;
}
