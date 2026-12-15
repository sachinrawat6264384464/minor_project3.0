import { create } from "zustand";
import { API_BASE_URL, ApiError, apiRequest } from "@/lib/api";
import { Message } from "@/types";

function getTokenScope(): string {
  if (typeof window === "undefined") return "anon";
  const token = localStorage.getItem("token") || "anon";
  return token.slice(-12);
}

export const WELCOME_MESSAGE: Message = {
  id: "m-welcome",
  conversation_id: "welcome",
  role: "assistant",
  content:
    "Hello! I am your AI Research Assistant. Ask any academic question across your saved papers and I will answer with verifiable page citations.",
  citations: [],
  created_at: new Date().toISOString(),
};

export interface QueuedPrompt {
  id: string;
  text: string;
  strategy: "hybrid" | "dense" | "bm25";
  createdAt: string;
}

export interface ProjectChatState {
  conversationId: string | null;
  messages: Message[];
  queue: QueuedPrompt[];
  isProcessing: boolean;
  activePrompt: string | null;
  apiError: string | null;
  historyLoaded: boolean;
}

const DEFAULT_PROJECT_CHAT: ProjectChatState = {
  conversationId: null,
  messages: [WELCOME_MESSAGE],
  queue: [],
  isProcessing: false,
  activePrompt: null,
  apiError: null,
  historyLoaded: false,
};

const abortControllers: Record<string, AbortController> = {};

function getChatCacheKey(projectId: string): string {
  return `researchlens_chat_cache:${getTokenScope()}:${projectId}`;
}

function persistProjectChat(projectId: string, state: ProjectChatState) {
  if (typeof window === "undefined" || !projectId) return;
  try {
    sessionStorage.setItem(
      getChatCacheKey(projectId),
      JSON.stringify({
        conversationId: state.conversationId,
        messages: state.messages,
        queue: state.queue,
      })
    );
  } catch {
    // ignore storage quota errors
  }
}

function loadCachedProjectChat(projectId: string): Partial<ProjectChatState> | null {
  if (typeof window === "undefined" || !projectId) return null;
  try {
    const raw = sessionStorage.getItem(getChatCacheKey(projectId));
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return {
      conversationId: typeof parsed.conversationId === "string" ? parsed.conversationId : null,
      messages: Array.isArray(parsed.messages) && parsed.messages.length > 0 ? parsed.messages : [WELCOME_MESSAGE],
      queue: Array.isArray(parsed.queue) ? parsed.queue : [],
    };
  } catch {
    return null;
  }
}

interface ChatQueueStore {
  byProject: Record<string, ProjectChatState>;
  ensureProjectLoaded: (projectId: string) => Promise<void>;
  enqueueMessage: (
    projectId: string,
    text: string,
    strategy: "hybrid" | "dense" | "bm25",
    interruptAndRunNow?: boolean
  ) => void;
  stopCurrentGeneration: (projectId: string, clearQueue?: boolean) => void;
  prioritizeAndRunQueuedItem: (projectId: string, queueId: string) => void;
  removeQueuedItem: (projectId: string, queueId: string) => void;
  clearHistory: (projectId: string) => Promise<void>;
  _processNextInQueue: (projectId: string) => Promise<void>;
}

