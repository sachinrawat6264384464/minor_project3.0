"use client";

import { useState, useEffect } from "react";
import { useParams } from "next/navigation";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import { 
  Sparkles, 
  CheckCircle, 
  AlertTriangle, 
  ShieldCheck, 
  FileText, 
  FlaskConical, 
  HelpCircle, 
  ArrowRight,
  TrendingUp,
  RefreshCw
} from "lucide-react";
import { apiRequest, ApiError } from "@/lib/api";
import { GapAnalysis } from "@/types";

export default function ResearchGapPage() {
  const params = useParams();
  const projectId = params?.projectId as string;

  const [analysis, setAnalysis] = useState<GapAnalysis | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeEvidenceTab, setActiveEvidenceTab] = useState<Record<string, "supporting" | "counter">>({});

  useEffect(() => {
    if (projectId) {
      fetchGapAnalysis();
    }
  }, [projectId]);

  const fetchGapAnalysis = async () => {
    try {
      setLoading(true);
      setError(null);
      const data = await apiRequest<GapAnalysis[]>(`/research-gaps/project/${projectId}`);
      if (data && data.length > 0) {
        setAnalysis(data[0]);
      } else {
        setAnalysis(null);
      }
    } catch (err: any) {
      setAnalysis(null);
      if (err instanceof ApiError && err.status === 401) {
        setError("Authentication required. Please sign in to view or run research gap analyses.");
      } else {
        setError(err?.message || "Failed to load research gap analyses.");
      }
    } finally {
      setLoading(false);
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
    <div className="flex min-h-screen bg-canvas">
      <Sidebar projectId={projectId} />

      <div className="flex-1 flex flex-col min-w-0">
        <Navbar />

        <main className="p-8 max-w-7xl mx-auto w-full">
          {/* Header Banner */}
          <div className="flex flex-col md:flex-row md:items-center justify-between mb-8 gap-4 pb-6 border-b border-royal-border">
            <div>
              <div className="flex items-center gap-2 mb-2">
                <span className="px-3 py-1 rounded-full bg-royal-100 text-royal-700 font-bold text-xs flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5" /> 9-Stage Evidence Matrix Engine
                </span>
              </div>
              <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">Research Gap Finder & Validation</h1>
              <p className="text-xs text-slate-500 mt-1">{analysis?.summary || "Identify novel research gaps supported by paper evidence."}</p>
            </div>

            <button
              onClick={handleStartAnalysis}
              disabled={running}
              className="px-5 py-2.5 rounded-xl bg-royal-gradient hover:opacity-95 text-white font-bold text-xs shadow-royal transition flex items-center gap-2"
            >
              <RefreshCw className={`w-4 h-4 ${running ? "animate-spin" : ""}`} />
              {running ? "Running 9-Stage Analysis..." : "Run Research Gap Analysis"}
            </button>
          </div>

          {/* Error or Empty State */}
          {error && (
            <div className="mb-6 p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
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
          <div className="space-y-6">
            {analysis?.candidate_gaps.map((gap) => {
              const currentTab = activeEvidenceTab[gap.id] || "supporting";
              const supportingEv = gap.evidence_items.filter((e) => e.evidence_type === "SUPPORTING");
              const counterEv = gap.evidence_items.filter((e) => e.evidence_type === "CONTRADICTING");

              return (
                <div key={gap.id} className="glass-royal-card p-6 rounded-2xl border-l-4 border-l-royal-600">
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

                  <h3 className="text-lg font-bold text-slate-900 mb-2">{gap.title}</h3>
                  <p className="text-xs text-slate-600 leading-relaxed mb-6">{gap.description}</p>

                  {/* Research Question & Experiment Proposal Box */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-6 p-4 rounded-xl bg-royal-offwhite border border-slate-200">
                    <div>
                      <span className="text-[11px] font-bold text-royal-700 uppercase tracking-wider flex items-center gap-1.5 mb-1">
                        <HelpCircle className="w-3.5 h-3.5" /> Proposed Research Question
                      </span>
                      <p className="text-xs text-slate-800 font-medium italic">"{gap.potential_question}"</p>
                    </div>

                    <div>
                      <span className="text-[11px] font-bold text-royal-700 uppercase tracking-wider flex items-center gap-1.5 mb-1">
                        <FlaskConical className="w-3.5 h-3.5" /> Suggested Validation Experiment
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
                        supportingEv.map((ev, idx) => (
                          <div key={idx} className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs">
                            <div className="flex items-center justify-between mb-1">
                              <span className="font-bold text-slate-900">{ev.paper_title} (Page {ev.page_number})</span>
                              <span className="px-2 py-0.5 rounded bg-royal-100 text-royal-700 text-[10px] font-bold">
                                {ev.is_explicit} STATED
                              </span>
                            </div>
                            <p className="text-slate-600 italic">"{ev.excerpt}"</p>
                          </div>
                        ))
                      ) : (
                        <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-900 flex items-center gap-2">
                          <CheckCircle className="w-4 h-4 text-emerald-600" /> No contradicting publications found in recent literature. Candidate gap validated!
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
