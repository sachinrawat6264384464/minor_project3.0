"use client";

import { useState, useEffect } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import { apiRequest, ApiError } from "@/lib/api";
import { GapAnalysis } from "@/types";

export default function ResearchGapPage() {
  const params = useParams();
  const projectId = params?.projectId as string;

  const [analysis, setAnalysis] = useState<GapAnalysis | null>(null);
  const [failedNotice, setFailedNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeEvidenceTab, setActiveEvidenceTab] = useState<Record<string, "supporting" | "counter">>({});

  const formatFailureMessage = (raw?: string | null) => {
    if (!raw) return "Transient database connection drop.";
    if (raw.includes("[SQL:") || raw.includes("OperationalError") || raw.includes("SSL connection has been closed")) {
      return "Temporary database SSL connection reset during the previous run.";
    }
    return raw;
  };

  useEffect(() => {
    if (projectId) {
      fetchGapAnalysis();
    }
  }, [projectId]);

  useEffect(() => {
    if (!projectId || analysis?.status !== "RUNNING") return;
    const timer = setInterval(() => {
      fetchGapAnalysis(true);
    }, 2500);
    return () => clearInterval(timer);
  }, [projectId, analysis?.status]);

  const fetchGapAnalysis = async (silent = false) => {
    try {
      if (!silent) setLoading(true);
      setError(null);
      const data = await apiRequest<GapAnalysis[]>(`/research-gaps/project/${projectId}`);
      if (data && data.length > 0) {
        const latest = data[0];
        if (latest.status === "FAILED") {
          setFailedNotice(formatFailureMessage(latest.summary));
          const lastCompleted = data.find((item) => item.status === "COMPLETED" && item.candidate_gaps?.length > 0);
          setAnalysis(lastCompleted || latest);
        } else {
          setFailedNotice(null);
          setAnalysis(latest);
        }
      } else {
        setFailedNotice(null);
        setAnalysis(null);
      }
    } catch (err: any) {
      if (!silent) setAnalysis(null);
      if (err instanceof ApiError && err.status === 401) {
        setError("Authentication required. Please sign in to view or run research gap analyses.");
      } else {
        setError(err?.message || "Failed to load research gap analyses.");
      }
    } finally {
      if (!silent) setLoading(false);
    }
  };

  const handleStartAnalysis = async () => {
    try {
      setRunning(true);
      setError(null);
      const res = await apiRequest<GapAnalysis>("/research-gaps/analyze", {
        method: "POST",
        body: JSON.stringify({ project_id: projectId, topic: "Research Gap Analysis" })
      });
      setAnalysis(res);
      setTimeout(() => fetchGapAnalysis(), 2000);
    } catch (err: any) {
      setError(err?.message || "Failed to start research gap analysis.");
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="flex h-[100dvh] overflow-hidden bg-canvas">
      <Sidebar projectId={projectId} />

      <div className="flex-1 flex flex-col min-w-0 h-[100dvh] overflow-y-auto">
        <Navbar />

        <main className="p-4 sm:p-6 md:p-8 max-w-7xl mx-auto w-full">
          {/* Header Banner */}
          <div className="flex flex-col md:flex-row md:items-center justify-between mb-6 sm:mb-8 gap-3 sm:gap-4 pb-4 sm:pb-6 border-b border-royal-border">
            <div>
              <h1 className="text-xl sm:text-2xl font-extrabold text-slate-900 tracking-tight">Research Gap Finder & Validation</h1>
              <p className="text-xs text-slate-500 mt-1">
                {analysis?.status === "FAILED"
                  ? "Identify novel research gaps supported by paper evidence."
                  : analysis?.summary || "Identify novel research gaps supported by paper evidence."}
              </p>
            </div>

            <button
              onClick={handleStartAnalysis}
              disabled={running || analysis?.status === "RUNNING"}
              className="w-full sm:w-auto px-4 py-2 sm:px-5 sm:py-2.5 rounded-xl bg-royal-gradient hover:opacity-95 text-white font-bold text-xs shadow-royal transition shrink-0 disabled:opacity-60"
            >
              {running || analysis?.status === "RUNNING" ? "Running 9-Stage Analysis..." : "Run Research Gap Analysis"}
            </button>
          </div>

          {/* Scope & 9-Stage Pipeline Clarification Banner */}
          <div className="mb-6 p-4 rounded-xl bg-blue-50/80 border border-blue-200 text-xs text-slate-700 leading-relaxed space-y-2">
            <div>
              <strong className="text-royal-800">What &ldquo;9-Stage Gap Analysis&rdquo; Means:</strong>{" "}
              &ldquo;9-Stage&rdquo; refers to the <strong>9 internal verification steps</strong> (scope, paper collection, structured extraction lookup, cross-paper matrix, gap synthesis, global counter-evidence check, excerpt verification, confidence scoring, and persistence) — <strong>not 9 gap cards</strong>. It synthesizes <strong>all saved papers in this workspace together</strong> and outputs typically <strong>2–4 evidence-verified cross-paper gaps</strong> below.
            </div>
            <div className="pt-1 border-t border-blue-200/70 flex flex-wrap items-center justify-between gap-2">
              <span className="text-slate-600">
                Looking for each paper&apos;s <strong>9 Research Dimensions</strong> (Objective, Problem Statement, Methodology, Models, Datasets, Metrics, Results, Limitations, Future Work)?
              </span>
              <Link
                href={`/workspace/${projectId}`}
                className="px-3 py-1 rounded-lg bg-white border border-blue-300 text-royal-700 font-bold hover:bg-blue-100/60 transition shrink-0"
              >
                Open Workspace Papers
              </Link>
            </div>
          </div>

          {(analysis?.status === "FAILED" || failedNotice) && (
            <div className="mb-6 p-4 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900">
              <strong>Previous run could not complete:</strong>{" "}
              {failedNotice || formatFailureMessage(analysis?.summary)} Click{" "}
              <strong>Run Research Gap Analysis</strong> to run a fresh analysis.
            </div>
          )}

          {/* Error or Empty State */}
          {error && (
            <div className="mb-6 p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800">
              <span>{error}</span>
            </div>
          )}

          {!loading && !error && !analysis && (
            <div className="glass-royal-card p-10 rounded-2xl text-center">
              <p className="text-sm font-bold text-slate-900 mb-1">No Gap Analysis Available Yet</p>
              <p className="text-xs text-slate-500">Click "Run Research Gap Analysis" above to analyze this project workspace.</p>
            </div>
          )}

          {/* Candidate Gaps List */}
          {analysis && analysis.candidate_gaps.length > 0 && (
            <div className="mb-3 flex items-center justify-between text-xs text-slate-600">
              <span className="font-bold text-slate-800">
                Showing {analysis.candidate_gaps.length} Evidence-Verified Research Gap(s)
              </span>
              <span className="text-[11px] text-slate-500">Scroll down to view all gap cards</span>
            </div>
          )}
          <div className="space-y-6">
            {analysis?.candidate_gaps.map((gap) => {
              const currentTab = activeEvidenceTab[gap.id] || "supporting";
              const supportingEv = gap.evidence_items.filter((e) => e.evidence_type === "SUPPORTING");
              const counterEv = gap.evidence_items.filter((e) => e.evidence_type === "CONTRADICTING");

              return (
                <div key={gap.id} className="glass-royal-card p-4 sm:p-6 rounded-2xl border-l-4 border-l-royal-600">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                    <span className="px-3 py-1 rounded-full bg-royal-50 text-royal-700 font-bold text-xs border border-royal-200">
                      {gap.category}
                    </span>
                    
                    <div className="flex items-center gap-3">
                      <span className="text-xs font-semibold text-slate-600">
                        Confidence: <strong className="text-royal-600">{(gap.confidence_score * 100).toFixed(0)}%</strong>
                      </span>
                      <span className="px-2.5 py-0.5 rounded-md bg-emerald-100 text-emerald-800 text-[11px] font-bold">
                        {gap.evidence_strength} STRENGTH
                      </span>
                    </div>
                  </div>

                  <h3 className="text-base sm:text-lg font-bold text-slate-900 mb-2">{gap.title}</h3>
                  <p className="text-xs text-slate-600 leading-relaxed mb-4 sm:mb-6">{gap.description}</p>

                  {/* Research Question & Experiment Proposal Box */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 sm:gap-4 mb-4 sm:mb-6 p-3.5 sm:p-4 rounded-xl bg-royal-offwhite border border-slate-200">
                    <div>
                      <span className="text-[11px] font-bold text-royal-700 uppercase tracking-wider block mb-1">
                        Proposed Research Question
                      </span>
                      <p className="text-xs text-slate-800 font-medium italic">"{gap.potential_question}"</p>
                    </div>

                    <div>
                      <span className="text-[11px] font-bold text-royal-700 uppercase tracking-wider block mb-1">
                        Suggested Validation Experiment
                      </span>
                      <p className="text-xs text-slate-800 font-medium">{gap.suggested_experiment}</p>
                    </div>
                  </div>

                  {/* Evidence Matrix Tabs */}
                  <div>
                    <div className="flex items-center gap-3 border-b border-slate-200 mb-3">
                      <button
                        onClick={() => setActiveEvidenceTab({ ...activeEvidenceTab, [gap.id]: "supporting" })}
                        className={`pb-2 font-semibold text-xs transition ${
                          currentTab === "supporting" ? "text-royal-600 border-b-2 border-royal-600" : "text-slate-400"
                        }`}
                      >
                        Supporting Evidence ({supportingEv.length})
                      </button>
                      <button
                        onClick={() => setActiveEvidenceTab({ ...activeEvidenceTab, [gap.id]: "counter" })}
                        className={`pb-2 font-semibold text-xs transition ${
                          currentTab === "counter" ? "text-royal-600 border-b-2 border-royal-600" : "text-slate-400"
                        }`}
                      >
                        Counter-Evidence Check ({counterEv.length})
                      </button>
                    </div>

                    <div className="space-y-2">
                      {currentTab === "supporting" ? (
                        supportingEv.length > 0 ? (
                          supportingEv.map((ev, idx) => (
                            <div key={idx} className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs">
                              <div className="flex items-center justify-between mb-1">
                                <span className="font-bold text-slate-900">{ev.paper_title} (Page {ev.page_number})</span>
                                <span className="px-2 py-0.5 rounded bg-royal-100 text-royal-700 text-[10px] font-bold">
                                  {ev.is_explicit} STATED
                                </span>
                              </div>
                              <p className="text-slate-600 italic">&ldquo;{ev.excerpt}&rdquo;</p>
                            </div>
                          ))
                        ) : (
                          <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-600">
                            No supporting excerpts recorded for this candidate gap.
                          </div>
                        )
                      ) : counterEv.length > 0 ? (
                        counterEv.map((ev, idx) => (
                          <div key={idx} className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs">
                            <div className="flex items-center justify-between mb-1">
                              <span className="font-bold text-slate-900">{ev.paper_title} (Page {ev.page_number})</span>
                              <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px] font-bold">
                                COUNTER-EVIDENCE
                              </span>
                            </div>
                            <p className="text-slate-700 italic">&ldquo;{ev.excerpt}&rdquo;</p>
                          </div>
                        ))
                      ) : (
                        <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-900">
                          No contradicting publications found in recent literature. Candidate gap validated!
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </main>
      </div>
    </div>
  );
}
