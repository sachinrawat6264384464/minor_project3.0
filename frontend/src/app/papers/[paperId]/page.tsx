"use client";

import { useState, useEffect, useCallback } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import { apiRequest, apiUpload, ApiError } from "@/lib/api";
import {
  Paper,
  PaperAnalysisResponse,
  PaperExtractionData,
  ExtractedField,
  ExtractionTriggerResponse,
  AnalysisRunStatus,
  PaperVersionItem,
  VersionListResponse,
  VersionUploadResponse,
  VersionComparisonResponse,
} from "@/types";

interface FieldDescriptor {
  key: keyof Pick<
    PaperExtractionData,
    | "objective"
    | "problem_statement"
    | "methodology"
    | "models_algorithms"
    | "datasets"
    | "evaluation_metrics"
    | "results"
    | "limitations"
    | "future_work"
  >;
  label: string;
  description: string;
}

const NINE_FIELDS: FieldDescriptor[] = [
  { key: "objective", label: "1. Research Objective", description: "Primary aim or intended contribution of the paper" },
  { key: "problem_statement", label: "2. Problem Statement", description: "Scientific or technical limitation the work addresses" },
  { key: "methodology", label: "3. Methodology", description: "Proposed approach, architecture pipeline, or study design" },
  { key: "models_algorithms", label: "4. Models / Algorithms", description: "Specific neural architectures, baselines, or algorithms" },
  { key: "datasets", label: "5. Datasets", description: "Training, validation, or benchmark corpora evaluated" },
  { key: "evaluation_metrics", label: "6. Evaluation Metrics", description: "Quantitative or qualitative criteria measured" },
  { key: "results", label: "7. Experimental Results", description: "Grounded empirical outcomes and comparisons" },
  { key: "limitations", label: "8. Limitations", description: "Author-reported constraints or threats to validity" },
  { key: "future_work", label: "9. Future Work", description: "Recommended follow-up directions and open challenges" },
];