export const useChatQueueStore = create<ChatQueueStore>((set, get) => ({
  byProject: {},

  ensureProjectLoaded: async (projectId: string) => {
    if (!projectId) return;

    const existing = get().byProject[projectId];
    if (!existing) {
      const cached = loadCachedProjectChat(projectId);
      set((state) => ({
        byProject: {
          ...state.byProject,
          [projectId]: {
            ...DEFAULT_PROJECT_CHAT,
            ...(cached || {}),
            isProcessing: false,
            activePrompt: null,
          },
        },
      }));
    }

    // If a request is actively running in background, keep live in-memory messages intact
    const curr = get().byProject[projectId];
    if (curr?.isProcessing) return;

    try {
      const data = await apiRequest<{ conversation_id: string | null; messages: Message[] }>(
        `/chat/project/${projectId}/history`
      );
      set((state) => {
        const latest = state.byProject[projectId] || DEFAULT_PROJECT_CHAT;
        if (latest.isProcessing) {
          return state;
        }
        const mergedMessages =
          data.messages && data.messages.length > 0 ? data.messages : latest.messages;
        const nextState: ProjectChatState = {
          ...latest,
          conversationId: data.conversation_id || latest.conversationId,
          messages: mergedMessages.length > 0 ? mergedMessages : [WELCOME_MESSAGE],
          historyLoaded: true,
        };
        persistProjectChat(projectId, nextState);
        return {
          byProject: {
            ...state.byProject,
            [projectId]: nextState,
          },
        };
      });
    } catch {
      // Preserve cached messages if backend check fails temporarily
    }
  },

  enqueueMessage: (projectId, rawText, strategy, interruptAndRunNow = false) => {
    const text = rawText.trim();
    if (!projectId || !text) return;

    const item: QueuedPrompt = {
      id: `q-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      text,
      strategy,
      createdAt: new Date().toISOString(),
    };

    const current = get().byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };

    if (interruptAndRunNow && current.isProcessing) {
      // Abort current in-flight request and push this prompt to the front of queue
      const controller = abortControllers[projectId];
      if (controller) {
        controller.abort();
      }
      set((state) => {
        const proj = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
        const nextProj: ProjectChatState = {
          ...proj,
          queue: [item, ...proj.queue],
          apiError: null,
        };
        persistProjectChat(projectId, nextProj);
        return { byProject: { ...state.byProject, [projectId]: nextProj } };
      });
      return;
    }

    set((state) => {
      const proj = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
      const nextProj: ProjectChatState = {
        ...proj,
        queue: [...proj.queue, item],
        apiError: null,
      };
      persistProjectChat(projectId, nextProj);
      return { byProject: { ...state.byProject, [projectId]: nextProj } };
    });

    if (!current.isProcessing) {
      void get()._processNextInQueue(projectId);
    }
  },

  stopCurrentGeneration: (projectId, clearQueue = false) => {
    const controller = abortControllers[projectId];
    if (controller) {
      controller.abort();
      delete abortControllers[projectId];
    }
    set((state) => {
      const proj = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
      const nextProj: ProjectChatState = {
        ...proj,
        isProcessing: false,
        activePrompt: null,
        queue: clearQueue ? [] : proj.queue,
      };
      persistProjectChat(projectId, nextProj);
      return { byProject: { ...state.byProject, [projectId]: nextProj } };
    });
  },

  prioritizeAndRunQueuedItem: (projectId, queueId) => {
    const proj = get().byProject[projectId];
    if (!proj) return;
    const target = proj.queue.find((q) => q.id === queueId);
    if (!target) return;
    const remaining = proj.queue.filter((q) => q.id !== queueId);

    set((state) => {
      const curr = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
      const nextProj: ProjectChatState = {
        ...curr,
        queue: [target, ...remaining],
      };
      persistProjectChat(projectId, nextProj);
      return { byProject: { ...state.byProject, [projectId]: nextProj } };
    });

    if (proj.isProcessing) {
      const controller = abortControllers[projectId];
      if (controller) controller.abort();
    } else {
      void get()._processNextInQueue(projectId);
    }
  },

  removeQueuedItem: (projectId, queueId) => {
    set((state) => {
      const curr = state.byProject[projectId];
      if (!curr) return state;
      const nextProj: ProjectChatState = {
        ...curr,
        queue: curr.queue.filter((q) => q.id !== queueId),
      };
      persistProjectChat(projectId, nextProj);
      return { byProject: { ...state.byProject, [projectId]: nextProj } };
    });
  },

  clearHistory: async (projectId) => {
    const controller = abortControllers[projectId];
    if (controller) {
      controller.abort();
      delete abortControllers[projectId];
    }
    await apiRequest(`/chat/project/${projectId}/history`, { method: "DELETE" });
    set((state) => {
      const nextProj: ProjectChatState = {
        ...DEFAULT_PROJECT_CHAT,
        messages: [WELCOME_MESSAGE],
        historyLoaded: true,
      };
      persistProjectChat(projectId, nextProj);
      return { byProject: { ...state.byProject, [projectId]: nextProj } };
    });
  },

  _processNextInQueue: async (projectId: string) => {
    const currentProj = get().byProject[projectId];
    if (!currentProj || currentProj.isProcessing || currentProj.queue.length === 0) {
      return;
    }

    const [nextItem, ...restQueue] = currentProj.queue;
    const userMsgObj: Message = {
      id: `user-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      conversation_id: currentProj.conversationId || "pending",
      role: "user",
      content: nextItem.text,
      citations: [],
      created_at: nextItem.createdAt,
    };

    const controller = new AbortController();
    abortControllers[projectId] = controller;

    set((state) => {
      const proj = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
      const nextProj: ProjectChatState = {
        ...proj,
        messages: [...proj.messages, userMsgObj],
        queue: restQueue,
        isProcessing: true,
        activePrompt: nextItem.text,
        apiError: null,
      };
      persistProjectChat(projectId, nextProj);
      return { byProject: { ...state.byProject, [projectId]: nextProj } };
    });

    try {
      const token = typeof window !== "undefined" ? localStorage.getItem("token") : null;
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        "ngrok-skip-browser-warning": "true",
      };
      if (token) headers["Authorization"] = `Bearer ${token}`;

      const latestProj = get().byProject[projectId];
      const response = await fetch(`${API_BASE_URL}/chat`, {
        method: "POST",
        headers,
        signal: controller.signal,
        body: JSON.stringify({
          project_id: projectId,
          conversation_id: latestProj?.conversationId || null,
          message: nextItem.text,
          strategy: nextItem.strategy,
        }),
      });

      if (!response.ok) {
        const errBody = await response.json().catch(() => ({}));
        const msg =
          typeof errBody?.detail === "string"
            ? errBody.detail
            : errBody?.message || `API Request failed with status ${response.status}`;
        throw new ApiError(msg, response.status);
      }

      const resp: Message = await response.json();
      set((state) => {
        const proj = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
        const nextProj: ProjectChatState = {
          ...proj,
          conversationId: resp.conversation_id || proj.conversationId,
          messages: [...proj.messages, resp],
          isProcessing: false,
          activePrompt: null,
        };
        persistProjectChat(projectId, nextProj);
        return { byProject: { ...state.byProject, [projectId]: nextProj } };
      });
    } catch (err: any) {
      const isAbort = err?.name === "AbortError";
      set((state) => {
        const proj = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
        const stoppedOrErrorBubble: Message = {
          id: `${isAbort ? "stopped" : "error"}-${Date.now()}`,
          conversation_id: proj.conversationId || "c1",
          role: "assistant",
          content: isAbort
            ? "*Generation stopped by user before completion.*"
            : `Error: ${err?.message || "Failed to retrieve grounded response from backend API."}`,
          citations: [],
          created_at: new Date().toISOString(),
        };
        const nextProj: ProjectChatState = {
          ...proj,
          messages: [...proj.messages, stoppedOrErrorBubble],
          isProcessing: false,
          activePrompt: null,
          apiError: isAbort ? null : err?.message || "Failed to retrieve response.",
        };
        persistProjectChat(projectId, nextProj);
        return { byProject: { ...state.byProject, [projectId]: nextProj } };
      });
    } finally {
      if (abortControllers[projectId] === controller) {
        delete abortControllers[projectId];
      }
      // Automatically process the next queued prompt if any remain
      const after = get().byProject[projectId];
      if (after && after.queue.length > 0 && !after.isProcessing) {
        void get()._processNextInQueue(projectId);
      }
    }
  },
}));
