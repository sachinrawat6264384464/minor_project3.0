export function notifyWorkspaceUpdated(projectId = ""): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent("researchlens:workspace-updated", { detail: { projectId } }));
}

export function getActiveWorkspaceId(): string {
  return "";
}

export function setActiveWorkspaceId(projectId: string, notify = false): void {
  if (notify) {
    notifyWorkspaceUpdated(projectId);
  }
}

export function getDiscoveryStorageKey(projectId: string): string {
  return `discovery:${projectId || "none"}`;
}