export default function PaperAnalysisDetailPage() {
  const params = useParams();
  const paperId = params?.paperId as string;

  const [paper, setPaper] = useState<Paper | null>(null);
  const [analysis, setAnalysis] = useState<PaperAnalysisResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [triggering, setTriggering] = useState(false);
  const [apiError, setApiError] = useState<string | null>(null);
  const [versions, setVersions] = useState<PaperVersionItem[]>([]);
  const [showUploadVersion, setShowUploadVersion] = useState(false);
  const [verFile, setVerFile] = useState<File | null>(null);
  const [verType, setVerType] = useState("Revised Preprint");
  const [verPubStatus, setVerPubStatus] = useState("Updated Document");
  const [verEffFrom, setVerEffFrom] = useState("");
  const [verUploading, setVerUploading] = useState(false);
  const [verNotice, setVerNotice] = useState<string | null>(null);
  const [compareOldId, setCompareOldId] = useState<string>("");
  const [compareNewId, setCompareNewId] = useState<string>("");
  const [comparing, setComparing] = useState(false);
  const [comparison, setComparison] = useState<VersionComparisonResponse | null>(null);

  const loadData = useCallback(async () => {
    if (!paperId) return;
    try {
      setApiError(null);
      const [paperRes, analysisRes, versionsRes] = await Promise.all([
        apiRequest<Paper>(`/papers/${paperId}`),
        apiRequest<PaperAnalysisResponse>(`/papers/${paperId}/analysis`),
        apiRequest<VersionListResponse>(`/papers/${paperId}/versions`).catch(() => null),
      ]);
      setPaper(paperRes);
      setAnalysis(analysisRes);
      if (versionsRes?.versions) {
        setVersions(versionsRes.versions);
        if (versionsRes.versions.length >= 2) {
          setCompareNewId((prev) => prev || versionsRes.versions[0].id);
          setCompareOldId((prev) => prev || versionsRes.versions[1].id);
        }
      }
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 401) {
        setApiError("Authentication required. Please sign in to inspect structured paper analysis.");
      } else if (err instanceof Error) {
        setApiError(err.message);
      } else {
        setApiError("Failed to load paper analysis details.");
      }
    } finally {
      setLoading(false);
    }
  }, [paperId]);

  useEffect(() => {
    setLoading(true);
    loadData();
  }, [loadData]);

  // Poll automatically while ingestion OR structured extraction is actively PROCESSING
  useEffect(() => {
    if (analysis?.status !== "PROCESSING" && paper?.ingestion_status !== "PROCESSING") return;
    const timer = setInterval(async () => {
      try {
        const [paperRes, updated] = await Promise.all([
          apiRequest<Paper>(`/papers/${paperId}`),
          apiRequest<PaperAnalysisResponse>(`/papers/${paperId}/analysis`),
        ]);
        setPaper(paperRes);
        setAnalysis(updated);
      } catch {
        // Silent retry during polling; user sees explicit error only if initial load fails
      }
    }, 2500);
    return () => clearInterval(timer);
  }, [analysis?.status, paper?.ingestion_status, paperId]);

  const handleRunExtraction = async (forceReextract: boolean) => {
    if (!paperId || triggering) return;
    try {
      setTriggering(true);
      setApiError(null);
      await apiRequest<ExtractionTriggerResponse>(`/papers/${paperId}/extract`, {
        method: "POST",
        body: JSON.stringify({ force_reextract: forceReextract }),
      });
      const updated = await apiRequest<PaperAnalysisResponse>(`/papers/${paperId}/analysis`);
      setAnalysis(updated);
    } catch (err: unknown) {
      if (err instanceof Error) {
        setApiError(err.message);
      } else {
        setApiError("Failed to trigger structured research extraction.");
      }
    } finally {
      setTriggering(false);
    }
  };

  const handleUploadVersion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!paperId || !verFile || verUploading) return;
    try {
      setVerUploading(true);
      setVerNotice(null);
      const formData = new FormData();
      formData.append("file", verFile);
      formData.append("version_type", verType);
      formData.append("publication_status", verPubStatus);
      if (verEffFrom) {
        formData.append("effective_from", verEffFrom);
      }
      const res = await apiUpload<VersionUploadResponse>(`/papers/${paperId}/versions`, formData);
      setVerNotice(res.message);
      setVerFile(null);
      setShowUploadVersion(false);
      await loadData();
    } catch (err: unknown) {
      setVerNotice(err instanceof Error ? err.message : "Failed to upload document version.");
    } finally {
      setVerUploading(false);
    }
  };

  const handleActivateVersion = async (versionId: string) => {
    if (!paperId) return;
    try {
      setVerNotice(null);
      await apiRequest<PaperVersionItem>(`/papers/${paperId}/versions/${versionId}/activate`, {
        method: "POST",
        body: JSON.stringify({ make_default: true }),
      });
      setVerNotice("Active default version updated.");
      await loadData();
    } catch (err: unknown) {
      setVerNotice(err instanceof Error ? err.message : "Failed to switch active version.");
    }
  };

  const handleCompareVersions = async () => {
    if (!paperId || !compareOldId || !compareNewId || compareOldId === compareNewId) return;
    try {
      setComparing(true);
      setVerNotice(null);
      const res = await apiRequest<VersionComparisonResponse>(
        `/papers/${paperId}/versions/compare?old_version_id=${encodeURIComponent(compareOldId)}&new_version_id=${encodeURIComponent(compareNewId)}`
      );
      setComparison(res);
    } catch (err: unknown) {
      setVerNotice(err instanceof Error ? err.message : "Failed to compare versions.");
    } finally {
      setComparing(false);
    }
  };

  const renderRunStatusBadge = (status: AnalysisRunStatus) => {
    switch (status) {
      case "COMPLETED":
        return (
          <span className="px-3 py-1 rounded-full bg-emerald-100 text-emerald-800 border border-emerald-200 text-xs font-bold">
            Completed
          </span>
        );
      case "PARTIAL":
        return (
          <span className="px-3 py-1 rounded-full bg-amber-100 text-amber-800 border border-amber-200 text-xs font-bold">
            Partially Extracted
          </span>
        );
      case "PROCESSING":
        return (
          <span className="px-3 py-1 rounded-full bg-blue-100 text-blue-800 border border-blue-200 text-xs font-bold">
            Processing
          </span>
        );
      case "FAILED":
        return (
          <span className="px-3 py-1 rounded-full bg-rose-100 text-rose-800 border border-rose-200 text-xs font-bold">
            Failed
          </span>
        );
      default:
        return (
          <span className="px-3 py-1 rounded-full bg-slate-100 text-slate-700 border border-slate-200 text-xs font-bold">
            Not Started
          </span>
        );
    }
  };

  const renderFieldStatusBadge = (field: ExtractedField) => {
    if (field.status === "found") {
      return (
        <span className="px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-[11px] font-bold">
          Found
        </span>
      );
    }
    if (field.status === "uncertain") {
      return (
        <span className="px-2.5 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200 text-[11px] font-bold">
          Uncertain
        </span>
      );
    }
    return (
      <span className="px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-500 border border-slate-200 text-[11px] font-bold">
        Not Found
      </span>
    );
  };

  const runStatus: AnalysisRunStatus = analysis?.status || "NOT_STARTED";
  const extractionData = analysis?.extraction_data || null;

  return (
    <div className="flex h-screen overflow-hidden bg-canvas">
      <Sidebar projectId={paper?.project_id} />

      <div className="flex-1 flex flex-col min-w-0 h-screen overflow-y-auto">
        <Navbar />

        <main className="p-4 sm:p-6 md:p-8 max-w-7xl mx-auto w-full">
          {paper?.project_id && (
            <Link
              href={`/workspace/${paper.project_id}`}
              className="inline-block text-xs font-semibold text-slate-500 hover:text-royal-600 mb-5 transition"
            >
              &larr; Back to Project Workspace
            </Link>
          )}

          {apiError && (
            <div className="mb-6 p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center justify-between gap-4">
              <span>{apiError}</span>
              <button
                type="button"
                onClick={loadData}
                className="px-3 py-1.5 rounded-lg bg-rose-600 text-white font-bold shrink-0"
              >
                Retry
              </button>
            </div>
          )}

          {loading ? (
            <div className="glass-royal-card p-12 rounded-2xl text-center text-xs text-slate-500">
              Loading paper metadata and structured analysis...
            </div>
          ) : paper ? (
            <>
              {/* Paper Header Summary */}
              <div className="glass-royal-card p-4 sm:p-6 rounded-2xl mb-6 sm:mb-8">
                <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4 sm:gap-6">
                  <div className="space-y-2 flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="px-2.5 py-0.5 rounded-full bg-royal-100 text-royal-700 font-bold">
                        Ingestion: {paper.ingestion_status}
                      </span>
                      {paper.year && <span className="text-slate-500 font-medium">Year: {paper.year}</span>}
                      {paper.venue && <span className="text-slate-500 font-medium">• {paper.venue}</span>}
                      {paper.doi && <span className="text-slate-400 font-mono text-[11px] break-all">DOI: {paper.doi}</span>}
                    </div>

                    <h1 className="text-lg sm:text-2xl font-extrabold text-slate-900 tracking-tight leading-snug">
                      {paper.title}
                    </h1>

                    {paper.authors && paper.authors.length > 0 && (
                      <p className="text-xs text-slate-500">
                        Authors: {paper.authors.join(", ")}
                      </p>
                    )}
                  </div>

                  {/* Extraction Status & Trigger Controls */}
                  <div className="flex flex-col sm:flex-row lg:flex-col items-start lg:items-end gap-3 shrink-0">
                    {renderRunStatusBadge(runStatus)}

                    <button
                      type="button"
                      disabled={triggering || runStatus === "PROCESSING" || paper.ingestion_status !== "INDEXED"}
                      onClick={() => handleRunExtraction(Boolean(extractionData))}
                      className="px-5 py-2.5 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs shadow-royal transition disabled:opacity-50"
                    >
                      {triggering || runStatus === "PROCESSING"
                        ? "Extracting..."
                        : extractionData
                        ? "Re-Extract 9 Fields"
                        : "Run Structured Extraction"}
                    </button>
                  </div>
                </div>

                {/* Analysis Telemetry Strip */}
                {analysis && analysis.status !== "NOT_STARTED" && analysis.error_message && (
                  <div className="mt-5 pt-4 border-t border-slate-200 flex flex-wrap items-center gap-4 text-[11px] text-rose-700 font-semibold">
                    <span>Note: {analysis.error_message}</span>
                  </div>
                )}
              </div>

              {/* Document Versions & Temporal History */}
              <div className="glass-royal-card p-4 sm:p-6 rounded-2xl mb-6 sm:mb-8 border border-slate-200 space-y-4">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <h2 className="text-sm sm:text-base font-extrabold text-slate-900">
                      Document Version History ({versions.length})
                    </h2>
                    <p className="text-[11px] text-slate-500">
                      Manage revisions, publication status, effective dates, and side-by-side version diffs without overwriting historical citations.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setShowUploadVersion((prev) => !prev)}
                      className="px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold transition"
                    >
                      {showUploadVersion ? "Cancel Upload" : "Upload New Version"}
                    </button>
                  </div>
                </div>

                {verNotice && (
                  <div className="p-3 rounded-xl bg-blue-50 border border-blue-200 text-xs text-blue-900 font-medium">
                    {verNotice}
                  </div>
                )}

                {showUploadVersion && (
                  <form onSubmit={handleUploadVersion} className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                      <div>
                        <label className="block font-bold text-slate-700 mb-1">PDF or DOCX File</label>
                        <input
                          type="file"
                          accept=".pdf,.docx"
                          required
                          onChange={(e) => setVerFile(e.target.files?.[0] || null)}
                          className="w-full text-xs bg-white border border-slate-200 rounded-lg p-1.5"
                        />
                      </div>
                      <div>
                        <label className="block font-bold text-slate-700 mb-1">Version Type</label>
                        <select
                          value={verType}
                          onChange={(e) => setVerType(e.target.value)}
                          className="w-full bg-white border border-slate-200 rounded-lg px-2.5 py-2 text-xs"
                        >
                          <option value="Original">Original</option>
                          <option value="Preprint">Preprint</option>
                          <option value="Revised Preprint">Revised Preprint</option>
                          <option value="Accepted Manuscript">Accepted Manuscript</option>
                          <option value="Published Version">Published Version</option>
                          <option value="Correction">Correction</option>
                          <option value="Retraction">Retraction</option>
                          <option value="Updated Document">Updated Document</option>
                        </select>
                      </div>
                      <div>
                        <label className="block font-bold text-slate-700 mb-1">Publication Status</label>
                        <select
                          value={verPubStatus}
                          onChange={(e) => setVerPubStatus(e.target.value)}
                          className="w-full bg-white border border-slate-200 rounded-lg px-2.5 py-2 text-xs"
                        >
                          <option value="Published Version">Published Version</option>
                          <option value="Preprint">Preprint</option>
                          <option value="Revised Preprint">Revised Preprint</option>
                          <option value="Accepted Manuscript">Accepted Manuscript</option>
                          <option value="Correction">Correction</option>
                          <option value="Retraction">Retraction</option>
                          <option value="Updated Document">Updated Document</option>
                        </select>
                      </div>
                      <div>
                        <label className="block font-bold text-slate-700 mb-1">Effective From (Optional)</label>
                        <input
                          type="date"
                          value={verEffFrom}
                          onChange={(e) => setVerEffFrom(e.target.value)}
                          className="w-full bg-white border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs"
                        />
                      </div>
                    </div>
                    <div className="flex justify-end">
                      <button
                        type="submit"
                        disabled={!verFile || verUploading}
                        className="px-4 py-2 rounded-xl bg-royal-600 hover:bg-royal-700 text-white text-xs font-bold disabled:opacity-50"
                      >
                        {verUploading ? "Staging & Indexing..." : "Index & Stage Version"}
                      </button>
                    </div>
                  </form>
                )}

                {versions.length > 0 && (
                  <div className="space-y-2.5">
                    {versions.map((v) => {
                      const isRetracted =
                        v.publication_status === "Retraction" || v.version_type === "Retraction";
                      return (
                        <div
                          key={v.id}
                          className={`p-3.5 rounded-xl border flex flex-col sm:flex-row sm:items-center justify-between gap-3 ${
                            v.is_active
                              ? "bg-royal-50/50 border-royal-300"
                              : "bg-white border-slate-200"
                          }`}
                        >
                          <div className="space-y-1 min-w-0">
                            <div className="flex flex-wrap items-center gap-2 text-xs">
                              <span className="font-extrabold text-slate-900">
                                {v.version_label} (Version {v.version_number})
                              </span>
                              <span
                                className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                  isRetracted
                                    ? "bg-rose-100 text-rose-800 border border-rose-200"
                                    : v.publication_status === "Correction"
                                    ? "bg-amber-100 text-amber-800 border border-amber-200"
                                    : "bg-slate-100 text-slate-700"
                                }`}
                              >
                                {v.publication_status}
                              </span>
                              {v.is_active && (
                                <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 text-[10px] font-bold">
                                  Default Current
                                </span>
                              )}
                              <span className="text-[10px] font-semibold text-slate-500">
                                Status: {v.status}
                              </span>
                            </div>
                            <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-500">
                              <span>Pages: {v.page_count}</span>
                              <span>Chunks: {v.chunks_count}</span>
                              {v.reused_chunks_count > 0 && (
                                <span className="text-emerald-700 font-semibold">
                                  {v.reused_chunks_count} reused embeddings
                                </span>
                              )}
                              {v.effective_from && (
                                <span>
                                  Effective: {new Date(v.effective_from).toLocaleDateString()}
                                  {v.effective_to ? ` - ${new Date(v.effective_to).toLocaleDateString()}` : "+"}
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="flex flex-wrap items-center gap-2 shrink-0">
                            {!v.is_active && v.status === "INDEXED" && (
                              <button
                                type="button"
                                onClick={() => handleActivateVersion(v.id)}
                                className="px-3 py-1.5 rounded-lg bg-white border border-slate-200 hover:border-royal-400 text-xs font-bold text-slate-700 transition"
                              >
                                Set Default
                              </button>
                            )}
                            {paper.project_id && (
                              <Link
                                href={`/chat/${paper.project_id}`}
                                className="px-3 py-1.5 rounded-lg bg-royal-50 hover:bg-royal-100 text-royal-700 text-xs font-bold transition"
                              >
                                Ask in Chat
                              </Link>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}

                {versions.filter((v) => v.status === "INDEXED").length >= 2 && (
                  <div className="pt-3 border-t border-slate-100 space-y-3">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="font-bold text-slate-700">Compare Versions:</span>
                      <select
                        value={compareOldId}
                        onChange={(e) => setCompareOldId(e.target.value)}
                        className="bg-white border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs"
                      >
                        {versions
                          .filter((v) => v.status === "INDEXED")
                          .map((v) => (
                            <option key={v.id} value={v.id}>
                              {v.version_label} ({v.publication_status})
                            </option>
                          ))}
                      </select>
                      <span className="text-slate-400 font-bold">vs</span>
                      <select
                        value={compareNewId}
                        onChange={(e) => setCompareNewId(e.target.value)}
                        className="bg-white border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs"
                      >
                        {versions
                          .filter((v) => v.status === "INDEXED")
                          .map((v) => (
                            <option key={v.id} value={v.id}>
                              {v.version_label} ({v.publication_status})
                            </option>
                          ))}
                      </select>
                      <button
                        type="button"
                        disabled={comparing || !compareOldId || !compareNewId || compareOldId === compareNewId}
                        onClick={handleCompareVersions}
                        className="px-3.5 py-1.5 rounded-lg bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs disabled:opacity-50"
                      >
                        {comparing ? "Comparing..." : "Run Version Diff"}
                      </button>
                    </div>

                    {comparison && (
                      <div className="p-4 rounded-xl bg-white border border-slate-200 space-y-3 text-xs">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-extrabold text-slate-900">
                            Diff: {comparison.old_version.version_label} vs {comparison.new_version.version_label}
                          </span>
                          <div className="flex flex-wrap gap-2 text-[11px]">
                            <span className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 font-semibold">
                              +{comparison.added_sections.length} added
                            </span>
                            <span className="px-2 py-0.5 rounded bg-amber-50 text-amber-700 font-semibold">
                              ~{comparison.modified_sections.length} modified
                            </span>
                            <span className="px-2 py-0.5 rounded bg-rose-50 text-rose-700 font-semibold">
                              -{comparison.removed_sections.length} removed
                            </span>
                          </div>
                        </div>

                        {comparison.changes.length > 0 ? (
                          <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
                            {comparison.changes.map((chg, idx) => (
                              <div key={idx} className="p-2.5 rounded-lg bg-slate-50 border border-slate-200 space-y-1">
                                <div className="flex items-center justify-between gap-2">
                                  <span className="font-bold text-slate-800">{chg.section_name || "General"}</span>
                                  <span
                                    className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                                      chg.change_type === "Potentially Conflicting"
                                        ? "bg-rose-100 text-rose-800"
                                        : chg.change_type === "Added"
                                        ? "bg-emerald-100 text-emerald-800"
                                        : chg.change_type === "Removed"
                                        ? "bg-slate-200 text-slate-700"
                                        : "bg-amber-100 text-amber-800"
                                    }`}
                                  >
                                    {chg.change_type}
                                  </span>
                                </div>
                                {chg.change_summary && <p className="text-slate-600">{chg.change_summary}</p>}
                                {chg.conflict_detail?.note && (
                                  <p className="text-rose-700 font-semibold">{String(chg.conflict_detail.note)}</p>
                                )}
                              </div>
                            ))}
                          </div>
                        ) : (
                          <p className="text-slate-500 italic">No content changes detected between selected versions.</p>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Empty / Not Started State */}
              {!extractionData && runStatus !== "PROCESSING" && (
                <div className="glass-royal-card p-10 rounded-2xl text-center space-y-3">
                  <h2 className="text-base font-bold text-slate-900">
                    {runStatus === "FAILED"
                      ? "Structured Extraction Failed"
                      : "Structured Research Analysis Not Run Yet"}
                  </h2>
                  <p className="text-xs text-slate-500 max-w-lg mx-auto leading-relaxed">
                    {runStatus === "FAILED"
                      ? analysis?.error_message || "Extraction encountered an error. You can retry safely."
                      : "Run Phase 1 extraction to parse all 9 research dimensions directly from indexed paper chunks with verified page and section citations."}
                  </p>
                </div>
              )}

              {/* 9-Field Structured Extraction Cards */}
              {extractionData && (
                <div className="space-y-5">
                  {NINE_FIELDS.map(({ key, label, description }) => {
                    const field = extractionData[key];
                    return (
                      <div key={key} className="glass-royal-card p-4 sm:p-6 rounded-2xl border border-slate-200">
                        <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                          <div>
                            <h2 className="text-sm sm:text-base font-bold text-slate-900">{label}</h2>
                            <p className="text-[11px] text-slate-500">{description}</p>
                          </div>

                          <div className="flex items-center gap-2.5">
                            {field.confidence !== null && field.confidence !== undefined && (
                              <span className="text-xs font-semibold text-slate-600">
                                Confidence:{" "}
                                <strong className="text-royal-700">
                                  {(field.confidence * 100).toFixed(0)}%
                                </strong>
                              </span>
                            )}
                            {renderFieldStatusBadge(field)}
                          </div>
                        </div>

                        {field.status === "not_found" ? (
                          <p className="text-xs italic text-slate-400 bg-slate-50 p-3.5 rounded-xl border border-slate-100">
                            Not reported in the analyzed paper passages.
                          </p>
                        ) : (
                          <div className="space-y-4">
                            {field.text && (
                              <p className="text-xs text-slate-800 leading-relaxed bg-white p-4 rounded-xl border border-slate-200">
                                {field.text}
                              </p>
                            )}

                            {field.items && field.items.length > 0 && (
                              <div className="flex flex-wrap gap-2">
                                {field.items.map((item, idx) => (
                                  <span
                                    key={idx}
                                    className="px-2.5 py-1 rounded-lg bg-royal-50 text-royal-800 border border-royal-200 text-[11px] font-semibold"
                                  >
                                    {item}
                                  </span>
                                ))}
                              </div>
                            )}

                            {field.evidence && field.evidence.length > 0 && (
                              <div className="space-y-2 pt-2 border-t border-slate-100">
                                <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500 block">
                                  Verified Source Evidence ({field.evidence.length})
                                </span>

                                <div className="grid grid-cols-1 gap-2.5">
                                  {field.evidence.map((ev, evIdx) => (
                                    <div
                                      key={evIdx}
                                      className="p-3.5 rounded-xl bg-blue-50/50 border border-blue-200 text-xs space-y-2"
                                    >
                                      <p className="text-slate-700 italic leading-relaxed">
                                        &ldquo;{ev.quote}&rdquo;
                                      </p>
                                      <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-600">
                                        <span className="px-2 py-0.5 rounded bg-royal-100 text-royal-800 font-bold">
                                          Page {ev.page_number}
                                        </span>
                                        {ev.normalized_section && (
                                          <span className="px-2 py-0.5 rounded bg-white border border-slate-200 font-semibold">
                                            Section: {ev.normalized_section}
                                          </span>
                                        )}
                                        {ev.original_section &&
                                          ev.original_section !== ev.normalized_section && (
                                            <span className="text-slate-500">
                                              Heading: &ldquo;{ev.original_section}&rdquo;
                                            </span>
                                          )}
                                        <span className="font-mono text-slate-400 ml-auto">
                                          chunk: {ev.chunk_id.slice(0, 8)}
                                        </span>
                                      </div>
                                    </div>
                                  ))}
                                </div>
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </>
          ) : null}
        </main>
      </div>
    </div>
  );
}
