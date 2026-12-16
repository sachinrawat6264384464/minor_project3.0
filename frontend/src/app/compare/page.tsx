"use client";

import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import { apiRequest, ApiError } from "@/lib/api";
import { Project } from "@/types";

interface ScoreBreakdown {
  methodology: number;
  relevance: number;
  impact: number;
  compliance: number;
  evidence: number;
}

interface RankedPaperItem {
  rank: number;
  is_top_pick: boolean;
  paper_id: string;
  project_id: string;
  project_title: string;
  title: string;
  authors: string[];
  year?: number | null;
  venue?: string | null;
  doi?: string | null;
  citation_count: number;
  is_open_access: boolean;
  ingestion_status: string;
  composite_score: number;
  score_breakdown: ScoreBreakdown;
  academic_rules_passed: string[];
  academic_rules_missing: string[];
  selection_reason: string;
  objective: string;
  methodology: string;
  dataset: string;
  evaluation_metrics: string;
  results: string;
  limitations: string;
  future_work: string;
}

interface PaperRankResponse {
  scope_label: string;
  focus_mode: string;
  research_goal: string;
  total_papers_evaluated: number;
  top_n_requested: number;
  avg_top_score: number;
  full_compliance_count: number;
  evaluation_criteria: string[];
  top_papers: RankedPaperItem[];
  all_ranked_papers: RankedPaperItem[];
}

