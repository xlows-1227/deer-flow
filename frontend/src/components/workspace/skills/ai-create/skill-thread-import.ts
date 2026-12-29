import type { Message } from "@langchain/langgraph-sdk";

import { loadArtifactContent } from "@/core/artifacts/loader";
import {
  buildWriteFileDraftContent,
  isWriteFileArtifact,
} from "@/core/artifacts/preview";
import { urlOfArtifact } from "@/core/artifacts/utils";
import { extractPresentFilesFromMessage } from "@/core/messages/utils";
import { fetchSandboxFiles, type SandboxFileInfo } from "@/core/sandbox/api";
import { getFileName } from "@/core/utils/files";

import {
  addLocalFile,
  type SkillLocalBinaryFile,
  type SkillLocalDraft,
} from "./skill-local-draft";

const TEXT_FILE_PATTERN =
  /\.(md|txt|json|ya?ml|sh|py|ts|tsx|js|css|html|csv|xml)$/i;

const BINARY_FILE_PATTERN =
  /\.(skill|zip|png|jpe?g|gif|webp|svg|pdf|docx?|xlsx?|pptx?)$/i;

const IMPORT_SOURCE_PREFIXES = ["outputs/", "workspace/"] as const;

/** Virtual mounts that must never enter the skill editor draft tree. */
const REJECTED_MOUNT_PREFIXES = ["mnt/skills/", "mnt/acp-workspace/"] as const;

/** Third-party/vendored trees that must never enter the skill editor draft. */
const EXCLUDED_IMPORT_SEGMENTS = new Set(["_vendor", "node_modules"]);

/**
 * Dot segments are excluded wholesale: `.git`, `.venv`, `.pytest_cache` and
 * `.security-scan.json` are tooling/temporary state, never part of a skill.
 * The skill listing API hides dot entries for the same reason, so importing
 * them would build a draft full of paths the gateway refuses to write.
 */
function isDotSegment(segment: string) {
  return segment.startsWith(".");
}

function isRejectedSandboxMountPath(path: string) {
  const normalized = path.replace(/\\/g, "/").replace(/^\/+/, "");
  return REJECTED_MOUNT_PREFIXES.some(
    (prefix) =>
      normalized === prefix.slice(0, -1) || normalized.startsWith(prefix),
  );
}

export function isExcludedImportPath(path: string) {
  return path
    .replace(/\\/g, "/")
    .toLowerCase()
    .split("/")
    .some(
      (segment) =>
        EXCLUDED_IMPORT_SEGMENTS.has(segment) || isDotSegment(segment),
    );
}

export function isImportableSandboxPath(sandboxPath: string) {
  if (isExcludedImportPath(sandboxPath)) return false;
  return sandboxPathToWorkspacePath(sandboxPath) !== "";
}

const POLLUTED_MOUNT_DRAFT_PATTERN = /(^|\/)mnt\/(skills|acp-workspace)(\/|$)/;

export function isPollutedMountDraftPath(path: string) {
  return POLLUTED_MOUNT_DRAFT_PATTERN.test(path.replace(/\\/g, "/"));
}

function pollutedMountParentDir(path: string): string | null {
  const parts = path.replace(/\\/g, "/").split("/");
  const index = parts.findIndex(
    (part, i) =>
      part === "mnt" &&
      (parts[i + 1] === "skills" || parts[i + 1] === "acp-workspace"),
  );
  if (index < 0) return null;
  return parts.slice(0, index + 1).join("/");
}

/** Drop draft entries created by mapping /mnt/skills into skills/mnt/skills. */
export function scrubPollutedMountPathsFromDraft(
  draft: SkillLocalDraft,
): SkillLocalDraft {
  const pollutedPaths = [
    ...draft.directories.filter(isPollutedMountDraftPath),
    ...Object.keys(draft.files).filter(isPollutedMountDraftPath),
  ];
  const orphanMntDirs = new Set(
    pollutedPaths
      .map(pollutedMountParentDir)
      .filter((path): path is string => Boolean(path)),
  );

  const directories = draft.directories.filter(
    (path) => !isPollutedMountDraftPath(path) && !orphanMntDirs.has(path),
  );
  const files = Object.fromEntries(
    Object.entries(draft.files).filter(
      ([path]) => !isPollutedMountDraftPath(path),
    ),
  );
  return { ...draft, directories, files };
}

