"use client";

import { useState, useEffect, useMemo, useCallback } from "react";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import Link from "next/link";
import { apiRequest, ApiError } from "@/lib/api";
import { notifyWorkspaceUpdated } from "@/lib/workspaceSession";
import { Paper, Project, DOIResolvedPaper, DOISaveResponse } from "@/types";

interface ParsedSearch {
  cleanQuery: string;
  detectedCount: number | null;
  effectiveLimit: number;
}

function parseSearchQuery(rawQuery: string, explicitLimit: number | null = null): ParsedSearch {
  const text = rawQuery.replace(/\s+/g, " ").trim();
  const fallbackLimit = explicitLimit ?? 10;
  if (!text) {
    return { cleanQuery: "", detectedCount: null, effectiveLimit: fallbackLimit };
  }

  let detectedCount: number | null = null;
  let cleaned = text;

  // 1. Request verb + optional article + count: "give me a 5 health care", "top 5 healthcare"
  const reqRegex =
    /\b(?:give\s+me|find\s+me|show\s+me|get\s+me|fetch\s+me|give|find|show|get|fetch|need|want|top|best|latest|first|mujhe)\s+(?:a|an|the|about|around|only|just)?\s*(\d{1,2})\b(?![a-zA-Z0-9%])/i;
  const reqMatch = cleaned.match(reqRegex);
  if (reqMatch && reqMatch.index !== undefined) {
    const n = Number(reqMatch[1]);
    if (n >= 1 && n <= 50) {
      detectedCount = n;
      cleaned = (cleaned.slice(0, reqMatch.index) + " " + cleaned.slice(reqMatch.index + reqMatch[0].length)).trim();
    }
  }

  // 2. Count before paper nouns: "5 research papers on healthcare", "5 healthcare papers"
  if (detectedCount === null) {
    const nounRegex =
      /(?:^|\s)(\d{1,2})\s+(?:research\s+)?(?:papers?|articles?|studies|publications?|documents?|docs?)\b/i;
    const nounMatch = cleaned.match(nounRegex);
    if (nounMatch && nounMatch.index !== undefined) {
      const n = Number(nounMatch[1]);
      if (n >= 1 && n <= 50) {
        detectedCount = n;
        cleaned = (cleaned.slice(0, nounMatch.index) + " " + cleaned.slice(nounMatch.index + nounMatch[0].length)).trim();
      }
    }
  }

  // 3. Leading standalone count: "5 health care"
  if (detectedCount === null) {
    const leadMatch = cleaned.match(/^(\d{1,2})\s+(?=[a-zA-Z])/);
    if (leadMatch) {
      const n = Number(leadMatch[1]);
      if (n >= 1 && n <= 50) {
        detectedCount = n;
        cleaned = cleaned.slice(leadMatch[0].length).trim();
      }
    }
  }

  if (detectedCount !== null) {
    cleaned = cleaned
      .replace(/^(?:please|pls|i\s+need|i\s+want|search\s+for|looking\s+for|about|on|of|for|ke)\b\s*/i, "")
      .replace(/\b(?:ke\s+)?(?:research\s+)?(?:papers?|articles?|studies|publications?)\b/gi, " ")
      .replace(/^(?:on|about|of|for|in|ke)\b\s*/i, "")
      .replace(/\s*\b(?:chahiye|please|pls)$/i, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  return {
    cleanQuery: cleaned || text,
    detectedCount,
    effectiveLimit: explicitLimit ?? detectedCount ?? 10,
  };
}

interface SourceConnectorOption {
  id: string;
  label: string;
  enabled: boolean;
  reason?: string | null;
}

const DEFAULT_SOURCE_OPTIONS: SourceConnectorOption[] = [
  { id: "all", label: "All Academic Sources (SerpAPI + DOI)", enabled: true, reason: null },
  { id: "serpapi", label: "Google Scholar (SerpAPI)", enabled: true, reason: null },
  { id: "ieee", label: "IEEE Xplore (Crossref DOI)", enabled: true, reason: null },
  { id: "openalex", label: "OpenAlex", enabled: true, reason: null },
  { id: "paperswithcode", label: "Papers With Code", enabled: true, reason: null },
  { id: "scopus", label: "Scopus", enabled: false, reason: "API Key Required" },
  { id: "semanticscholar", label: "Semantic Scholar", enabled: false, reason: "API Key Required" },
  { id: "pubmed", label: "PubMed (NCBI)", enabled: true, reason: null },
];

const DOI_INPUT_DETECT_REGEX = /^(?:https?:\/\/(?:dx\.)?doi\.org\/|doi:\s*)?10\.\d{4,9}\/\S+$/i;

export default function GlobalPapersPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [searchMode, setSearchMode] = useState<"topic" | "doi">("topic");
  const [query, setQuery] = useState("");
  const [doiInput, setDoiInput] = useState("");
  const [doiResult, setDoiResult] = useState<DOIResolvedPaper | null>(null);
  const [doiLoading, setDoiLoading] = useState(false);
  const [doiError, setDoiError] = useState<string | null>(null);
  const [doiSaving, setDoiSaving] = useState(false);
  const [doiSaveMessage, setDoiSaveMessage] = useState<string | null>(null);
  const [showDoiAbstract, setShowDoiAbstract] = useState(true);
  const [copiedDoi, setCopiedDoi] = useState(false);
  const [source, setSource] = useState("all");
  const [sourceOptions, setSourceOptions] = useState<SourceConnectorOption[]>(DEFAULT_SOURCE_OPTIONS);
  const [limitOption, setLimitOption] = useState<"auto" | "5" | "10" | "15" | "20">("auto");
  const [openAccessOnly, setOpenAccessOnly] = useState(false);
  const [copiedQuery, setCopiedQuery] = useState(false);
  const [results, setResults] = useState<any[]>([]);
  const [lastSearchMeta, setLastSearchMeta] = useState<{
    topic: string;
    requestedLimit: number;
    returnedCount: number;
  } | null>(null);
  const [selectedIndices, setSelectedIndices] = useState<Record<number, boolean>>({});
  const [savedIndices, setSavedIndices] = useState<Record<number, boolean>>({});
  const [savedPaperKeys, setSavedPaperKeys] = useState<Set<string>>(new Set());
  const [savingIdx, setSavingIdx] = useState<number | null>(null);
  const [batchSaving, setBatchSaving] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const fetchSavedPaperKeys = useCallback(async (projectId: string) => {
    if (!projectId) {
      setSavedPaperKeys(new Set());
      return;
    }
    try {
      const projectPapers = await apiRequest<Paper[]>(`/papers/project/${projectId}`);
      const keys = new Set<string>();
      for (const p of projectPapers) {
        if (p.doi) keys.add(`doi:${p.doi.trim().toLowerCase()}`);
        if (p.title) keys.add(`title:${p.title.trim().toLowerCase()}`);
      }
      setSavedPaperKeys(keys);
    } catch {
      setSavedPaperKeys(new Set());
    }
  }, []);

  const loadProjects = useCallback(async (preferredProjectId = "") => {
    try {
      const data = await apiRequest<Project[]>("/projects");
      setProjects(data);
      if (data.length > 0) {
        const resolved =
          (preferredProjectId && data.find((p) => p.id === preferredProjectId)) || data[0];
        setSelectedProjectId(resolved.id);
      } else {
        setSelectedProjectId("");
      }
    } catch {
      setProjects([]);
      setSelectedProjectId("");
    }
  }, []);

  useEffect(() => {
    loadProjects();
    apiRequest<{ sources: SourceConnectorOption[] }>("/papers/sources")
      .then((res) => {
        if (Array.isArray(res?.sources) && res.sources.length > 0) {
          setSourceOptions(res.sources);
          setSource((curr) => {
            const match = res.sources.find((s) => s.id === curr);
            return match && match.enabled ? curr : "all";
          });
        }
      })
      .catch(() => {
        // Keep safe DEFAULT_SOURCE_OPTIONS when unauthenticated or offline
      });
  }, [loadProjects]);

  useEffect(() => {
    setSelectedIndices({});
    setSavedIndices({});
    setStatusMessage(null);
    if (!selectedProjectId) {
      setSavedPaperKeys(new Set());
      return;
    }
    fetchSavedPaperKeys(selectedProjectId);
  }, [selectedProjectId, fetchSavedPaperKeys]);

  const handleClearResults = () => {
    setResults([]);
    setLastSearchMeta(null);
    setSelectedIndices({});
    setSavedIndices({});
    setStatusMessage(null);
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
    notifyWorkspaceUpdated(created.id);
    return created.id;
  };

  const parsedPreview = useMemo(
    () => parseSearchQuery(query, limitOption === "auto" ? null : Number(limitOption)),
    [query, limitOption]
  );

  const handleCopyQuery = async () => {
    if (!query.trim()) return;
    try {
      await navigator.clipboard.writeText(query);
      setCopiedQuery(true);
      setTimeout(() => setCopiedQuery(false), 1800);
    } catch {
      const textarea = document.createElement("textarea");
      textarea.value = query;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand("copy");
      document.body.removeChild(textarea);
      setCopiedQuery(true);
      setTimeout(() => setCopiedQuery(false), 1800);
    }
  };

  const resolveDoiLookup = async (rawDoiOrUrl: string) => {
    const trimmed = rawDoiOrUrl.trim();
    if (!trimmed) {
      setDoiError("Please enter a DOI (e.g. 10.1109/5.771073) or https://doi.org/... URL.");
      return;
    }
    try {
      setSearchMode("doi");
      setDoiInput(trimmed);
      setDoiLoading(true);
      setDoiError(null);
      setDoiSaveMessage(null);
      setShowDoiAbstract(true);
      const res = await apiRequest<DOIResolvedPaper>("/doi/resolve", {
        method: "POST",
        body: JSON.stringify({ doi_or_url: trimmed }),
      });
      setDoiResult(res);
    } catch (err: any) {
      setDoiResult(null);
      if (err instanceof ApiError && err.status === 401) {
        setDoiError("Authentication required. Please sign in first to verify DOIs.");
      } else {
        setDoiError(err?.message || "Failed to resolve DOI metadata.");
      }
    } finally {
      setDoiLoading(false);
    }
  };

  const handleDoiSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await resolveDoiLookup(doiInput);
  };

  const handleCopyDoi = async (doiText: string) => {
    try {
      await navigator.clipboard.writeText(doiText);
      setCopiedDoi(true);
      setTimeout(() => setCopiedDoi(false), 1800);
    } catch {
      // ignore clipboard errors
    }
  };

  const handleSaveDoiToLibrary = async () => {
    if (!doiResult) return;
    try {
      setDoiSaving(true);
      setDoiError(null);
      setDoiSaveMessage(null);
      const projectId = await ensureProjectId();
      const encodedDoi = doiResult.doi
        .split("/")
        .map((seg) => encodeURIComponent(seg))
        .join("/");
      const resp = await apiRequest<DOISaveResponse>(`/doi/${encodedDoi}/save`, {
        method: "POST",
        body: JSON.stringify({
          project_id: projectId,
          import_pdf: true,
        }),
      });
      setDoiSaveMessage(resp.message);
      await loadProjects(projectId);
      await fetchSavedPaperKeys(projectId);
      notifyWorkspaceUpdated(projectId);
    } catch (err: any) {
      if (err instanceof ApiError && err.status === 401) {
        setDoiError("Please sign in first to save papers into your Research Library.");
      } else {
        setDoiError(err?.message || "Failed to save DOI paper to Research Library.");
      }
    } finally {
      setDoiSaving(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;

    // Auto-route if user pasted a DOI or https://doi.org/... link into the topic search bar
    if (DOI_INPUT_DETECT_REGEX.test(query.trim())) {
      await resolveDoiLookup(query.trim());
      return;
    }

    const parsed = parseSearchQuery(query, limitOption === "auto" ? null : Number(limitOption));
    const fetchLimit = openAccessOnly ? Math.min(30, parsed.effectiveLimit * 3) : parsed.effectiveLimit;

    try {
      setLoading(true);
      setStatusMessage(null);
      setSelectedIndices({});
      setSavedIndices({});
      const resp = await apiRequest<{ papers: any[] }>("/papers/search", {
        method: "POST",
        body: JSON.stringify({
          query: parsed.cleanQuery,
          source,
          limit: fetchLimit,
        }),
      });
      let filtered = resp.papers || [];
      if (openAccessOnly) {
        filtered = filtered.filter((p) => p.is_open_access);
      }
      const bounded = filtered.slice(0, parsed.effectiveLimit);
      setResults(bounded);
      setLastSearchMeta({
        topic: parsed.cleanQuery,
        requestedLimit: parsed.effectiveLimit,
        returnedCount: bounded.length,
      });
    } catch (err: any) {
      setErrorMessage("Search error: " + (err?.message || err));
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
      `${resp.count || items.length} paper(s) processed and saved to your workspace.`
    );
    await loadProjects(projectId);
    await fetchSavedPaperKeys(projectId);
    notifyWorkspaceUpdated(projectId);
  };

  const handleSaveSingle = async (item: any, idx: number) => {
    try {
      setSavingIdx(idx);
      setStatusMessage(null);
      setErrorMessage(null);
      await indexPapersToVectorDB([item], [idx]);
    } catch (err: any) {
      if (err instanceof ApiError && err.status === 401) {
        setErrorMessage("Please sign in first to save papers into your workspace.");
      } else {
        setErrorMessage("Failed to save paper: " + (err?.message || err));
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
      setErrorMessage(null);
      await indexPapersToVectorDB(
        chosenIndices.map((i) => results[i]),
        chosenIndices
      );
      setSelectedIndices({});
    } catch (err: any) {
      if (err instanceof ApiError && err.status === 401) {
        setErrorMessage("Please sign in first to save papers into your workspace.");
      } else {
        setErrorMessage("Batch save error: " + (err?.message || err));
      }
    } finally {
      setBatchSaving(false);
    }
  };

  const selectedCount = Object.values(selectedIndices).filter(Boolean).length;

  return (
    <div className="flex h-[100dvh] overflow-hidden bg-canvas">
      <Sidebar projectId={selectedProjectId || undefined} />

      <div className="flex-1 flex flex-col min-w-0 h-[100dvh] overflow-y-auto">
        <Navbar />

        <main className="p-4 sm:p-6 md:p-8 max-w-7xl mx-auto w-full">
          {/* Header */}
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 sm:gap-4 mb-6 sm:mb-8 pb-4 sm:pb-6 border-b border-royal-border">
            <div>
              <h1 className="text-xl sm:text-2xl font-extrabold text-slate-900 tracking-tight">Research Paper Discovery</h1>
              <p className="text-xs text-slate-500 mt-1">
                Search academic papers, select results, and save them directly into your workspace for AI Q&amp;A.
              </p>
            </div>

            <div className="bg-white px-3.5 py-2 sm:px-4 sm:py-2.5 rounded-xl border border-royal-border shadow-sm self-start md:self-auto w-full sm:w-auto">
              <div className="text-left">
                <span className="text-[10px] font-bold text-slate-400 block uppercase tracking-wider">Target Workspace</span>
                <select
                  value={selectedProjectId}
                  onChange={(e) => {
                    const nextId = e.target.value;
                    setSelectedProjectId(nextId);
                    notifyWorkspaceUpdated(nextId);
                  }}
                  className="text-xs font-bold text-slate-800 bg-transparent outline-none cursor-pointer w-full sm:w-auto"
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

          {errorMessage && (
            <div className="mb-6 p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex flex-wrap items-center justify-between gap-3">
              <span className="font-semibold">{errorMessage}</span>
              <button
                type="button"
                onClick={() => setErrorMessage(null)}
                className="px-3 py-1 rounded-lg bg-white border border-rose-200 text-rose-700 font-semibold"
              >
                Dismiss
              </button>
            </div>
          )}

          {statusMessage && (
            <div className="mb-6 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-900 flex flex-wrap items-center justify-between gap-3">
              <span className="font-semibold">{statusMessage}</span>
              {selectedProjectId && (
                <Link
                  href={`/chat/${selectedProjectId}`}
                  className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold"
                >
                  Open Research Chat
                </Link>
              )}
            </div>
          )}

          {/* Search Mode Switcher: Topic Search vs DOI Verification */}
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setSearchMode("topic")}
              className={`px-4 py-2 rounded-xl text-xs font-bold border transition ${
                searchMode === "topic"
                  ? "bg-royal-gradient text-white border-transparent shadow-royal"
                  : "bg-white text-slate-700 border-slate-300 hover:bg-slate-50"
              }`}
            >
              Topic Search (SerpAPI &amp; DOI)
            </button>
            <button
              type="button"
              onClick={() => setSearchMode("doi")}
              className={`px-4 py-2 rounded-xl text-xs font-bold border transition ${
                searchMode === "doi"
                  ? "bg-royal-gradient text-white border-transparent shadow-royal"
                  : "bg-white text-slate-700 border-slate-300 hover:bg-slate-50"
              }`}
            >
              DOI Search &amp; Verification
            </button>
          </div>

          {searchMode === "doi" ? (
            <div className="space-y-6 mb-8">
              <form onSubmit={handleDoiSubmit} className="glass-royal-card p-4 sm:p-6 rounded-2xl space-y-4">
                <div>
                  <h2 className="text-sm sm:text-base font-extrabold text-slate-900">
                    DOI-Based Research Paper Discovery &amp; Verification
                  </h2>
                  <p className="text-xs text-slate-500 mt-1">
                    Enter a complete DOI or <code className="px-1 py-0.5 rounded bg-slate-100 text-slate-700">https://doi.org/...</code> URL to verify registration via doi.org, Crossref, DataCite, and legal Open Access via Unpaywall.
                  </p>
                </div>

                <div className="flex flex-col sm:flex-row gap-2.5 sm:gap-3">
                  <div className="flex-1 flex items-center gap-2 bg-white border border-slate-300 px-3 sm:px-4 py-2 sm:py-2.5 rounded-xl focus-within:border-royal-600 min-w-0">
                    <input
                      type="text"
                      value={doiInput}
                      onChange={(e) => setDoiInput(e.target.value)}
                      placeholder="Enter DOI or URL (e.g. 10.1038/nature14539 or https://doi.org/10.1109/...)"
                      className="w-full min-w-0 bg-transparent border-none outline-none text-base sm:text-sm text-slate-800 placeholder-slate-400 font-medium select-text"
                    />
                    {doiInput && (
                      <button
                        type="button"
                        onClick={() => {
                          setDoiInput("");
                          setDoiError(null);
                        }}
                        className="px-2 py-1 rounded-lg text-[11px] font-semibold text-slate-500 hover:text-slate-800 hover:bg-slate-100 shrink-0"
                      >
                        Clear
                      </button>
                    )}
                  </div>

                  <button
                    type="submit"
                    disabled={doiLoading}
                    className="w-full sm:w-auto px-5 py-2.5 sm:px-8 sm:py-3 bg-royal-gradient hover:opacity-95 text-white font-bold text-xs sm:text-sm rounded-xl shadow-royal shrink-0 disabled:opacity-60"
                  >
                    {doiLoading ? "Verifying DOI..." : "Search & Verify DOI"}
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                  <span className="font-semibold">Quick verify examples:</span>
                  {["10.1038/nature14539", "10.1145/3292500.3330919", "10.48550/arXiv.1706.03762"].map((sample) => (
                    <button
                      key={sample}
                      type="button"
                      onClick={() => resolveDoiLookup(sample)}
                      className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-royal-50 hover:text-royal-700 border border-slate-200 font-mono text-[10px] transition"
                    >
                      {sample}
                    </button>
                  ))}
                </div>
              </form>

              {doiError && (
                <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 font-medium">
                  {doiError}
                </div>
              )}

              {doiSaveMessage && (
                <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-900 flex flex-wrap items-center justify-between gap-3">
                  <span className="font-semibold">{doiSaveMessage}</span>
                  <div className="flex flex-wrap gap-2">
                    {selectedProjectId && (
                      <>
                        <Link
                          href={`/workspace/${selectedProjectId}`}
                          className="px-3.5 py-1.5 rounded-lg bg-white border border-emerald-300 text-emerald-800 font-bold hover:bg-emerald-100/60"
                        >
                          Open Workspace
                        </Link>
                        <Link
                          href={`/chat/${selectedProjectId}`}
                          className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold"
                        >
                          Ask in RAG Chat
                        </Link>
                      </>
                    )}
                  </div>
                </div>
              )}

              {doiLoading && (
                <div className="glass-royal-card p-6 rounded-2xl text-xs text-slate-600 animate-pulse">
                  Resolving DOI via doi.org, verifying Crossref/DataCite metadata, and checking legal Open Access via Unpaywall...
                </div>
              )}

              {!doiLoading && !doiResult && !doiError && (
                <div className="glass-royal-card p-8 rounded-2xl text-center">
                  <p className="text-sm font-bold text-slate-900 mb-1">Verify Any Paper by DOI</p>
                  <p className="text-xs text-slate-500 max-w-lg mx-auto">
                    Paste a DOI or <code className="px-1 py-0.5 bg-slate-100 rounded">https://doi.org/...</code> URL above to check its registry status, publisher, retraction status, legal Open Access PDF, and save it directly into your RAG library.
                  </p>
                </div>
              )}

              {doiResult && !doiLoading && (
                <div className="glass-royal-card p-5 sm:p-6 rounded-2xl space-y-5 border-l-4 border-l-royal-600">
                  {/* Verification & Open Access Badges */}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`px-2.5 py-1 rounded-full text-[11px] font-extrabold uppercase ${
                          doiResult.verification_status === "verified"
                            ? "bg-emerald-100 text-emerald-800 border border-emerald-200"
                            : doiResult.verification_status === "partial"
                            ? "bg-amber-100 text-amber-800 border border-amber-200"
                            : "bg-rose-100 text-rose-800 border border-rose-200"
                        }`}
                      >
                        DOI Verification: {doiResult.verification_status}
                      </span>

                      <span
                        className={`px-2.5 py-1 rounded-full text-[11px] font-bold ${
                          doiResult.access.is_open_access
                            ? "bg-emerald-50 text-emerald-700 border border-emerald-300"
                            : "bg-amber-50 text-amber-800 border border-amber-200"
                        }`}
                      >
                        {doiResult.access.is_open_access
                          ? `Open Access (${doiResult.access.oa_status || "OA"})`
                          : "Closed / Subscription Access"}
                      </span>

                      <span
                        className={`px-2.5 py-1 rounded-full text-[11px] font-bold ${
                          doiResult.retraction_status === "retracted"
                            ? "bg-rose-100 text-rose-800 border border-rose-300"
                            : doiResult.retraction_status === "corrected"
                            ? "bg-amber-100 text-amber-800"
                            : "bg-slate-100 text-slate-700"
                        }`}
                      >
                        Retraction Status: {doiResult.retraction_status.replace(/_/g, " ")}
                      </span>
                    </div>

                    <span className="text-[11px] font-mono text-slate-500">
                      DOI: {doiResult.doi}
                    </span>
                  </div>

                  {/* Title & Authors */}
                  <div>
                    <h3 className="text-base sm:text-lg font-extrabold text-slate-900 leading-snug mb-1.5">
                      {doiResult.title || `DOI Record (${doiResult.doi})`}
                    </h3>
                    <p className="text-xs text-slate-600">
                      <strong>Authors:</strong>{" "}
                      {doiResult.authors.length > 0 ? doiResult.authors.join(", ") : "Not deposited by publisher"}
                    </p>
                  </div>

                  {/* Publisher / Journal Metadata Grid */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-xs">
                    <div>
                      <span className="text-[10px] font-bold text-slate-400 uppercase block">Publisher</span>
                      <span className="font-semibold text-slate-800">{doiResult.publisher || "Not reported"}</span>
                    </div>
                    <div>
                      <span className="text-[10px] font-bold text-slate-400 uppercase block">Journal / Conference</span>
                      <span className="font-semibold text-slate-800">{doiResult.journal_name || "Not reported"}</span>
                    </div>
                    <div>
                      <span className="text-[10px] font-bold text-slate-400 uppercase block">Publication Date / Year</span>
                      <span className="font-semibold text-slate-800">
                        {doiResult.publication_date || doiResult.publication_year || "N/A"}
                      </span>
                    </div>
                    <div>
                      <span className="text-[10px] font-bold text-slate-400 uppercase block">Vol / Issue / Pages</span>
                      <span className="font-semibold text-slate-800">
                        {[
                          doiResult.volume ? `Vol. ${doiResult.volume}` : null,
                          doiResult.issue ? `No. ${doiResult.issue}` : null,
                          doiResult.page_numbers ? `pp. ${doiResult.page_numbers}` : null,
                        ]
                          .filter(Boolean)
                          .join(", ") || "N/A"}
                      </span>
                    </div>
                    <div>
                      <span className="text-[10px] font-bold text-slate-400 uppercase block">ISSN</span>
                      <span className="font-semibold text-slate-800">
                        {doiResult.issn.length > 0 ? doiResult.issn.join(", ") : "N/A"}
                      </span>
                    </div>
                    <div>
                      <span className="text-[10px] font-bold text-slate-400 uppercase block">Citations / References</span>
                      <span className="font-semibold text-slate-800">
                        {doiResult.citation_count} citations • {doiResult.references_count} references
                      </span>
                    </div>
                    <div>
                      <span className="text-[10px] font-bold text-slate-400 uppercase block">DOI Registration</span>
                      <span className="font-semibold text-slate-800">
                        {doiResult.doi_registered ? "Registered (doi.org)" : "Unconfirmed"}
                      </span>
                    </div>
                    <div>
                      <span className="text-[10px] font-bold text-slate-400 uppercase block">Metadata Sources</span>
                      <span className="font-semibold text-slate-800 uppercase">{doiResult.metadata_source}</span>
                    </div>
                  </div>

                  {/* Abstract Toggle */}
                  <div>
                    <button
                      type="button"
                      onClick={() => setShowDoiAbstract((v) => !v)}
                      className="text-xs font-bold text-royal-700 hover:underline mb-2"
                    >
                      {showDoiAbstract ? "Hide Abstract" : "View Abstract"}
                    </button>
                    {showDoiAbstract && (
                      <div className="p-3.5 rounded-xl bg-white border border-slate-200 text-xs text-slate-700 leading-relaxed">
                        {doiResult.abstract || "Publisher has not deposited an abstract in Crossref/DataCite for this DOI."}
                      </div>
                    )}
                  </div>

                  {/* Legal Access Note + Verification Provenance */}
                  <div className="p-3.5 rounded-xl bg-blue-50/70 border border-blue-200 text-xs space-y-2">
                    <p className="text-slate-800 font-medium">{doiResult.access.legal_access_note}</p>
                    <div className="flex flex-wrap gap-2">
                      {doiResult.sources_checked.map((sc) => (
                        <span
                          key={sc.source}
                          className="px-2 py-0.5 rounded bg-white border border-blue-200 text-[10px] font-mono text-slate-700"
                        >
                          {sc.source}: {sc.status}
                        </span>
                      ))}
                    </div>
                    <p className="text-[11px] text-slate-500">{doiResult.verification_disclaimer}</p>
                  </div>

                  {/* Direct Paper Access & Save Buttons */}
                  <div className="flex flex-wrap items-center gap-2.5 pt-2 border-t border-slate-200">
                    <button
                      type="button"
                      onClick={handleSaveDoiToLibrary}
                      disabled={doiSaving}
                      className="px-4 py-2 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs shadow-royal disabled:opacity-60"
                    >
                      {doiSaving ? "Saving & Indexing..." : "Save to Research Library"}
                    </button>

                    <a
                      href={doiResult.access.view_original_paper_url}
                      target="_blank"
                      rel="noreferrer"
                      className="px-4 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white font-semibold text-xs"
                    >
                      View Original Paper (doi.org)
                    </a>

                    <a
                      href={doiResult.access.publisher_page_url}
                      target="_blank"
                      rel="noreferrer"
                      className="px-4 py-2 rounded-xl bg-royal-50 hover:bg-royal-100 text-royal-700 font-semibold text-xs border border-royal-200"
                    >
                      Open Publisher Page
                    </a>

                    {doiResult.access.can_read_pdf && doiResult.access.pdf_url ? (
                      <a
                        href={doiResult.access.pdf_url}
                        target="_blank"
                        rel="noreferrer"
                        className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs"
                      >
                        Read PDF (Open Access)
                      </a>
                    ) : (
                      <button
                        type="button"
                        disabled
                        title="No legal Open Access PDF available from Unpaywall"
                        className="px-4 py-2 rounded-xl bg-slate-100 text-slate-400 font-semibold text-xs border border-slate-200 cursor-not-allowed"
                      >
                        PDF Unavailable (Paywall)
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => handleCopyDoi(doiResult.doi)}
                      className="px-3.5 py-2 rounded-xl bg-white hover:bg-slate-50 text-slate-700 font-semibold text-xs border border-slate-300"
                    >
                      {copiedDoi ? "Copied DOI" : "Copy DOI"}
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <>
              {/* Search Bar & Filters Form */}
              <form onSubmit={handleSearch} className="glass-royal-card p-4 sm:p-6 rounded-2xl mb-6 sm:mb-8 space-y-4">
            <div className="flex flex-col sm:flex-row gap-2.5 sm:gap-3">
              <div className="flex-1 flex items-center gap-2 bg-white border border-slate-300 px-3 sm:px-4 py-2 sm:py-2.5 rounded-xl focus-within:border-royal-600 min-w-0">
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search by topic or ask naturally (e.g. 'give me 5 health care papers')..."
                  className="w-full min-w-0 bg-transparent border-none outline-none text-base sm:text-sm text-slate-800 placeholder-slate-400 font-medium select-text"
                />
                {query && (
                  <button
                    type="button"
                    onClick={() => setQuery("")}
                    title="Clear search input"
                    className="px-2 py-1 rounded-lg text-[11px] font-semibold text-slate-500 hover:text-slate-800 hover:bg-slate-100 transition-colors shrink-0"
                  >
                    Clear
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleCopyQuery}
                  disabled={!query.trim()}
                  title="Copy search text"
                  className="px-2.5 py-1 rounded-lg border border-slate-200 bg-slate-50 hover:bg-slate-100 text-[11px] font-semibold text-slate-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors shrink-0"
                >
                  {copiedQuery ? (
                    <span className="text-emerald-700">Copied</span>
                  ) : (
                    <span>Copy</span>
                  )}
                </button>
              </div>

              <button
                type="submit"
                disabled={loading}
                className="w-full sm:w-auto px-5 py-2.5 sm:px-8 sm:py-3 bg-royal-gradient hover:opacity-95 text-white font-bold text-xs sm:text-sm rounded-xl shadow-royal shrink-0"
              >
                {loading ? "Searching..." : "Search Papers"}
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-3 sm:gap-6 pt-2 text-xs">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-slate-600">Source Connector:</span>
                <select
                  value={source}
                  onChange={(e) => setSource(e.target.value)}
                  className="px-3 py-1.5 bg-white border border-slate-300 rounded-lg outline-none font-semibold text-slate-700"
                >
                  {sourceOptions.map((opt) => (
                    <option
                      key={opt.id}
                      value={opt.id}
                      disabled={!opt.enabled}
                      className={opt.enabled ? "text-slate-800" : "text-slate-400"}
                    >
                      {opt.enabled ? opt.label : `${opt.label} (${opt.reason || "Unavailable"})`}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex items-center gap-2">
                <span className="font-semibold text-slate-600">Results:</span>
                <select
                  value={limitOption}
                  onChange={(e) => setLimitOption(e.target.value as "auto" | "5" | "10" | "15" | "20")}
                  className="px-3 py-1.5 bg-white border border-slate-300 rounded-lg outline-none font-semibold text-slate-700"
                >
                  <option value="auto">Auto (Detect from query)</option>
                  <option value="5">5 papers</option>
                  <option value="10">10 papers</option>
                  <option value="15">15 papers</option>
                  <option value="20">20 papers</option>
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

              {limitOption === "auto" && parsedPreview.detectedCount !== null && (
                <span className="px-2.5 py-1 rounded-full bg-royal-50 border border-royal-200 text-royal-700 font-semibold">
                  Detected: {parsedPreview.detectedCount} papers • Topic: &ldquo;{parsedPreview.cleanQuery}&rdquo;
                </span>
              )}
            </div>
          </form>

          {lastSearchMeta && (
            <div className="mb-4 flex items-center justify-between text-xs text-slate-600 px-1">
              <span>
                Showing <strong className="text-slate-900">{lastSearchMeta.returnedCount}</strong>{" "}
                {lastSearchMeta.returnedCount === 1 ? "paper" : "papers"} (requested:{" "}
                <strong className="text-slate-900">{lastSearchMeta.requestedLimit}</strong>) for{" "}
                <strong className="text-slate-900">&ldquo;{lastSearchMeta.topic}&rdquo;</strong>
              </span>
              <button
                type="button"
                onClick={handleClearResults}
                className="text-xs font-semibold text-slate-500 hover:text-slate-800 underline underline-offset-2"
              >
                Clear results
              </button>
            </div>
          )}

          {results.length > 0 && selectedCount > 0 && (
            <div className="mb-6 p-3.5 sm:p-4 rounded-2xl bg-royal-50 border border-royal-200 flex flex-wrap items-center justify-between gap-3">
              <span className="text-xs font-bold text-slate-800">
                {selectedCount} paper(s) selected
              </span>
              <button
                type="button"
                onClick={handleSaveSelected}
                disabled={batchSaving}
                className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs disabled:opacity-50"
              >
                {batchSaving ? "Saving..." : `Save ${selectedCount} Selected to Workspace`}
              </button>
            </div>
          )}

          {/* Results List */}
          {lastSearchMeta && results.length === 0 && !loading && (
            <div className="glass-royal-card p-6 sm:p-8 rounded-2xl text-center">
              <p className="text-sm font-bold text-slate-900 mb-1">No Matching Papers Found</p>
              <p className="text-xs text-slate-500">
                No real publications matched &ldquo;{lastSearchMeta.topic}&rdquo;. Try concise English keywords (e.g., &ldquo;PyTorch deep learning&rdquo; or &ldquo;Vision Transformers&rdquo;).
              </p>
            </div>
          )}

          <div className="space-y-4">
            {results.map((item, idx) => {
              const itemDoiKey = item.doi ? `doi:${String(item.doi).trim().toLowerCase()}` : "";
              const itemTitleKey = item.title ? `title:${String(item.title).trim().toLowerCase()}` : "";
              const isSavedInWorkspace =
                Boolean(savedIndices[idx]) ||
                (itemDoiKey !== "" && savedPaperKeys.has(itemDoiKey)) ||
                (itemTitleKey !== "" && savedPaperKeys.has(itemTitleKey));

              return (
              <div key={idx} className="glass-royal-card p-4 sm:p-6 rounded-2xl flex flex-col md:flex-row items-start justify-between gap-4">
                <div className="flex items-start gap-3 flex-1 min-w-0">
                  <input
                    type="checkbox"
                    checked={Boolean(selectedIndices[idx])}
                    onChange={() =>
                      setSelectedIndices((prev) => ({ ...prev, [idx]: !prev[idx] }))
                    }
                    className="mt-1.5 w-4 h-4 rounded border-slate-300 text-royal-600 cursor-pointer shrink-0"
                  />
                  <div className="flex-1 min-w-0">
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
                      {item.doi && (
                        <span className="px-2 py-0.5 rounded text-[10px] font-mono font-bold bg-emerald-50 text-emerald-800 border border-emerald-200">
                          DOI: {item.doi}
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

                    <h3 className="text-sm sm:text-base font-bold text-slate-900 mb-1">{item.title}</h3>
                    <p className="text-xs text-slate-500 mb-2">Authors: {item.authors?.join(", ") || "Unknown"}</p>
                    <p className="text-xs text-slate-600 line-clamp-3 leading-relaxed">{item.abstract || "No abstract snippet available."}</p>
                  </div>
                </div>

                <div className="flex flex-wrap sm:flex-col gap-2 w-full md:w-auto">
                  <button
                    onClick={() => handleSaveSingle(item, idx)}
                    disabled={savingIdx === idx || isSavedInWorkspace}
                    className={`px-4 py-2 rounded-xl font-semibold text-xs whitespace-nowrap ${
                      isSavedInWorkspace
                        ? "bg-emerald-600 text-white"
                        : "bg-royal-600 hover:bg-royal-700 text-white shadow-royal"
                    } disabled:opacity-70`}
                  >
                    {isSavedInWorkspace
                      ? "Saved to Workspace"
                      : savingIdx === idx
                      ? "Saving..."
                      : "+ Save to Workspace"}
                  </button>
                  {item.github_repo && (
                    <a
                      href={item.github_repo}
                      target="_blank"
                      rel="noreferrer"
                      className="px-4 py-2 rounded-xl bg-purple-50 text-purple-700 hover:bg-purple-100 font-semibold text-xs border border-purple-200 text-center"
                    >
                      View GitHub Code
                    </a>
                  )}
                    {item.doi && (
                      <button
                        type="button"
                        onClick={() => resolveDoiLookup(String(item.doi))}
                        className="px-4 py-2 rounded-xl bg-emerald-50 text-emerald-800 hover:bg-emerald-100 font-semibold text-xs border border-emerald-200 text-center"
                      >
                        Verify DOI &amp; PDF
                      </button>
                    )}
                    {item.source_url && (
                      <a
                        href={item.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="px-4 py-2 rounded-xl bg-royal-50 text-royal-700 hover:bg-royal-100 font-semibold text-xs border border-royal-200 text-center"
                      >
                        View Source
                      </a>
                    )}
                  </div>
                </div>
                );
              })}
            </div>
            </>
          )}
        </main>
      </div>
    </div>
  );
}