export default function PaperComparisonPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [scopeProjectId, setScopeProjectId] = useState<string>("all");
  const [topN, setTopN] = useState<number>(5);
  const [focusMode, setFocusMode] = useState<string>("balanced");
  const [researchGoal, setResearchGoal] = useState<string>("");
  const [showAllMatrix, setShowAllMatrix] = useState<boolean>(false);

  const [result, setResult] = useState<PaperRankResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const runComparison = useCallback(
    async (
      projScope: string = scopeProjectId,
      nCount: number = topN,
      mode: string = focusMode,
      goal: string = researchGoal
    ) => {
      setLoading(true);
      setErrorMsg(null);
      try {
        const clampedTopN = Math.max(1, Math.min(100, Number(nCount) || 5));
        const res = await apiRequest<PaperRankResponse>("/compare/rank", {
          method: "POST",
          body: JSON.stringify({
            project_id: projScope === "all" ? null : projScope,
            top_n: clampedTopN,
            research_goal: goal.trim() || null,
            focus_mode: mode,
          }),
        });
        setResult(res);
      } catch (err: any) {
        if (err instanceof ApiError && err.status === 401) {
          setErrorMsg("Please sign in to compare and rank papers in your database.");
        } else {
          setErrorMsg(err?.message || "Failed to compare research papers.");
        }
      } finally {
        setLoading(false);
      }
    },
    [scopeProjectId, topN, focusMode, researchGoal]
  );

  useEffect(() => {
    const initLoad = async () => {
      try {
        const projList = await apiRequest<Project[]>("/projects");
        setProjects(projList);
      } catch {
        setProjects([]);
      }
      await runComparison("all", 5, "balanced", "");
    };
    initLoad();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    runComparison(scopeProjectId, topN, focusMode, researchGoal);
  };

  const matrixRows = showAllMatrix
    ? result?.all_ranked_papers || []
    : result?.top_papers || [];

  return (
    <div className="flex h-screen overflow-hidden bg-canvas">
      <Sidebar projectId={scopeProjectId !== "all" ? scopeProjectId : undefined} />

      <div className="flex-1 flex flex-col min-w-0 h-screen overflow-y-auto">
        <Navbar />

        <main className="p-4 sm:p-6 md:p-8 max-w-7xl mx-auto w-full space-y-6">
          {/* Header */}
          <div className="pb-4 sm:pb-5 border-b border-royal-border flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div>
              <h1 className="text-xl sm:text-2xl md:text-3xl font-extrabold text-slate-900 tracking-tight">
                Academic Paper Comparison &amp; Top-N Selector
              </h1>
              <p className="text-xs sm:text-sm text-slate-500 mt-1">
                Compare all saved research papers across your database using methodology rigor, citation impact, goal alignment, and 5 academic compliance rules.
              </p>
            </div>
            {result && (
              <div className="text-xs font-semibold text-royal-800 bg-royal-50 border border-royal-200 px-3.5 py-2 rounded-xl self-start md:self-auto">
                Scope: {result.scope_label}
              </div>
            )}
          </div>

          {/* Comparison Configuration Form */}
          <form
            onSubmit={handleSubmit}
            className="glass-royal-card p-4 sm:p-6 rounded-2xl border border-slate-200 space-y-4"
          >
            <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
              <div>
                <label className="block text-[11px] font-bold text-slate-700 uppercase tracking-wider mb-1.5">
                  Database Scope
                </label>
                <select
                  value={scopeProjectId}
                  onChange={(e) => setScopeProjectId(e.target.value)}
                  className="w-full px-3 py-2 text-xs sm:text-sm bg-white text-black border border-slate-300 rounded-xl font-semibold outline-none focus:border-royal-600"
                >
                  <option value="all">All Saved Papers (Entire Database)</option>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      Workspace: {p.title} ({p.paper_count ?? 0})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-[11px] font-bold text-slate-700 uppercase tracking-wider mb-1.5">
                  Top Papers Needed (N)
                </label>
                <div className="flex items-center gap-2">
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={topN}
                    onChange={(e) => setTopN(Math.max(1, Number(e.target.value) || 1))}
                    className="w-24 px-3 py-2 text-xs sm:text-sm bg-white text-black border border-slate-300 rounded-xl font-bold outline-none focus:border-royal-600"
                  />
                  <div className="flex gap-1">
                    {[3, 5, 10].map((preset) => (
                      <button
                        key={preset}
                        type="button"
                        onClick={() => setTopN(preset)}
                        className={`px-2.5 py-1.5 rounded-lg text-[11px] font-bold border transition ${
                          topN === preset
                            ? "bg-royal-600 text-white border-royal-600"
                            : "bg-slate-100 text-slate-700 border-slate-200 hover:bg-slate-200"
                        }`}
                      >
                        {preset}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-bold text-slate-700 uppercase tracking-wider mb-1.5">
                  Evaluation Rules Priority
                </label>
                <select
                  value={focusMode}
                  onChange={(e) => setFocusMode(e.target.value)}
                  className="w-full px-3 py-2 text-xs sm:text-sm bg-white text-black border border-slate-300 rounded-xl font-semibold outline-none focus:border-royal-600"
                >
                  <option value="balanced">Balanced Academic Score</option>
                  <option value="methodology">Methodology &amp; Datasets</option>
                  <option value="impact">Citation Impact &amp; Venue</option>
                  <option value="recency">Recent Literature (Year)</option>
                  <option value="reproducibility">Academic Rules &amp; Reproducibility</option>
                </select>
              </div>

              <div className="flex items-end">
                <button
                  type="submit"
                  disabled={loading}
                  className="w-full py-2.5 px-4 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs sm:text-sm shadow-royal transition disabled:opacity-50"
                >
                  {loading ? "Comparing Papers..." : `Compare All & Pick Top ${topN}`}
                </button>
              </div>
            </div>

            <div>
              <label className="block text-[11px] font-bold text-slate-700 uppercase tracking-wider mb-1.5">
                Target Research Topic / Question (Optional — scores alignment against your goal)
              </label>
              <input
                type="text"
                value={researchGoal}
                onChange={(e) => setResearchGoal(e.target.value)}
                placeholder="e.g. Early Type 2 diabetes risk prediction using machine learning & ensemble models"
                className="w-full px-3.5 py-2 text-xs sm:text-sm bg-white text-black placeholder:text-slate-400 border border-slate-300 rounded-xl outline-none focus:border-royal-600 focus:ring-2 focus:ring-royal-100"
              />
            </div>
          </form>

          {errorMsg && (
            <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 font-medium">
              {errorMsg}
            </div>
          )}

          {/* KPI Summary */}
          {result && (
            <>
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
                <div className="glass-royal-card p-4 rounded-2xl">
                  <p className="text-[11px] font-bold uppercase text-slate-400">Papers Compared</p>
                  <p className="text-2xl font-black text-slate-900 mt-1">
                    {result.total_papers_evaluated}
                  </p>
                </div>
                <div className="glass-royal-card p-4 rounded-2xl">
                  <p className="text-[11px] font-bold uppercase text-slate-400">Top-N Selected</p>
                  <p className="text-2xl font-black text-royal-600 mt-1">
                    {result.top_papers.length}
                  </p>
                </div>
                <div className="glass-royal-card p-4 rounded-2xl">
                  <p className="text-[11px] font-bold uppercase text-slate-400">Avg Top Score</p>
                  <p className="text-2xl font-black text-emerald-600 mt-1">
                    {result.avg_top_score}/100
                  </p>
                </div>
                <div className="glass-royal-card p-4 rounded-2xl">
                  <p className="text-[11px] font-bold uppercase text-slate-400">4+/5 Rules Passed</p>
                  <p className="text-2xl font-black text-slate-900 mt-1">
                    {result.full_compliance_count}
                  </p>
                </div>
              </div>

              {/* Academic Evaluation Basis Banner */}
              <div className="rounded-xl bg-slate-50 border border-slate-200 p-4">
                <p className="text-[11px] font-bold uppercase tracking-wider text-slate-600 mb-2">
                  Evaluation Rules &amp; Methodology Basis Applied
                </p>
                <div className="flex flex-wrap gap-2">
                  {result.evaluation_criteria.map((crit) => (
                    <span
                      key={crit}
                      className="text-xs font-medium text-slate-700 bg-white border border-slate-200 px-2.5 py-1 rounded-lg"
                    >
                      {crit}
                    </span>
                  ))}
                </div>
              </div>

              {result.total_papers_evaluated === 0 ? (
                <div className="glass-royal-card p-10 rounded-2xl text-center space-y-3">
                  <p className="text-sm font-bold text-slate-800">
                    No saved papers found in this scope yet.
                  </p>
                  <p className="text-xs text-slate-500">
                    Save research papers from Global Paper Discovery or upload PDFs in your workspace first, then run comparison here.
                  </p>
                  <Link
                    href="/papers"
                    className="inline-block px-4 py-2 rounded-xl bg-royal-600 text-white font-bold text-xs"
                  >
                    Open Paper Discovery
                  </Link>
                </div>
              ) : (
                <>
                  {/* Top-N Ranked Winner Cards */}
                  <div className="space-y-4">
                    <div className="flex items-center justify-between">
                      <h2 className="text-base sm:text-lg font-extrabold text-slate-900">
                        Top {result.top_papers.length} Ranked Research Papers (out of {result.total_papers_evaluated})
                      </h2>
                    </div>

                    <div className="space-y-4">
                      {result.top_papers.map((item) => (
                        <div
                          key={item.paper_id}
                          className="glass-royal-card p-5 rounded-2xl border border-royal-200 space-y-4"
                        >
                          <div className="flex flex-col md:flex-row md:items-start justify-between gap-3">
                            <div className="space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="px-2.5 py-1 rounded-lg bg-royal-600 text-white text-xs font-black">
                                  Rank #{item.rank}
                                </span>
                                <span className="px-2.5 py-1 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200 text-xs font-bold">
                                  Score: {item.composite_score}/100
                                </span>
                                <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[11px] font-semibold">
                                  Workspace: {item.project_title}
                                </span>
                                {item.year && (
                                  <span className="text-xs font-semibold text-slate-500">
                                    {item.year}
                                  </span>
                                )}
                                <span className="text-xs font-semibold text-slate-500">
                                  {item.citation_count} citations
                                </span>
                              </div>

                              <h3 className="text-base sm:text-lg font-extrabold text-slate-900 pt-1">
                                {item.title}
                              </h3>
                              <p className="text-xs text-slate-500">
                                {item.authors?.length ? item.authors.slice(0, 4).join(", ") : "Unknown Authors"}
                                {item.venue ? ` • ${item.venue}` : ""}
                                {item.doi ? ` • DOI: ${item.doi}` : ""}
                              </p>
                            </div>

                            <Link
                              href={`/papers/${item.paper_id}`}
                              className="shrink-0 px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold self-start"
                            >
                              Inspect Paper
                            </Link>
                          </div>

                          <p className="text-xs font-medium text-royal-800 bg-royal-50/70 border border-royal-100 px-3 py-2 rounded-xl">
                            <span className="font-bold">Why Ranked #{item.rank}:</span> {item.selection_reason}
                          </p>

                          {/* 5-Pillar Score Bars */}
                          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
                            {[
                              { label: "Methodology", val: item.score_breakdown.methodology },
                              { label: "Goal Alignment", val: item.score_breakdown.relevance },
                              { label: "Impact & Year", val: item.score_breakdown.impact },
                              { label: "Academic Rules", val: item.score_breakdown.compliance },
                              { label: "Evidence", val: item.score_breakdown.evidence },
                            ].map((bar) => (
                              <div key={bar.label} className="p-2.5 rounded-xl bg-slate-50 border border-slate-200">
                                <div className="flex justify-between text-[11px] font-bold text-slate-700 mb-1">
                                  <span>{bar.label}</span>
                                  <span>{bar.val}</span>
                                </div>
                                <div className="h-1.5 w-full rounded-full bg-slate-200 overflow-hidden">
                                  <div
                                    className="h-full bg-royal-600 rounded-full"
                                    style={{ width: `${Math.min(100, Math.max(4, bar.val))}%` }}
                                  />
                                </div>
                              </div>
                            ))}
                          </div>

                          {/* Structured Methodology / Dataset / Metrics / Limitations */}
                          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
                            <div className="p-3 rounded-xl bg-white border border-slate-200">
                              <span className="font-bold text-slate-900 block mb-1">Methodology &amp; Models</span>
                              <p className="text-slate-600 line-clamp-3">{item.methodology}</p>
                            </div>
                            <div className="p-3 rounded-xl bg-white border border-slate-200">
                              <span className="font-bold text-slate-900 block mb-1">Datasets &amp; Metrics</span>
                              <p className="text-slate-600 line-clamp-3">
                                <strong className="text-slate-800">Dataset:</strong> {item.dataset}
                                {" • "}
                                <strong className="text-slate-800">Metrics:</strong> {item.evaluation_metrics}
                              </p>
                            </div>
                            <div className="p-3 rounded-xl bg-white border border-slate-200">
                              <span className="font-bold text-slate-900 block mb-1">Results &amp; Limitations</span>
                              <p className="text-slate-600 line-clamp-3">
                                <strong className="text-slate-800">Results:</strong> {item.results}
                                {" • "}
                                <strong className="text-slate-800">Limits:</strong> {item.limitations}
                              </p>
                            </div>
                          </div>

                          {/* Academic Rules & Compliance Chips */}
                          <div className="flex flex-wrap items-center gap-1.5 pt-1">
                            <span className="text-[11px] font-bold text-slate-600 mr-1">
                              Academic Rules:
                            </span>
                            {item.academic_rules_passed.map((rule) => (
                              <span
                                key={rule}
                                className="px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-800 border border-emerald-200 text-[10px] font-bold"
                              >
                                {rule}
                              </span>
                            ))}
                            {item.academic_rules_missing.map((rule) => (
                              <span
                                key={rule}
                                className="px-2 py-0.5 rounded-md bg-amber-50 text-amber-800 border border-amber-200 text-[10px] font-semibold"
                              >
                                {rule}
                              </span>
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Side-by-Side Comparison Matrix Table */}
                  <div className="glass-royal-card p-4 sm:p-6 rounded-2xl border border-slate-200 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <h2 className="text-base sm:text-lg font-extrabold text-slate-900">
                          Side-by-Side Comparison Matrix
                        </h2>
                        <p className="text-xs text-slate-500">
                          {showAllMatrix
                            ? `Showing all ${result.all_ranked_papers.length} evaluated papers from your database`
                            : `Showing Top ${result.top_papers.length} selected papers (switch to view all ${result.all_ranked_papers.length})`}
                        </p>
                      </div>

                      <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-xl text-xs font-bold">
                        <button
                          type="button"
                          onClick={() => setShowAllMatrix(false)}
                          className={`px-3 py-1.5 rounded-lg transition ${
                            !showAllMatrix ? "bg-white text-royal-700 shadow-sm" : "text-slate-600"
                          }`}
                        >
                          Top {result.top_papers.length}
                        </button>
                        <button
                          type="button"
                          onClick={() => setShowAllMatrix(true)}
                          className={`px-3 py-1.5 rounded-lg transition ${
                            showAllMatrix ? "bg-white text-royal-700 shadow-sm" : "text-slate-600"
                          }`}
                        >
                          All Papers ({result.all_ranked_papers.length})
                        </button>
                      </div>
                    </div>

                    <div className="overflow-x-auto">
                      <table className="w-full text-left border-collapse text-xs">
                        <thead>
                          <tr className="border-b border-slate-200 text-slate-500 uppercase text-[10px]">
                            <th className="py-2.5 pr-3">Rank</th>
                            <th className="py-2.5 pr-3">Paper &amp; Workspace</th>
                            <th className="py-2.5 pr-3">Year / Cites</th>
                            <th className="py-2.5 pr-3">Methodology</th>
                            <th className="py-2.5 pr-3">Datasets</th>
                            <th className="py-2.5 pr-3">Rules Passed</th>
                            <th className="py-2.5 text-right">Score</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {matrixRows.map((row) => (
                            <tr
                              key={row.paper_id}
                              className={row.is_top_pick ? "bg-royal-50/35" : "bg-white"}
                            >
                              <td className="py-3 pr-3 font-black text-slate-900 whitespace-nowrap">
                                #{row.rank}
                                {row.is_top_pick && (
                                  <span className="ml-1.5 px-1.5 py-0.5 rounded bg-royal-600 text-white text-[9px] uppercase">
                                    Top
                                  </span>
                                )}
                              </td>
                              <td className="py-3 pr-3 max-w-[240px]">
                                <Link
                                  href={`/papers/${row.paper_id}`}
                                  className="font-bold text-slate-900 hover:text-royal-600 line-clamp-2"
                                >
                                  {row.title}
                                </Link>
                                <span className="text-[10px] text-slate-500 block mt-0.5">
                                  {row.project_title}
                                </span>
                              </td>
                              <td className="py-3 pr-3 whitespace-nowrap text-slate-700">
                                {row.year || "N/A"} • {row.citation_count}
                              </td>
                              <td className="py-3 pr-3 max-w-[200px] text-slate-600">
                                <span className="line-clamp-2">{row.methodology}</span>
                              </td>
                              <td className="py-3 pr-3 max-w-[160px] text-slate-600">
                                <span className="line-clamp-2">{row.dataset}</span>
                              </td>
                              <td className="py-3 pr-3 whitespace-nowrap">
                                <span
                                  className={`px-2 py-0.5 rounded font-bold text-[10px] ${
                                    row.academic_rules_passed.length >= 4
                                      ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
                                      : "bg-amber-50 text-amber-800 border border-amber-200"
                                  }`}
                                >
                                  {row.academic_rules_passed.length}/5 Rules
                                </span>
                              </td>
                              <td className="py-3 text-right font-black text-slate-900 whitespace-nowrap">
                                {row.composite_score}/100
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </>
              )}
            </>
          )}
        </main>
      </div>
    </div>
  );
}
