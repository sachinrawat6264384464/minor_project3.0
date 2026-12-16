"use client";

import { useState, useEffect } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import InPageConfirmModal from "@/components/ui/InPageConfirmModal";
import { apiRequest, apiUpload, ApiError } from "@/lib/api";
import { setActiveWorkspaceId } from "@/lib/workspaceSession";
import { useWorkspaceStore } from "@/lib/workspaceStore";
import { useDeleteQueueStore } from "@/lib/deleteQueueStore";
import { Paper, Project, UploadedFileItem, SaveUploadsResponse } from "@/types";

function formatFileSize(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 KB";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function WorkspacePage() {
  const params = useParams();
  const projectId = params?.projectId as string;

  const [project, setProject] = useState<Project | null>(null);
  const [papers, setPapers] = useState<Paper[]>([]);
  const [uploadedFiles, setUploadedFiles] = useState<UploadedFileItem[]>([]);
  const [selectedUploadIds, setSelectedUploadIds] = useState<Record<string, boolean>>({});
  const [editingUploadId, setEditingUploadId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editNotes, setEditNotes] = useState("");
  const [savingUploadEdit, setSavingUploadEdit] = useState(false);
  const [savingToWorkspace, setSavingToWorkspace] = useState(false);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [pageNotice, setPageNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmModal, setConfirmModal] = useState<{
    title: string;
    message: string;
    confirmLabel: string;
    onConfirm: () => void;
  } | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<any[]>([]);
  const [searching, setSearching] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [activeTab, setActiveTab] = useState<"collection" | "discovery" | "upload">("collection");

  const storeProject = useWorkspaceStore((s) => s.projects.find((p) => p.id === projectId) || null);
  const hydrateFromSession = useWorkspaceStore((s) => s.hydrateFromSession);
  const deleteQueueState = useDeleteQueueStore((s) => s.byProject[projectId]);
  const enqueueDelete = useDeleteQueueStore((s) => s.enqueueDelete);
  const clearDeleteNotice = useDeleteQueueStore((s) => s.clearNotice);

  const effectiveProject = project || storeProject;

  const getDeleteItemStatus = (kind: "paper" | "upload", targetId: string) => {
    if (deleteQueueState?.activeItem?.kind === kind && deleteQueueState.activeItem.targetId === targetId) {
      return { state: "deleting" as const, position: 0 };
    }
    const idx = (deleteQueueState?.queue || []).findIndex(
      (q) => q.kind === kind && q.targetId === targetId
    );
    if (idx >= 0) {
      return { state: "queued" as const, position: idx + 1 };
    }
    return { state: "idle" as const, position: -1 };
  };

  useEffect(() => {
    if (projectId) {
      hydrateFromSession();
      setActiveWorkspaceId(projectId, false);
      fetchProjectData();
      fetchPapers();
      fetchUploadedFiles();
    }
  }, [projectId, hydrateFromSession]);

  useEffect(() => {
    const handleItemDeleted = (evt: Event) => {
      const detail = (evt as CustomEvent<{ projectId: string; kind: "paper" | "upload"; targetId: string }>).detail;
      if (!detail || detail.projectId !== projectId) return;
      if (detail.kind === "paper") {
        setPapers((prev) => prev.filter((item) => item.id !== detail.targetId));
        void fetchUploadedFiles();
      } else {
        setUploadedFiles((prev) => prev.filter((item) => item.id !== detail.targetId));
        setSelectedUploadIds((prev) => {
          const next = { ...prev };
          delete next[detail.targetId];
          return next;
        });
        void fetchPapers();
      }
    };
    window.addEventListener("researchlens:item-deleted", handleItemDeleted);
    return () => window.removeEventListener("researchlens:item-deleted", handleItemDeleted);
  }, [projectId]);

  const fetchUploadedFiles = async () => {
    try {
      const data = await apiRequest<UploadedFileItem[]>(`/papers/uploads/project/${projectId}`);
      setUploadedFiles(data);
    } catch {
      setUploadedFiles([]);
    }
  };

  const fetchProjectData = async () => {
    try {
      setError(null);
      const data = await apiRequest<Project>(`/projects/${projectId}`);
      setProject(data);
    } catch (err: any) {
      setProject(null);
      if (err instanceof ApiError && err.status === 401) {
        setError("Authentication required. Please sign in to view this project workspace.");
      } else {
        setError(err?.message || "Failed to load project workspace.");
      }
    }
  };

  const fetchPapers = async () => {
    try {
      const data = await apiRequest<Paper[]>(`/papers/project/${projectId}`);
      setPapers(data);
    } catch (err: any) {
      setPapers([]);
      setError((prev) => prev || err?.message || "Failed to load project papers.");
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery) return;
    try {
      setSearching(true);
      const res = await apiRequest<{ papers: any[] }>("/papers/search", {
        method: "POST",
        body: JSON.stringify({ query: searchQuery, limit: 10 })
      });
      setSearchResults(res.papers);
    } catch (err: any) {
      setError("Search error: " + (err?.message || err));
    } finally {
      setSearching(false);
    }
  };

  const handleAddPaper = async (paperData: any) => {
    try {
      const added = await apiRequest<Paper>("/papers", {
        method: "POST",
        body: JSON.stringify({
          project_id: projectId,
          title: paperData.title,
          doi: paperData.doi,
          abstract: paperData.abstract,
          authors: paperData.authors,
          year: paperData.year,
          venue: paperData.venue,
          citation_count: paperData.citation_count,
          source_url: paperData.source_url,
          pdf_url: paperData.pdf_url,
          is_open_access: paperData.is_open_access
        })
      });
      setPapers([added, ...papers]);
      window.dispatchEvent(new CustomEvent("researchlens:workspace-updated", { detail: { projectId } }));
      setError(null);
      setPageNotice(`"${added.title}" saved to your workspace collection.`);
    } catch (err: any) {
      setError("Failed to save paper: " + (err?.message || err));
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const fileList = e.target.files;
    if (!fileList || fileList.length === 0) return;

    const formData = new FormData();
    formData.append("project_id", projectId);
    Array.from(fileList).forEach((f) => formData.append("files", f));

    try {
      setUploading(true);
      setError(null);
      setUploadNotice(null);
      const uploaded = await apiUpload<UploadedFileItem[]>("/papers/uploads", formData);
      await fetchUploadedFiles();
      const autoCheck: Record<string, boolean> = { ...selectedUploadIds };
      uploaded.forEach((u) => {
        if (u.status !== "SAVED_TO_WORKSPACE") {
          autoCheck[u.id] = true;
        }
      });
      setSelectedUploadIds(autoCheck);
      setUploadNotice(
        `${uploaded.length} file(s) uploaded to your history. Select the files you want and click "Save Selected to Workspace" to index them into the RAG vector database.`
      );
    } catch (err: any) {
      setError(err?.message || "Document upload failed.");
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  };

  const handleSaveUploadsToWorkspace = async (idsToSave: string[]) => {
    if (idsToSave.length === 0) return;
    try {
      setSavingToWorkspace(true);
      setError(null);
      setUploadNotice(null);
      const res = await apiRequest<SaveUploadsResponse>("/papers/uploads/save-to-workspace", {
        method: "POST",
        body: JSON.stringify({ project_id: projectId, upload_ids: idsToSave }),
      });
      await Promise.all([fetchUploadedFiles(), fetchPapers()]);
      setSelectedUploadIds({});
      window.dispatchEvent(new CustomEvent("researchlens:workspace-updated", { detail: { projectId } }));
      setUploadNotice(
        `${res.saved_count} file(s) saved to Workspace and indexed into the RAG vector database!`
      );
    } catch (err: any) {
      setError(err?.message || "Failed to index selected files into workspace.");
    } finally {
      setSavingToWorkspace(false);
    }
  };

  const handleStartEditUpload = (u: UploadedFileItem) => {
    setEditingUploadId(u.id);
    setEditTitle(u.title);
    setEditNotes(u.notes || "");
  };

  const handleSaveEditUpload = async (uploadId: string) => {
    if (!editTitle.trim()) return;
    try {
      setSavingUploadEdit(true);
      await apiRequest<UploadedFileItem>(`/papers/uploads/${uploadId}`, {
        method: "PATCH",
        body: JSON.stringify({ title: editTitle.trim(), notes: editNotes }),
      });
      setEditingUploadId(null);
      await Promise.all([fetchUploadedFiles(), fetchPapers()]);
    } catch (err: any) {
      setError(err?.message || "Failed to update uploaded file metadata.");
    } finally {
      setSavingUploadEdit(false);
    }
  };

  const handleDeleteUploadedFile = (u: UploadedFileItem) => {
    setConfirmModal({
      title: "Delete Uploaded File",
      message: `Queue "${u.title}" for permanent deletion from Upload History, Workspace Collection, and Vector Database?`,
      confirmLabel: "Queue Delete",
      onConfirm: () => {
        enqueueDelete(projectId, "upload", u.id, u.title);
      },
    });
  };

  const handleDeletePaper = (paper: Paper) => {
    setConfirmModal({
      title: "Delete Paper from Workspace",
      message: `Queue "${paper.title}" for permanent deletion along with its indexed vector chunks?`,
      confirmLabel: "Queue Delete",
      onConfirm: () => {
        enqueueDelete(projectId, "paper", paper.id, paper.title);
      },
    });
  };

  return (
    <div className="flex h-[100dvh] overflow-hidden bg-canvas">
      <Sidebar projectId={projectId} />

      <div className="flex-1 flex flex-col min-w-0 h-[100dvh] overflow-y-auto">
        <Navbar />

        <main className="p-4 sm:p-6 md:p-8 max-w-7xl mx-auto w-full">
          {error && (
            <div className="mb-6 p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center justify-between gap-4">
              <span>{error}</span>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => setError(null)}
                  className="px-2.5 py-1 rounded-lg bg-white border border-rose-200 text-rose-700 font-semibold"
                >
                  Dismiss
                </button>
                <Link href="/?auth=login" className="px-3 py-1.5 rounded-lg bg-royal-600 text-white font-bold">
                  Sign In
                </Link>
              </div>
            </div>
          )}

          {deleteQueueState?.error && (
            <div className="mb-6 p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center justify-between gap-4">
              <span>{deleteQueueState.error}</span>
              <button
                type="button"
                onClick={() => clearDeleteNotice(projectId)}
                className="px-2.5 py-1 rounded-lg bg-white border border-rose-200 text-rose-700 font-semibold shrink-0"
              >
                Dismiss
              </button>
            </div>
          )}

          {(deleteQueueState?.activeItem || (deleteQueueState?.queue?.length ?? 0) > 0) && (
            <div className="mb-6 p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 flex flex-wrap items-center justify-between gap-3">
              <div className="space-y-0.5 min-w-0">
                <p className="font-bold truncate">
                  FIFO Delete Queue: {deleteQueueState?.activeItem ? `Deleting "${deleteQueueState.activeItem.title}"` : "Processing..."}
                </p>
                {(deleteQueueState?.queue?.length ?? 0) > 0 && (
                  <p className="text-[11px] text-amber-800 truncate">
                    {deleteQueueState.queue.length} item(s) waiting next in queue:{" "}
                    {deleteQueueState.queue.map((q) => q.title).join(" -> ")}
                  </p>
                )}
              </div>
              <span className="px-2.5 py-1 rounded-full bg-amber-100 border border-amber-300 font-bold text-[10px] shrink-0">
                {(deleteQueueState?.activeItem ? 1 : 0) + (deleteQueueState?.queue?.length ?? 0)} Remaining
              </span>
            </div>
          )}

          {deleteQueueState?.lastDeletedMessage && !deleteQueueState?.activeItem && (deleteQueueState?.queue?.length ?? 0) === 0 && (
            <div className="mb-6 p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center justify-between gap-4">
              <span className="font-medium break-all">{deleteQueueState.lastDeletedMessage}</span>
              <button
                type="button"
                onClick={() => clearDeleteNotice(projectId)}
                className="px-2.5 py-1 rounded-lg bg-white border border-emerald-200 text-emerald-700 font-semibold shrink-0"
              >
                Dismiss
              </button>
            </div>
          )}

          {pageNotice && (
            <div className="mb-6 p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center justify-between gap-4">
              <span className="font-medium break-all">{pageNotice}</span>
              <button
                type="button"
                onClick={() => setPageNotice(null)}
                className="px-2.5 py-1 rounded-lg bg-white border border-emerald-200 text-emerald-700 font-semibold shrink-0"
              >
                Dismiss
              </button>
            </div>
          )}

          {/* Workspace Title Header */}
          <div className="flex flex-col md:flex-row md:items-center justify-between mb-6 sm:mb-8 gap-4 pb-4 sm:pb-6 border-b border-royal-border">
            <div className="min-w-0">
              <div className="flex items-center gap-2 mb-2">
                <span className="px-3 py-1 rounded-full bg-royal-100 text-royal-700 font-bold text-xs">
                  {effectiveProject?.research_topic || "Research Workspace"}
                </span>
              </div>
              <h1 className="text-xl sm:text-2xl font-extrabold text-slate-900 tracking-tight">{effectiveProject?.title}</h1>
              <p className="text-xs text-slate-500 mt-1">{effectiveProject?.primary_question}</p>
            </div>

            {/* Quick Action Buttons */}
            <div className="flex flex-wrap items-center gap-2 sm:gap-3">
              <button
                onClick={() => {
                  const shareUrl = `${window.location.origin}/workspace/${projectId}?role=advisor`;
                  navigator.clipboard.writeText(shareUrl);
                  setPageNotice(`Advisor review link copied to clipboard: ${shareUrl}`);
                }}
                className="px-3 py-2 sm:px-3.5 sm:py-2.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold text-xs border border-slate-300 transition"
                title="Copy shareable link for thesis supervisor or co-author"
              >
                Share with Advisor
              </button>
              <Link
                href={`/chat/${projectId}`}
                className="px-3 py-2 sm:px-3.5 sm:py-2.5 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-semibold text-xs shadow-royal transition"
              >
                Start Research Chat
              </Link>
              <Link
                href={`/research-gaps/${projectId}`}
                className="px-3 py-2 sm:px-3.5 sm:py-2.5 rounded-xl bg-royal-gradient text-white font-semibold text-xs shadow-royal hover:opacity-95 transition"
              >
                Find Research Gaps
              </Link>
            </div>
          </div>

          {/* Workspace Navigation Tabs */}
          <div className="flex items-center gap-4 mb-6 sm:mb-8 border-b border-slate-200 overflow-x-auto whitespace-nowrap">
            <button
              onClick={() => setActiveTab("collection")}
              className={`pb-3 font-semibold text-xs sm:text-sm transition relative shrink-0 ${
                activeTab === "collection" ? "text-royal-600 border-b-2 border-royal-600" : "text-slate-500 hover:text-slate-900"
              }`}
            >
              Paper Collection ({papers.length})
            </button>
            <button
              onClick={() => setActiveTab("discovery")}
              className={`pb-3 font-semibold text-xs sm:text-sm transition relative shrink-0 ${
                activeTab === "discovery" ? "text-royal-600 border-b-2 border-royal-600" : "text-slate-500 hover:text-slate-900"
              }`}
            >
              Academic Search Discovery
            </button>
            <button
              onClick={() => setActiveTab("upload")}
              className={`pb-3 font-semibold text-xs sm:text-sm transition relative shrink-0 ${
                activeTab === "upload" ? "text-royal-600 border-b-2 border-royal-600" : "text-slate-500 hover:text-slate-900"
              }`}
            >
              Upload PDF &amp; DOCX ({uploadedFiles.length})
            </button>
          </div>

          {/* TAB 1: Paper Collection */}
          {activeTab === "collection" && (
            <div className="space-y-4">
              {papers.map((p) => {
                const delStatus = getDeleteItemStatus("paper", p.id);
                return (
                <div key={p.id} className="glass-royal-card p-4 sm:p-6 rounded-2xl flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-2">
                      <span className="px-2.5 py-0.5 rounded-full bg-emerald-100 text-emerald-800 font-bold text-[11px]">
                        {p.ingestion_status}
                      </span>
                      {delStatus.state === "deleting" && (
                        <span className="px-2.5 py-0.5 rounded-full bg-rose-100 text-rose-800 font-bold text-[10px] animate-pulse">
                          Deleting...
                        </span>
                      )}
                      {delStatus.state === "queued" && (
                        <span className="px-2.5 py-0.5 rounded-full bg-amber-100 text-amber-800 font-bold text-[10px]">
                          Queued #{delStatus.position}
                        </span>
                      )}
                      {p.year && <span className="text-xs text-slate-400">• {p.year}</span>}
                      {p.venue && <span className="text-xs text-slate-400">• {p.venue}</span>}
                    </div>

                    <h3 className="text-base font-bold text-slate-900 mb-1">{p.title}</h3>
                    <p className="text-xs text-slate-500 mb-2">
                      Authors: {p.authors?.join(", ") || "Unknown Authors"}
                    </p>
                    {p.abstract && (
                      <p className="text-xs text-slate-600 line-clamp-2 leading-relaxed">{p.abstract}</p>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      href={`/papers/${p.id}`}
                      className="px-3.5 py-2 rounded-xl bg-royal-50 hover:bg-royal-100 text-royal-700 font-semibold text-xs border border-royal-200 transition whitespace-nowrap"
                    >
                      Inspect Analysis
                    </Link>
                    {p.source_url && (
                      <a
                        href={p.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="px-3 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-600 hover:text-royal-600 hover:border-royal-300 transition"
                      >
                        Source
                      </a>
                    )}
                    <button
                      type="button"
                      onClick={() => handleDeletePaper(p)}
                      disabled={delStatus.state !== "idle"}
                      className="px-3 py-2 rounded-xl border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-700 font-semibold text-xs transition disabled:opacity-50"
                    >
                      {delStatus.state === "deleting"
                        ? "Deleting..."
                        : delStatus.state === "queued"
                        ? `Queued #${delStatus.position}`
                        : "Delete"}
                    </button>
                  </div>
                </div>
                );
              })}
            </div>
          )}

          {/* TAB 2: Academic Discovery */}
          {activeTab === "discovery" && (
            <div>
              <form onSubmit={handleSearch} className="flex flex-col sm:flex-row gap-2.5 sm:gap-3 mb-6 sm:mb-8">
                <div className="flex-1 bg-white border border-slate-300 px-3.5 sm:px-4 py-2 sm:py-2.5 rounded-xl focus-within:border-royal-600">
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search academic papers by title, keywords, or DOI..."
                    className="w-full bg-transparent border-none outline-none text-xs sm:text-sm text-slate-800 placeholder-slate-400"
                  />
                </div>
                <button
                  type="submit"
                  disabled={searching}
                  className="w-full sm:w-auto px-5 sm:px-6 py-2.5 bg-royal-600 hover:bg-royal-700 text-white font-semibold text-xs sm:text-sm rounded-xl shadow-royal"
                >
                  {searching ? "Searching..." : "Search Papers"}
                </button>
              </form>

              <div className="space-y-4">
                {searchResults.map((item, idx) => (
                  <div key={idx} className="glass-royal-card p-4 sm:p-6 rounded-2xl flex flex-col md:flex-row items-start justify-between gap-4">
                    <div className="flex-1">
                      <div className="flex items-center gap-2 mb-1">
                        <span className="text-xs font-semibold text-royal-600">{item.venue || "Academic Venue"}</span>
                        <span className="text-xs text-slate-400">• {item.year}</span>
                        <span className="text-xs text-slate-400">• Citations: {item.citation_count}</span>
                      </div>
                      <h4 className="text-base font-bold text-slate-900 mb-1">{item.title}</h4>
                      <p className="text-xs text-slate-500 mb-2">Authors: {item.authors?.join(", ")}</p>
                      <p className="text-xs text-slate-600 line-clamp-3">{item.abstract}</p>
                    </div>

                    <button
                      onClick={() => handleAddPaper(item)}
                      className="px-4 py-2 rounded-xl bg-royal-50 hover:bg-royal-100 text-royal-700 font-semibold text-xs border border-royal-200 whitespace-nowrap"
                    >
                      + Save to Workspace
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* TAB 3: Upload PDF & DOCX + Persistent History CRUD */}
          {activeTab === "upload" && (
            <div className="space-y-6">
              <div className="glass-royal-card p-6 sm:p-10 rounded-3xl text-center max-w-2xl mx-auto border-2 border-dashed border-royal-300">
                <h3 className="text-base sm:text-lg font-bold text-slate-900 mb-2">
                  Upload Research Documents (.PDF &amp; .DOCX)
                </h3>
                <p className="text-xs text-slate-500 mb-5 max-w-md mx-auto leading-relaxed">
                  Upload one or multiple PDF / Word (.docx) files into your Upload History first, manage or rename them, and choose which files to save &amp; index into your workspace vector database.
                </p>

                <label className="inline-block px-6 py-3 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs sm:text-sm shadow-royal cursor-pointer transition">
                  {uploading ? "Uploading Files..." : "Choose PDF / DOCX Files"}
                  <input
                    type="file"
                    accept=".pdf,.docx"
                    multiple
                    disabled={uploading}
                    onChange={handleFileUpload}
                    className="hidden"
                  />
                </label>

                {uploading && (
                  <div className="mt-4 text-xs text-royal-600 font-semibold animate-pulse">
                    Saving files to your Upload History...
                  </div>
                )}
              </div>

              {uploadNotice && (
                <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-900 flex flex-wrap items-center justify-between gap-3">
                  <span className="font-semibold">{uploadNotice}</span>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => setActiveTab("collection")}
                      className="px-3 py-1.5 rounded-lg bg-white border border-emerald-300 text-emerald-800 font-bold hover:bg-emerald-100/60"
                    >
                      View Paper Collection
                    </button>
                    <Link
                      href={`/chat/${projectId}`}
                      className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold"
                    >
                      Open Research Chat
                    </Link>
                  </div>
                </div>
              )}

              {/* Persistent Upload History & CRUD Management */}
              <div className="glass-royal-card p-4 sm:p-6 rounded-2xl space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-200">
                  <div>
                    <h4 className="text-sm sm:text-base font-extrabold text-slate-900">
                      Uploaded Files History ({uploadedFiles.length})
                    </h4>
                    <p className="text-[11px] text-slate-500">
                      Select uploaded files to store in your Workspace Vector DB (RAG), edit details, or delete permanently from database.
                    </p>
                  </div>

                  {uploadedFiles.length > 0 && (
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          const allSelected = uploadedFiles.every((u) => selectedUploadIds[u.id]);
                          if (allSelected) {
                            setSelectedUploadIds({});
                          } else {
                            const next: Record<string, boolean> = {};
                            uploadedFiles.forEach((u) => {
                              next[u.id] = true;
                            });
                            setSelectedUploadIds(next);
                          }
                        }}
                        className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold border border-slate-300"
                      >
                        {uploadedFiles.every((u) => selectedUploadIds[u.id]) ? "Unselect All" : "Select All"}
                      </button>

                      <button
                        type="button"
                        disabled={
                          savingToWorkspace ||
                          Object.values(selectedUploadIds).filter(Boolean).length === 0
                        }
                        onClick={() =>
                          handleSaveUploadsToWorkspace(
                            uploadedFiles.filter((u) => selectedUploadIds[u.id]).map((u) => u.id)
                          )
                        }
                        className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold shadow-sm disabled:opacity-50"
                      >
                        {savingToWorkspace
                          ? "Indexing into Vector DB..."
                          : `Save Selected (${Object.values(selectedUploadIds).filter(Boolean).length}) to Workspace`}
                      </button>
                    </div>
                  )}
                </div>

                {uploadedFiles.length === 0 ? (
                  <div className="py-8 text-center text-xs text-slate-500">
                    No files uploaded yet in this workspace. Choose one or more <code className="px-1 py-0.5 bg-slate-100 rounded">.pdf</code> or <code className="px-1 py-0.5 bg-slate-100 rounded">.docx</code> files above to get started.
                  </div>
                ) : (
                  <div className="space-y-3">
                    {uploadedFiles.map((u) => {
                      const isEditing = editingUploadId === u.id;
                      const isSaved = u.status === "SAVED_TO_WORKSPACE";

                      return (
                        <div
                          key={u.id}
                          className="p-4 rounded-xl bg-slate-50/80 border border-slate-200 flex flex-col lg:flex-row lg:items-center justify-between gap-4"
                        >
                          <div className="flex items-start gap-3 flex-1 min-w-0">
                            <input
                              type="checkbox"
                              checked={Boolean(selectedUploadIds[u.id])}
                              onChange={() =>
                                setSelectedUploadIds((prev) => ({ ...prev, [u.id]: !prev[u.id] }))
                              }
                              className="mt-1 w-4 h-4 rounded border-slate-300 text-royal-600 cursor-pointer shrink-0"
                            />

                            <div className="flex-1 min-w-0">
                              <div className="flex flex-wrap items-center gap-2 mb-1.5">
                                <span className="px-2 py-0.5 rounded bg-slate-200 text-slate-800 font-mono font-bold text-[10px] uppercase">
                                  {u.file_type}
                                </span>
                                <span
                                  className={`px-2.5 py-0.5 rounded-full font-bold text-[10px] uppercase ${
                                    isSaved
                                      ? "bg-emerald-100 text-emerald-800 border border-emerald-200"
                                      : u.status === "FAILED"
                                      ? "bg-rose-100 text-rose-800 border border-rose-200"
                                      : "bg-amber-100 text-amber-800 border border-amber-200"
                                  }`}
                                >
                                  {isSaved
                                    ? `Saved in Workspace (${u.chunks_count} chunks)`
                                    : u.status === "FAILED"
                                    ? "Indexing Failed"
                                    : "Uploaded (Ready to Save)"}
                                </span>
                                <span className="text-[11px] text-slate-400">
                                  {formatFileSize(u.file_size)}
                                </span>
                                <span className="text-[11px] text-slate-400">
                                  • {new Date(u.created_at).toLocaleDateString()}
                                </span>
                              </div>

                              {isEditing ? (
                                <div className="space-y-2 mt-2">
                                  <input
                                    type="text"
                                    value={editTitle}
                                    onChange={(e) => setEditTitle(e.target.value)}
                                    placeholder="Document title"
                                    className="w-full px-3 py-1.5 rounded-lg border border-slate-300 bg-white text-base sm:text-xs font-semibold text-slate-900 outline-none focus:border-royal-500"
                                  />
                                  <input
                                    type="text"
                                    value={editNotes}
                                    onChange={(e) => setEditNotes(e.target.value)}
                                    placeholder="Optional notes..."
                                    className="w-full px-3 py-1.5 rounded-lg border border-slate-300 bg-white text-base sm:text-xs text-slate-700 outline-none focus:border-royal-500"
                                  />
                                  <div className="flex gap-2">
                                    <button
                                      type="button"
                                      disabled={savingUploadEdit}
                                      onClick={() => handleSaveEditUpload(u.id)}
                                      className="px-3 py-1 rounded-lg bg-royal-600 text-white text-xs font-bold hover:bg-royal-700 disabled:opacity-50"
                                    >
                                      {savingUploadEdit ? "Saving..." : "Save Changes"}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setEditingUploadId(null)}
                                      className="px-3 py-1 rounded-lg bg-white border border-slate-300 text-slate-700 text-xs font-semibold"
                                    >
                                      Cancel
                                    </button>
                                  </div>
                                </div>
                              ) : (
                                <>
                                  <p className="text-sm font-bold text-slate-900 truncate">{u.title}</p>
                                  <p className="text-[11px] font-mono text-slate-500 truncate">{u.filename}</p>
                                  {u.notes && (
                                    <p className="text-xs text-slate-600 mt-1">{u.notes}</p>
                                  )}
                                  {u.error_message && (
                                    <p className="text-xs text-rose-700 mt-1">{u.error_message}</p>
                                  )}
                                </>
                              )}
                            </div>
                          </div>

                          <div className="flex flex-wrap items-center gap-2 shrink-0">
                            <button
                              type="button"
                              disabled={savingToWorkspace}
                              onClick={() => handleSaveUploadsToWorkspace([u.id])}
                              className={`px-3.5 py-2 rounded-xl font-bold text-xs transition ${
                                isSaved
                                  ? "bg-white border border-emerald-300 text-emerald-700 hover:bg-emerald-50"
                                  : "bg-royal-600 hover:bg-royal-700 text-white shadow-sm"
                              } disabled:opacity-50`}
                            >
                              {isSaved ? "Re-Index to Vector DB" : "Save to Workspace"}
                            </button>

                            <button
                              type="button"
                              onClick={() => handleStartEditUpload(u)}
                              className="px-3 py-2 rounded-xl bg-white hover:bg-slate-100 text-slate-700 font-semibold text-xs border border-slate-300 transition"
                            >
                              Edit
                            </button>

                            {(() => {
                              const upDel = getDeleteItemStatus("upload", u.id);
                              return (
                                <button
                                  type="button"
                                  disabled={upDel.state !== "idle"}
                                  onClick={() => handleDeleteUploadedFile(u)}
                                  className="px-3 py-2 rounded-xl bg-rose-50 hover:bg-rose-100 text-rose-700 font-semibold text-xs border border-rose-200 transition disabled:opacity-50"
                                >
                                  {upDel.state === "deleting"
                                    ? "Deleting..."
                                    : upDel.state === "queued"
                                    ? `Queued #${upDel.position}`
                                    : "Delete"}
                                </button>
                              );
                            })()}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          )}
        </main>
      </div>

      <InPageConfirmModal
        open={Boolean(confirmModal)}
        title={confirmModal?.title || "Confirm Action"}
        message={confirmModal?.message || ""}
        confirmLabel={confirmModal?.confirmLabel || "Delete"}
        variant="danger"
        loading={false}
        onCancel={() => setConfirmModal(null)}
        onConfirm={() => {
          if (!confirmModal) return;
          confirmModal.onConfirm();
          setConfirmModal(null);
        }}
      />
    </div>
  );
}
