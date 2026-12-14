import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { fetchSandboxFiles } from "./api";

// The sandbox file list only changes after a run finishes or a file is
// uploaded, and both paths invalidate this key explicitly. A long staleTime
// keeps incidental re-renders/mounts from turning into request storms.
const SANDBOX_FILES_STALE_TIME_MS = 60_000;

export function sandboxFilesQueryKey(threadId: string) {
  return ["sandbox-files", threadId] as const;
}

function isPageVisible() {
  return typeof document === "undefined"
    ? true
    : document.visibilityState === "visible";
}

function usePageVisible() {
  const [pageVisible, setPageVisible] = useState(isPageVisible);

  useEffect(() => {
    if (typeof document === "undefined") return;
    const handleVisibilityChange = () => {
      setPageVisible(isPageVisible());
    };
    // Sync once in case visibility changed between render and effect.
    handleVisibilityChange();
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, []);

  return pageVisible;
}

export function useSandboxFiles(threadId: string, enabled = true) {
  const pageVisible = usePageVisible();

  return useQuery({
    queryKey: sandboxFilesQueryKey(threadId),
    queryFn: () => fetchSandboxFiles(threadId),
    // Only fetch while the file panel is open and the page is in the
    // foreground. No interval is configured, so a background tab makes no
    // requests at all.
    enabled: enabled && pageVisible && Boolean(threadId),
    staleTime: SANDBOX_FILES_STALE_TIME_MS,
    refetchOnWindowFocus: false,
    retry: false,
  });
}
