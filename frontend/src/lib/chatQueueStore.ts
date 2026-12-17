import { create } from "zustand";
import { API_BASE_URL, ApiError, apiRequest } from "@/lib/api";
import { ConversationSummary, Message } from "@/types";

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
  conversationTitle: string;
  isPinned: boolean;
  isArchived: boolean;
  isLocked: boolean;
  conversations: ConversationSummary[];
  archivedConversations: ConversationSummary[];
  messages: Message[];
  queue: QueuedPrompt[];
  isProcessing: boolean;
  activePrompt: string | null;
  apiError: string | null;
  historyLoaded: boolean;
}

const DEFAULT_PROJECT_CHAT: ProjectChatState = {
  conversationId: null,
  conversationTitle: "New Chat",
  isPinned: false,
  isArchived: false,
  isLocked: false,
  conversations: [],
  archivedConversations: [],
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
  const payload = {
    conversationId: state.conversationId,
    conversationTitle: state.conversationTitle,
    isPinned: state.isPinned,
    isArchived: state.isArchived,
    isLocked: state.isLocked,
    messages: state.messages,
    queue: state.queue,
  };
  try {
    sessionStorage.setItem(getChatCacheKey(projectId), JSON.stringify(payload));
  } catch {
    // Retry without heavy base64 figure blobs if sessionStorage quota is tight;
    // DB history endpoint still returns full figures on hard reload.
    try {
      const compactMessages = state.messages.map((m) => ({
        ...m,
        figures: (m.figures || []).map((fg) => ({ ...fg, image_data_url: null })),
      }));
      sessionStorage.setItem(
        getChatCacheKey(projectId),
        JSON.stringify({ ...payload, messages: compactMessages })
      );
    } catch {
      // ignore storage quota errors
    }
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
      conversationTitle: typeof parsed.conversationTitle === "string" ? parsed.conversationTitle : "New Chat",
      isPinned: Boolean(parsed.isPinned),
      isArchived: Boolean(parsed.isArchived),
      isLocked: Boolean(parsed.isLocked),
      messages: Array.isArray(parsed.messages) && parsed.messages.length > 0 ? parsed.messages : [WELCOME_MESSAGE],
      queue: Array.isArray(parsed.queue) ? parsed.queue : [],
    };
  } catch {
    return null;
  }
}

interface ChatQueueStore {
  byProject: Record<string, ProjectChatState>;
  ensureProjectLoaded: (projectId: string, preferredConversationId?: string | null) => Promise<void>;
  refreshConversations: (projectId: string) => Promise<void>;
  startNewChat: (projectId: string) => void;
  selectConversation: (projectId: string, conversationId: string) => Promise<void>;
  updateConversationMeta: (
    projectId: string,
    conversationId: string,
    patch: {
      title?: string;
      is_pinned?: boolean;
      is_archived?: boolean;
      is_locked?: boolean;
      target_project_id?: string;
    }
  ) => Promise<ConversationSummary | null>;
  deleteConversation: (projectId: string, conversationId: string) => Promise<void>;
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

  refreshConversations: async (projectId: string) => {
    if (!projectId) return;
    try {
      const [activeList, archivedList] = await Promise.all([
        apiRequest<ConversationSummary[]>(`/chat/project/${projectId}/conversations?include_archived=false`),
        apiRequest<ConversationSummary[]>(`/chat/project/${projectId}/conversations?include_archived=true`),
      ]);
      set((state) => {
        const curr = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
        const activeMatch = activeList.find((c) => c.id === curr.conversationId) ||
          archivedList.find((c) => c.id === curr.conversationId);
        return {
          byProject: {
            ...state.byProject,
            [projectId]: {
              ...curr,
              conversations: activeList || [],
              archivedConversations: archivedList || [],
              ...(activeMatch
                ? {
                    conversationTitle: activeMatch.title,
                    isPinned: activeMatch.is_pinned,
                    isArchived: activeMatch.is_archived,
                    isLocked: activeMatch.is_locked,
                  }
                : {}),
            },
          },
        };
      });
    } catch {
      // ignore transient refresh failure
    }
  },

