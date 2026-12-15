"use client";

import { useState, useEffect } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import { apiRequest, apiUpload, ApiError } from "@/lib/api";
import { setActiveWorkspaceId, getDiscoveryStorageKey } from "@/lib/workspaceSession";
import { Paper, Project } from "@/types";

export default function WorkspacePage() {
  const params = useParams();
  const projectId = params?.projectId as string;

  const [project, setProject] = useState<Project | null>(null);
  const [papers, setPapers] = useState<Paper[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<any[]>([]);
  const [searching, setSearching] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"collection" | "discovery" | "upload">("collection");

  useEffect(() => {
    if (projectId) {
      setActiveWorkspaceId(projectId, false);
      fetchProjectData();
      fetchPapers();
    }
  }, [projectId]);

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
    } catch (err) {
      alert("Search error: " + err);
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
      alert("Paper saved to workspace collection!");
    } catch (err) {
      alert("Failed to save paper: " + err);
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const formData = new FormData();
    formData.append("project_id", projectId);
    formData.append("file", file);

    try {
      setUploading(true);
      const newPaper = await apiUpload<Paper>("/papers/upload", formData);
      setPapers([newPaper, ...papers]);
      setActiveTab("collection");
      window.dispatchEvent(new CustomEvent("researchlens:workspace-updated", { detail: { projectId } }));
      alert("PDF uploaded and queued for indexing!");
    } catch (err: any) {
      alert("PDF upload failed: " + (err?.message || err));
    } finally {
      setUploading(false);
    }
  };

  const handleDeletePaper = async (paper: Paper) => {
    if (!confirm(`Permanently delete "${paper.title}" and all its indexed vector chunks from this workspace?`)) {
      return;
    }
    try {
      setDeletingId(paper.id);
      await apiRequest(`/papers/${paper.id}`, { method: "DELETE" });
      setPapers((prev) => prev.filter((item) => item.id !== paper.id));
      try {
        sessionStorage.removeItem(getDiscoveryStorageKey(projectId));
      } catch {
        // ignore storage errors
      }
      setActiveWorkspaceId(projectId, true);
    } catch (err: any) {
      alert("Failed to delete paper: " + (err?.message || err));
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="flex h-screen overflow-hidden bg-canvas">
      <Sidebar projectId={projectId} />

      <div className="flex-1 flex flex-col min-w-0 h-screen overflow-y-auto">
        <Navbar />

        <main className="p-4 sm:p-6 md:p-8 max-w-7xl mx-auto w-full">
          {error && (
            <div className="mb-6 p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center justify-between gap-4">
              <span>{error}</span>
              <Link href="/?auth=login" className="px-3 py-1.5 rounded-lg bg-royal-600 text-white font-bold shrink-0">
                Sign In
              </Link>
            </div>
          )}

          {/* Workspace Title Header */}
          <div className="flex flex-col md:flex-row md:items-center justify-between mb-6 sm:mb-8 gap-4 pb-4 sm:pb-6 border-b border-royal-border">
            <div className="min-w-0">
              <div className="flex items-center gap-2 mb-2">
                <span className="px-3 py-1 rounded-full bg-royal-100 text-royal-700 font-bold text-xs">
                  {project?.research_topic || "Research Workspace"}
                </span>
              </div>
              <h1 className="text-xl sm:text-2xl font-extrabold text-slate-900 tracking-tight">{project?.title}</h1>
              <p className="text-xs text-slate-500 mt-1">{project?.primary_question}</p>
            </div>

            {/* Quick Action Buttons */}
            <div className="flex flex-wrap items-center gap-2 sm:gap-3">
              <button
                onClick={() => {
                  const shareUrl = `${window.location.origin}/workspace/${projectId}?role=advisor`;
                  navigator.clipboard.writeText(shareUrl);
                  alert(`Advisor review link copied to clipboard!\n\n${shareUrl}`);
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
              Upload PDF Paper
            </button>
          </div>

          {/* TAB 1: Paper Collection */}
          {activeTab === "collection" && (
            <div className="space-y-4">
              {papers.map((p) => (
                <div key={p.id} className="glass-royal-card p-4 sm:p-6 rounded-2xl flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-2">
                      <span className="px-2.5 py-0.5 rounded-full bg-emerald-100 text-emerald-800 font-bold text-[11px]">
                        {p.ingestion_status}
                      </span>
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
                      disabled={deletingId === p.id}
                      className="px-3 py-2 rounded-xl border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-700 font-semibold text-xs transition disabled:opacity-50"
                    >
                      {deletingId === p.id ? "Deleting..." : "Delete"}
                    </button>
                  </div>
                </div>
              ))}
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

          {/* TAB 3: Upload PDF */}
          {activeTab === "upload" && (
            <div className="glass-royal-card p-6 sm:p-12 rounded-3xl text-center max-w-xl mx-auto border-2 border-dashed border-royal-300">
              <h3 className="text-base sm:text-lg font-bold text-slate-900 mb-2">Upload Academic PDF Paper</h3>
              <p className="text-xs text-slate-500 mb-6">
                Automatic section extraction, page tracking, and smart indexing will run automatically.
              </p>

              <label className="inline-block px-6 py-3 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-sm shadow-royal cursor-pointer transition">
                Choose PDF File
                <input type="file" accept=".pdf" onChange={handleFileUpload} className="hidden" />
              </label>

              {uploading && (
                <div className="mt-6 text-xs text-royal-600 font-semibold animate-pulse">
                  Processing PDF and indexing sections...
                </div>
              )}
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