export function sandboxPathToWorkspacePath(sandboxPath: string): string {
  let path = sandboxPath.replace(/\\/g, "/").replace(/^\/+/, "");
  if (isRejectedSandboxMountPath(path)) {
    return "";
  }
  // Unknown mounts under /mnt (not user-data) must not become skills/mnt/...
  if (path === "mnt" || path.startsWith("mnt/")) {
    if (!path.startsWith("mnt/user-data/") && path !== "mnt/user-data") {
      return "";
    }
  }
  path = path.replace(/^mnt\/user-data\//, "");
  for (const prefix of IMPORT_SOURCE_PREFIXES) {
    if (path.startsWith(prefix)) {
      path = path.slice(prefix.length);
      break;
    }
  }
  if (path.startsWith("uploads/")) {
    return "";
  }
  if (!path) return "";
  if (path.startsWith("skills/")) return path;
  return `skills/${path}`;
}

function shouldImportSandboxFile(file: SandboxFileInfo) {
  if (file.source === "uploads") return false;
  if (file.source === "outputs" || file.source === "workspace") return true;
  const short = file.path.replace(/^\/?mnt\/user-data\//, "");
  return IMPORT_SOURCE_PREFIXES.some((prefix) => short.startsWith(prefix));
}

function normalizeSandboxPath(path: string) {
  const normalized = path.replace(/\\/g, "/");
  return normalized.startsWith("/") ? normalized : `/${normalized}`;
}

const ARTIFACT_CONTENT_CACHE_LIMIT = 500;
/** Total bytes the artifact body cache may hold before evicting oldest-first. */
const ARTIFACT_CONTENT_CACHE_MAX_BYTES = 8 * 1024 * 1024;

/**
 * Text files larger than this are imported partially: pulling a multi-MB body
 * into the draft multiplies it across sessionStorage, React state and the
 * editor, and the quota failure used to drop the whole draft.
 */
export const MAX_IMPORT_TEXT_BYTES = 5 * 1024 * 1024;
/** Bytes kept for an oversized file (a readable prefix instead of the whole body). */
export const MAX_IMPORT_TEXT_KEEP_BYTES = 256 * 1024;

interface CachedArtifactContent {
  content: string;
  bytes: number;
  truncated: boolean;
}

const artifactContentCache = new Map<string, CachedArtifactContent>();
let artifactContentCacheBytes = 0;

/** Test helper: drop all cached artifact bodies. */
export function clearArtifactContentCache() {
  artifactContentCache.clear();
  artifactContentCacheBytes = 0;
}

function artifactContentCacheKey(
  threadId: string,
  sandboxPath: string,
  version?: number,
  size?: number,
) {
  // `modified_at` alone is not enough: rewriting a file in place can keep the
  // same mtime, and the stale body would be replayed into the draft forever.
  return `${threadId}|${normalizeSandboxPath(sandboxPath)}|${version ?? ""}|${size ?? ""}`;
}

function cacheArtifactContent(key: string, entry: CachedArtifactContent) {
  if (entry.bytes > ARTIFACT_CONTENT_CACHE_MAX_BYTES) return;
  const existing = artifactContentCache.get(key);
  if (existing) {
    artifactContentCacheBytes -= existing.bytes;
    artifactContentCache.delete(key);
  }
  artifactContentCache.set(key, entry);
  artifactContentCacheBytes += entry.bytes;
  while (
    artifactContentCacheBytes > ARTIFACT_CONTENT_CACHE_MAX_BYTES ||
    artifactContentCache.size > ARTIFACT_CONTENT_CACHE_LIMIT
  ) {
    const oldest = artifactContentCache.keys().next().value;
    if (oldest === undefined) break;
    const evicted = artifactContentCache.get(oldest);
    artifactContentCache.delete(oldest);
    artifactContentCacheBytes -= evicted?.bytes ?? 0;
  }
}

function utf8ByteLength(value: string) {
  return new TextEncoder().encode(value).length;
}

function truncateUtf8(value: string, maxBytes: number) {
  const bytes = new TextEncoder().encode(value);
  if (bytes.length <= maxBytes) return value;
  // Dropping the partial code point avoids a replacement char at the cut.
  return new TextDecoder()
    .decode(bytes.slice(0, maxBytes))
    .replace(/\uFFFD+$/, "");
}

interface ResolvedTextContent {
  content: string;
  truncated: boolean;
}

function boundImportedText(content: string): ResolvedTextContent {
  if (utf8ByteLength(content) <= MAX_IMPORT_TEXT_BYTES) {
    return { content, truncated: false };
  }
  return {
    content: truncateUtf8(content, MAX_IMPORT_TEXT_KEEP_BYTES),
    truncated: true,
  };
}

export type ImportSchedulerOptions = { replaceExisting?: boolean };

export type ImportScheduler<T> = (
  options?: ImportSchedulerOptions,
) => Promise<T>;

/**
 * Coalesce concurrent import triggers: while one pass is running, further
 * triggers only mark that one more pass is needed. The extra pass runs once
 * after the current one finishes, so bursts cannot fan out into parallel
 * full-tree scans.
 */
export function createImportScheduler<T>(
  run: (options: ImportSchedulerOptions) => Promise<T>,
): ImportScheduler<T> {
  let inFlight: Promise<T> | null = null;
  let pending: ImportSchedulerOptions | null = null;

  return (options = {}) => {
    pending = {
      replaceExisting:
        pending?.replaceExisting === true || options.replaceExisting === true,
    };
    if (inFlight) return inFlight;

    const promise = (async () => {
      let result!: T;
      while (pending) {
        const current = pending;
        pending = null;
        result = await run(current);
      }
      return result;
    })().finally(() => {
      inFlight = null;
    });
    inFlight = promise;
    return promise;
  };
}

export type RequestGate = {
  run<T>(task: () => Promise<T>): Promise<T>;
};

/**
 * Bounds artifact traffic even if several callers overlap: at most
 * `maxConcurrency` requests in flight and at most one start per
 * `minIntervalMs` (5 req/s at the default 200ms below).
 */
export function createRequestGate({
  maxConcurrency,
  minIntervalMs = 0,
}: {
  maxConcurrency: number;
  minIntervalMs?: number;
}): RequestGate {
  let active = 0;
  let nextStartAt = 0;
  let timer: ReturnType<typeof setTimeout> | null = null;
  const queue: Array<() => void> = [];

  const pump = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
    while (queue.length > 0 && active < maxConcurrency) {
      const wait = nextStartAt - Date.now();
      if (wait > 0) {
        timer = setTimeout(pump, wait);
        return;
      }
      const start = queue.shift();
      if (!start) return;
      nextStartAt = Date.now() + minIntervalMs;
      active += 1;
      start();
    }
  };

  return {
    run(task) {
      return new Promise((resolve, reject) => {
        queue.push(() => {
          void Promise.resolve()
            .then(task)
            .then(resolve, reject)
            .finally(() => {
              active -= 1;
              pump();
            });
        });
        pump();
      });
    },
  };
}

const ARTIFACT_REQUEST_GATE = createRequestGate({
  maxConcurrency: 3,
  minIntervalMs: 200,
});

async function mapWithConcurrency<T, R>(
  items: T[],
  limit: number,
  mapper: (item: T) => Promise<R>,
): Promise<R[]> {
  const results = new Array<R>(items.length);
  let nextIndex = 0;
  const workerCount = Math.max(1, Math.min(limit, items.length));
  await Promise.all(
    Array.from({ length: workerCount }, async () => {
      while (nextIndex < items.length) {
        const index = nextIndex;
        nextIndex += 1;
        const item = items[index];
        if (item === undefined) continue;
        results[index] = await mapper(item);
      }
    }),
  );
  return results;
}

function parseSandboxPathFromWriteArtifact(artifact: string): string | null {
  if (!isWriteFileArtifact(artifact)) return null;
  try {
    const url = new URL(artifact);
    return normalizeSandboxPath(decodeURIComponent(url.pathname));
  } catch {
    return null;
  }
}

function isBinaryArtifactPath(path: string) {
  const name = getFileName(path).toLowerCase();
  return BINARY_FILE_PATTERN.test(name);
}

function isTextArtifactPath(path: string) {
  if (isBinaryArtifactPath(path)) return false;
  const name = getFileName(path);
  return TEXT_FILE_PATTERN.test(name);
}

export function extractFileToolPathsFromMessages(messages: Message[]) {
  const paths = new Set<string>();
  for (const message of messages) {
    if (message.type !== "ai") continue;
    for (const toolCall of message.tool_calls ?? []) {
      if (toolCall.name !== "write_file" && toolCall.name !== "str_replace") {
        continue;
      }
      const path = toolCall.args?.path;
      if (typeof path === "string" && path.trim()) {
        paths.add(path.trim());
      }
    }
  }
  return [...paths];
}

export function collectThreadOutputSandboxPaths({
  messages,
  artifacts,
  sandboxFiles,
}: {
  messages: Message[];
  artifacts: string[];
  sandboxFiles: SandboxFileInfo[];
}) {
  const paths = new Set<string>();

  const maybeAdd = (filepath: string) => {
    if (isImportableSandboxPath(filepath)) {
      paths.add(filepath);
    }
  };

  for (const filepath of extractFileToolPathsFromMessages(messages)) {
    maybeAdd(filepath);
  }

  for (const message of messages) {
    for (const filepath of extractPresentFilesFromMessage(message)) {
      maybeAdd(filepath);
    }
  }

  for (const artifact of artifacts) {
    if (isWriteFileArtifact(artifact)) {
      const sandboxPath = parseSandboxPathFromWriteArtifact(artifact);
      if (sandboxPath) maybeAdd(sandboxPath);
      continue;
    }
    maybeAdd(artifact);
  }

  for (const file of sandboxFiles) {
    if (shouldImportSandboxFile(file)) {
      maybeAdd(file.path);
    }
  }

  return [...paths];
}

async function fetchArtifactBinaryFile(
  sandboxPath: string,
  threadId: string,
  workspacePath: string,
): Promise<SkillLocalBinaryFile | null> {
  try {
    return await ARTIFACT_REQUEST_GATE.run(async () => {
      const response = await fetch(
        urlOfArtifact({ filepath: sandboxPath, threadId, download: true }),
      );
      if (!response.ok) return null;
      const blob = await response.blob();
      const name = getFileName(workspacePath) || getFileName(sandboxPath);
      return {
        path: workspacePath,
        file: new File([blob], name, {
          type: blob.type || "application/octet-stream",
        }),
      };
    });
  } catch {
    return null;
  }
}

async function resolveTextContent({
  sandboxPath,
  threadId,
  messages,
  artifacts,
  version,
  size,
}: {
  sandboxPath: string;
  threadId: string;
  messages: Message[];
  artifacts: string[];
  version?: number;
  size?: number;
}): Promise<ResolvedTextContent | null> {
  for (const artifact of artifacts) {
    if (!isWriteFileArtifact(artifact)) continue;
    const artifactPath = parseSandboxPathFromWriteArtifact(artifact);
    if (
      artifactPath !== normalizeSandboxPath(sandboxPath) &&
      artifactPath !== sandboxPath
    ) {
      continue;
    }
    const draft = buildWriteFileDraftContent({ filepath: artifact, messages });
    if (draft !== undefined) return boundImportedText(draft);
  }

  const cacheKey = artifactContentCacheKey(
    threadId,
    sandboxPath,
    version,
    size,
  );
  const cached = artifactContentCache.get(cacheKey);
  if (cached !== undefined) {
    return { content: cached.content, truncated: cached.truncated };
  }

  try {
    const { content } = await ARTIFACT_REQUEST_GATE.run(() =>
      loadArtifactContent({
        filepath: sandboxPath,
        threadId,
      }),
    );
    const bounded = boundImportedText(content);
    cacheArtifactContent(cacheKey, {
      content: bounded.content,
      bytes: utf8ByteLength(bounded.content),
      truncated: bounded.truncated,
    });
    return bounded;
  } catch {
    return null;
  }
}

export async function importThreadOutputsIntoDraft({
  threadId,
  messages,
  artifacts,
  draft,
  binaries,
  options = {},
}: {
  threadId: string;
  messages: Message[];
  artifacts: string[];
  draft: SkillLocalDraft;
  binaries: SkillLocalBinaryFile[];
  options?: {
    replaceExisting?: boolean;
    /**
     * Workspace paths owned by the local editor (dirty tabs plus everything the
     * user has edited or saved). They are skipped so a thread update can never
     * overwrite local work.
     */
    preservePaths?: Set<string>;
  };
}): Promise<{
  draft: SkillLocalDraft;
  binaries: SkillLocalBinaryFile[];
  importedPaths: string[];
  /** Imported paths that exceeded {@link MAX_IMPORT_TEXT_BYTES} and were cut. */
  truncatedPaths: string[];
  didScrub: boolean;
}> {
  const replaceExisting = options.replaceExisting ?? false;
  const preservePaths = options.preservePaths ?? new Set<string>();
  const sandboxResponse = await fetchSandboxFiles(threadId);
  const sandboxPaths = collectThreadOutputSandboxPaths({
    messages,
    artifacts,
    sandboxFiles: sandboxResponse.files,
  });

  const scrubbedDraft = scrubPollutedMountPathsFromDraft(draft);
  const didScrub =
    scrubbedDraft.directories.length !== draft.directories.length ||
    Object.keys(scrubbedDraft.files).length !== Object.keys(draft.files).length;
  let nextDraft = scrubbedDraft;
  const nextBinaries = new Map(
    binaries
      .filter((entry) => !isPollutedMountDraftPath(entry.path))
      .map((entry) => [entry.path, entry]),
  );
  const importedPaths: string[] = [];
  const truncatedPaths: string[] = [];
  const sandboxVersions = new Map<string, number>();
  const sandboxSizes = new Map<string, number>();
  for (const file of sandboxResponse.files) {
    const key = normalizeSandboxPath(file.path);
    sandboxVersions.set(key, file.modified_at);
    if (typeof file.size === "number") {
      sandboxSizes.set(key, file.size);
    }
  }
  const textTasks: Array<{
    sandboxPath: string;
    workspacePath: string;
    version?: number;
    size?: number;
  }> = [];

  for (const sandboxPath of sandboxPaths) {
    if (!isImportableSandboxPath(sandboxPath)) continue;
    const workspacePath = sandboxPathToWorkspacePath(sandboxPath);
    if (!workspacePath) continue;

    if (preservePaths.has(workspacePath)) continue;

    if (isBinaryArtifactPath(sandboxPath)) {
      if (!replaceExisting && nextBinaries.has(workspacePath)) continue;
      const binary = await fetchArtifactBinaryFile(
        sandboxPath,
        threadId,
        workspacePath,
      );
      if (!binary) continue;
      nextBinaries.set(workspacePath, binary);
      importedPaths.push(workspacePath);
      continue;
    }

    if (!isTextArtifactPath(sandboxPath)) continue;
    if (!replaceExisting && workspacePath in nextDraft.files) continue;

    textTasks.push({
      sandboxPath,
      workspacePath,
      version: sandboxVersions.get(normalizeSandboxPath(sandboxPath)),
      size: sandboxSizes.get(normalizeSandboxPath(sandboxPath)),
    });
  }

  const textResults = await mapWithConcurrency(textTasks, 3, async (task) => ({
    ...task,
    resolved: await resolveTextContent({
      sandboxPath: task.sandboxPath,
      threadId,
      messages,
      artifacts,
      version: task.version,
      size: task.size,
    }),
  }));

  for (const result of textResults) {
    if (result.resolved === null) continue;
    // A cached pass re-reads the same body; skip no-op state updates.
    if (nextDraft.files[result.workspacePath] === result.resolved.content) {
      continue;
    }
    nextDraft = addLocalFile(
      nextDraft,
      result.workspacePath,
      result.resolved.content,
    );
    importedPaths.push(result.workspacePath);
    if (result.resolved.truncated) {
      truncatedPaths.push(result.workspacePath);
    }
  }

  return {
    draft: nextDraft,
    binaries: [...nextBinaries.values()],
    importedPaths,
    truncatedPaths,
    didScrub,
  };
}