  ensureProjectLoaded: async (projectId: string, preferredConversationId?: string | null) => {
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

    const curr = get().byProject[projectId];
    if (curr?.isProcessing) return;

    try {
      const targetConvId = preferredConversationId || curr?.conversationId || null;
      const historyUrl = targetConvId
        ? `/chat/project/${projectId}/history?conversation_id=${encodeURIComponent(targetConvId)}`
        : `/chat/project/${projectId}/history`;

      const [data, activeList, archivedList] = await Promise.all([
        apiRequest<{
          conversation_id: string | null;
          title?: string;
          is_pinned?: boolean;
          is_archived?: boolean;
          is_locked?: boolean;
          messages: Message[];
        }>(historyUrl),
        apiRequest<ConversationSummary[]>(`/chat/project/${projectId}/conversations?include_archived=false`).catch(() => []),
        apiRequest<ConversationSummary[]>(`/chat/project/${projectId}/conversations?include_archived=true`).catch(() => []),
      ]);

      set((state) => {
        const latest = state.byProject[projectId] || DEFAULT_PROJECT_CHAT;
        if (latest.isProcessing) {
          return state;
        }
        const mergedMessages =
          data.messages && data.messages.length > 0 ? data.messages : [WELCOME_MESSAGE];
        const nextState: ProjectChatState = {
          ...latest,
          conversationId: data.conversation_id || null,
          conversationTitle: data.title || "New Chat",
          isPinned: Boolean(data.is_pinned),
          isArchived: Boolean(data.is_archived),
          isLocked: Boolean(data.is_locked),
          conversations: activeList || [],
          archivedConversations: archivedList || [],
          messages: mergedMessages,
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
      set((state) => ({
        byProject: {
          ...state.byProject,
          [projectId]: {
            ...(state.byProject[projectId] || DEFAULT_PROJECT_CHAT),
            historyLoaded: true,
          },
        },
      }));
    }
  },

  startNewChat: (projectId: string) => {
    const controller = abortControllers[projectId];
    if (controller) {
      controller.abort();
      delete abortControllers[projectId];
    }
    set((state) => {
      const curr = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
      const nextState: ProjectChatState = {
        ...curr,
        conversationId: null,
        conversationTitle: "New Chat",
        isPinned: false,
        isArchived: false,
        isLocked: false,
        messages: [WELCOME_MESSAGE],
        queue: [],
        isProcessing: false,
        activePrompt: null,
        apiError: null,
        historyLoaded: true,
      };
      persistProjectChat(projectId, nextState);
      return { byProject: { ...state.byProject, [projectId]: nextState } };
    });
  },

  selectConversation: async (projectId: string, conversationId: string) => {
    if (!projectId || !conversationId) return;
    const data = await apiRequest<{
      conversation_id: string | null;
      title?: string;
      is_pinned?: boolean;
      is_archived?: boolean;
      is_locked?: boolean;
      messages: Message[];
    }>(`/chat/project/${projectId}/history?conversation_id=${encodeURIComponent(conversationId)}`);

    set((state) => {
      const curr = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
      const nextState: ProjectChatState = {
        ...curr,
        conversationId: data.conversation_id,
        conversationTitle: data.title || "Research Conversation",
        isPinned: Boolean(data.is_pinned),
        isArchived: Boolean(data.is_archived),
        isLocked: Boolean(data.is_locked),
        messages: data.messages && data.messages.length > 0 ? data.messages : [WELCOME_MESSAGE],
        apiError: null,
        historyLoaded: true,
      };
      persistProjectChat(projectId, nextState);
      return { byProject: { ...state.byProject, [projectId]: nextState } };
    });
  },

  updateConversationMeta: async (projectId, conversationId, patch) => {
    const updated = await apiRequest<ConversationSummary>(`/chat/conversations/${conversationId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
    if (patch.target_project_id && patch.target_project_id !== projectId) {
      set((state) => {
        const curr = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
        const remaining = curr.conversations.filter((c) => c.id !== conversationId);
        const switchedAway = curr.conversationId === conversationId;
        const nextState: ProjectChatState = {
          ...curr,
          conversations: remaining,
          ...(switchedAway
            ? {
                conversationId: remaining[0]?.id || null,
                conversationTitle: remaining[0]?.title || "New Chat",
                messages: [WELCOME_MESSAGE],
              }
            : {}),
        };
        persistProjectChat(projectId, nextState);
        return { byProject: { ...state.byProject, [projectId]: nextState } };
      });
      await get().ensureProjectLoaded(projectId);
      return updated;
    }

    set((state) => {
      const curr = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
      const isActive = curr.conversationId === conversationId;
      const nextState: ProjectChatState = {
        ...curr,
        ...(isActive
          ? {
              conversationTitle: updated.title,
              isPinned: updated.is_pinned,
              isArchived: updated.is_archived,
              isLocked: updated.is_locked,
            }
          : {}),
      };
      return { byProject: { ...state.byProject, [projectId]: nextState } };
    });
    await get().refreshConversations(projectId);
    return updated;
  },

  deleteConversation: async (projectId, conversationId) => {
    await apiRequest(`/chat/conversations/${conversationId}`, { method: "DELETE" });
    set((state) => {
      const curr = state.byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
      const remaining = curr.conversations.filter((c) => c.id !== conversationId);
      const remainingArchived = curr.archivedConversations.filter((c) => c.id !== conversationId);
      const deletedActive = curr.conversationId === conversationId;
      const nextState: ProjectChatState = {
        ...curr,
        conversations: remaining,
        archivedConversations: remainingArchived,
        ...(deletedActive
          ? {
              conversationId: null,
              conversationTitle: "New Chat",
              isPinned: false,
              isArchived: false,
              isLocked: false,
              messages: [WELCOME_MESSAGE],
            }
          : {}),
      };
      persistProjectChat(projectId, nextState);
      return { byProject: { ...state.byProject, [projectId]: nextState } };
    });
    const after = get().byProject[projectId];
    if (after && !after.conversationId && after.conversations.length > 0) {
      await get().selectConversation(projectId, after.conversations[0].id);
    }
  },

  enqueueMessage: (projectId, rawText, strategy, interruptAndRunNow = false) => {
    const text = rawText.trim();
    if (!projectId || !text) return;

    const current = get().byProject[projectId] || { ...DEFAULT_PROJECT_CHAT };
    if (current.isLocked) {
      set((state) => ({
        byProject: {
          ...state.byProject,
          [projectId]: {
            ...current,
            apiError: "This conversation is locked. Unlock it from the chat menu before sending new prompts.",
          },
        },
      }));
      return;
    }

    const item: QueuedPrompt = {
      id: `q-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      text,
      strategy,
      createdAt: new Date().toISOString(),
    };

    if (interruptAndRunNow && current.isProcessing) {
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
        const autoTitle =
          proj.conversationTitle === "New Chat" ? nextItem.text.slice(0, 60) : proj.conversationTitle;
        const nextProj: ProjectChatState = {
          ...proj,
          conversationId: resp.conversation_id || proj.conversationId,
          conversationTitle: autoTitle,
          messages: [...proj.messages, resp],
          isProcessing: false,
          activePrompt: null,
        };
        persistProjectChat(projectId, nextProj);
        return { byProject: { ...state.byProject, [projectId]: nextProj } };
      });
      void get().refreshConversations(projectId);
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
      const after = get().byProject[projectId];
      if (after && after.queue.length > 0 && !after.isProcessing) {
        void get()._processNextInQueue(projectId);
      }
    }
  },
}));
