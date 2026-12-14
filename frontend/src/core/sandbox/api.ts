import { fetch } from "../api/fetcher";
import { getBackendBaseURL } from "../config";

export interface SandboxFileInfo {
  path: string;
  name: string;
  size: number;
  modified_at: number;
  source: "workspace" | "uploads" | "outputs" | "user-data" | string;
  extension?: string;
  mime_type?: string | null;
}

export interface SandboxFilesResponse {
  files: SandboxFileInfo[];
  count: number;
  truncated?: boolean;
}

async function readErrorDetail(
  response: Response,
  fallback: string,
): Promise<string> {
  const error = await response.json().catch(() => ({ detail: fallback }));
  return error.detail ?? fallback;
}

// In-flight requests per thread. Shared by the React Query hook and the
// skill-import path so concurrent callers collapse into one HTTP request.
// Entries are removed as soon as the request settles, so a later call always
// sees fresh data (new files are not hidden behind a stale completed result).
const inFlightSandboxFileRequests = new Map<
  string,
  Promise<SandboxFilesResponse>
>();

export function fetchSandboxFiles(
  threadId: string,
): Promise<SandboxFilesResponse> {
  const existing = inFlightSandboxFileRequests.get(threadId);
  if (existing) {
    return existing;
  }
  const request = listSandboxFiles(threadId);
  inFlightSandboxFileRequests.set(threadId, request);
  const clear = () => {
    if (inFlightSandboxFileRequests.get(threadId) === request) {
      inFlightSandboxFileRequests.delete(threadId);
    }
  };
  request.then(clear, clear);
  return request;
}

export async function listSandboxFiles(
  threadId: string,
): Promise<SandboxFilesResponse> {
  const response = await fetch(
    `${getBackendBaseURL()}/api/threads/${threadId}/sandbox/files`,
  );

  if (!response.ok) {
    if (response.status === 403 || response.status === 404) {
      return { files: [], count: 0 };
    }
    throw new Error(
      await readErrorDetail(response, "Failed to list sandbox files"),
    );
  }

  return response.json();
}
