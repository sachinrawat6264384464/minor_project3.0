"use client";

import { useState, useEffect, useCallback } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import {
  ArrowLeft,
  Sparkles,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
  HelpCircle,
  XCircle,
  FileText,
  Quote,
  BookOpen,
  Cpu,
  AlertCircle,
  ShieldCheck,
} from "lucide-react";
import { apiRequest, ApiError } from "@/lib/api";
import {
  Paper,
  PaperAnalysisResponse,
  PaperExtractionData,
  ExtractedField,
  ExtractionTriggerResponse,
  AnalysisRunStatus,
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

  const loadData = useCallback(async () => {
    if (!paperId) return;
    try {
      setApiError(null);
      const [paperRes, analysisRes] = await Promise.all([
        apiRequest<Paper>(`/papers/${paperId}`),
        apiRequest<PaperAnalysisResponse>(`/papers/${paperId}/analysis`),
      ]);
      setPaper(paperRes);
      setAnalysis(analysisRes);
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

  const renderRunStatusBadge = (status: AnalysisRunStatus) => {
    switch (status) {
      case "COMPLETED":
        return (
          <span className="px-3 py-1 rounded-full bg-emerald-100 text-emerald-800 border border-emerald-200 text-xs font-bold inline-flex items-center gap-1.5">
            <CheckCircle2 className="w-3.5 h-3.5" /> Completed
          </span>
        );
      case "PARTIAL":
        return (
          <span className="px-3 py-1 rounded-full bg-amber-100 text-amber-800 border border-amber-200 text-xs font-bold inline-flex items-center gap-1.5">
            <AlertTriangle className="w-3.5 h-3.5" /> Partially Extracted
          </span>
        );
      case "PROCESSING":
        return (
          <span className="px-3 py-1 rounded-full bg-blue-100 text-blue-800 border border-blue-200 text-xs font-bold inline-flex items-center gap-1.5">
            <RefreshCw className="w-3.5 h-3.5 animate-spin" /> Processing
          </span>
        );
      case "FAILED":
        return (
          <span className="px-3 py-1 rounded-full bg-rose-100 text-rose-800 border border-rose-200 text-xs font-bold inline-flex items-center gap-1.5">
            <XCircle className="w-3.5 h-3.5" /> Failed
          </span>
        );
      default:
        return (
          <span className="px-3 py-1 rounded-full bg-slate-100 text-slate-700 border border-slate-200 text-xs font-bold inline-flex items-center gap-1.5">
            <HelpCircle className="w-3.5 h-3.5" /> Not Started
          </span>
        );
    }
  };

  const renderFieldStatusBadge = (field: ExtractedField) => {
    if (field.status === "found") {
      return (
        <span className="px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-[11px] font-bold inline-flex items-center gap-1">
          <CheckCircle2 className="w-3 h-3" /> Found
        </span>
      );
    }
    if (field.status === "uncertain") {
      return (
        <span className="px-2.5 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200 text-[11px] font-bold inline-flex items-center gap-1">
          <AlertTriangle className="w-3 h-3" /> Uncertain
        </span>
      );
    }
    return (
      <span className="px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-500 border border-slate-200 text-[11px] font-bold inline-flex items-center gap-1">
        <XCircle className="w-3 h-3" /> Not Found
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

        <main className="p-8 max-w-7xl mx-auto w-full">
          {paper?.project_id && (
            <Link
              href={`/workspace/${paper.project_id}`}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-royal-600 mb-5 transition"
            >
              <ArrowLeft className="w-3.5 h-3.5" /> Back to Project Workspace
            </Link>
          )}

          {apiError && (
            <div className="mb-6 p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center justify-between gap-4">
              <div className="flex items-center gap-2">
                <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
                <span>{apiError}</span>
              </div>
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
            <div className="glass-royal-card p-12 rounded-2xl text-center text-xs text-slate-500 flex items-center justify-center gap-2">
              <RefreshCw className="w-4 h-4 animate-spin text-royal-600" />
              Loading paper metadata and structured analysis...
            </div>
          ) : paper ? (
            <>
              {/* Paper Header Summary */}
              <div className="glass-royal-card p-6 rounded-2xl mb-8">
                <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-6">
                  <div className="space-y-2 flex-1">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="px-2.5 py-0.5 rounded-full bg-royal-100 text-royal-700 font-bold">
                        Ingestion: {paper.ingestion_status}
                      </span>
                      {paper.year && <span className="text-slate-500 font-medium">Year: {paper.year}</span>}
                      {paper.venue && <span className="text-slate-500 font-medium">• {paper.venue}</span>}
                      {paper.doi && <span className="text-slate-400 font-mono text-[11px]">DOI: {paper.doi}</span>}
                    </div>

                    <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight leading-snug">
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
                      className="px-5 py-2.5 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs shadow-royal transition flex items-center gap-2 disabled:opacity-50"
                    >
                      {triggering || runStatus === "PROCESSING" ? (
                        <>
                          <RefreshCw className="w-3.5 h-3.5 animate-spin" /> Extracting...
                        </>
                      ) : extractionData ? (
                        <>
                          <RefreshCw className="w-3.5 h-3.5" /> Re-Extract 9 Fields
                        </>
                      ) : (
                        <>
                          <Sparkles className="w-3.5 h-3.5" /> Run Structured Extraction
                        </>
                      )}
                    </button>
                  </div>
                </div>

                {/* Analysis Telemetry Strip */}
                {analysis && analysis.status !== "NOT_STARTED" && (
                  <div className="mt-5 pt-4 border-t border-slate-200 flex flex-wrap items-center gap-4 text-[11px] text-slate-500">
                    <span className="inline-flex items-center gap-1">
                      <ShieldCheck className="w-3.5 h-3.5 text-royal-600" />
                      Evidence-Grounded Schema v{analysis.extraction_version}
                    </span>
                    {analysis.provider_used && (
                      <span className="inline-flex items-center gap-1">
                        <Cpu className="w-3.5 h-3.5 text-slate-400" />
                        {analysis.provider_used} ({analysis.model_used || "default"})
                      </span>
                    )}
                    {analysis.error_message && (
                      <span className="text-rose-700 font-semibold">
                        Note: {analysis.error_message}
                      </span>
                    )}
                  </div>
                )}
              </div>

              {/* Empty / Not Started State */}
              {!extractionData && runStatus !== "PROCESSING" && (
                <div className="glass-royal-card p-10 rounded-2xl text-center space-y-3">
                  <FileText className="w-10 h-10 text-royal-500 mx-auto" />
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
                      <div key={key} className="glass-royal-card p-6 rounded-2xl border border-slate-200">
                        <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                          <div>
                            <h2 className="text-base font-bold text-slate-900">{label}</h2>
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
                                <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500 inline-flex items-center gap-1">
                                  <Quote className="w-3 h-3 text-royal-600" />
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
                                        <span className="px-2 py-0.5 rounded bg-royal-100 text-royal-800 font-bold inline-flex items-center gap-1">
                                          <BookOpen className="w-3 h-3" /> Page {ev.page_number}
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
