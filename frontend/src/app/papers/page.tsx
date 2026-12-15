"use client";

import { useState, useEffect } from "react";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import { Search, Plus, ExternalLink, CheckCircle2, Layers, Database, MessageSquare } from "lucide-react";
import Link from "next/link";
import { apiRequest, ApiError } from "@/lib/api";
import { Project } from "@/types";

export default function GlobalPapersPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [query, setQuery] = useState("");
  const [source, setSource] = useState("all");
  const [openAccessOnly, setOpenAccessOnly] = useState(false);
  const [results, setResults] = useState<any[]>([]);
  const [selectedIndices, setSelectedIndices] = useState<Record<number, boolean>>({});
  const [savedIndices, setSavedIndices] = useState<Record<number, boolean>>({});
  const [savingIdx, setSavingIdx] = useState<number | null>(null);
  const [batchSaving, setBatchSaving] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    loadProjects();
  }, []);

  const loadProjects = async () => {
    try {
      const data = await apiRequest<Project[]>("/projects");
      setProjects(data);
      if (data.length > 0) {
        setSelectedProjectId(data[0].id);
      }
    } catch {
      setProjects([]);
    }
  };

  const ensureProjectId = async (): Promise<string> => {
    if (selectedProjectId) return selectedProjectId;
    const created = await apiRequest<Project>("/projects", {
      method: "POST",
      body: JSON.stringify({
        title: query.trim().slice(0, 60) || "Research Workspace",
        research_topic: query.trim() || "Literature Discovery",
        primary_question: "What are the key methodologies, findings, and limitations?",
      }),
    });
    setProjects([created]);
    setSelectedProjectId(created.id);
    return created.id;
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;

    try {
      setLoading(true);
      setStatusMessage(null);
      setSelectedIndices({});
      setSavedIndices({});
      const resp = await apiRequest<{ papers: any[] }>("/papers/search", {
        method: "POST",
        body: JSON.stringify({
          query,
          source,
          limit: 15,
        }),
      });
      let filtered = resp.papers || [];
      if (openAccessOnly) {
        filtered = filtered.filter((p) => p.is_open_access);
      }
      setResults(filtered);
    } catch (err: any) {
      alert("Search error: " + (err?.message || err));
    } finally {
      setLoading(false);
    }
  };

  const indexPapersToVectorDB = async (items: any[], indicesToMark: number[]) => {
    const projectId = await ensureProjectId();
    const payload = {
      project_id: projectId,
      papers: items.map((p) => ({
        title: p.title,
        doi: p.doi || null,
        abstract: p.abstract || null,
        authors: p.authors || [],
        year: p.year || 2024,
        venue: p.venue || null,
        citation_count: p.citation_count || 0,
        source_url: p.source_url || null,
        pdf_url: p.pdf_url || null,
        is_open_access: Boolean(p.is_open_access),
      })),
    };

    const resp = await apiRequest<{ status: string; count: number }>("/papers/batch-process", {
      method: "POST",
      body: JSON.stringify(payload),
    });

    const updatedSaved = { ...savedIndices };
    indicesToMark.forEach((i) => {
      updatedSaved[i] = true;
    });
    setSavedIndices(updatedSaved);
    setStatusMessage(
      `${resp.count || items.length} paper(s) chunked, embedded (384-d BGE), and saved to Vector Database.`
    );
  };

  const handleSaveSingle = async (item: any, idx: number) => {
    try {
      setSavingIdx(idx);
      setStatusMessage(null);
      await indexPapersToVectorDB([item], [idx]);
    } catch (err: any) {
      if (err instanceof ApiError && err.status === 401) {
        alert("Please sign in first to save and embed papers into your Vector Database.");
      } else {
        alert("Failed to embed and save paper: " + (err?.message || err));
      }
    } finally {
      setSavingIdx(null);
    }
  };

  const handleSaveSelected = async () => {
    const chosenIndices = Object.keys(selectedIndices)
      .map(Number)
      .filter((i) => selectedIndices[i] && results[i]);
    if (chosenIndices.length === 0) return;

    try {
      setBatchSaving(true);
      setStatusMessage(null);
      await indexPapersToVectorDB(
        chosenIndices.map((i) => results[i]),
        chosenIndices
      );
      setSelectedIndices({});
    } catch (err: any) {
      if (err instanceof ApiError && err.status === 401) {
        alert("Please sign in first to save and embed papers into your Vector Database.");
      } else {
        alert("Batch indexing error: " + (err?.message || err));
      }
    } finally {
      setBatchSaving(false);
    }
  };

  const selectedCount = Object.values(selectedIndices).filter(Boolean).length;

  return (
    <div className="flex h-screen overflow-hidden bg-canvas">
      <Sidebar projectId={selectedProjectId || undefined} />

      <div className="flex-1 flex flex-col min-w-0 h-screen overflow-y-auto">
        <Navbar />

        <main className="p-8 max-w-7xl mx-auto w-full">
          {/* Header */}
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-8 pb-6 border-b border-royal-border">
            <div>
              <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">Academic Discovery Engine</h1>
              <p className="text-xs text-slate-500 mt-1">
                Search papers, select results, and embed them into your Neon pgvector Database for RAG chat.
              </p>
            </div>

            <div className="flex items-center gap-2 bg-white px-4 py-2.5 rounded-xl border border-royal-border shadow-sm self-start md:self-auto">
              <Layers className="w-4 h-4 text-royal-600" />
              <div className="text-left">
                <span className="text-[10px] font-bold text-slate-400 block uppercase tracking-wider">Target Vector Workspace</span>
                <select
                  value={selectedProjectId}
                  onChange={(e) => setSelectedProjectId(e.target.value)}
                  className="text-xs font-bold text-slate-800 bg-transparent outline-none cursor-pointer"
                >
                  {projects.length === 0 ? (
                    <option value="">Auto-create workspace on save</option>
                  ) : (
                    projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.title}
                      </option>
                    ))
                  )}
                </select>
              </div>
            </div>
          </div>

          {statusMessage && (
            <div className="mb-6 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-900 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 font-semibold">
                <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                <span>{statusMessage}</span>
              </div>
              {selectedProjectId && (
                <Link
                  href={`/chat/${selectedProjectId}`}
                  className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold flex items-center gap-1.5"
                >
                  <MessageSquare className="w-3.5 h-3.5" /> Open RAG Chat
                </Link>
              )}
            </div>
          )}

          {/* Search Bar & Filters Form */}
          <form onSubmit={handleSearch} className="glass-royal-card p-6 rounded-2xl mb-8 space-y-4">
            <div className="flex gap-3">
              <div className="flex-1 flex items-center gap-3 bg-white border border-slate-300 px-4 py-3 rounded-xl focus-within:border-royal-600">
                <Search className="w-4 h-4 text-slate-400" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search by topic, keywords, authors, or DOI (e.g. Vision Transformers Medical Segmentation)..."
                  className="w-full bg-transparent border-none outline-none text-sm text-slate-800 placeholder-slate-400 font-medium"
                />
              </div>

              <button
                type="submit"
                disabled={loading}
                className="px-8 py-3 bg-royal-gradient hover:opacity-95 text-white font-bold text-sm rounded-xl shadow-royal flex items-center gap-2"
              >
                {loading ? "Searching..." : "Search Papers"}
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-6 pt-2 text-xs">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-slate-600">Source Connector:</span>
                <select
                  value={source}
                  onChange={(e) => setSource(e.target.value)}
                  className="px-3 py-1.5 bg-white border border-slate-300 rounded-lg outline-none font-semibold text-slate-700"
                >
                  <option value="all">All Academic Providers (Unified)</option>
                  <option value="serpapi">Google Scholar (SerpAPI)</option>
                  <option value="paperswithcode">Papers With Code (Code & Models)</option>
                  <option value="scopus">Scopus (Elsevier Peer-Reviewed)</option>
                  <option value="openalex">OpenAlex API</option>
                  <option value="semanticscholar">Semantic Scholar API</option>
                </select>
              </div>

              <label className="flex items-center gap-2 cursor-pointer font-semibold text-slate-700">
                <input
                  type="checkbox"
                  checked={openAccessOnly}
                  onChange={(e) => setOpenAccessOnly(e.target.checked)}
                  className="rounded text-royal-600 focus:ring-royal-500"
                />
                Open-Access PDF Available Only
              </label>
            </div>
          </form>

          {results.length > 0 && selectedCount > 0 && (
            <div className="mb-6 p-4 rounded-2xl bg-royal-50 border border-royal-200 flex items-center justify-between gap-4">
              <span className="text-xs font-bold text-slate-800">
                {selectedCount} paper(s) selected for Vector DB embedding
              </span>
              <button
                type="button"
                onClick={handleSaveSelected}
                disabled={batchSaving}
                className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs flex items-center gap-2 disabled:opacity-50"
              >
                <Database className="w-3.5 h-3.5" />
                {batchSaving ? "Embedding & Saving..." : `Embed & Save ${selectedCount} Selected to Vector DB`}
              </button>
            </div>
          )}

          {/* Results List */}
          <div className="space-y-4">
            {results.map((item, idx) => (
              <div key={idx} className="glass-royal-card p-6 rounded-2xl flex flex-col md:flex-row items-start justify-between gap-4">
                <div className="flex items-start gap-3 flex-1">
                  <input
                    type="checkbox"
                    checked={Boolean(selectedIndices[idx])}
                    onChange={() =>
                      setSelectedIndices((prev) => ({ ...prev, [idx]: !prev[idx] }))
                    }
                    className="mt-1.5 w-4 h-4 rounded border-slate-300 text-royal-600 cursor-pointer"
                  />
                  <div className="flex-1">
                    <div className="flex flex-wrap items-center gap-2 mb-2">
                      <span className="px-2.5 py-0.5 rounded-full bg-royal-100 text-royal-700 font-bold text-[11px]">
                        {item.venue || "Academic Publication"}
                      </span>
                      {item.year && <span className="text-xs text-slate-400">• Year: {item.year}</span>}
                      <span className="text-xs text-slate-400">• Citations: {item.citation_count || 0}</span>
                      {item.source && (
                        <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-blue-100 text-blue-800">
                          {item.source}
                        </span>
                      )}
                      {item.is_open_access && (
                        <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 text-[10px] font-bold">
                          OPEN ACCESS PDF
                        </span>
                      )}
                      {(item.has_code || item.github_repo) && (
                        <span className="px-2 py-0.5 rounded bg-indigo-100 text-indigo-800 text-[10px] font-bold">
                          CODE REPO
                        </span>
                      )}
                    </div>

                    <h3 className="text-base font-bold text-slate-900 mb-1">{item.title}</h3>
                    <p className="text-xs text-slate-500 mb-2">Authors: {item.authors?.join(", ") || "Unknown"}</p>
                    <p className="text-xs text-slate-600 line-clamp-3 leading-relaxed">{item.abstract || "No abstract snippet available."}</p>
                  </div>
                </div>

                <div className="flex flex-col gap-2">
                  <button
                    onClick={() => handleSaveSingle(item, idx)}
                    disabled={savingIdx === idx || savedIndices[idx]}
                    className={`px-4 py-2 rounded-xl font-semibold text-xs flex items-center gap-1.5 whitespace-nowrap ${
                      savedIndices[idx]
                        ? "bg-emerald-600 text-white"
                        : "bg-royal-600 hover:bg-royal-700 text-white shadow-royal"
                    } disabled:opacity-70`}
                  >
                    {savedIndices[idx] ? (
                      <>
                        <CheckCircle2 className="w-4 h-4" /> Saved in Vector DB
                      </>
                    ) : savingIdx === idx ? (
                      "Embedding..."
                    ) : (
                      <>
                        <Plus className="w-4 h-4" /> Embed & Save to Vector DB
                      </>
                    )}
                  </button>
                  {item.github_repo && (
                    <a
                      href={item.github_repo}
                      target="_blank"
                      rel="noreferrer"
                      className="px-4 py-2 rounded-xl bg-purple-50 text-purple-700 hover:bg-purple-100 font-semibold text-xs border border-purple-200 flex items-center justify-center gap-1.5"
                    >
                      <ExternalLink className="w-3.5 h-3.5" /> View GitHub Code
                    </a>
                  )}
                  {item.source_url && (
                    <a
                      href={item.source_url}
                      target="_blank"
                      rel="noreferrer"
                      className="px-4 py-2 rounded-xl bg-royal-50 text-royal-700 hover:bg-royal-100 font-semibold text-xs border border-royal-200 flex items-center justify-center gap-1.5"
                    >
                      <ExternalLink className="w-3.5 h-3.5" /> View Source
                    </a>
                  )}
                </div>
              </div>
            ))}
          </div>
        </main>
      </div>
    </div>
  );
}
