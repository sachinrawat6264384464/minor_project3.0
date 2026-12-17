"use client";

import { useState, useEffect, useRef, useMemo } from "react";
import { useParams, useSearchParams, useRouter } from "next/navigation";
import Link from "next/link";
import ReactMarkdown from "react-markdown";
import {
  Archive,
  ArrowUp,
  ChevronDown,
  ChevronRight,
  Copy,
  FolderInput,
  FolderOpen,
  Link2,
  Lock,
  MoreHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Pin,
  Search,
  Share2,
  Square,
  SquarePen,
  Trash2,
  Unlock,
  X,
  Zap,
} from "lucide-react";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import InPageConfirmModal from "@/components/ui/InPageConfirmModal";
import { apiRequest, ApiError } from "@/lib/api";
import { setActiveWorkspaceId } from "@/lib/workspaceSession";
import { useChatQueueStore, WELCOME_MESSAGE } from "@/lib/chatQueueStore";
import { useWorkspaceStore } from "@/lib/workspaceStore";
import { Citation, ConversationSummary, FigureItem, Project } from "@/types";

export default function ResearchChatPage() {
  const params = useParams();
  const searchParams = useSearchParams();
  const router = useRouter();
  const projectId = (params?.projectId as string) || "";
  const queryConversationId = searchParams?.get("c") || null;

  const [project, setProject] = useState<Project | null>(null);
  const [projectError, setProjectError] = useState<string | null>(null);
  const [inputMsg, setInputMsg] = useState("");
  const [strategy, setStrategy] = useState<"hybrid" | "dense" | "bm25">("hybrid");
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  const [selectedFigure, setSelectedFigure] = useState<FigureItem | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  // History Sidebar & Dropdown State
  const [historyOpen, setHistoryOpen] = useState(true);
  const [mobileHistoryOpen, setMobileHistoryOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [menuConvId, setMenuConvId] = useState<string | null>(null);
  const [moveSubmenuOpen, setMoveSubmenuOpen] = useState(false);
  const [renamingConv, setRenamingConv] = useState<{ id: string; title: string } | null>(null);
  const [deleteTargetConv, setDeleteTargetConv] = useState<ConversationSummary | null>(null);
  const [deletingConv, setDeletingConv] = useState(false);
  const [showClearConfirm, setShowClearConfirm] = useState(false);
  const [clearingChat, setClearingChat] = useState(false);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const messagesStreamRef = useRef<HTMLDivElement>(null);
  const chatInputRef = useRef<HTMLTextAreaElement>(null);

  const allProjects = useWorkspaceStore((s) => s.projects);
  const storeProject = useWorkspaceStore((s) => s.projects.find((p) => p.id === projectId) || null);
  const hydrateFromSession = useWorkspaceStore((s) => s.hydrateFromSession);
  const effectiveProject = project || storeProject;

  const projectChat = useChatQueueStore((s) => s.byProject[projectId]);
  const ensureProjectLoaded = useChatQueueStore((s) => s.ensureProjectLoaded);
  const startNewChat = useChatQueueStore((s) => s.startNewChat);
  const selectConversation = useChatQueueStore((s) => s.selectConversation);
  const updateConversationMeta = useChatQueueStore((s) => s.updateConversationMeta);
  const deleteConversation = useChatQueueStore((s) => s.deleteConversation);
  const enqueueMessage = useChatQueueStore((s) => s.enqueueMessage);
  const stopCurrentGeneration = useChatQueueStore((s) => s.stopCurrentGeneration);
  const prioritizeAndRunQueuedItem = useChatQueueStore((s) => s.prioritizeAndRunQueuedItem);
  const removeQueuedItem = useChatQueueStore((s) => s.removeQueuedItem);
  const clearHistory = useChatQueueStore((s) => s.clearHistory);

  const activeConversationId = projectChat?.conversationId || null;
  const activeConversationTitle = projectChat?.conversationTitle || "New Chat";
  const isLocked = Boolean(projectChat?.isLocked);
  const conversations = projectChat?.conversations || [];
  const archivedConversations = projectChat?.archivedConversations || [];
  const messages = projectChat?.messages && projectChat.messages.length > 0 ? projectChat.messages : [WELCOME_MESSAGE];
  const queue = projectChat?.queue || [];
  const loading = Boolean(projectChat?.isProcessing);
  const activePrompt = projectChat?.activePrompt || null;
  const apiError = projectError || projectChat?.apiError || null;

  const showNotice = (msg: string) => {
    setActionNotice(msg);
    setTimeout(() => setActionNotice(null), 2600);
  };

  useEffect(() => {
    setSelectedCitation(null);
    if (projectId) {
      hydrateFromSession();
      setActiveWorkspaceId(projectId, false);
      fetchProjectInfo();
      void ensureProjectLoaded(projectId, queryConversationId);
    } else {
      setProjectError("No project selected. Please open a workspace from the Dashboard.");
    }
  }, [projectId, queryConversationId, ensureProjectLoaded, hydrateFromSession]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, loading, queue.length]);

  // Scoped Ctrl+A: Select all chat conversation text cleanly without selecting sidebars/chrome
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "a") return;
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || target?.isContentEditable) {
        return; // Inputs handle Ctrl+A natively / via input handler
      }
      if (messagesStreamRef.current) {
        e.preventDefault();
        const selection = window.getSelection();
        if (selection) {
          selection.removeAllRanges();
          const range = document.createRange();
          range.selectNodeContents(messagesStreamRef.current);
          selection.addRange(range);
        }
        showNotice("Selected all chat messages (press Ctrl+C to copy)");
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  // Close open dropdown menu when clicking outside
  useEffect(() => {
    if (!menuConvId) return;
    const handleClick = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (!target?.closest("[data-conv-menu]")) {
        setMenuConvId(null);
        setMoveSubmenuOpen(false);
      }
    };
    window.addEventListener("mousedown", handleClick);
    return () => window.removeEventListener("mousedown", handleClick);
  }, [menuConvId]);

  const fetchProjectInfo = async () => {
    try {
      setProjectError(null);
      const data = await apiRequest<Project>(`/projects/${projectId}`);
      if (data) setProject(data);
    } catch (err: any) {
      setProject(null);
      if (err instanceof ApiError && err.status === 401) {
        setProjectError("Authentication required. Please sign in to chat with this project.");
      } else {
        setProjectError(err?.message || "Failed to load project workspace.");
      }
    }
  };

  const starterPrompts = [
    {
      label: "Limitations & Bottlenecks",
      prompt: "What are the key limitations, threats to validity, and bottlenecks reported across these indexed papers?",
    },
    {
      label: "Methodology Comparison",
      prompt: "Compare the baseline models, datasets, and experimental evaluation metrics used in these papers.",
    },
    {
      label: "Open Research Gaps",
      prompt: "What unaddressed research questions or future directions do the authors explicitly propose?",
    },
    {
      label: "Architectural Synthesis",
      prompt: "Summarize the core technical novelties, algorithms, and architectural mechanisms introduced in these papers.",
    },
  ];

  const handleSendMessage = (textToSend?: string, interruptNow = false) => {
    const text = (textToSend ?? inputMsg).trim();
    if (!text || !projectId || isLocked) return;
    if (!textToSend) {
      setInputMsg("");
      if (chatInputRef.current) {
        chatInputRef.current.style.height = "auto";
      }
    }
    enqueueMessage(projectId, text, strategy, interruptNow);
  };

  const handleCopy = (id: string, text: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const handleCopyInput = () => {
    if (!inputMsg) return;
    chatInputRef.current?.focus();
    chatInputRef.current?.select();
    void navigator.clipboard.writeText(inputMsg);
    showNotice("Chatbox text selected & copied");
  };

  const handleCopyFullConversation = () => {
    const formatted = messages
      .filter((m) => m.id !== "m-welcome")
      .map((m) => `${m.role === "user" ? "You" : "ResearchLens Assistant"}:\n${m.content}`)
      .join("\n\n---\n\n");
    if (!formatted) {
      showNotice("No conversation messages to copy yet");
      return;
    }
    void navigator.clipboard.writeText(formatted);
    showNotice("Entire conversation copied to clipboard");
  };

  const handleSelectConversation = async (convId: string) => {
    if (!projectId) return;
    setSelectedCitation(null);
    setMobileHistoryOpen(false);
    setMenuConvId(null);
    try {
      await selectConversation(projectId, convId);
    } catch (err: any) {
      setProjectError(err?.message || "Failed to load conversation.");
    }
  };

  const handleNewChat = () => {
    if (!projectId) return;
    setSelectedCitation(null);
    setMobileHistoryOpen(false);
    setMenuConvId(null);
    startNewChat(projectId);
    if (queryConversationId) {
      router.replace(`/chat/${projectId}`);
    }
  };

  const handleConvAction = async (
    conv: ConversationSummary,
    action: "pin" | "rename" | "share" | "copy_link" | "lock" | "archive" | "delete"
  ) => {
    if (action === "rename") {
      setMenuConvId(null);
      setRenamingConv({ id: conv.id, title: conv.title });
      return;
    }
    if (action === "share" || action === "copy_link") {
      const shareUrl = `${window.location.origin}/chat/${projectId}?c=${conv.id}`;
      void navigator.clipboard.writeText(shareUrl);
      setMenuConvId(null);
      showNotice(action === "share" ? "Share link copied to clipboard" : "Chat link copied");
      return;
    }
    if (action === "delete") {
      setMenuConvId(null);
      if (conv.is_locked) {
        showNotice("Unlock conversation before deleting");
        return;
      }
      setDeleteTargetConv(conv);
      return;
    }

    try {
      setMenuConvId(null);
      if (action === "pin") {
        await updateConversationMeta(projectId, conv.id, { is_pinned: !conv.is_pinned });
        showNotice(conv.is_pinned ? "Unpinned chat" : "Pinned chat to top");
      } else if (action === "lock") {
        await updateConversationMeta(projectId, conv.id, { is_locked: !conv.is_locked });
        showNotice(conv.is_locked ? "Conversation unlocked" : "Conversation locked");
      } else if (action === "archive") {
        await updateConversationMeta(projectId, conv.id, { is_archived: !conv.is_archived });
        showNotice(conv.is_archived ? "Restored from archive" : "Archived conversation");
      }
    } catch (err: any) {
      setProjectError(err?.message || "Failed to update conversation.");
    }
  };

  const handleMoveToProject = async (conv: ConversationSummary, targetProjectId: string) => {
    setMenuConvId(null);
    setMoveSubmenuOpen(false);
    try {
      await updateConversationMeta(projectId, conv.id, { target_project_id: targetProjectId });
      showNotice("Conversation moved to selected project");
    } catch (err: any) {
      setProjectError(err?.message || "Failed to move conversation.");
    }
  };

  const submitRename = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!renamingConv || !renamingConv.title.trim()) return;
    try {
      await updateConversationMeta(projectId, renamingConv.id, { title: renamingConv.title.trim() });
      setRenamingConv(null);
      showNotice("Conversation renamed");
    } catch (err: any) {
      setProjectError(err?.message || "Failed to rename conversation.");
    }
  };

  const executeDeleteSingleConversation = async () => {
    if (!deleteTargetConv || deletingConv) return;
    try {
      setDeletingConv(true);
      await deleteConversation(projectId, deleteTargetConv.id);
      setDeleteTargetConv(null);
      showNotice("Conversation deleted");
    } catch (err: any) {
      setProjectError(err?.message || "Failed to delete conversation.");
    } finally {
      setDeletingConv(false);
    }
  };

  const executeClearChat = async () => {
    try {
      setClearingChat(true);
      if (projectId) {
        await clearHistory(projectId);
      }
      setSelectedCitation(null);
    } catch (err: any) {
      setProjectError(err?.message || "Failed to clear conversation history.");
    } finally {
      setClearingChat(false);
      setShowClearConfirm(false);
    }
  };

  const filteredConversations = useMemo(() => {
    const source = showArchived ? archivedConversations : conversations;
    const q = searchQuery.trim().toLowerCase();
    if (!q) return source;
    return source.filter((c) => c.title.toLowerCase().includes(q));
  }, [showArchived, archivedConversations, conversations, searchQuery]);

  const pinnedChats = useMemo(
    () => (showArchived ? [] : filteredConversations.filter((c) => c.is_pinned)),
    [filteredConversations, showArchived]
  );
  const recentChats = useMemo(
    () => (showArchived ? filteredConversations : filteredConversations.filter((c) => !c.is_pinned)),
    [filteredConversations, showArchived]
  );

  const activeConvSummary =
    conversations.find((c) => c.id === activeConversationId) ||
    archivedConversations.find((c) => c.id === activeConversationId) ||
    (activeConversationId
      ? {
          id: activeConversationId,
          project_id: projectId,
          title: activeConversationTitle,
          is_pinned: Boolean(projectChat?.isPinned),
          is_archived: Boolean(projectChat?.isArchived),
          is_locked: Boolean(projectChat?.isLocked),
          message_count: messages.length,
          created_at: new Date().toISOString(),
        }
      : null);

  const renderConversationMenu = (conv: ConversationSummary, align: "left" | "right" = "right") => (
    <div
      data-conv-menu
      className={`absolute top-full mt-1.5 z-50 w-56 rounded-2xl bg-slate-900 text-slate-100 border border-slate-700/90 shadow-2xl p-1.5 text-xs ${
        align === "left" ? "left-0" : "right-0"
      }`}
    >
      <button
        type="button"
        onClick={() => void handleConvAction(conv, "pin")}
        className="w-full flex items-center justify-between px-3 py-2 rounded-xl hover:bg-slate-800 transition text-left"
      >
        <span className="flex items-center gap-2.5">
          <Pin className="w-3.5 h-3.5 text-slate-300" />
          <span>{conv.is_pinned ? "Unpin" : "Pin it"}</span>
        </span>
        <span className="text-[10px] text-slate-400 font-mono">P</span>
      </button>

      <button
        type="button"
        onClick={() => void handleConvAction(conv, "rename")}
        className="w-full flex items-center justify-between px-3 py-2 rounded-xl hover:bg-slate-800 transition text-left"
      >
        <span className="flex items-center gap-2.5">
          <Pencil className="w-3.5 h-3.5 text-slate-300" />
          <span>Change name</span>
        </span>
        <span className="text-[10px] text-slate-400 font-mono">R</span>
      </button>

      <button
        type="button"
        onClick={() => void handleConvAction(conv, "share")}
        className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl hover:bg-slate-800 transition text-left"
      >
        <Share2 className="w-3.5 h-3.5 text-slate-300" />
        <span>Share</span>
      </button>

      <button
        type="button"
        onClick={() => void handleConvAction(conv, "copy_link")}
        className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl hover:bg-slate-800 transition text-left"
      >
        <Link2 className="w-3.5 h-3.5 text-slate-300" />
        <span>Copy link</span>
      </button>

      <div className="my-1 border-t border-slate-700/80" />

      <button
        type="button"
        onClick={() => void handleConvAction(conv, "lock")}
        className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl hover:bg-slate-800 transition text-left"
      >
        {conv.is_locked ? (
          <Unlock className="w-3.5 h-3.5 text-amber-400" />
        ) : (
          <Lock className="w-3.5 h-3.5 text-slate-300" />
        )}
        <span>{conv.is_locked ? "Unlock" : "Lock"}</span>
      </button>

      <div className="relative">
        <button
          type="button"
          onClick={() => setMoveSubmenuOpen((prev) => !prev)}
          className="w-full flex items-center justify-between px-3 py-2 rounded-xl hover:bg-slate-800 transition text-left"
        >
          <span className="flex items-center gap-2.5">
            <FolderInput className="w-3.5 h-3.5 text-slate-300" />
            <span>Move to project</span>
          </span>
          <ChevronRight className="w-3.5 h-3.5 text-slate-400" />
        </button>

        {moveSubmenuOpen && (
          <div className="mt-1 ml-2 p-1 rounded-xl bg-slate-950 border border-slate-700 space-y-0.5 max-h-40 overflow-y-auto">
            {allProjects.filter((p) => p.id !== projectId).length === 0 ? (
              <p className="px-2.5 py-1.5 text-[11px] text-slate-400">No other projects</p>
            ) : (
              allProjects
                .filter((p) => p.id !== projectId)
                .map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => void handleMoveToProject(conv, p.id)}
                    className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-slate-800 text-[11px] text-slate-200 truncate"
                  >
                    {p.title}
                  </button>
                ))
            )}
          </div>
        )}
      </div>

      <div className="my-1 border-t border-slate-700/80" />

      <button
        type="button"
        onClick={() => void handleConvAction(conv, "archive")}
        className="w-full flex items-center justify-between px-3 py-2 rounded-xl hover:bg-slate-800 transition text-left"
      >
        <span className="flex items-center gap-2.5">
          <Archive className="w-3.5 h-3.5 text-slate-300" />
          <span>{conv.is_archived ? "Unarchive" : "Archive"}</span>
        </span>
        <span className="text-[10px] text-slate-400 font-mono">A</span>
      </button>

      <button
        type="button"
        onClick={() => void handleConvAction(conv, "delete")}
        className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl hover:bg-rose-950/70 text-rose-400 transition text-left"
      >
        <Trash2 className="w-3.5 h-3.5" />
        <span>Delete</span>
      </button>
    </div>
  );

  const renderChatRow = (conv: ConversationSummary) => {
    const isSelected = conv.id === activeConversationId;
    const isMenuOpen = menuConvId === conv.id;
    return (
      <div key={conv.id} className="relative group" data-conv-menu>
        <div
          className={`flex items-center justify-between gap-1.5 px-2.5 py-2 rounded-xl text-xs cursor-pointer transition ${
            isSelected
              ? "bg-slate-800 text-white font-semibold"
              : "text-slate-300 hover:bg-slate-900 hover:text-white"
          }`}
        >
          <button
            type="button"
            onClick={() => void handleSelectConversation(conv.id)}
            className="flex-1 min-w-0 text-left flex items-center gap-1.5 truncate"
          >
            {conv.is_pinned && <Pin className="w-3 h-3 text-royal-400 shrink-0" />}
            {conv.is_locked && <Lock className="w-3 h-3 text-amber-400 shrink-0" />}
            <span className="truncate">{conv.title}</span>
          </button>

          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              setMoveSubmenuOpen(false);
              setMenuConvId(isMenuOpen ? null : conv.id);
            }}
            title="Chat options"
            className={`p-1 rounded-lg hover:bg-slate-700 text-slate-400 hover:text-white transition shrink-0 ${
              isMenuOpen || isSelected ? "opacity-100" : "opacity-0 group-hover:opacity-100"
            }`}
          >
            <MoreHorizontal className="w-3.5 h-3.5" />
          </button>
        </div>

        {isMenuOpen && renderConversationMenu(conv, "left")}
      </div>
    );
  };

  const renderHistorySidebarContent = (isMobile = false) => (
    <div className="flex flex-col h-full bg-slate-950 text-slate-100 border-r border-slate-800 w-64 select-none">
      {/* Top Bar */}
      <div className="px-3 py-3 flex items-center justify-between border-b border-slate-800/80">
        <span className="text-xs font-extrabold tracking-tight text-white">Chat History</span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setSearchOpen((prev) => !prev)}
            title="Search chats"
            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-300 transition"
          >
            <Search className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={() => (isMobile ? setMobileHistoryOpen(false) : setHistoryOpen(false))}
            title="Collapse chat sidebar"
            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-300 transition"
          >
            <PanelLeftClose className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* New Chat Button (No Images entry per requirement) */}
      <div className="p-2.5 space-y-2 border-b border-slate-800/60">
        <button
          type="button"
          onClick={handleNewChat}
          className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-800 text-xs font-semibold text-white transition"
        >
          <SquarePen className="w-3.5 h-3.5 text-royal-400" />
          <span>New chat</span>
        </button>

        {searchOpen && (
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search recent chats..."
            autoFocus
            className="w-full px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-xs text-white placeholder-slate-400 outline-none focus:border-royal-500"
          />
        )}
      </div>

      {/* Scrollable Sections: Projects + Pinned + Recent Chats */}
      <div className="flex-1 overflow-y-auto px-2 py-3 space-y-4">
        {/* Projects Switcher */}
        {allProjects.length > 0 && (
          <div>
            <div className="px-2.5 mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">
              Projects
            </div>
            <div className="space-y-0.5">
              {allProjects.slice(0, 5).map((p) => (
                <Link
                  key={p.id}
                  href={`/chat/${p.id}`}
                  onClick={() => setMobileHistoryOpen(false)}
                  className={`flex items-center gap-2 px-2.5 py-1.5 rounded-xl text-xs transition ${
                    p.id === projectId
                      ? "bg-royal-600/20 text-royal-300 font-semibold"
                      : "text-slate-300 hover:bg-slate-900 hover:text-white"
                  }`}
                >
                  <FolderOpen className="w-3.5 h-3.5 shrink-0 text-slate-400" />
                  <span className="truncate">{p.title}</span>
                </Link>
              ))}
            </div>
          </div>
        )}

        {/* Pinned Section */}
        {pinnedChats.length > 0 && (
          <div>
            <div className="px-2.5 mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">
              Pinned
            </div>
            <div className="space-y-0.5">{pinnedChats.map(renderChatRow)}</div>
          </div>
        )}

        {/* Recent / Archived Section */}
        <div>
          <div className="px-2.5 mb-1.5 flex items-center justify-between">
            <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
              {showArchived ? "Archived Chats" : "Recent Chats"}
            </span>
            {archivedConversations.length > 0 && (
              <button
                type="button"
                onClick={() => setShowArchived((prev) => !prev)}
                className="text-[10px] font-semibold text-royal-400 hover:text-royal-300"
              >
                {showArchived ? "Back to Recent" : `Archived (${archivedConversations.length})`}
              </button>
            )}
          </div>

          {recentChats.length === 0 ? (
            <p className="px-2.5 py-2 text-[11px] text-slate-500">
              {showArchived ? "No archived chats." : "No chats yet. Start a conversation!"}
            </p>
          ) : (
            <div className="space-y-0.5">{recentChats.map(renderChatRow)}</div>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex h-[100dvh] overflow-hidden bg-slate-50/75">
      <Sidebar projectId={projectId} />

      <div className="flex-1 flex flex-col min-w-0 h-[100dvh] overflow-hidden">
        <Navbar />

        <div className="flex-1 flex flex-row h-full overflow-hidden relative">
          {/* Desktop ChatGPT-Style Chat History Sidebar */}
          {historyOpen && <div className="hidden md:flex shrink-0 h-full">{renderHistorySidebarContent(false)}</div>}

          {/* Mobile Drawer Overlay for Chat History */}
          {mobileHistoryOpen && (
            <div className="md:hidden fixed inset-0 z-50 flex">
              <div className="h-full">{renderHistorySidebarContent(true)}</div>
              <div
                className="flex-1 bg-slate-900/50 backdrop-blur-xs"
                onClick={() => setMobileHistoryOpen(false)}
              />
            </div>
          )}

          {/* Main Chat Interface */}
          <div className="flex-1 flex flex-col justify-between overflow-hidden bg-white/60 backdrop-blur-md min-w-0">
            {/* Top Workspace Header Bar */}
            <div className="flex flex-wrap items-center justify-between px-3 sm:px-5 py-2.5 bg-white border-b border-slate-200/80 shadow-xs gap-2 z-20">
              <div className="flex items-center gap-2 min-w-0">
                {!historyOpen && (
                  <button
                    type="button"
                    onClick={() => setHistoryOpen(true)}
                    title="Open chat history sidebar"
                    className="hidden md:inline-flex p-1.5 rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-100 transition"
                  >
                    <PanelLeftOpen className="w-4 h-4" />
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setMobileHistoryOpen(true)}
                  className="md:hidden inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                >
                  <PanelLeftOpen className="w-3.5 h-3.5" />
                  <span>Chats</span>
                </button>

                <div className="min-w-0 relative" data-conv-menu>
                  <button
                    type="button"
                    onClick={() => {
                      if (!activeConvSummary) return;
                      setMoveSubmenuOpen(false);
                      setMenuConvId(menuConvId === `header-${activeConvSummary.id}` ? null : `header-${activeConvSummary.id}`);
                    }}
                    className="flex items-center gap-1.5 px-2 py-1 rounded-xl hover:bg-slate-100 transition max-w-[200px] sm:max-w-sm text-left"
                  >
                    {isLocked && <Lock className="w-3 h-3 text-amber-600 shrink-0" />}
                    <span className="font-bold text-slate-900 text-xs sm:text-sm tracking-tight truncate">
                      {activeConversationTitle}
                    </span>
                    {activeConvSummary && <ChevronDown className="w-3.5 h-3.5 text-slate-400 shrink-0" />}
                  </button>
                  {activeConvSummary &&
                    menuConvId === `header-${activeConvSummary.id}` &&
                    renderConversationMenu(activeConvSummary, "left")}
                  <p className="text-[10px] sm:text-[11px] text-slate-500 truncate px-2">
                    {effectiveProject
                      ? `${effectiveProject.title} • ${effectiveProject.paper_count ?? 0} papers`
                      : "Syncing workspace..."}
                  </p>
                </div>
              </div>

              {/* Action Bar: New Chat, Copy Chat (Ctrl+A / Copy), Clear */}
              <div className="flex items-center gap-1.5 sm:gap-2">
                {actionNotice && (
                  <span className="px-2.5 py-1 rounded-lg bg-emerald-50 border border-emerald-200 text-[11px] font-semibold text-emerald-700">
                    {actionNotice}
                  </span>
                )}
                <button
                  type="button"
                  onClick={handleCopyFullConversation}
                  title="Copy entire conversation (or press Ctrl+A inside chat)"
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl text-xs font-semibold text-slate-700 hover:bg-slate-100 border border-slate-200 transition"
                >
                  <Copy className="w-3.5 h-3.5" />
                  <span className="hidden sm:inline">Copy Chat</span>
                </button>
                <button
                  type="button"
                  onClick={handleNewChat}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl text-xs font-semibold text-royal-700 bg-royal-50 hover:bg-royal-100 border border-royal-200 transition"
                >
                  <SquarePen className="w-3.5 h-3.5" />
                  <span className="hidden sm:inline">New Chat</span>
                </button>
                <button
                  type="button"
                  onClick={() => setShowClearConfirm(true)}
                  className="px-2.5 py-1.5 rounded-xl text-xs font-semibold text-slate-600 hover:text-rose-600 hover:bg-rose-50 border border-slate-200 transition"
                >
                  Clear All
                </button>
              </div>
            </div>

            {/* Messages Scroll Area (Selectable on Ctrl+A) */}
            <div
              ref={messagesStreamRef}
              className="flex-1 overflow-y-auto px-3 sm:px-6 py-4 sm:py-6 space-y-4 sm:space-y-6 select-text"
            >
              {apiError && (
                <div className="max-w-4xl mx-auto p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 font-medium">
                  {apiError}
                </div>
              )}

              {!projectChat?.historyLoaded && messages.length <= 1 ? (
                <div className="max-w-3xl mx-auto my-8 text-center">
                  <p className="text-xs text-slate-500 font-medium">Loading conversation history...</p>
                </div>
              ) : messages.length <= 1 && (
                <div className="max-w-3xl mx-auto my-3 sm:my-6 text-center space-y-3 sm:space-y-4">
                  <div>
                    <h2 className="text-base sm:text-xl font-black text-slate-900 tracking-tight">
                      Research Literature Q&amp;A Assistant
                    </h2>
                    <p className="text-[11px] sm:text-xs text-slate-500 max-w-md mx-auto mt-1 leading-relaxed">
                      Ask questions across your saved papers. Answers include verifiable page-level citations.
                    </p>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1 sm:pt-2 text-left">
                    {starterPrompts.map((item, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => handleSendMessage(item.prompt)}
                        className="p-3 sm:p-3.5 rounded-2xl bg-white border border-slate-200/90 hover:border-royal-400 hover:shadow-card transition group text-xs"
                      >
                        <span className="font-bold text-slate-800 block mb-0.5 group-hover:text-royal-600 transition">
                          {item.label}
                        </span>
                        <span className="text-[11px] text-slate-500 line-clamp-2 leading-relaxed">
                          {item.prompt}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Messages Stream */}
              {messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex items-start gap-2.5 sm:gap-3.5 max-w-4xl mx-auto ${
                    msg.role === "user" ? "flex-row-reverse" : "flex-row"
                  }`}
                >
                  <div
                    className={`flex-1 rounded-2xl p-3.5 sm:p-5 text-xs sm:text-sm leading-relaxed transition min-w-0 ${
                      msg.role === "user"
                        ? "bg-gradient-to-r from-royal-700 to-royal-600 text-white rounded-tr-xs shadow-md max-w-[88%] sm:max-w-xl ml-auto"
                        : "bg-white border border-slate-200/90 text-slate-800 rounded-tl-xs shadow-xs"
                    }`}
                  >
                    <div className="flex items-center justify-between mb-2">
                      <span
                        className={`text-[11px] font-bold ${
                          msg.role === "user" ? "text-royal-200" : "text-royal-600 uppercase tracking-wider"
                        }`}
                      >
                        {msg.role === "user" ? "You" : "AI Research Assistant"}
                      </span>

                      <button
                        type="button"
                        onClick={() => handleCopy(msg.id, msg.content)}
                        className={`inline-flex items-center gap-1 text-[11px] opacity-80 hover:opacity-100 transition ${
                          msg.role === "user" ? "text-white" : "text-slate-500"
                        }`}
                      >
                        <Copy className="w-3 h-3" />
                        <span>{copiedId === msg.id ? "Copied" : "Copy"}</span>
                      </button>
                    </div>

                    {msg.role === "assistant" ? (
                      <div className="text-[13px] leading-relaxed text-slate-800 space-y-2.5">
                        <ReactMarkdown
                          components={{
                            h1: ({ children }) => (
                              <h2 className="text-base font-extrabold text-slate-900 mt-3 mb-1.5 border-b border-slate-100 pb-1">
                                {children}
                              </h2>
                            ),
                            h2: ({ children }) => (
                              <h3 className="text-sm font-extrabold text-slate-900 mt-3 mb-1.5">{children}</h3>
                            ),
                            h3: ({ children }) => (
                              <h4 className="text-[13px] font-bold text-slate-900 mt-2.5 mb-1">{children}</h4>
                            ),
                            p: ({ children }) => (
                              <p className="leading-relaxed mb-2 last:mb-0 text-slate-800">{children}</p>
                            ),
                            strong: ({ children }) => <strong className="font-bold text-slate-950">{children}</strong>,
                            ul: ({ children }) => (
                              <ul className="list-disc pl-5 space-y-1.5 my-2 text-slate-800">{children}</ul>
                            ),
                            ol: ({ children }) => (
                              <ol className="list-decimal pl-5 space-y-2 my-2 text-slate-800">{children}</ol>
                            ),
                            li: ({ children }) => <li className="leading-relaxed pl-0.5">{children}</li>,
                            code: ({ children }) => (
                              <code className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-800 text-[11px] font-semibold">
                                {children}
                              </code>
                            ),
                            blockquote: ({ children }) => (
                              <blockquote className="border-l-2 border-royal-400 pl-3 italic text-slate-600 my-2">
                                {children}
                              </blockquote>
                            ),
                          }}
                        >
                          {msg.content}
                        </ReactMarkdown>
                      </div>
                    ) : (
                      <div className="whitespace-pre-line text-[13px] leading-relaxed">{msg.content}</div>
                    )}

                    {msg.figures && msg.figures.length > 0 && (
                      <div className="mt-4 pt-3.5 border-t border-slate-100 space-y-2.5">
                        <div className="flex items-center justify-between text-[11px] font-bold text-slate-700">
                          <span className="text-royal-700 uppercase tracking-wider">
                            Extracted Paper Figures &amp; Graphs ({msg.figures.length})
                          </span>
                          <span className="text-[10px] text-slate-400 font-normal">
                            Click any figure to enlarge
                          </span>
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                          {msg.figures.map((fig, fIdx) => (
                            <button
                              key={`${fig.paper_id}-${fig.figure_label}-${fIdx}`}
                              type="button"
                              onClick={() => setSelectedFigure(fig)}
                              className="group rounded-xl border border-slate-200 bg-slate-50/70 hover:border-royal-400 hover:bg-white p-2.5 text-left transition flex flex-col gap-2"
                            >
                              {fig.image_data_url && (
                                <div className="w-full rounded-lg bg-white border border-slate-200 overflow-hidden flex items-center justify-center p-1.5">
                                  <img
                                    src={fig.image_data_url}
                                    alt={`${fig.figure_label} — ${fig.paper_title}`}
                                    className="max-h-56 w-auto object-contain group-hover:scale-[1.01] transition-transform"
                                  />
                                </div>
                              )}
                              <div className="space-y-1 min-w-0">
                                <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                                  <span className="px-2 py-0.5 rounded bg-royal-600 text-white font-bold">
                                    {fig.figure_label}
                                  </span>
                                  <span className="px-2 py-0.5 rounded bg-royal-100 text-royal-800 font-bold">
                                    Page {fig.page_number}
                                  </span>
                                  {fig.location_label && (
                                    <span className="px-2 py-0.5 rounded bg-amber-50 border border-amber-200 text-amber-800 font-semibold">
                                      {fig.location_label}
                                    </span>
                                  )}
                                  {fig.section_name && (
                                    <span className="px-2 py-0.5 rounded bg-white border border-slate-200 text-slate-700 font-semibold truncate max-w-[180px]">
                                      {fig.section_name}
                                    </span>
                                  )}
                                </div>
                                <p className="text-xs font-bold text-slate-900 truncate">
                                  {fig.paper_title}
                                </p>
                                <p className="text-[11px] text-slate-600 line-clamp-2 leading-snug">
                                  {fig.caption}
                                </p>
                              </div>
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {msg.citations && msg.citations.length > 0 && (
                      <div className="mt-4 pt-3.5 border-t border-slate-100 space-y-2">
                        <div className="flex items-center justify-between text-[11px] font-bold text-slate-700">
                          <span className="text-royal-700 uppercase tracking-wider">
                            Verifiable Page Citations ({msg.citations.length})
                          </span>
                          <span className="text-[10px] text-slate-400 font-normal">
                            Click to inspect verbatim excerpt
                          </span>
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          {msg.citations.map((c, idx) => {
                            const isSelected =
                              selectedCitation?.paper_id === c.paper_id &&
                              selectedCitation?.page_number === c.page_number &&
                              selectedCitation?.paragraph_number === c.paragraph_number;
                            return (
                            <button
                              key={idx}
                              type="button"
                              onClick={() => setSelectedCitation(c)}
                              className={`p-2.5 rounded-xl border text-left transition ${
                                isSelected
                                  ? "bg-royal-50 border-royal-500 shadow-xs ring-1 ring-royal-400"
                                  : "bg-slate-50/80 border-slate-200 hover:bg-slate-100/80"
                              }`}
                            >
                              <div className="min-w-0">
                                <span className="font-bold text-slate-900 block text-xs truncate">{c.title}</span>
                                <div className="flex flex-wrap items-center gap-1.5 mt-1 text-[10px] text-slate-500">
                                  {(c.version_label || c.version_number) && (
                                    <span
                                      className={`font-bold px-1.5 py-0.5 rounded ${
                                        c.publication_status === "Retraction"
                                          ? "bg-rose-100 text-rose-800"
                                          : "bg-slate-200 text-slate-800"
                                      }`}
                                    >
                                      {c.version_label || `v${c.version_number}`}
                                    </span>
                                  )}
                                  <span className="font-bold text-royal-700 bg-royal-100 px-1.5 py-0.5 rounded">
                                    Page {c.page_number ?? 1}
                                  </span>
                                  {c.paragraph_number && (
                                    <span className="font-semibold text-slate-700 bg-white border border-slate-200 px-1.5 py-0.5 rounded">
                                      Para #{c.paragraph_number}
                                    </span>
                                  )}
                                  {c.location_label && (
                                    <span className="font-semibold text-amber-800 bg-amber-50 border border-amber-200 px-1.5 py-0.5 rounded">
                                      {c.location_label}
                                    </span>
                                  )}
                                  {c.figure_labels && c.figure_labels.length > 0 && c.figure_labels.map((fl) => (
                                    <span
                                      key={fl}
                                      className="font-bold text-indigo-700 bg-indigo-50 border border-indigo-200 px-1.5 py-0.5 rounded"
                                    >
                                      {fl}
                                    </span>
                                  ))}
                                  <span className="truncate font-medium text-slate-600">
                                    {c.original_section || c.section_name}
                                  </span>
                                </div>
                              </div>
                            </button>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              ))}

              {loading && (
                <div className="max-w-4xl mx-auto">
                  <div className="bg-white border border-royal-200 rounded-2xl rounded-tl-xs p-4 shadow-xs text-xs text-slate-600 flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <span className="w-2.5 h-2.5 rounded-full bg-royal-600 animate-pulse shrink-0" />
                      <span className="truncate">
                        Searching your research papers{activePrompt ? ` for "${activePrompt}"` : ""}...
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => stopCurrentGeneration(projectId, false)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 font-bold text-[11px] border border-rose-200 shrink-0 transition"
                    >
                      <Square className="w-3 h-3 fill-current" />
                      Stop
                    </button>
                  </div>
                </div>
              )}

              <div ref={messagesEndRef} />
            </div>

            {/* Queued Messages + Floating Bottom Input Bar */}
            <div className="p-2.5 sm:p-4 bg-gradient-to-t from-white via-white to-transparent space-y-2">
              {queue.length > 0 && (
                <div className="max-w-4xl mx-auto bg-slate-50 border border-slate-200 rounded-xl p-2.5 space-y-1.5">
                  <div className="flex items-center justify-between text-[11px] font-bold text-slate-600 px-1">
                    <span>Queued Messages ({queue.length}) — auto-runs after current reply</span>
                    <button
                      type="button"
                      onClick={() => stopCurrentGeneration(projectId, true)}
                      className="text-[10px] font-semibold text-rose-600 hover:underline"
                    >
                      Clear queue
                    </button>
                  </div>
                  <div className="space-y-1 max-h-32 overflow-y-auto">
                    {queue.map((qItem, idx) => (
                      <div
                        key={qItem.id}
                        className="flex items-center justify-between gap-2 bg-white border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="px-1.5 py-0.5 rounded bg-royal-100 text-royal-700 font-bold text-[10px] shrink-0">
                            #{idx + 1}
                          </span>
                          <span className="text-slate-800 truncate">{qItem.text}</span>
                        </div>
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            type="button"
                            onClick={() => prioritizeAndRunQueuedItem(projectId, qItem.id)}
                            title="Run this message immediately (interrupt current)"
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-royal-50 hover:bg-royal-100 text-royal-700 font-bold text-[10px] border border-royal-200 transition"
                          >
                            <ArrowUp className="w-3 h-3" />
                            Run Now
                          </button>
                          <button
                            type="button"
                            onClick={() => removeQueuedItem(projectId, qItem.id)}
                            title="Remove from queue"
                            className="p-1 rounded-md text-slate-400 hover:text-rose-600 hover:bg-rose-50 transition"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleSendMessage();
                }}
                className="max-w-4xl mx-auto bg-white border border-slate-300/80 rounded-2xl shadow-card focus-within:border-royal-500 focus-within:ring-4 focus-within:ring-royal-100 transition p-1.5 sm:p-2 flex items-end gap-1.5 sm:gap-2"
              >
                <textarea
                  ref={chatInputRef}
                  rows={1}
                  value={inputMsg}
                  disabled={isLocked}
                  onChange={(e) => {
                    setInputMsg(e.target.value);
                    e.target.style.height = "auto";
                    e.target.style.height = `${Math.min(e.target.scrollHeight, 140)}px`;
                  }}
                  onKeyDown={(e) => {
                    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
                      e.stopPropagation();
                      e.currentTarget.select();
                      return;
                    }
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      handleSendMessage();
                    }
                  }}
                  placeholder={
                    isLocked
                      ? "Conversation is locked. Unlock it from the chat menu to send messages."
                      : loading
                      ? "Type your next question to queue, or click Run Now..."
                      : "Ask a research question across your saved papers..."
                  }
                  className="flex-1 min-w-0 px-2.5 sm:px-3 py-1.5 sm:py-2 text-base sm:text-sm text-slate-900 placeholder-slate-400 outline-none bg-transparent resize-none max-h-36 leading-snug disabled:opacity-60"
                />

                {inputMsg.trim() && (
                  <button
                    type="button"
                    onClick={handleCopyInput}
                    title="Select all (Ctrl+A) and copy chatbox text"
                    className="inline-flex items-center gap-1 px-2.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold text-xs border border-slate-200 transition shrink-0"
                  >
                    <Copy className="w-3.5 h-3.5" />
                    <span className="hidden sm:inline">Copy</span>
                  </button>
                )}

                {loading && inputMsg.trim() && !isLocked && (
                  <button
                    type="button"
                    onClick={() => handleSendMessage(undefined, true)}
                    title="Interrupt current reply and send this question immediately"
                    className="inline-flex items-center gap-1 px-2.5 sm:px-3 py-2 rounded-xl bg-amber-500 hover:bg-amber-600 text-white font-bold text-xs shadow-sm transition shrink-0"
                  >
                    <Zap className="w-3.5 h-3.5" />
                    <span className="hidden sm:inline">Run Now</span>
                  </button>
                )}

                {loading && !inputMsg.trim() ? (
                  <button
                    type="button"
                    onClick={() => stopCurrentGeneration(projectId, false)}
                    title="Stop current generation"
                    className="inline-flex items-center gap-1.5 px-3.5 sm:px-4 py-2 sm:py-2.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white font-bold text-xs shadow-sm transition shrink-0"
                  >
                    <Square className="w-3.5 h-3.5 fill-current" />
                    <span>Stop</span>
                  </button>
                ) : (
                  <button
                    type="submit"
                    disabled={!inputMsg.trim() || isLocked}
                    title={loading ? "Add to message queue" : "Send message"}
                    className="inline-flex items-center gap-1.5 px-3.5 sm:px-4 py-2 sm:py-2.5 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs shadow-royal transition disabled:opacity-40 disabled:cursor-not-allowed shrink-0"
                  >
                    <ArrowUp className="w-3.5 h-3.5" />
                    <span>{loading ? "Queue" : "Send"}</span>
                  </button>
                )}
              </form>
              <p className="text-center text-[10px] text-slate-400 mt-1">
                Tip: Press Ctrl+A in chatbox or conversation stream to select text cleanly. All answers stay grounded in your workspace papers.
              </p>
            </div>
          </div>

          {/* Right Pane: Citation Card Inspector Drawer */}
          {selectedCitation && (
            <div className="w-full lg:w-96 bg-white border-t lg:border-t-0 lg:border-l border-slate-200 shadow-2xl p-6 flex flex-col justify-between overflow-y-auto z-30">
              <div className="space-y-5">
                <div className="flex items-center justify-between pb-3 border-b border-slate-100">
                  <h3 className="font-bold text-slate-900 text-xs uppercase tracking-wider">
                    Verifiable Evidence Card
                  </h3>
                  <button
                    type="button"
                    onClick={() => setSelectedCitation(null)}
                    className="text-xs font-bold text-slate-400 hover:text-slate-700 px-2 py-1 rounded-lg hover:bg-slate-100 transition"
                  >
                    Close
                  </button>
                </div>

                <div className="space-y-3 text-xs">
                  <div>
                    <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block mb-1">
                      Paper Title
                    </span>
                    <h4 className="font-bold text-slate-900 leading-snug">{selectedCitation.title}</h4>
                  </div>

                  <div className="grid grid-cols-2 gap-2 pt-1">
                    <div className="p-2.5 bg-slate-50 rounded-xl border border-slate-100">
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">
                        Page &amp; Paragraph
                      </span>
                      <span className="font-extrabold text-royal-600 text-sm">
                        {selectedCitation.version_label ? `${selectedCitation.version_label} • ` : ""}
                        Page {selectedCitation.page_number ?? 1}
                        {selectedCitation.paragraph_number ? ` • Para #${selectedCitation.paragraph_number}` : ""}
                      </span>
                      {selectedCitation.publication_status && (
                        <span className="text-[10px] font-semibold text-slate-500 block mt-0.5">
                          {selectedCitation.publication_status}
                        </span>
                      )}
                    </div>
                    <div className="p-2.5 bg-slate-50 rounded-xl border border-slate-100">
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">
                        Section &amp; Subsection
                      </span>
                      <span className="font-bold text-slate-800 text-xs block">
                        {selectedCitation.original_section || selectedCitation.section_name || "General Text"}
                      </span>
                      {selectedCitation.original_section &&
                        selectedCitation.section_name &&
                        selectedCitation.original_section.toLowerCase() !== selectedCitation.section_name.toLowerCase() && (
                          <span className="text-[10px] text-slate-500 block mt-0.5">
                            Group: {selectedCitation.section_name}
                          </span>
                        )}
                    </div>
                  </div>

                  {(selectedCitation.location_label || (selectedCitation.figure_labels && selectedCitation.figure_labels.length > 0)) && (
                    <div className="grid grid-cols-1 gap-2">
                      {selectedCitation.location_label && (
                        <div className="p-2.5 bg-amber-50/70 rounded-xl border border-amber-200 flex items-center justify-between gap-2">
                          <span className="text-[10px] font-bold text-amber-900 uppercase tracking-wider">
                            Page Location
                          </span>
                          <span className="text-xs font-bold text-amber-800">
                            {selectedCitation.location_label}
                          </span>
                        </div>
                      )}
                      {selectedCitation.figure_labels && selectedCitation.figure_labels.length > 0 && (
                        <div className="p-2.5 bg-indigo-50/70 rounded-xl border border-indigo-200 space-y-1.5">
                          <span className="text-[10px] font-bold text-indigo-900 uppercase tracking-wider block">
                            Figures on This Page
                          </span>
                          <div className="flex flex-wrap gap-1.5">
                            {selectedCitation.figure_labels.map((fl) => (
                              <span
                                key={fl}
                                className="px-2 py-0.5 rounded bg-white border border-indigo-200 text-[11px] font-bold text-indigo-700"
                              >
                                {fl}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  <div className="pt-2">
                    <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block mb-1.5">
                      Exact Document Excerpt
                    </span>
                    <div className="p-4 rounded-xl bg-blue-50/50 border border-blue-200 text-slate-800 text-xs leading-relaxed italic">
                      &ldquo;{selectedCitation.excerpt}&rdquo;
                    </div>
                  </div>
                </div>
              </div>

              <div className="pt-6 border-t border-slate-100 mt-6">
                <Link
                  href={`/papers/${selectedCitation.paper_id}`}
                  className="block w-full py-2.5 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs text-center shadow-royal transition"
                >
                  Open Paper Details (Page {selectedCitation.page_number})
                </Link>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Extracted Figure Lightbox Modal */}
      {selectedFigure && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/75 backdrop-blur-xs flex items-center justify-center p-3 sm:p-6"
          onClick={() => setSelectedFigure(null)}
        >
          <div
            className="w-full max-w-4xl max-h-[90vh] bg-white rounded-2xl border border-slate-200 shadow-2xl overflow-hidden flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="px-2 py-0.5 rounded bg-royal-600 text-white font-bold">
                    {selectedFigure.figure_label}
                  </span>
                  <span className="px-2 py-0.5 rounded bg-royal-100 text-royal-800 font-bold">
                    Page {selectedFigure.page_number}
                  </span>
                  {selectedFigure.location_label && (
                    <span className="px-2 py-0.5 rounded bg-amber-50 border border-amber-200 text-amber-800 font-semibold">
                      {selectedFigure.location_label}
                    </span>
                  )}
                  {selectedFigure.section_name && (
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-semibold">
                      {selectedFigure.section_name}
                    </span>
                  )}
                </div>
                <h3 className="text-sm font-bold text-slate-900 truncate mt-1">
                  {selectedFigure.paper_title}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setSelectedFigure(null)}
                className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-xs font-bold text-slate-700 shrink-0"
              >
                Close
              </button>
            </div>
            <div className="p-4 sm:p-6 overflow-y-auto space-y-4 bg-slate-50">
              {selectedFigure.image_data_url && (
                <div className="bg-white rounded-xl border border-slate-200 p-3 flex items-center justify-center">
                  <img
                    src={selectedFigure.image_data_url}
                    alt={selectedFigure.figure_label}
                    className="max-h-[62vh] w-auto object-contain"
                  />
                </div>
              )}
              <div className="bg-white rounded-xl border border-slate-200 p-3.5 text-xs text-slate-700 leading-relaxed">
                <span className="font-bold text-slate-900 block mb-1">Original Paper Caption:</span>
                {selectedFigure.caption}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Rename Conversation In-Page Modal */}
      {renamingConv && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
          <form
            onSubmit={submitRename}
            className="w-full max-w-md bg-white rounded-2xl border border-slate-200 shadow-2xl p-5 space-y-4"
          >
            <h3 className="text-sm font-extrabold text-slate-900">Rename Conversation</h3>
            <input
              type="text"
              value={renamingConv.title}
              onChange={(e) => setRenamingConv({ ...renamingConv, title: e.target.value })}
              autoFocus
              maxLength={100}
              className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 text-sm text-slate-900 outline-none focus:border-royal-500"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setRenamingConv(null)}
                className="px-3.5 py-2 rounded-xl border border-slate-200 text-xs font-bold text-slate-600"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={!renamingConv.title.trim()}
                className="px-4 py-2 rounded-xl bg-royal-600 hover:bg-royal-700 text-white text-xs font-bold disabled:opacity-50"
              >
                Save Name
              </button>
            </div>
          </form>
        </div>
      )}

      <InPageConfirmModal
        open={Boolean(deleteTargetConv)}
        title="Delete Conversation"
        message={`Permanently delete "${deleteTargetConv?.title || ""}" and all of its messages?`}
        confirmLabel="Delete"
        variant="danger"
        loading={deletingConv}
        onCancel={() => {
          if (!deletingConv) setDeleteTargetConv(null);
        }}
        onConfirm={executeDeleteSingleConversation}
      />

      <InPageConfirmModal
        open={showClearConfirm}
        title="Clear All Conversations"
        message="Clear all conversation histories and queued prompts in this workspace?"
        confirmLabel="Clear All"
        variant="danger"
        loading={clearingChat}
        onCancel={() => {
          if (!clearingChat) setShowClearConfirm(false);
        }}
        onConfirm={executeClearChat}
      />
    </div>
  );
}
