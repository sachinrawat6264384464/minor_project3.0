import { create } from "zustand";
import { apiRequest } from "@/lib/api";
import { getDiscoveryStorageKey, notifyWorkspaceUpdated } from "@/lib/workspaceSession";
import { useWorkspaceStore } from "@/lib/workspaceStore";

export type DeleteTargetKind = "paper" | "upload";

export interface QueuedDeleteItem {
  id: string;
  projectId: string;
  kind: DeleteTargetKind;
  targetId: string;
  title: string;
  enqueuedAt: string;
}

export interface ProjectDeleteQueueState {
  activeItem: QueuedDeleteItem | null;
  queue: QueuedDeleteItem[];
  completedCount: number;
  error: string | null;
  lastDeletedMessage: string | null;
}

const DEFAULT_DELETE_STATE: ProjectDeleteQueueState = {
  activeItem: null,
  queue: [],
  completedCount: 0,
  error: null,
  lastDeletedMessage: null,
};

interface DeleteQueueStore {
  byProject: Record<string, ProjectDeleteQueueState>;
  enqueueDelete: (projectId: string, kind: DeleteTargetKind, targetId: string, title: string) => void;
  clearNotice: (projectId: string) => void;
  _processNext: (projectId: string) => Promise<void>;
}

export const useDeleteQueueStore = create<DeleteQueueStore>((set, get) => ({
  byProject: {},

  clearNotice: (projectId: string) => {
    const curr = get().byProject[projectId];
    if (!curr) return;
    set((state) => ({
      byProject: {
        ...state.byProject,
        [projectId]: {
          ...curr,
          error: null,
          lastDeletedMessage: null,
        },
      },
    }));
  },

  enqueueDelete: (projectId: string, kind: DeleteTargetKind, targetId: string, title: string) => {
    if (!projectId || !targetId) return;
    const curr = get().byProject[projectId] || { ...DEFAULT_DELETE_STATE };

    // Prevent duplicate queuing for the same item if already running or waiting
    const alreadyActive = curr.activeItem?.targetId === targetId && curr.activeItem?.kind === kind;
    const alreadyQueued = curr.queue.some((q) => q.targetId === targetId && q.kind === kind);
    if (alreadyActive || alreadyQueued) return;

    const item: QueuedDeleteItem = {
      id: `del-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      projectId,
      kind,
      targetId,
      title,
      enqueuedAt: new Date().toISOString(),
    };

    const nextQueue = [...curr.queue, item];
    set((state) => ({
      byProject: {
        ...state.byProject,
        [projectId]: {
          ...curr,
          queue: nextQueue,
          error: null,
        },
      },
    }));

    if (!curr.activeItem) {
      void get()._processNext(projectId);
    }
  },

  _processNext: async (projectId: string) => {
    const curr = get().byProject[projectId];
    if (!curr) return;
    if (curr.activeItem) return;

    if (curr.queue.length === 0) {
      // Queue drained cleanly: sync workspace project metadata once
      void useWorkspaceStore.getState().fetchProjects(projectId, true);
      notifyWorkspaceUpdated(projectId);
      return;
    }

    // Strict FIFO pop from front of queue
    const [nextItem, ...remaining] = curr.queue;
    set((state) => ({
      byProject: {
        ...state.byProject,
        [projectId]: {
          ...(state.byProject[projectId] || DEFAULT_DELETE_STATE),
          activeItem: nextItem,
          queue: remaining,
          error: null,
        },
      },
    }));

    try {
      const endpoint =
        nextItem.kind === "upload"
          ? `/papers/uploads/${nextItem.targetId}`
          : `/papers/${nextItem.targetId}`;
      await apiRequest(endpoint, { method: "DELETE" });

      if (nextItem.kind === "paper" && typeof window !== "undefined") {
        try {
          sessionStorage.removeItem(getDiscoveryStorageKey(projectId));
        } catch {
          // ignore storage errors
        }
      }

      if (typeof window !== "undefined") {
        window.dispatchEvent(
          new CustomEvent("researchlens:item-deleted", {
            detail: {
              projectId,
              kind: nextItem.kind,
              targetId: nextItem.targetId,
              title: nextItem.title,
            },
          })
        );
      }

      const latest = get().byProject[projectId] || DEFAULT_DELETE_STATE;
      set((state) => ({
        byProject: {
          ...state.byProject,
          [projectId]: {
            ...latest,
            activeItem: null,
            completedCount: latest.completedCount + 1,
            lastDeletedMessage: `"${nextItem.title}" deleted cleanly from workspace and vector database.`,
          },
        },
      }));

      // Keep sidebar/header paper counts updated after each completed deletion
      void useWorkspaceStore.getState().fetchProjects(projectId, true);
      notifyWorkspaceUpdated(projectId);
    } catch (err: any) {
      const latest = get().byProject[projectId] || DEFAULT_DELETE_STATE;
      set((state) => ({
        byProject: {
          ...state.byProject,
          [projectId]: {
            ...latest,
            activeItem: null,
            error: `Failed to delete "${nextItem.title}": ${err?.message || err}`,
          },
        },
      }));
    }

    // Continue strictly FIFO to the next queued item
    const after = get().byProject[projectId];
    if (after && after.queue.length > 0) {
      await get()._processNext(projectId);
    } else if (after) {
      set((state) => ({
        byProject: {
          ...state.byProject,
          [projectId]: {
            ...(state.byProject[projectId] || DEFAULT_DELETE_STATE),
            completedCount: 0,
          },
        },
      }));
    }
  },
}));
