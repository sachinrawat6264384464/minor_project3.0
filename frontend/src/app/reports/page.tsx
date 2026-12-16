"use client";

import { useState, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import { apiRequest, ApiError } from "@/lib/api";
import { Project, Paper } from "@/types";

interface IncludedPaperMeta {
  id?: string;
  title: string;
  year?: number;
  venue?: string;
}

export default function ReportsPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [projectPapers, setProjectPapers] = useState<Paper[]>([]);
  const [apiError, setApiError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);

  const [reports, setReports] = useState<any[]>([]);
  const [selectedReport, setSelectedReport] = useState<any | null>(null);

  const fetchProjects = async () => {
    try {
      setApiError(null);
      const data = await apiRequest<Project[]>("/projects");
      setProjects(data);
      if (data.length > 0) {
        setSelectedProjectId(data[0].id);
      }
    } catch (err: any) {
      setProjects([]);
      if (err instanceof ApiError && err.status === 401) {
        setApiError("Authentication required. Please sign in to load literature reports.");
      } else {
        setApiError(err?.message || "Failed to load projects.");
      }
    }
  };

  const fetchProjectReportsAndPapers = async (projId: string) => {
    try {
      const [reportsRes, papersRes] = await Promise.all([
        apiRequest<any[]>(`/reports/project/${projId}`),
        apiRequest<Paper[]>(`/papers/project/${projId}`).catch(() => []),
      ]);
      setReports(reportsRes);
      setSelectedReport(reportsRes.length > 0 ? reportsRes[0] : null);
      setProjectPapers(papersRes);
    } catch (err: any) {
      setReports([]);
      setSelectedReport(null);
      setApiError((prev) => prev || err?.message || "Failed to fetch reports.");
    }
  };

  const handleGenerateReport = async () => {
    if (!selectedProjectId || generating) return;
    setGenerating(true);
    try {
      setApiError(null);
      const proj = projects.find((p) => p.id === selectedProjectId);
      const newReport = await apiRequest<any>("/reports", {
        method: "POST",
        body: JSON.stringify({
          project_id: selectedProjectId,
          title: `${proj?.title || "Project"} — Literature Review`,
          report_type: "LITERATURE_REVIEW",
        }),
      });
      setReports((prev) => [newReport, ...prev]);
      setSelectedReport(newReport);
    } catch (err: any) {
      setApiError(err?.message || "Failed to generate report.");
    } finally {
      setGenerating(false);
    }
  };

  useEffect(() => {
    fetchProjects();
  }, []);

  useEffect(() => {
    if (selectedProjectId) {
      fetchProjectReportsAndPapers(selectedProjectId);
    }
  }, [selectedProjectId]);

  const handleDownloadMarkdown = (r: any) => {
    const md = r.content_markdown || r.content || "";
    const blob = new Blob([md], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${(r.title || "report").replace(/\s+/g, "_")}.md`;
    a.click();
  };

  const activeProject = projects.find((p) => p.id === selectedProjectId) || null;
  const metaPapers: IncludedPaperMeta[] =
    selectedReport?.metadata_json?.included_papers &&
    Array.isArray(selectedReport.metadata_json.included_papers)
      ? selectedReport.metadata_json.included_papers
      : projectPapers.map((p) => ({
          id: p.id,
          title: p.title,
          year: p.year,
          venue: p.venue,
        }));

  return (
    <div className="flex h-screen overflow-hidden bg-canvas">
      <Sidebar projectId={selectedProjectId || undefined} />

      <div className="flex-1 flex flex-col min-w-0 h-screen overflow-y-auto">
        <Navbar />

        <main className="p-4 sm:p-6 md:p-8 max-w-7xl mx-auto w-full">
          {/* Header Banner */}
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 sm:gap-4 mb-6 sm:mb-8 pb-4 sm:pb-6 border-b border-royal-border">
            <div>
              <h1 className="text-xl sm:text-2xl md:text-3xl font-extrabold text-slate-900 tracking-tight">
                Literature Reports
              </h1>
              <p className="text-xs sm:text-sm text-slate-500 mt-1">
                Structured literature synthesis reports showing the exact project workspace, included research papers, and detected gaps.
              </p>
            </div>

            {/* Project Selector */}
            <div className="flex flex-wrap items-center gap-2 sm:gap-3 self-start md:self-auto w-full md:w-auto">
              <div className="bg-white px-3 py-2 rounded-xl border border-royal-border text-xs w-full sm:w-auto">
                <label className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mr-2">
                  Workspace:
                </label>
                <select
                  value={selectedProjectId}
                  onChange={(e) => setSelectedProjectId(e.target.value)}
                  className="font-bold text-slate-800 bg-transparent outline-none cursor-pointer"
                >
                  {projects.length === 0 ? (
                    <option value="">No projects</option>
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

          {apiError && (
            <div className="mb-6 p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800">
              <span>{apiError}</span>
            </div>
          )}

          {/* Reports Layout */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-5 sm:gap-8">
            <div className="space-y-4">
              <button
                onClick={handleGenerateReport}
                disabled={!selectedProjectId || generating}
                className="w-full py-2.5 px-4 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs shadow-royal transition disabled:opacity-50"
              >
                {generating ? "Generating Report..." : "+ Generate New Literature Report"}
              </button>

              {reports.map((r) => {
                const count =
                  r.metadata_json?.paper_count ?? projectPapers.length;
                return (
                  <div
                    key={r.id}
                    onClick={() => setSelectedReport(r)}
                    className={`glass-royal-card p-5 rounded-2xl cursor-pointer transition border-l-4 ${
                      selectedReport?.id === r.id
                        ? "border-l-royal-600 bg-royal-50/50"
                        : "border-l-transparent hover:border-l-royal-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 mb-2">
                      <span className="px-2.5 py-0.5 rounded bg-royal-100 text-royal-700 font-bold text-[10px] uppercase inline-block">
                        {r.report_type || "LITERATURE_REVIEW"}
                      </span>
                      <span className="text-[10px] font-bold text-slate-500">
                        {count} {count === 1 ? "Paper" : "Papers"}
                      </span>
                    </div>
                    <h4 className="text-sm font-bold text-slate-900 mb-1.5">{r.title}</h4>
                    {activeProject && (
                      <p className="text-[11px] text-slate-500 line-clamp-1 mb-1">
                        Topic: {activeProject.research_topic}
                      </p>
                    )}
                    <span className="text-[11px] text-slate-400">
                      Generated {r.created_at ? new Date(r.created_at).toLocaleDateString() : ""}
                    </span>
                  </div>
                );
              })}
            </div>

            <div className="lg:col-span-2 glass-royal-card p-4 sm:p-8 rounded-2xl flex flex-col border border-slate-200">
              {selectedReport ? (
                <div className="space-y-5">
                  <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-200">
                    <div>
                      <h3 className="text-base sm:text-xl font-bold text-slate-900">
                        {selectedReport.title}
                      </h3>
                      <p className="text-xs text-slate-500 mt-1">
                        Workspace:{" "}
                        <span className="font-semibold text-slate-800">
                          {selectedReport.metadata_json?.project_title || activeProject?.title || "Active Workspace"}
                        </span>{" "}
                        • Topic:{" "}
                        <span className="font-semibold text-slate-800">
                          {selectedReport.metadata_json?.research_topic || activeProject?.research_topic || "N/A"}
                        </span>
                      </p>
                    </div>
                    <button
                      onClick={() => handleDownloadMarkdown(selectedReport)}
                      className="px-3.5 py-2 sm:px-4 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs shadow-royal transition shrink-0"
                    >
                      Download Report (.md)
                    </button>
                  </div>

                  {/* Clear Provenance Banner: Which Research Papers Are Included */}
                  <div className="rounded-xl bg-royal-50/70 border border-royal-200 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                      <span className="text-xs font-bold text-royal-900 uppercase tracking-wide">
                        Papers Covered in This Literature Report ({metaPapers.length})
                      </span>
                      <span className="text-[11px] font-medium text-royal-700">
                        Synthesized from your active project workspace
                      </span>
                    </div>
                    {metaPapers.length > 0 ? (
                      <ol className="space-y-1.5 text-xs text-slate-700 list-decimal list-inside">
                        {metaPapers.map((mp, idx) => (
                          <li key={mp.id || idx} className="leading-snug">
                            <span className="font-semibold text-slate-900">{mp.title}</span>
                            {(mp.year || mp.venue) && (
                              <span className="text-slate-500">
                                {" "}
                                ({[mp.year, mp.venue].filter(Boolean).join(" • ")})
                              </span>
                            )}
                          </li>
                        ))}
                      </ol>
                    ) : (
                      <p className="text-xs text-slate-600">
                        No research papers were saved in this workspace when the report was generated.
                      </p>
                    )}
                  </div>

                  {/* Clean Formatted Literature Report (No Raw ** or ## Markdown Syntax) */}
                  <div className="bg-white p-4 sm:p-6 rounded-xl border border-slate-200 text-slate-800">
                    <ReactMarkdown
                      components={{
                        h1: ({ children }) => (
                          <h1 className="text-lg sm:text-xl font-extrabold text-slate-900 mt-2 mb-3 pb-2 border-b border-slate-200">
                            {children}
                          </h1>
                        ),
                        h2: ({ children }) => (
                          <h2 className="text-base sm:text-lg font-bold text-slate-900 mt-6 mb-2.5">
                            {children}
                          </h2>
                        ),
                        h3: ({ children }) => (
                          <h3 className="text-sm sm:text-base font-bold text-slate-900 mt-4 mb-2">
                            {children}
                          </h3>
                        ),
                        p: ({ children }) => (
                          <p className="text-xs sm:text-sm text-slate-700 leading-relaxed mb-3 font-sans">
                            {children}
                          </p>
                        ),
                        ul: ({ children }) => (
                          <ul className="list-disc pl-5 space-y-1.5 mb-3 text-xs sm:text-sm text-slate-700 font-sans">
                            {children}
                          </ul>
                        ),
                        ol: ({ children }) => (
                          <ol className="list-decimal pl-5 space-y-1.5 mb-3 text-xs sm:text-sm text-slate-700 font-sans">
                            {children}
                          </ol>
                        ),
                        li: ({ children }) => (
                          <li className="leading-relaxed">{children}</li>
                        ),
                        strong: ({ children }) => (
                          <strong className="font-bold text-slate-900">{children}</strong>
                        ),
                        em: ({ children }) => (
                          <em className="italic text-slate-700">{children}</em>
                        ),
                        hr: () => <hr className="my-4 border-slate-200" />,
                        code: ({ children }) => (
                          <code className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-800 font-semibold text-xs">
                            {children}
                          </code>
                        ),
                      }}
                    >
                      {selectedReport.content_markdown || selectedReport.content || ""}
                    </ReactMarkdown>
                  </div>
                </div>
              ) : (
                <div className="text-center py-12 text-xs text-slate-500">
                  No reports generated for this project yet. Click &quot;+ Generate New Literature Report&quot; to create one.
                </div>
              )}
            </div>
          </div>
        </main>
      </div>
    </div>
  );
}
