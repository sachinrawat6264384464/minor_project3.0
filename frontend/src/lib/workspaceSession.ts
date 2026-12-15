export function getTokenScope(): string {
  if (typeof window === "undefined") return "anon";
  const token = localStorage.getItem("token") || "anon";
  return token.slice(-12);
}

export function getActiveWorkspaceStorageKey(): string {
  return `researchlens_active_project:${getTokenScope()}`;
}

export function getActiveWorkspaceId(): string {
  if (typeof window === "undefined") return "";
  try {
    return sessionStorage.getItem(getActiveWorkspaceStorageKey()) || "";
  } catch {
    return "";
  }
}

export function setActiveWorkspaceId(projectId: string, notify = false): void {
  if (typeof window === "undefined") return;
  try {
    if (projectId) {
      sessionStorage.setItem(getActiveWorkspaceStorageKey(), projectId);
    } else {
      sessionStorage.removeItem(getActiveWorkspaceStorageKey());
    }
  } catch {
    // ignore storage errors
  }
  if (notify) {
    window.dispatchEvent(new CustomEvent("researchlens:workspace-updated", { detail: { projectId } }));
  }
}

export function getDiscoveryStorageKey(projectId: string): string {
  return `researchlens_discovery_state:${getTokenScope()}:${projectId || "none"}`;
}
