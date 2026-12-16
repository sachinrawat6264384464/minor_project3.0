"use client";

import { useState, useEffect, useRef } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import ReactMarkdown from "react-markdown";
import { ArrowUp, Square, X, Zap } from "lucide-react";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import InPageConfirmModal from "@/components/ui/InPageConfirmModal";
import { apiRequest, ApiError } from "@/lib/api";
import { setActiveWorkspaceId } from "@/lib/workspaceSession";
import { useChatQueueStore, WELCOME_MESSAGE } from "@/lib/chatQueueStore";
import { useWorkspaceStore } from "@/lib/workspaceStore";
import { Citation, Project } from "@/types";

export default function ResearchChatPage() {
  const params = useParams();
  const projectId = (params?.projectId as string) || "";

  const [project, setProject] = useState<Project | null>(null);
  const [projectError, setProjectError] = useState<string | null>(null);
  const [inputMsg, setInputMsg] = useState("");
  const [strategy, setStrategy] = useState<"hybrid" | "dense" | "bm25">("hybrid");
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [showClearConfirm, setShowClearConfirm] = useState(false);
  const [clearingChat, setClearingChat] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const storeProject = useWorkspaceStore((s) => s.projects.find((p) => p.id === projectId) || null);
  const hydrateFromSession = useWorkspaceStore((s) => s.hydrateFromSession);
  const effectiveProject = project || storeProject;

  const projectChat = useChatQueueStore((s) => s.byProject[projectId]);
  const ensureProjectLoaded = useChatQueueStore((s) => s.ensureProjectLoaded);
  const enqueueMessage = useChatQueueStore((s) => s.enqueueMessage);
  const stopCurrentGeneration = useChatQueueStore((s) => s.stopCurrentGeneration);
  const prioritizeAndRunQueuedItem = useChatQueueStore((s) => s.prioritizeAndRunQueuedItem);
  const removeQueuedItem = useChatQueueStore((s) => s.removeQueuedItem);
  const clearHistory = useChatQueueStore((s) => s.clearHistory);

  const messages = projectChat?.messages && projectChat.messages.length > 0 ? projectChat.messages : [WELCOME_MESSAGE];
  const queue = projectChat?.queue || [];
  const loading = Boolean(projectChat?.isProcessing);
  const activePrompt = projectChat?.activePrompt || null;
  const apiError = projectError || projectChat?.apiError || null;

  useEffect(() => {
    setSelectedCitation(null);
    if (projectId) {
      hydrateFromSession();
      setActiveWorkspaceId(projectId, false);
      fetchProjectInfo();
      void ensureProjectLoaded(projectId);
    } else {
      setProjectError("No project selected. Please open a workspace from the Dashboard.");
    }
  }, [projectId, ensureProjectLoaded, hydrateFromSession]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, loading, queue.length]);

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
      prompt: "What are the key limitations, threats to validity, and bottlenecks reported across these indexed papers?"
    },
    {
      label: "Methodology Comparison",
      prompt: "Compare the baseline models, datasets, and experimental evaluation metrics used in these papers."
    },
    {
      label: "Open Research Gaps",
      prompt: "What unaddressed research questions or future directions do the authors explicitly propose?"
    },
    {
      label: "Architectural Synthesis",
      prompt: "Summarize the core technical novelties, algorithms, and architectural mechanisms introduced in these papers."
    }
  ];

  const handleSendMessage = (textToSend?: string, interruptNow = false) => {
    const text = (textToSend ?? inputMsg).trim();
    if (!text || !projectId) return;
    if (!textToSend) {
      setInputMsg("");
    }
    enqueueMessage(projectId, text, strategy, interruptNow);
  };

  const handleCopy = (id: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const handleClearChat = () => {
    setShowClearConfirm(true);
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

  return (
    <div className="flex h-[100dvh] overflow-hidden bg-slate-50/75">
      <Sidebar projectId={projectId} />

      <div className="flex-1 flex flex-col min-w-0 h-[100dvh] overflow-hidden">
        <Navbar />

        <div className="flex-1 flex flex-col lg:flex-row h-full overflow-hidden">
          {/* Main Chat Interface */}
          <div className="flex-1 flex flex-col justify-between overflow-hidden bg-white/60 backdrop-blur-md">
            {/* Top Workspace Header Bar */}
            <div className="flex flex-wrap items-center justify-between px-4 sm:px-6 py-3 bg-white border-b border-slate-200/80 shadow-xs gap-2 z-10">
              <div className="min-w-0">
                <h1 className="font-bold text-slate-900 text-xs sm:text-sm tracking-tight">
                  Research Assistant Chat
                </h1>
                <p className="text-[10px] sm:text-[11px] text-slate-500 truncate max-w-[220px] sm:max-w-md">
                  {effectiveProject
                    ? `${effectiveProject.title} • ${effectiveProject.paper_count ?? 0} papers in workspace`
                    : "Syncing workspace..."}
                </p>
              </div>

              {/* Clear Chat Button */}
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleClearChat}
                  className="px-3 py-1.5 rounded-xl text-xs font-semibold text-slate-600 hover:text-rose-600 hover:bg-rose-50 border border-slate-200 transition"
                >
                  Clear
                </button>
              </div>
            </div>

            {/* Messages Scroll Area */}
            <div className="flex-1 overflow-y-auto px-3 sm:px-6 py-4 sm:py-6 space-y-4 sm:space-y-6">
              {apiError && (
                <div className="max-w-4xl mx-auto p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 font-medium">
                  {apiError}
                </div>
              )}
              {/* Hero Banner when conversation is fresh (wait for history hydration so saved chats never flash empty on refresh) */}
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

                  {/* Starter Prompt Cards */}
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
                  {/* Message Bubble Card */}
                  <div className={`flex-1 rounded-2xl p-3.5 sm:p-5 text-xs sm:text-sm leading-relaxed transition min-w-0 ${
                    msg.role === "user"
                      ? "bg-gradient-to-r from-royal-700 to-royal-600 text-white rounded-tr-xs shadow-md max-w-[88%] sm:max-w-xl ml-auto"
                      : "bg-white border border-slate-200/90 text-slate-800 rounded-tl-xs shadow-xs"
                  }`}>
                    {/* Header info */}
                    <div className="flex items-center justify-between mb-2">
                      <span className={`text-[11px] font-bold ${
                        msg.role === "user" ? "text-royal-200" : "text-royal-600 uppercase tracking-wider"
                      }`}>
                        {msg.role === "user" ? "You" : "AI Research Assistant"}
                      </span>

                      {/* Copy Message Action */}
                      <button
                        type="button"
                        onClick={() => handleCopy(msg.id, msg.content)}
                        className={`text-[11px] opacity-70 hover:opacity-100 transition ${
                          msg.role === "user" ? "text-white" : "text-slate-500"
                        }`}
                      >
                        {copiedId === msg.id ? "Copied" : "Copy"}
                      </button>
                    </div>

                    {/* Content */}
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
                              <h3 className="text-sm font-extrabold text-slate-900 mt-3 mb-1.5">
                                {children}
                              </h3>
                            ),
                            h3: ({ children }) => (
                              <h4 className="text-[13px] font-bold text-slate-900 mt-2.5 mb-1">
                                {children}
                              </h4>
                            ),
                            p: ({ children }) => (
                              <p className="leading-relaxed mb-2 last:mb-0 text-slate-800">
                                {children}
                              </p>
                            ),
                            strong: ({ children }) => (
                              <strong className="font-bold text-slate-950">{children}</strong>
                            ),
                            ul: ({ children }) => (
                              <ul className="list-disc pl-5 space-y-1.5 my-2 text-slate-800">
                                {children}
                              </ul>
                            ),
                            ol: ({ children }) => (
                              <ol className="list-decimal pl-5 space-y-2 my-2 text-slate-800">
                                {children}
                              </ol>
                            ),
                            li: ({ children }) => (
                              <li className="leading-relaxed pl-0.5">{children}</li>
                            ),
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
                      <div className="whitespace-pre-line text-[13px] leading-relaxed">
                        {msg.content}
                      </div>
                    )}

                    {/* Verifiable Citation Cards */}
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
                          {msg.citations.map((c, idx) => (
                            <button
                              key={idx}
                              type="button"
                              onClick={() => setSelectedCitation(c)}
                              className={`p-2.5 rounded-xl border text-left transition ${
                                selectedCitation?.title === c.title
                                  ? "bg-royal-50 border-royal-500 shadow-xs ring-1 ring-royal-400"
                                  : "bg-slate-50/80 border-slate-200 hover:bg-slate-100/80"
                              }`}
                            >
                              <div className="min-w-0">
                                <span className="font-bold text-slate-900 block text-xs truncate">
                                  {c.title}
                                </span>
                                <div className="flex flex-wrap items-center gap-1.5 mt-1 text-[10px] text-slate-500">
                                  <span className="font-bold text-royal-700 bg-royal-100 px-1.5 py-0.5 rounded">
                                    Page {c.page_number ?? 1}
                                  </span>
                                  {c.paragraph_number && (
                                    <span className="font-semibold text-slate-700 bg-white border border-slate-200 px-1.5 py-0.5 rounded">
                                      Para #{c.paragraph_number}
                                    </span>
                                  )}
                                  <span className="truncate">{c.section_name}</span>
                                </div>
                              </div>
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              ))}

              {/* Loading Indicator */}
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
                className="max-w-4xl mx-auto bg-white border border-slate-300/80 rounded-2xl shadow-card focus-within:border-royal-500 focus-within:ring-4 focus-within:ring-royal-100 transition p-1.5 sm:p-2 flex items-center gap-1.5 sm:gap-2"
              >
                <input
                  type="text"
                  value={inputMsg}
                  onChange={(e) => setInputMsg(e.target.value)}
                  placeholder={
                    loading
                      ? "Type your next question to queue, or click Run Now..."
                      : "Ask a research question across your saved papers..."
                  }
                  className="flex-1 min-w-0 px-2.5 sm:px-3 py-1.5 sm:py-2 text-base sm:text-sm text-slate-900 placeholder-slate-400 outline-none bg-transparent"
                />

                {loading && inputMsg.trim() && (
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
                    disabled={!inputMsg.trim()}
                    title={loading ? "Add to message queue" : "Send message"}
                    className="inline-flex items-center gap-1.5 px-3.5 sm:px-4 py-2 sm:py-2.5 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs shadow-royal transition disabled:opacity-40 disabled:cursor-not-allowed shrink-0"
                  >
                    <ArrowUp className="w-3.5 h-3.5" />
                    <span>{loading ? "Queue" : "Send"}</span>
                  </button>
                )}
              </form>
              <p className="text-center text-[10px] text-slate-400 mt-1">
                All responses are grounded in the research papers saved in your workspace. Requests continue in the background across pages.
              </p>
            </div>
          </div>

          {/* Evidence Inspector Side Drawer */}
          {selectedCitation && (
            <div className="fixed inset-0 z-40 lg:static lg:inset-auto w-full lg:w-96 bg-white border-l border-slate-200 p-4 sm:p-6 overflow-y-auto flex flex-col justify-between shadow-lg">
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

                {/* Paper Details */}
                <div className="space-y-3 text-xs">
                  <div>
                    <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block mb-1">
                      Paper Title
                    </span>
                    <h4 className="font-bold text-slate-900 leading-snug">
                      {selectedCitation.title}
                    </h4>
                  </div>

                  <div className="grid grid-cols-2 gap-2 pt-1">
                    <div className="p-2.5 bg-slate-50 rounded-xl border border-slate-100">
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">
                        Page &amp; Paragraph
                      </span>
                      <span className="font-extrabold text-royal-600 text-sm">
                        Page {selectedCitation.page_number ?? 1}
                        {selectedCitation.paragraph_number ? ` • Para #${selectedCitation.paragraph_number}` : ""}
                      </span>
                    </div>
                    <div className="p-2.5 bg-slate-50 rounded-xl border border-slate-100">
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">
                        Section
                      </span>
                      <span className="font-bold text-slate-800 text-xs truncate block">
                        {selectedCitation.section_name}
                      </span>
                    </div>
                  </div>

                  {/* Verbatim Excerpt */}
                  <div className="pt-2">
                    <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block mb-1.5">
                      Exact Document Excerpt
                    </span>
                    <div className="p-4 rounded-xl bg-blue-50/50 border border-blue-200 text-slate-800 text-xs leading-relaxed italic">
                      "{selectedCitation.excerpt}"
                    </div>
                  </div>
                </div>
              </div>

              {/* Card Footer */}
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

      <InPageConfirmModal
        open={showClearConfirm}
        title="Clear Conversation History"
        message="Clear all current chat messages and queued prompts in this workspace?"
        confirmLabel="Clear Chat"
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
